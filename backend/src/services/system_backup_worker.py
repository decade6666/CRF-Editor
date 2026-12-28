"""C7-D worker runtime: one owned host that claims due/manual runs, executes the engine in a
drained executor and reconciles interrupted/publishing outcomes at startup.

The host is deliberately small and injectable:

* ``BackupHost`` owns ONE worker thread-future at a time (no unbounded queue): a manual
  request only returns202 when the host is available, otherwise the caller reports busy;
* every worker run uses its own control store/engine context and stops cooperatively
  between C phases via a threading.Event;
* the startup reconcile never guesses success: a proven publishing set is completed
  idempotently through C's ``reconcile_publication``; anything else is interrupted/failed;
* a manual request whose outcome is unknown is never resubmitted automatically.

No production token, account impersonation or Agent authority is used here.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Callable

from src.config import AppConfig, get_config
from src.services import system_backup_scheduler as scheduler
from src.services import system_backup_service as engine
from src.services import system_maintenance
from src.services.system_backup_control import ControlStore, OperationOwner, RunView
from src.services.system_backup_errors import (
    SYSTEM_BACKUP_BUSY,
    SYSTEM_BACKUP_UNAVAILABLE,
    SystemBackupError,
)

logger = logging.getLogger("src.services.system_backup_worker")

# Injectable seams kept as module attributes so tests supply synthetic clocks/stores.
ControlFactory = Callable[[AppConfig], ControlStore]
EngineRunner = Callable[..., Any]

# Root maintenance ticket held by one running backup (capture, publication and cleanup).
RUN_TICKET_KIND = "system_backup_run"


def _default_control(config: AppConfig) -> ControlStore:
    return ControlStore(config)


def _default_retention_runner(config: AppConfig, control: ControlStore, *, stop=None):
    from src.services import system_backup_retention as retention

    return retention.run_scheduled_retention(config, control, stop=stop)


@dataclass
class _Job:
    run_id: str
    origin: str
    future: Any
    ticket: Any = None
    finished: concurrent.futures.Future = field(default_factory=concurrent.futures.Future)
    lock: threading.Lock = field(default_factory=threading.Lock)
    # pending: not handed to a worker thread yet; running: queued for or running on that
    # thread, which closes the ticket in finally; abandoned: settled before the handover.
    state: str = "pending"


class BackupHost:
    """One owned, drained worker host for claimed full-backup runs."""

    def __init__(
        self,
        *,
        control_factory: ControlFactory = _default_control,
        engine_runner: EngineRunner = engine.run_full_backup,
        reconcile: Callable[[AppConfig, ControlStore, str], str] | None = None,
        retention_runner: Callable[..., Any] | None = None,
        clock: Callable[[], Any] = scheduler.real_local_now,
        now_utc: Callable[[], Any] | None = None,
        monotonic: Callable[[], float] | None = None,
        grace_seconds: float = scheduler.STARTUP_GRACE_SECONDS,
    ) -> None:
        self._control_factory = control_factory
        self._engine_runner = engine_runner
        self._reconcile = reconcile or engine.reconcile_publication
        self._retention_runner = retention_runner or _default_retention_runner
        self._clock = clock
        self._now_utc = now_utc
        self._monotonic = monotonic or _monotonic
        self._grace_seconds = grace_seconds
        self.stop = threading.Event()
        self.wake = asyncio.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()
        self._job: _Job | None = None
        self._config: AppConfig | None = None
        self._control: ControlStore | None = None
        self._started_monotonic: float | None = None

    # --- lifecycle --------------------------------------------------------

    def bind_loop(self) -> None:
        self._loop = asyncio.get_running_loop()

    def available(self) -> bool:
        """True only while this host is running, not stopping and owns a live loop."""
        return self._loop is not None and not self.stop.is_set()

    def busy(self) -> bool:
        with self._lock:
            return self._job is not None and not self._job.finished.done()

    def start(self, config: AppConfig | None = None) -> None:
        """Create the durable control store and reconcile prior interrupted outcomes."""
        self._config = config or get_config()
        self._control = self._control_factory(self._config)
        self._control.initialize()
        self.stop.clear()
        self._started_monotonic = self._monotonic()
        self.reconcile_startup()

    def stop_host(self) -> None:
        # A submission that wins this lock publishes its job before shutdown can join it.
        with self._lock:
            self.stop.set()
        with _suppress_all():
            if self._loop is not None:
                self._loop.call_soon_threadsafe(self.wake.set)

    def control(self) -> ControlStore:
        if self._control is None:
            raise SystemBackupError(SYSTEM_BACKUP_UNAVAILABLE, "系统备份服务当前不可用", 409)
        return self._control

    # --- startup reconcile ------------------------------------------------

    def reconcile_startup(self) -> None:
        """Reconcile interrupted/publishing runs using only proven on-disk identity.

        A run that was still nonterminal at startup was interrupted by the previous
        process; a publishing run whose exact sealed set verifies is completed through
        C's reconcile, otherwise interrupted/failed. Manual unknown outcomes are left
        observable and are NOT resubmitted.
        """
        control = self.control()
        config = self._config
        assert config is not None
        page = 1
        while True:
            runs = control.list_runs(page=page, limit=100)
            for run in runs.items:
                if run.status in {"accepted", "capturing", "rendering", "verifying"}:
                    self._interrupt(run)
                elif run.status == "publishing":
                    self._reconcile_publishing(run)
            if page * 100 >= runs.total:
                break
            page += 1

    def _interrupt(self, run: RunView) -> None:
        try:
            self.control().transition(
                run.run_id,
                to="interrupted",
                error_code="SYSTEM_BACKUP_INTERRUPTED",
                error_detail="服务重启导致备份中断，未完成",
            )
        except SystemBackupError:
            logger.warning("无法将中断的备份任务标记为 interrupted", exc_info=True)

    def _reconcile_publishing(self, run: RunView) -> None:
        assert self._config is not None
        # D5: a publishing MANUAL run must not be promoted to a new usable result unless the
        # recorded actor is STILL a current live admin with the same auth generation. Re-read
        # the account state immediately before reconciliation; a revoked/removed/demoted/
        # mismatched/unverifiable actor fails closed. Scheduled/system runs need no online admin.
        if run.origin == "manual" and not self._authorize_current_admin(run):
            self._fail_unauthorized(run)
            return
        try:
            self._reconcile(self._config, self.control(), run.run_id)
        except SystemBackupError:
            logger.warning("发布状态核对发现不可验证备份集，已安全失败", exc_info=True)

    def _fail_unauthorized(self, run: RunView) -> None:
        """Terminate an owned manual publishing run whose actor is no longer a live admin.

        Preserves the stored actor/due/time/request provenance; never fabricates success and
        never deletes the on-disk set. Uses the existing safe invalid-input/auth-expired
        convention so an administrator sees an honest terminal outcome.
        """
        try:
            self.control().transition(
                run.run_id,
                to="failed",
                error_code="SYSTEM_BACKUP_INVALID_INPUT",
                error_detail="手动备份授权已失效，未发布为可用备份",
            )
        except SystemBackupError:
            logger.warning("无法将授权失效的手动备份标记为 failed", exc_info=True)

    # --- scheduling / claims ----------------------------------------------

    def tick(self) -> None:
        """One scheduler tick: decide from durable state and claim at most one due run."""
        if self.stop.is_set():
            return
        self._release_expired_reviews()
        if self.busy():
            return
        control = self.control()
        policy_state = control.get_policy()
        policy = policy_state.policy
        observation = scheduler.observe(self._clock())
        last_due = control.get_last_due()
        last_run = control.get_run(last_due.run_id) if last_due is not None else None
        in_grace = self._in_grace()
        now_utc = self._now_utc() if self._now_utc is not None else _utc_now()
        decision = scheduler.decide(
            schedule_enabled=policy.schedule_enabled,
            schedule_time=policy.schedule_time,
            observation=observation,
            last_due=last_due,
            last_run=last_run,
            now_utc=now_utc,
            in_grace=in_grace,
        )
        try:
            if decision.action == "claim" and decision.provenance is not None:
                run = control.claim_due(local_date=decision.local_date, provenance=decision.provenance)
            elif decision.action == "retry":
                run = control.claim_due_retry(local_date=decision.local_date)
            else:
                return
        except SystemBackupError as exc:
            # Another owner won before the claim committed. The next tick can try again.
            if exc.code == SYSTEM_BACKUP_BUSY:
                return
            raise
        if run is not None:
            self._submit(run.run_id, run.origin)

    def _release_expired_reviews(self) -> None:
        """An expired restore preview must not keep its backup pinned until the next preview."""
        try:
            if self.control().has_expired_recovery_review():
                from src.services.system_recovery_control import SystemRecoveryControl

                recovery = SystemRecoveryControl(self._config)
                try:
                    recovery.sweep_expired_reviews()
                finally:
                    recovery.close()
        except Exception:  # noqa: BLE001 - housekeeping must not stop the backup schedule
            logger.warning("过期的恢复预览未能清理，下一轮重试", exc_info=True)

    def _in_grace(self) -> bool:
        if self._started_monotonic is None:
            return False
        return max(0.0, self._grace_seconds - (self._monotonic() - self._started_monotonic)) > 0

    def submit_manual(self, run_id: str) -> None:
        """Start an already-claimed manual run; the caller maps unavailability to409."""
        if not self.available():
            raise SystemBackupError(SYSTEM_BACKUP_UNAVAILABLE, "系统备份服务当前不可用", 409)
        if self.busy():
            raise SystemBackupError(SYSTEM_BACKUP_BUSY, "已有备份任务在处理中，请稍后重试", 409)
        self._submit(run_id, "manual")

    # --- manual authorization --------------------------------------------

    def _authorize_current_admin(self, run: RunView) -> bool:
        """Re-read the live account/admin/auth generation for a manual run's recorded actor.

        No saved bearer token or account impersonation: this only confirms the same
        principal still exists, is still an administrator and has the same auth
        generation. It reads auth state only, never live design/Logo render data.
        """
        if run.actor_user_id is None or run.actor_username is None or run.auth_version is None:
            return False
        from sqlalchemy import select
        from sqlalchemy.orm import Session

        from src.database import get_engine
        from src.models.user import User

        try:
            with Session(get_engine()) as session:
                user = session.scalar(select(User).where(User.id == int(run.actor_user_id)))
                if user is None:
                    return False
                return (
                    bool(user.is_admin)
                    and user.username == run.actor_username
                    and int(user.auth_version) == int(run.auth_version)
                )
        except Exception:  # noqa: BLE001 - an unverifiable authorization fails closed
            logger.warning("手动备份当前管理员复核失败，按失效处理", exc_info=True)
            return False

    # --- automatic scheduled retention (D7) ------------------------------

    def _run_completed(self, control: ControlStore, run_id: str) -> bool:
        try:
            return control.get_run(run_id).status == "complete"
        except SystemBackupError:
            return False

    def _apply_scheduled_retention(self, config: AppConfig, control: ControlStore) -> None:
        """Apply current retention to scheduled groups inside this owned worker turn.

        Stop is honored via the host stop event. Cleanup failure is logged with bounded
        safe detail and never alters the already-complete backup; nothing is detached.
        """
        try:
            outcome = self._retention_runner(config, control, stop=self.stop.is_set)
        except Exception:  # noqa: BLE001 - retention never invalidates a completed backup
            logger.warning("自动计划备份已完成，但自动清理失败；已保留本次备份", exc_info=True)
            return
        removed = getattr(outcome, "removed_ids", ())
        complete = getattr(outcome, "cleanup_complete", True)
        warnings = getattr(outcome, "warnings", ())
        if removed:
            logger.info("系统备份自动清理：删除 %d 个计划备份集合", len(removed))
        if not complete or warnings:
            logger.warning(
                "系统备份自动清理未完全完成（保留本次已完成备份）：removed=%d complete=%s warnings=%d",
                len(removed),
                complete,
                len(warnings),
            )

    # --- owned execution --------------------------------------------------

    def _submit(self, run_id: str, origin: str) -> None:
        if self._loop is None:
            raise SystemBackupError(SYSTEM_BACKUP_UNAVAILABLE, "系统备份服务当前不可用", 409)
        # A root ticket (never a child) taken before the host lock, while the caller's own
        # request/scheduler ticket is still open: the drain refuses new work, not late work.
        controller = system_maintenance.active_controller()
        ticket: Any = None
        admission_closed = False
        if controller is not None:
            try:
                ticket = controller.acquire_root(RUN_TICKET_KIND)
            except system_maintenance.AdmissionClosed:
                admission_closed = True
        job: _Job | None = None
        try:
            with self._lock:
                # Stop takes precedence even when a previous worker is still finishing.
                stopped = self.stop.is_set() or admission_closed
                if not stopped and self._job is not None and not self._job.finished.done():
                    if origin != "scheduled" or self._job.run_id == run_id:
                        raise SystemBackupError(SYSTEM_BACKUP_BUSY, "已有备份任务在处理中，请稍后重试", 409)
                elif not stopped:
                    job = _Job(run_id=run_id, origin=origin, future=None, ticket=ticket)
                    coroutine = self._run(job)
                    try:
                        future = asyncio.run_coroutine_threadsafe(coroutine, self._loop)
                    except BaseException:
                        coroutine.close()
                        raise
                    job.future = future
                    self._job = job
        except BaseException:
            if ticket is not None:
                ticket.close()
            raise
        if job is not None:
            # A completed future may call _settle inline, which takes the same lock.
            job.future.add_done_callback(lambda _f, _job=job: self._settle(_job))
            return
        if ticket is not None:
            ticket.close()
        if origin != "scheduled":
            # The router owns terminalization of an unadmitted manual run.
            raise SystemBackupError(SYSTEM_BACKUP_UNAVAILABLE, "系统备份服务当前不可用", 409)
        # A previous worker can outlive its durable claim. Settle only this newly
        # claimed attempt, outside the lock, without resetting the retry budget.
        self.control().transition(
            run_id,
            to="interrupted",
            error_code="SYSTEM_BACKUP_INTERRUPTED",
            error_detail="备份已停止，未完成" if stopped else "已有备份任务仍在收尾，本次计划备份未启动",
        )

    def _settle(self, job: _Job) -> None:
        abandoned = False
        with job.lock:
            if job.state == "pending":
                job.state = "abandoned"
                abandoned = True
        if abandoned:
            # The worker thread never started: this caller owns the ticket's single close.
            if job.ticket is not None:
                job.ticket.close()
            if not job.finished.done():
                job.finished.set_result(None)
        with self._lock:
            if self._job is job and job.finished.done():
                self._job = None
        with _suppress_all():
            if self._loop is not None:
                self._loop.call_soon_threadsafe(self.wake.set)

    async def _run(self, job: _Job) -> str:
        """Run one engine invocation in an executor with cancel-drain semantics."""
        from src.services.await_drain import await_with_drain

        run_id = job.run_id
        origin = job.origin
        loop = asyncio.get_running_loop()
        control = self.control()
        config = self._config
        assert config is not None

        def authorize_manual() -> bool:
            # Manual origin must re-read the CURRENT live account/admin/auth generation
            # (never a saved token). A demoted/removed/changed admin fails closed here.
            return self._authorize_current_admin(control.get_run(run_id))

        def worker() -> str:
            with job.lock:
                if job.state == "abandoned":
                    return ""
                job.state = "running"
            try:
                # Per-worker control connections; a fresh engine per run, no request session.
                kwargs = {"stop": self.stop.is_set, "control": control}
                if origin == "manual":
                    kwargs["authorize_manual"] = authorize_manual
                result = self._engine_runner(config, run_id, **kwargs)
                set_id = getattr(result, "set_id", result)
                # D7: only a SCHEDULED run that actually completed triggers automatic retention,
                # using the CURRENT external policy. It is part of this owned worker turn (no
                # detached task); a cleanup failure never changes the completed backup's outcome.
                if origin == "scheduled" and self._run_completed(control, run_id):
                    self._apply_scheduled_retention(config, control)
                return set_id
            finally:
                # Only the thread that really ran the backup closes the ticket, after cleanup.
                if job.ticket is not None:
                    job.ticket.close()
                if not job.finished.done():
                    job.finished.set_result(None)
                self._settle(job)

        future = loop.run_in_executor(None, worker)
        with job.lock:
            # A queued worker still runs after a cancel: it sees stop and settles the run.
            if job.state == "pending":
                job.state = "running"
        try:
            return await asyncio.shield(future)
        except asyncio.CancelledError:
            self.stop.set()
            try:
                await await_with_drain(future, track_child=False)
            except Exception:  # noqa: BLE001
                logger.warning("备份任务在取消排水期间失败", exc_info=True)
            raise
        except Exception:  # noqa: BLE001 - engine already reports a safe failure to control
            logger.warning("备份任务执行失败", exc_info=True)
            raise

    async def join(self) -> None:
        """Await the current owned job, if any (used by shutdown tests/cleanup)."""
        with self._lock:
            job = self._job
        if job is None:
            return
        waiter = asyncio.wrap_future(job.finished)
        waiter.add_done_callback(lambda done: done.cancelled() or done.exception())
        with contextlib.suppress(Exception):
            await asyncio.shield(waiter)

    async def shutdown(self) -> None:
        """Stop scheduling, request engine stop and drain the running job."""
        self.stop_host()
        await self.join()


class BackupDrainAdapter:
    """Typed stop-and-drain adapter for the backup host (not registered here).

    No owner check: an accepted restore holds the durable owner slot itself. The host is
    stopped, joined with the bounded remaining budget, and reported drained only when it
    really owns no live job (``busy()`` is driven by the worker thread's completion).
    """

    name = "system_backup"

    def __init__(self, host: BackupHost) -> None:
        self._host = host

    async def stop_and_drain(self, timeout: float) -> system_maintenance.AdapterDrainResult:
        self._host.stop_host()
        try:
            await asyncio.wait_for(self._host.join(), timeout=max(0.0, float(timeout)))
        except (asyncio.TimeoutError, TimeoutError):
            pass
        drained = not self._host.busy()
        return system_maintenance.AdapterDrainResult(
            backend=self.name,
            drained=drained,
            detail_code="" if drained else "timeout",
        )


# --- small injectable helpers ---------------------------------------------


def _monotonic() -> float:
    import time

    return time.monotonic()


def _utc_now():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc)


class _suppress_all(contextlib.AbstractContextManager):
    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return True


def acquire_owner(control: ControlStore, run_id: str) -> None:
    """Bind the single durable full/C8 owner slot for a claimed run (idempotent replay)."""
    control.acquire_active_owner(OperationOwner(kind="full", run_id=run_id))


def system_provenance_available(host: BackupHost | None) -> bool:
    return host is not None and host.available()
