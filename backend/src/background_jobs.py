"""后台任务：回收站定时清理循环 + Word 导入临时文件过期清扫 + 快速历史自动快照（C6 S2b）。

进程内 asyncio 后台任务，uvicorn lifespan 启停。无外部调度依赖。
- 阻塞 SQLite / 文件 I/O 通过 asyncio.to_thread 挪出事件循环，避免拖慢并发请求。
- 回收站循环每轮重读配置，策略改动在下一轮（≤ interval）生效，无需重启。
- docx 临时上传按固定 24 小时 TTL 清扫：启动即跑一次，其后每小时一次。
- 快速历史：启动即跑一轮，其后按 start + k·300 秒对齐；超时轮次跳过错过的时隙，单任务不重叠。
  停止时先置位 stop 事件（进行中的轮次在项目/阶段之间收尾），再取消并等待工作线程排水。
- 测试隔离：CRF_DISABLE_BACKGROUND_JOBS=1 时不启动循环；回收站默认两条规则关闭，即使循环运行也是 no-op。
- 单实例限制：N 个应用实例会跑 N 个循环，行为仍正确（删前重查 + 单项目事务使重复工作变 no-op），
  但浪费，与现有限流器同属单节点限制。快速历史的租约与重活槽也只在进程内互斥。
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import logging
import math
import os
import threading
import time
from collections.abc import Awaitable, Callable
from typing import Any

from src.services import system_maintenance

logger = logging.getLogger("src.background_jobs")

_DISABLE_ENV = "CRF_DISABLE_BACKGROUND_JOBS"
_DISABLED_VALUES = {"1", "true", "yes", "on"}
_DOCX_TEMP_SWEEP_INTERVAL_MINUTES = 60
QUICK_HISTORY_INTERVAL_SECONDS = 300


def should_enable_background_jobs() -> bool:
    """CRF_DISABLE_BACKGROUND_JOBS=1/true/yes/on 时关闭后台任务。"""
    raw = os.environ.get(_DISABLE_ENV, "").strip().lower()
    return raw not in _DISABLED_VALUES


async def _run_loop_with_ticket(
    ticket: system_maintenance.TicketHandle | None, loop_factory: Callable[[], Awaitable[Any]]
) -> None:
    if ticket is None:
        await loop_factory()
        return
    with system_maintenance.bind_ticket(ticket):
        try:
            await loop_factory()
        finally:
            ticket.close()


async def _await_owned_thread(fn: Callable[[], Any]) -> Any:
    from src.services.await_drain import await_with_drain

    controller = system_maintenance.active_controller()
    ticket = controller.open_child_for_current("background_worker") if controller is not None else None
    claim_lock = threading.Lock()
    claim = {"state": "pending"}

    def wrapped() -> Any:
        with claim_lock:
            if claim["state"] != "pending":
                return None
            claim["state"] = "running"
        if ticket is None:
            return fn()
        with system_maintenance.bind_ticket(ticket):
            try:
                return fn()
            finally:
                ticket.close()

    try:
        return await await_with_drain(asyncio.to_thread(wrapped), track_child=False)
    except BaseException:
        with claim_lock:
            abandoned = claim["state"] == "pending"
            if abandoned:
                claim["state"] = "abandoned"
        if abandoned and ticket is not None:
            ticket.close()
        raise


def _run_cleanup_once_sync() -> dict:
    """在工作线程里跑一轮清理：自建 Session，不复用请求作用域依赖。"""
    from sqlalchemy.orm import Session

    from src.database import get_engine
    from src.services.recycle_bin_cleanup_service import run_recycle_bin_cleanup

    with Session(get_engine()) as session:
        return run_recycle_bin_cleanup(session)


async def _recycle_bin_cleanup_loop() -> None:
    """回收站清理循环：启动即跑一次，其后按 interval 每轮重读配置。"""
    from src.config import get_config

    while True:
        try:
            report = await _await_owned_thread(_run_cleanup_once_sync)
            purged = report.get("purged_count", 0)
            blocked = report.get("blocked_count", 0)
            if purged or blocked:
                from src.services.project_size_service import format_bytes

                logger.info(
                    "回收站定时清理：彻底删除 %d 个项目，释放约 %s，跳过 %d 个快速历史超限项目",
                    purged,
                    format_bytes(report.get("freed_bytes", 0)),
                    blocked,
                )
        except asyncio.CancelledError:
            raise  # 必须原样上抛，否则 shutdown 卡死
        except Exception:  # noqa: BLE001 - 单轮失败不杀死循环
            logger.exception("回收站定时清理失败，本轮跳过")
        interval = max(1, get_config().recycle_bin.interval_minutes)
        try:
            await asyncio.sleep(interval * 60)
        except asyncio.CancelledError:
            raise


def _run_docx_temp_sweep_once_sync() -> int:
    """在工作线程里跑一轮 docx 临时上传清扫。"""
    from src.services.docx_import_service import DocxImportService

    return DocxImportService.purge_expired_uploads()


async def _docx_temp_sweep_loop() -> None:
    """docx 临时上传清扫循环：启动即跑一次，其后每小时一次。"""
    while True:
        try:
            purged = await _await_owned_thread(_run_docx_temp_sweep_once_sync)
            if purged:
                logger.info("Word 导入临时文件清扫：删除 %d 个过期上传", purged)
        except asyncio.CancelledError:
            raise  # 必须原样上抛，否则 shutdown 卡死
        except Exception:  # noqa: BLE001 - 单轮失败不杀死循环
            logger.exception("Word 导入临时文件清扫失败，本轮跳过")
        try:
            await asyncio.sleep(_DOCX_TEMP_SWEEP_INTERVAL_MINUTES * 60)
        except asyncio.CancelledError:
            raise


def _run_quick_round_sync(stop: threading.Event) -> Any:
    """在工作线程里跑一轮快速历史：每个项目单元自建 Session，stop 在项目之间与阶段之间生效。"""
    from src.services.design_quick_round_service import run_quick_round

    return run_quick_round(stop=stop)


async def _run_round_draining(stop: threading.Event, run_round: Callable[[threading.Event], Any]) -> None:
    """取消到达时先置位 stop 再排水：绕过 stop_background_jobs 的取消也只等当前阶段。

    工作线程用执行器 Future 而非 Task（asyncio.to_thread 会包成 Task）：强制退出时
    asyncio.run 收尾只取消 Task，Future 不随之取消，排水因此仍在 lifespan 后续清理之前完成。
    """
    from src.services.await_drain import await_with_drain

    controller = system_maintenance.active_controller()
    ticket = controller.open_child_for_current("quick_round_worker") if controller is not None else None
    completion = threading.Event()
    claim_lock = threading.Lock()
    claim = {"state": "pending"}

    def run_owned() -> Any:
        with claim_lock:
            if claim["state"] != "pending":
                return None
            claim["state"] = "running"
        try:
            if ticket is None:
                return contextvars.copy_context().run(run_round, stop)
            with system_maintenance.bind_ticket(ticket):
                return contextvars.copy_context().run(run_round, stop)
        finally:
            if ticket is not None:
                ticket.close()
            completion.set()

    loop = asyncio.get_running_loop()
    try:
        worker = loop.run_in_executor(None, run_owned)
    except BaseException:
        # 提交报错后，排队的工作仍可能被线程取走：只放弃尚未开始的工作。
        with claim_lock:
            abandoned = claim["state"] == "pending"
            if abandoned:
                claim["state"] = "abandoned"
        if abandoned and ticket is not None:
            ticket.close()
        raise
    if ticket is not None and controller is not None:
        controller.attach_worker(ticket, system_maintenance.CompletionSignalledWorker(completion))
    try:
        await asyncio.shield(worker)
    except asyncio.CancelledError:
        stop.set()
        try:
            await await_with_drain(worker, track_child=False)
        except Exception:  # noqa: BLE001 - 取消仍是本轮结果，排水期间的轮次异常只记录
            logger.warning("快速历史轮次在取消排水期间失败", exc_info=True)
        raise


async def _quick_history_loop(
    stop: threading.Event,
    run_round: Callable[[threading.Event], Any],
    *,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    interval: float = QUICK_HISTORY_INTERVAL_SECONDS,
) -> None:
    """快速历史循环：启动即跑一轮，其后在 start + k·interval 开始；错过的时隙跳过，不补跑。"""
    start = monotonic()
    while not stop.is_set():
        try:
            await _run_round_draining(stop, run_round)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - 单轮失败不杀死循环
            logger.exception("快速历史自动轮次失败，本轮跳过")
        if stop.is_set():
            break
        now = monotonic()
        await sleep(start + (math.floor((now - start) / interval) + 1) * interval - now)


def quick_history_available(app) -> bool:
    """自动快照/清理可用 = 本进程的快速历史循环任务存在且未结束；禁用或已停止时为 False。"""
    task = getattr(app.state, "quick_history_task", None)
    return task is not None and not task.done()


class _BackgroundJobsDrainAdapter:
    """Drain B-owned loops and scheduler; C7 host shutdown stays in the C7 adapter."""

    name = "background_jobs"

    def __init__(self, app: Any) -> None:
        self._app = app

    async def stop_and_drain(self, timeout: float) -> system_maintenance.AdapterDrainResult:
        app = self._app
        stop = getattr(app.state, "quick_history_stop", None)
        if stop is not None:
            stop.set()
        host = getattr(app.state, "system_backup_host", None)
        if host is not None:
            try:
                host.stop_host()
            except Exception:  # noqa: BLE001 - stop signal failure becomes timeout/blocked below
                logger.warning("系统备份主机停止信号发送失败", exc_info=True)
        attrs = (
            "recycle_bin_cleanup_task",
            "docx_temp_sweep_task",
            "quick_history_task",
            "system_backup_task",
        )
        pending: list[tuple[str, asyncio.Task[Any]]] = []
        for attr in attrs:
            task = getattr(app.state, attr, None)
            if task is None:
                continue
            task.cancel()
            pending.append((attr, task))
        if not pending:
            app.state.quick_history_stop = None
            return system_maintenance.AdapterDrainResult(backend=self.name, drained=True)
        done_set, _ = await asyncio.wait([task for _, task in pending], timeout=max(0.0, timeout))
        drained = True
        for attr, task in pending:
            if task in done_set:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    task.result()
                setattr(app.state, attr, None)
            else:
                drained = False
        if drained:
            app.state.quick_history_stop = None
        return system_maintenance.AdapterDrainResult(
            backend=self.name,
            drained=drained,
            detail_code="" if drained else "timeout",
        )


def _create_loop_task(
    ticket: system_maintenance.TicketHandle | None, loop_factory: Callable[[], Awaitable[Any]], name: str
) -> asyncio.Task[Any]:
    task = asyncio.create_task(_run_loop_with_ticket(ticket, loop_factory), name=name)
    if ticket is not None:
        # A task cancelled before its first step never reaches its own cleanup.
        task.add_done_callback(lambda _task: ticket.close())
    return task


def start_background_jobs(app) -> None:
    """在 app.state 上创建后台任务（lifespan startup 调用）。"""
    if not should_enable_background_jobs():
        logger.info("后台任务已通过 %s 关闭", _DISABLE_ENV)
        return
    controller = system_maintenance.active_controller()
    loop_tickets: list[system_maintenance.TicketHandle] = []
    try:
        if controller is not None:
            for kind in ("recycle_loop", "docx_sweep_loop", "quick_history_loop"):
                loop_tickets.append(controller.acquire_root(kind))
    except system_maintenance.AdmissionClosed:
        for ticket in loop_tickets:
            ticket.close()
        logger.warning("后台任务启动被系统维护准入拒绝")
        return
    created: list[tuple[str, asyncio.Task[Any]]] = []
    stop = threading.Event()
    try:
        recycle_task = _create_loop_task(
            loop_tickets[0] if loop_tickets else None, _recycle_bin_cleanup_loop, "recycle-bin-cleanup"
        )
        app.state.recycle_bin_cleanup_task = recycle_task
        created.append(("recycle_bin_cleanup_task", recycle_task))
        sweep_task = _create_loop_task(
            loop_tickets[1] if loop_tickets else None, _docx_temp_sweep_loop, "docx-temp-sweep"
        )
        app.state.docx_temp_sweep_task = sweep_task
        created.append(("docx_temp_sweep_task", sweep_task))
        app.state.quick_history_stop = stop
        quick_task = _create_loop_task(
            loop_tickets[2] if loop_tickets else None,
            lambda: _quick_history_loop(stop, _run_quick_round_sync),
            "quick-history",
        )
        app.state.quick_history_task = quick_task
        created.append(("quick_history_task", quick_task))
    except BaseException:
        stop.set()
        for attr, task in created:
            task.cancel()
            if getattr(app.state, attr, None) is task:
                setattr(app.state, attr, None)
        app.state.quick_history_stop = None
        for ticket in loop_tickets:
            ticket.close()
        raise
    if controller is not None:
        controller.register_drain_adapter(_BackgroundJobsDrainAdapter(app))
    # Scheduler + owned worker host start AFTER the existing loops so a host failure
    # cannot disturb the already-running maintenance loops.
    start_system_backup_jobs(app)
    logger.info("后台任务已启动：回收站定时清理 + docx 临时文件过期清扫 + 快速历史自动快照 + 系统完整备份")


def restart_background_jobs(app) -> bool:
    """Start new loops and a new backup host after maintenance; False when a part did not start.

    Must run on the application's event loop, after the drain has ended every old task.
    """
    if not should_enable_background_jobs():
        return True
    tasks = ("recycle_bin_cleanup_task", "docx_temp_sweep_task", "quick_history_task", "system_backup_task")
    host = getattr(app.state, "system_backup_host", None)
    if any(getattr(app.state, attr, None) is not None for attr in tasks) or (host is not None and host.busy()):
        logger.error("维护结束后仍有旧的后台任务，未重新启动")
        return False
    # The drain stopped this host for good; its adapter must not outlive it.
    app.state.system_backup_host = None
    controller = system_maintenance.active_controller()
    if controller is not None:
        controller.unregister_drain_adapter("system_backup")
        controller.clear_required_backend("system_backup")
    try:
        start_background_jobs(app)
    except Exception:  # noqa: BLE001 - the restored data is served; the caller reports missing jobs
        logger.exception("维护结束后后台任务启动失败")
        return False
    return all(getattr(app.state, attr, None) is not None for attr in tasks) and system_backup_available(app)


async def stop_background_jobs(app) -> None:
    """先置位快速历史 stop，再取消并等待全部后台任务（lifespan shutdown 调用，先于其他清理）。"""
    stop = getattr(app.state, "quick_history_stop", None)
    if stop is not None:
        stop.set()
    # The owned system-backup host must have its stop requested before its task is
    # cancelled so an in-flight engine run drains rather than being abandoned.
    backup_host = getattr(app.state, "system_backup_host", None)
    if backup_host is not None:
        backup_host.stop_host()
    # 一个循环先前的异常不能跳过其余任务和备份线程的收尾。最后仍向 lifespan 报告首次失败。
    shutdown_error: Exception | None = None
    for attr in ("recycle_bin_cleanup_task", "docx_temp_sweep_task", "quick_history_task", "system_backup_task"):
        task = getattr(app.state, attr, None)
        if task is None:
            continue
        task.cancel()
        try:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        except Exception as exc:
            if shutdown_error is None:
                shutdown_error = exc
            logger.warning("后台任务 %s 停止时失败", attr, exc_info=True)
        setattr(app.state, attr, None)
    if backup_host is not None:
        try:
            if shutdown_error is None:
                await backup_host.shutdown()
            else:
                # 已有失败时，取消不能跳过收尾或覆盖 lifespan 保留进程锁所需的异常。
                from src.services.await_drain import await_with_drain

                await await_with_drain(backup_host.shutdown(), track_child=False)
        except asyncio.CancelledError:
            if shutdown_error is None:
                raise
        except Exception as exc:
            if shutdown_error is None:
                shutdown_error = exc
            logger.warning("系统备份主机停止时失败", exc_info=True)
        else:
            app.state.system_backup_host = None
    app.state.quick_history_stop = None
    if shutdown_error is not None:
        raise shutdown_error
    logger.info("后台任务已停止")


# --- system full-backup host (C7-D) ---------------------------------------


def _default_backup_host():
    from src.services.system_backup_worker import BackupHost

    return BackupHost()


# Injectable BEFORE ``start_background_jobs``/lifespan so tests never start a real
# backup host; production keeps the default.
backup_host_factory = _default_backup_host


def system_backup_available(app) -> bool:
    """Automatic full-backup scheduling available = owned host running with a live loop."""
    host = getattr(app.state, "system_backup_host", None)
    return host is not None and host.available()


def start_system_backup_jobs(app) -> None:
    """Create the ONE owned host + scheduler task when background jobs are enabled.

    A host construction failure is logged and leaves the host unavailable (explicit 409),
    never a partially started worker and never an accidental detached backup.
    """
    if not should_enable_background_jobs():
        return
    if getattr(app.state, "system_backup_host", None) is not None:
        return
    controller = system_maintenance.active_controller()
    scheduler_ticket: system_maintenance.TicketHandle | None = None
    if controller is not None:
        try:
            scheduler_ticket = controller.acquire_root("system_backup_scheduler")
        except system_maintenance.AdmissionClosed:
            logger.warning("系统备份调度器启动被系统维护准入拒绝")
            return
    try:
        host = backup_host_factory()
        host.bind_loop()
        host.start()
    except Exception:  # noqa: BLE001 - unavailable is explicit, not a fatal startup error
        if scheduler_ticket is not None:
            scheduler_ticket.close()
        logger.exception("系统备份主机启动失败，自动备份当前不可用")
        app.state.system_backup_host = None
        return
    app.state.system_backup_host = host
    if controller is not None:
        controller.require_backend("system_backup")
    from src.services import system_backup_scheduler as scheduler

    try:
        app.state.system_backup_task = _create_loop_task(
            scheduler_ticket, lambda: scheduler.scheduler_loop(host), "system-backup-scheduler"
        )
    except BaseException:
        if scheduler_ticket is not None:
            scheduler_ticket.close()
        if controller is not None:
            controller.clear_required_backend("system_backup")
        app.state.system_backup_host = None
        with contextlib.suppress(Exception):
            host.stop_host()
        raise
    logger.info("系统备份主机已启动：每日计划 + 手动完整备份")
