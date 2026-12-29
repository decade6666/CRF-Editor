"""FastAPI 应用入口"""

import asyncio
import json
import logging
import re

import os

from pathlib import Path
from contextlib import asynccontextmanager
from urllib.parse import unquote

from fastapi import FastAPI, Request

from fastapi.responses import FileResponse, Response, JSONResponse

from fastapi.exceptions import RequestValidationError

from sqlalchemy.exc import IntegrityError


from src.config import get_config, is_production_env

import src.config as config_module

from src.database import ensure_safe_database_path, init_db

from src.services import (
    system_backup_retention,
    system_maintenance,
    system_recovery_bootstrap,
    system_recovery_retention,
)

from src.routers import (
    projects,
    visits,
    forms,
    fields,
    codelists,
    units,
    export,
    settings,
    import_template,
    import_docx,
    organization_presets,
    template_fields,
)
from src.routers import agent_access, agent_tools, design_baselines, recycled_quick_history

from src.routers import system_backups
from src.routers import system_recovery

from src.routers.auth import router as auth_router

from src.routers.admin import router as admin_router

from src.services.docx_screenshot_service import DocxScreenshotService

from src.utils import is_safe_path


_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'",
}


class _SuppressNotFoundAccessLog(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno != logging.INFO:
            return True
        status_code = _get_access_log_status_code(record)
        return status_code != 404


def _get_access_log_status_code(record: logging.LogRecord) -> int | None:
    args = record.args
    status_code = None
    if isinstance(args, dict):
        status_code = args.get("status_code")
    elif isinstance(args, tuple) and args:
        status_code = args[-1]
    if status_code is None:
        status_code = getattr(record, "status_code", None)
    try:
        return int(status_code)
    except (TypeError, ValueError):
        return None


class _HideRecoveryQuery(logging.Filter):
    """The recovery routes take no query; a password sent there by mistake must not be logged."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) == 5:
            path = str(args[2]).partition("?")[0]
            if "/api/admin/system-recovery" in path:
                record.args = (*args[:2], path, *args[3:])
        return True


def _install_access_log_filter() -> None:
    access_logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(item, _HideRecoveryQuery) for item in access_logger.filters):
        access_logger.addFilter(_HideRecoveryQuery())
    has_filter = any(isinstance(item, _SuppressNotFoundAccessLog) for item in access_logger.filters)
    if not has_filter:
        access_logger.addFilter(_SuppressNotFoundAccessLog())


# 配置应用日志：uvicorn 只管自己的 logger，src.* 的日志需要单独挂 handler

# 放在 startup 事件中，确保在 uvicorn dictConfig 之后执行


def _setup_app_logging():

    app_logger = logging.getLogger("src")

    app_logger.setLevel(logging.INFO)

    if not app_logger.handlers:
        h = logging.StreamHandler()

        h.setFormatter(logging.Formatter("%(levelname)-8s %(name)s - %(message)s"))

        app_logger.addHandler(h)

    _install_access_log_filter()


def _validate_app_config() -> None:

    config = get_config()
    if is_production_env():
        if not os.environ.get("CRF_AUTH_SECRET_KEY", "").strip():
            raise RuntimeError("production 环境必须通过 CRF_AUTH_SECRET_KEY 提供 auth.secret_key")
        return
    if not config.auth.secret_key:
        raise RuntimeError("config.yaml 缺少 auth.secret_key")


def _build_fastapi_kwargs() -> dict:

    if is_production_env():
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {}


def should_enable_reload() -> bool:
    """开发模式启用热重载；production 下必须关闭（守护进程不需要文件监听）。"""
    return not is_production_env()


_RECOVERY_STOP_SECONDS = 30.0


@asynccontextmanager
async def lifespan(app: FastAPI):

    _setup_app_logging()

    bootstrap_config = config_module.get_config()
    ensure_safe_database_path(bootstrap_config)
    try:
        with system_recovery_bootstrap.recovery_startup_scope():
            session = await system_recovery_bootstrap.start_application(bootstrap_config)
    except Exception as exc:  # noqa: BLE001 - startup boundary fails closed to the generic shell
        logging.getLogger("src.main").error("系统维护启动检查失败: %s", type(exc).__name__)
        session = system_recovery_bootstrap.create_blocked_session(bootstrap_config, reason_code="startup_failure")
    if session.mode == "blocked":
        logging.getLogger("src.main").warning("系统维护启动进入受限模式: %s", session.reason_code)
    app.state.recovery_session = session

    auth_binding_ready = False
    if session.starts_business:
        try:
            session.bind_recovery_auth()
        except Exception as exc:  # noqa: BLE001 - auth bridge failure blocks startup generically
            logging.getLogger("src.main").error("恢复认证运行时绑定失败: %s", type(exc).__name__)
            session.block_after_auth_binding_failure()
        else:
            auth_binding_ready = True

    if not auth_binding_ready or not session.starts_business or session.audit_only:
        try:
            yield
        finally:
            outcome = session.shutdown()
            if not outcome.closed:
                logging.getLogger("src.main").warning("应用关闭未完成: %s", outcome.retained_reason)
        return

    config = get_config()

    try:
        Path(config.upload_path).mkdir(parents=True, exist_ok=True)

        if session.mode == "normal":
            system_recovery_retention.finish_pair_removals(config)
            # Under the exclusive lifecycle lock, before the backup host and requests start.
            system_backup_retention.remove_stale_cleanup_pins(config)

        init_db()

        # 启动自检：提前暴露 Word 导入截图渲染后端缺失（如 Linux 未装 LibreOffice），只记日志不阻断启动
        DocxScreenshotService.log_render_backend_status()

        # 启动后台任务（回收站定时清理 + Word 导入临时文件过期清扫 + 快速历史自动快照）；测试环境通过 CRF_DISABLE_BACKGROUND_JOBS 关闭
        from src.background_jobs import start_background_jobs, stop_background_jobs

        start_background_jobs(app)
        # 恢复线程在事件循环上停止并重启后台任务；只有普通运行模式可以恢复。
        app.state.recovery_loop = asyncio.get_running_loop() if session.mode == "normal" else None

        try:
            yield

        finally:
            coordinator = system_recovery_bootstrap.close_recovery_coordinator(app, session)
            if coordinator is not None:
                # 切换前中止，切换后等它收尾；超时则保留生命周期锁，由下次启动处理。
                coordinator.request_stop()
                try:
                    if not await asyncio.to_thread(coordinator.join, _RECOVERY_STOP_SECONDS):
                        session.note_shutdown_failure()
                except asyncio.CancelledError:
                    session.note_shutdown_failure()
                    raise
            if session.normal_shutdown_allowed():
                # 先停止后台任务，再清理截图缓存，避免 shutdown 期间启动新的清理循环
                stop_failed = False
                try:
                    await stop_background_jobs(app)
                except asyncio.CancelledError:
                    # 等待被取消不代表备份线程已结束，保留生命周期锁并继续传递取消。
                    session.note_shutdown_failure()
                    raise
                except Exception as e:
                    stop_failed = True
                    session.note_shutdown_failure()
                    logging.getLogger("src.main").warning("停止后台任务失败: %s", e)

                logger = logging.getLogger("src.main")
                if not stop_failed and session.owned_work_drained():
                    try:
                        result = DocxScreenshotService.cleanup_old_caches(days=0)

                        logger.info(
                            "应用关闭，已清理截图缓存：删除 %d 个目录，释放 %.2f MB",
                            result["deleted_count"],
                            result["freed_bytes"] / 1024 / 1024,
                        )

                    except Exception as e:
                        logger.warning("清理截图缓存失败: %s", e)
                else:
                    if not stop_failed:
                        session.note_shutdown_failure()
                    logger.warning("未证明后台工作已结束：跳过后台停止清理并保留生命周期锁")
            else:
                # 跳过普通停止时若仍有备份主机存在，记录关闭未完成，保留生命周期锁并阻止进程锁释放。
                if getattr(app.state, "system_backup_host", None) is not None:
                    session.note_shutdown_failure()
                logging.getLogger("src.main").warning("系统维护或未证明安全关闭：跳过后台停止与清理")
    finally:
        outcome = session.shutdown()
        if not outcome.closed:
            logging.getLogger("src.main").warning("应用关闭未完成: %s", outcome.retained_reason)


_validate_app_config()
app = FastAPI(title="CRF编辑器", lifespan=lifespan, **_build_fastapi_kwargs())


app.include_router(auth_router, prefix="/api")

app.include_router(projects.router, prefix="/api")

app.include_router(visits.router, prefix="/api")

app.include_router(forms.router, prefix="/api")

app.include_router(fields.router, prefix="/api")

app.include_router(codelists.router, prefix="/api")

app.include_router(units.router, prefix="/api")

app.include_router(export.router, prefix="/api")

app.include_router(settings.router, prefix="/api")

app.include_router(import_template.router, prefix="/api")

app.include_router(template_fields.router, prefix="/api")

app.include_router(import_docx.router, prefix="/api")

app.include_router(admin_router, prefix="/api")
app.include_router(design_baselines.router, prefix="/api")
app.include_router(recycled_quick_history.router, prefix="/api")
app.include_router(organization_presets.router, prefix="/api")

app.include_router(agent_access.router, prefix="/api")

app.include_router(agent_tools.router, prefix="/api")

app.include_router(system_backups.router, prefix="/api")
app.include_router(system_recovery.router, prefix="/api")


# 打包后由 app_launcher.py 注入 CRF_STATIC_DIR，开发时用前端构建产物目录

_static_dir = os.environ.get("CRF_STATIC_DIR", str(Path(__file__).resolve().parent.parent / "frontend" / "dist"))

_assets_dir = Path(_static_dir) / "assets"

_WINDOWS_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:")


def _iter_asset_path_variants(filepath: str):
    """遍历原始路径及其有限次 URL 解码结果，用于拒绝危险输入。"""

    current = filepath

    seen = set()

    for _ in range(3):
        if current in seen:
            break

        seen.add(current)

        yield current

        decoded = unquote(current)

        if decoded == current:
            break

        current = decoded


def _validate_asset_raw_path(filepath: str):
    """在拼接到 assets 根目录前，先拒绝绝对路径、点段、反斜杠和编码绕过。"""

    if not filepath:
        return False, "资源路径不能为空"

    for candidate in _iter_asset_path_variants(filepath):
        if candidate.startswith(("/", "\\")):
            return False, "资源路径不合法"

        if "\\" in candidate:
            return False, "资源路径不合法"

        if _WINDOWS_DRIVE_PREFIX_RE.match(candidate):
            return False, "资源路径不合法"

        parts = candidate.split("/")

        if any(part in ("", ".", "..") for part in parts):
            return False, "资源路径不合法"

    return True, ""


_IMMUTABLE_ASSET_CACHE_CONTROL = "public, max-age=31536000, immutable"

_REVALIDATE_ASSET_CACHE_CONTROL = "no-cache, must-revalidate"

_ASSET_MANIFEST_FILENAME = "asset-manifest.json"


def _load_manifest_asset_paths(manifest_path: Path) -> frozenset[str]:
    """读取 Vite 构建清单声明的资源相对路径；缺失、损坏或结构不符时返回空集合。"""

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return frozenset()

    if not isinstance(manifest, dict):
        return frozenset()

    asset_paths: set[str] = set()
    for entry in manifest.values():
        if not isinstance(entry, dict) or not isinstance(entry.get("file"), str):
            return frozenset()
        extra_groups = [entry.get(key) for key in ("css", "assets") if key in entry]
        if any(
            not isinstance(group, list) or not all(isinstance(item, str) for item in group) for group in extra_groups
        ):
            return frozenset()
        asset_paths.add(entry["file"])
        for group in extra_groups:
            asset_paths.update(group)

    return frozenset(asset_paths)


def _asset_cache_control(asset_path: Path) -> str:
    """仅清单中精确声明的构建产物长期缓存，其余资源（含清单缺失或损坏时）每次重新验证。"""

    static_dir = _assets_dir.parent.resolve()
    manifest_paths = _load_manifest_asset_paths(static_dir / _ASSET_MANIFEST_FILENAME)
    try:
        relative_path = asset_path.resolve().relative_to(static_dir).as_posix()
    except ValueError:
        return _REVALIDATE_ASSET_CACHE_CONTROL

    if relative_path in manifest_paths:
        return _IMMUTABLE_ASSET_CACHE_CONTROL

    return _REVALIDATE_ASSET_CACHE_CONTROL


@app.get("/assets/{filepath:path}", include_in_schema=False)
async def serve_asset(filepath: str):
    """提供静态资源：清单声明的构建产物长期缓存，其余资源每次重新验证。"""

    # 防止路径穿越攻击

    safe, err = _validate_asset_raw_path(filepath)
    if not safe:
        return Response(status_code=400, content=err)
    asset_path = Path(os.path.normpath(_assets_dir / filepath)).resolve()
    safe, err = is_safe_path(str(asset_path), allowed_dirs=[str(_assets_dir)])

    if not safe:
        return Response(status_code=400, content=err)

    if not asset_path.is_file():
        return Response(status_code=404)

    return FileResponse(
        str(asset_path),
        headers={"Cache-Control": _asset_cache_control(asset_path)},
    )


def _apply_security_headers(response: Response) -> Response:

    for header, value in _SECURITY_HEADERS.items():
        response.headers.setdefault(header, value)
    return response


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):

    try:
        response = await call_next(request)
    except Exception:
        # 只记方法与路径，不记请求体 / 请求头（见 logging-guidelines）
        logging.getLogger("src.main").exception("未处理异常 %s %s", request.method, request.url.path)
        response = JSONResponse(status_code=500, content={"detail": "内部服务器错误"})
    return _apply_security_headers(response)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    """将 Pydantic 422 验证错误转换为可读的中文字符串"""

    errors = exc.errors()

    messages = []

    for e in errors:
        loc = " → ".join(str(x) for x in e.get("loc", []))

        msg = e.get("msg", "参数错误")

        messages.append(f"{loc}: {msg}" if loc else msg)

    detail = "；".join(messages) if messages else "请求参数无效"

    return JSONResponse(status_code=422, content={"detail": detail})


@app.exception_handler(IntegrityError)
async def integrity_error_handler(request: Request, exc: IntegrityError):
    """将数据库唯一约束冲突转换为可读的 409 错误"""

    msg = str(exc.orig).lower() if exc.orig else str(exc).lower()

    if "variable_name" in msg or "uq_project_field" in msg:
        detail = "变量名已存在，请使用其他变量名"

    elif "form" in msg and "name" in msg:
        detail = "表单名称已存在，请使用其他名称"

    elif "visit" in msg and "name" in msg:
        detail = "访视名称已存在，请使用其他名称"

    elif "visit" in msg and "sequence" in msg:
        detail = "访视序号已存在，请使用其他序号"

    elif "codelist" in msg and "name" in msg:
        detail = "字典名称已存在，请使用其他名称"

    elif "uq_form_field" in msg:
        detail = "该字段已在表单中"

    elif "not null" in msg:
        detail = "数据库结构不兼容，请重启应用执行迁移"

        return JSONResponse(status_code=500, content={"detail": detail})

    else:
        detail = "数据已存在，请检查是否重复"

    return JSONResponse(status_code=409, content={"detail": detail})


@app.exception_handler(ValueError)
async def value_error_handler(request: Request, exc: ValueError):
    """将业务参数错误转换为 400 响应。"""

    return JSONResponse(status_code=400, content={"detail": str(exc)})


# Task 4.4: 项目导入错误转换为稳定 JSON（detail + code）
from src.routers.projects import ImportError as ProjectImportError


@app.exception_handler(ProjectImportError)
async def project_import_error_handler(request: Request, exc: ProjectImportError):
    """将项目导入错误转换为稳定 JSON 响应（detail + code）"""
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.message, "code": exc.code},
    )


# Task 4.5: 项目导出错误转换为稳定 JSON（detail + code）
from src.services.export_service import ExportError


@app.exception_handler(ExportError)
async def export_error_handler(request: Request, exc: ExportError):
    """将项目导出错误转换为稳定 JSON 响应（detail + code）"""
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.message, "code": exc.code},
    )


@app.get("/favicon.ico", include_in_schema=False)
def favicon():

    return Response(status_code=204)


@app.get("/")
def index():

    static_dir = os.environ.get("CRF_STATIC_DIR", str(Path(__file__).resolve().parent.parent / "frontend" / "dist"))

    index_file = Path(static_dir) / "index.html"

    if index_file.exists():
        # 禁用缓存，确保每次都返回最新的index.html

        return FileResponse(
            str(index_file),
            headers={"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache", "Expires": "0"},
        )

    return Response(content="Frontend not built. Run 'npm run build' in frontend/", status_code=404)


# 最外层纯 ASGI 维护准入：必须在日志/错误处理/认证/路由/响应后台任务之外覆盖完整生命周期。
app.add_middleware(system_maintenance.MaintenanceAdmissionMiddleware, security_headers=_SECURITY_HEADERS)


if __name__ == "__main__":
    import uvicorn

    # 确保从 backend/ 目录启动，避免 reload 模式下子进程日志丢失

    _backend_dir = str(Path(__file__).resolve().parent)

    os.chdir(_backend_dir)

    config = get_config()

    # 自定义日志配置：在 uvicorn 默认基础上给 root logger 加 handler，

    # 让 src.* 的应用日志也能输出到控制台

    log_config = {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "default": {
                "()": "uvicorn.logging.DefaultFormatter",
                "fmt": "%(levelprefix)s %(message)s",
                "use_colors": True,
            },
            "access": {
                "()": "uvicorn.logging.AccessFormatter",
                "fmt": '%(levelprefix)s %(client_addr)s - "%(request_line)s" %(status_code)s',
            },
            "app": {
                "format": "%(levelname)-8s %(name)s - %(message)s",
            },
        },
        "handlers": {
            "default": {
                "formatter": "default",
                "class": "logging.StreamHandler",
                "stream": "ext://sys.stderr",
            },
            "access": {
                "formatter": "access",
                "class": "logging.StreamHandler",
                "stream": "ext://sys.stdout",
            },
            "app": {
                "formatter": "app",
                "class": "logging.StreamHandler",
                "stream": "ext://sys.stderr",
            },
        },
        "loggers": {
            "uvicorn": {"handlers": ["default"], "level": "INFO", "propagate": False},
            "uvicorn.error": {"level": "INFO"},
            "uvicorn.access": {"handlers": ["access"], "level": "INFO", "propagate": False},
            "src": {"handlers": ["app"], "level": "INFO", "propagate": False},
        },
    }

    _reload = should_enable_reload()

    uvicorn.run(
        "main:app",
        host=config.server.host,
        port=config.server.port,
        reload=_reload,
        reload_dirs=[_backend_dir] if _reload else None,
        log_config=log_config,
    )
