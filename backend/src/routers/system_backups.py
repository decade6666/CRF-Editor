"""C7-D current-admin system-backup API.

Prefix ``/api/admin/system-backups``. Every success and error response is ``no-store``;
every operation re-authorizes the CURRENT browser administrator (Agent realm refused)
and the body/query is closed (unknown/duplicate keys -> 400 ``SYSTEM_BACKUP_INVALID_INPUT``,
never the generic 422). The run-result lookup route is registered BEFORE the opaque
``/runs/{run_id}`` route so a valid request id is never captured as a run id.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Callable, Coroutine, Iterator
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.config import get_config
from src.database import get_plain_session
from src.dependencies import _oauth2_scheme, get_current_user, require_admin
from src.schemas.system_backup import (
    MAX_CONTROL_REQUEST_BYTES,
    MAX_REQUEST_BYTES,
    CleanupConfirmRequest,
    DeleteConfirmRequest,
    EmptyRequest,
    ManualRunRequest,
    PolicyPreviewRequest,
    PolicySaveRequest,
    policy_from_control,
)
from src.services import system_backup_admin as admin
from src.services import system_backup_retention as retention
from src.services import system_backup_scheduler as scheduler
from src.services.design_snapshot_service import SnapshotError
from src.services.system_backup_control import ControlStore
from src.services.system_backup_errors import (
    SYSTEM_BACKUP_INTERNAL,
    SYSTEM_BACKUP_INVALID_INPUT,
    SYSTEM_BACKUP_NOT_FOUND,
    SYSTEM_BACKUP_REQUEST_LIMIT,
    SYSTEM_BACKUP_UNAVAILABLE,
    SystemBackupError,
)

MAX_PAGE_LIMIT = 100
# Fixed Chinese detail for controlled write bodies (mirrors the archive control style).
CONTROL_DETAIL = "系统备份请求格式不正确，请检查编号、确认项和请求体"
PREFIX = "/admin/system-backups"
INTERNAL_DETAIL = "系统备份内部错误，未完成"
_LOWER_HEX32 = re.compile(r"[0-9a-f]{32}")
_LOWER_HEX64 = re.compile(r"[0-9a-f]{64}")
_POSITIVE_INT = re.compile(r"[1-9][0-9]{0,18}")
_CATEGORIES = frozenset({"semantic", "layout", "order", "delivery"})
# CLOSED allowlist of controlled comparison/snapshot domain failures (frozen C7 table).
# Only an exact (code, status) pair is translated, always to its fixed detail; anything
# else (unknown code, other status) stays the generic safe 500. Raw text is never echoed.
_DOMAIN_ERRORS: dict[tuple[str, int], str] = {
    ("COMPARISON_FILTER_INVALID", 422): "比较筛选范围无效",
    ("COMPARISON_PROJECT_MISMATCH", 422): "仅支持同一项目的历史记录比较",
    ("COMPARISON_RECORD_INVALID", 422): "历史记录内容无效，无法比较",
    ("COMPARISON_RECORD_NOT_FOUND", 404): "历史记录不存在",
    ("COMPARISON_LIMIT_EXCEEDED", 413): "完整差异或修订说明超出处理上限，未返回截断结果",
    ("SNAPSHOT_SCHEMA_UNSUPPORTED", 409): "历史记录版本不受支持，请使用兼容版本",
    ("SNAPSHOT_INVALID", 422): "历史记录设计数据无效，无法比较",
    ("SNAPSHOT_LIMIT_EXCEEDED", 413): "历史记录设计超出处理上限，未执行比较",
}


def _error(code: str, detail: str, status: int) -> dict[str, Any]:
    return {"detail": detail, "code": code}


class _BackupRoute(APIRoute):
    """Bound the body, translate domain failures, and force ``no-store`` on every response."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            try:
                if request.method in {"POST", "PUT", "DELETE"}:
                    limit = MAX_CONTROL_REQUEST_BYTES if request.url.path.endswith("policy") else MAX_REQUEST_BYTES
                    body = bytearray()
                    async for chunk in request.stream():
                        if len(body) + len(chunk) > limit:
                            raise SystemBackupError(SYSTEM_BACKUP_REQUEST_LIMIT, "请求体超过处理上限", 413)
                        body.extend(chunk)
                    raw = bytes(body)
                    # D6: reject duplicate JSON object keys at ANY nesting depth with the fixed
                    # 400 BEFORE the lossy schema parse collapses them. Ordinary invalid JSON /
                    # type / unknown-key handling is unchanged (only actual duplicates raise here).
                    _reject_duplicate_keys(raw)
                    request._body = raw
                response = await original(request)
            except SystemBackupError as exc:
                response = JSONResponse(_error(exc.code, exc.detail, exc.status), status_code=exc.status)
            except RequestValidationError:
                response = JSONResponse(_error(SYSTEM_BACKUP_INVALID_INPUT, CONTROL_DETAIL, 400), status_code=400)
            except SnapshotError as exc:
                response = _domain_response(exc)
            except StarletteHTTPException as exc:
                response = JSONResponse(
                    _error(_http_code(exc.status_code), str(exc.detail), exc.status_code),
                    status_code=exc.status_code,
                    headers=exc.headers,
                )
            except Exception:  # noqa: BLE001 - never leak internals; a safe fixed 500
                response = JSONResponse(_error(SYSTEM_BACKUP_INTERNAL, INTERNAL_DETAIL, 500), status_code=500)
            response.headers["Cache-Control"] = "no-store"
            return response

        return guarded


def _domain_response(exc: SnapshotError) -> JSONResponse:
    """Translate ONLY an allowlisted exact (code, status) pair; otherwise the safe 500."""
    code, status = exc.code, exc.status_code
    if isinstance(code, str) and type(status) is int and (code, status) in _DOMAIN_ERRORS:
        return JSONResponse(_error(code, _DOMAIN_ERRORS[(code, status)], status), status_code=status)
    return JSONResponse(_error(SYSTEM_BACKUP_INTERNAL, INTERNAL_DETAIL, 500), status_code=500)


def _http_code(status: int) -> str:
    if status == 401:
        return "UNAUTHORIZED"
    if status == 403:
        return "ADMIN_REQUIRED"
    if status == 404:
        return SYSTEM_BACKUP_NOT_FOUND
    return SYSTEM_BACKUP_INVALID_INPUT if status < 500 else SYSTEM_BACKUP_INTERNAL


class _DuplicateKey(ValueError):
    """A JSON object with a repeated key at some nesting depth."""


def _reject_duplicate_keys(raw: bytes) -> None:
    """Parse ``raw`` JSON and raise the fixed 400 if any object repeats a key.

    Uses ``object_pairs_hook`` so detection happens per object at every depth, BEFORE any
    later lossy ``dict`` collapse. Invalid JSON is swallowed here (the normal FastAPI parse
    keeps its ordinary invalid-JSON 400/off-schema behavior); only genuine duplicates raise.
    Duplicate nested *values* need not differ — repetition itself is rejected.
    """

    def _hook(pairs):
        keys = [key for key, _ in pairs]
        if len(set(keys)) != len(keys):
            raise _DuplicateKey()
        return dict(pairs)

    try:
        json.loads(raw, object_pairs_hook=_hook)
    except _DuplicateKey as exc:
        raise SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, "请求体包含重复字段", 400) from exc
    except (ValueError, UnicodeDecodeError):
        # Not our concern: leave ordinary malformed bodies to the standard parse path.
        return


router = APIRouter(tags=["admin-system-backups"], route_class=_BackupRoute)


def admin_scope(
    request: Request,
    response: Response,
    token: str = Depends(_oauth2_scheme),
    session: Session = Depends(get_plain_session),
) -> Iterator[Any]:
    """Preflight the current browser admin (Agent tokens are rejected by the JWT scheme)."""
    try:
        user = get_current_user(token=token, session=session, response=response)
        require_admin(user)
    finally:
        if session.in_transaction():
            session.rollback()
    actor = admin.principal(user)
    try:
        yield actor
    finally:
        if session.in_transaction():
            session.rollback()


def _strict_query(request: Request, allowed: set[str]) -> dict[str, str]:
    if len(request.scope.get("query_string", b"")) > 4096:
        raise SystemBackupError(SYSTEM_BACKUP_REQUEST_LIMIT, "查询参数超出处理上限", 413)
    items = list(request.query_params.multi_items())
    keys = [key for key, _ in items]
    if len(set(keys)) != len(keys):
        raise SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, "查询参数不能重复", 400)
    if not set(keys) <= allowed:
        raise SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, "查询参数无效", 400)
    return dict(items)


def _page(request: Request) -> tuple[int, int]:
    params = _strict_query(request, {"page", "limit"})
    try:
        page = int(params.get("page", "1"))
        limit = int(params.get("limit", "20"))
    except ValueError as exc:
        raise SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, "分页参数不合法", 400) from exc
    if page < 1 or not 1 <= limit <= MAX_PAGE_LIMIT:
        raise SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, "分页参数不合法", 400)
    return page, limit


def _control(request: Request) -> ControlStore:
    host = getattr(request.app.state, "system_backup_host", None)
    if host is not None and getattr(host, "_control", None) is not None:
        return host._control  # noqa: SLF001 - host owns the one durable control store
    store = ControlStore(get_config())
    store.initialize()
    return store


def _host(request: Request):
    return getattr(request.app.state, "system_backup_host", None)


def _path_int(request: Request, name: str) -> int:
    raw = request.path_params.get(name)
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise SystemBackupError(SYSTEM_BACKUP_NOT_FOUND, "备份内容不存在", 404) from exc
    if not 0 < value < 2**63:
        raise SystemBackupError(SYSTEM_BACKUP_NOT_FOUND, "备份内容不存在", 404)
    return value


def _hex32(request: Request, name: str) -> str:
    raw = str(request.path_params.get(name, ""))
    if len(raw) != 32 or any(ch not in "0123456789abcdef" for ch in raw):
        raise SystemBackupError(SYSTEM_BACKUP_NOT_FOUND, "备份内容不存在", 404)
    return raw


# --- policy ---------------------------------------------------------------


@router.get(PREFIX + "/policy")
def get_policy(request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    _strict_query(request, set())
    state = _control(request).get_policy()
    return {"generation": state.generation, "policy": policy_from_control(state.policy)}


@router.post(PREFIX + "/policy/preview")
def preview_policy(data: PolicyPreviewRequest, request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    _strict_query(request, set())
    return admin.build_policy_preview(
        _control(request),
        actor=actor,
        expected_generation=data.expected_generation,
        policy_body=data.policy.model_dump(),
    )


@router.put(PREFIX + "/policy")
def save_policy(data: PolicySaveRequest, request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    _strict_query(request, set())
    saved = admin.consume_policy_preview(
        _control(request),
        actor=actor,
        preview_id=data.preview_id,
        preview_hash=data.preview_hash,
        expected_generation=data.expected_generation,
        policy_body=data.policy.model_dump(),
    )
    return {"generation": saved.generation, "policy": policy_from_control(saved.policy)}


# --- status ---------------------------------------------------------------


@router.get(PREFIX + "/status")
def get_status(request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    _strict_query(request, set())
    observation = scheduler.observe(scheduler.real_local_now())
    return admin.status_payload(get_config(), _control(request), host=_host(request), observation=observation)


# --- runs -----------------------------------------------------------------


@router.post(PREFIX + "/runs", status_code=202)
def request_manual_run(
    data: ManualRunRequest,
    request: Request,
    response: Response,
    actor=Depends(admin_scope),
) -> dict[str, Any]:
    _strict_query(request, set())
    control = _control(request)
    input_hash = _manual_input_hash(data.request_id)
    claim = control.claim_manual(actor, request_id=data.request_id, input_hash=input_hash)
    if claim.replayed:
        # Replay-first: an exact same request returns its existing outcome without admission.
        run = control.get_run(claim.run_id)
        response.status_code = 200
        return {"run_id": run.run_id, "status": run.status}
    # A genuinely new request was durably claimed (accepted + owner). If the host cannot
    # admit it, terminalize/release THIS new run so no accepted run or active owner is left
    # dangling and a later independent request can be admitted; the outcome stays observable
    # by request id. Never terminalize running/replayed work (replay handled above).
    host = _host(request)
    if host is None or not host.available():
        _release_unadmitted(control, claim.run_id, "系统备份服务当前不可用")
        raise SystemBackupError(SYSTEM_BACKUP_UNAVAILABLE, "系统备份服务当前不可用", 409)
    try:
        host.submit_manual(claim.run_id)
    except SystemBackupError:
        _release_unadmitted(control, claim.run_id, "系统备份服务当前不可用")
        raise
    except Exception:  # noqa: BLE001 - a submission failure terminalizes the owned new run
        _release_unadmitted(control, claim.run_id, "系统备份服务提交失败")
        raise SystemBackupError(SYSTEM_BACKUP_UNAVAILABLE, "系统备份服务当前不可用", 409)
    run = control.get_run(claim.run_id)
    return {"run_id": run.run_id, "status": run.status}


def _release_unadmitted(control: ControlStore, run_id: str, detail: str) -> None:
    """Terminalize a just-claimed run that the host could not admit (also releases owner).

    Only this run's own binding is completed/failed; a run already advanced by a real worker
    (or a replay) is never reached here. Failures are contained so the fixed 409 still shows.
    """
    try:
        control.transition(run_id, to="failed", error_code=SYSTEM_BACKUP_UNAVAILABLE, error_detail=detail)
    except SystemBackupError:
        pass


def _manual_input_hash(request_id: str) -> str:
    """Canonical manual input (no source selectors accepted) bound to the request id."""
    return hashlib.sha256(json.dumps({"request_id": request_id}, sort_keys=True).encode()).hexdigest()


@router.get(PREFIX + "/runs/by-request/{request_id}")
def run_by_request(request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    _strict_query(request, set())
    request_id = _hex32(request, "request_id")
    run = _control(request).find_by_request(actor, request_id)
    if run is None:
        raise SystemBackupError(SYSTEM_BACKUP_NOT_FOUND, "备份请求不存在", 404)
    return {"run_id": run.run_id, "status": run.status}


@router.get(PREFIX + "/runs")
def list_runs(request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    page, limit = _page(request)
    control = _control(request)
    result = control.list_runs(page=page, limit=limit)
    sets = {item.set_id: item for item in retention._catalog_scan(control)}  # noqa: SLF001
    return {
        "items": [admin.run_payload(run, sets.get(run.set_id) if run.set_id else None) for run in result.items],
        "total": result.total,
        "page": result.page,
        "limit": result.limit,
    }


@router.get(PREFIX + "/runs/{run_id}")
def get_run(request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    _strict_query(request, set())
    run_id = _hex32(request, "run_id")
    control = _control(request)
    run = control.get_run(run_id)
    descriptor = None
    if run.set_id:
        descriptor = next((item for item in retention._catalog_scan(control) if item.set_id == run.set_id), None)
    return admin.run_payload(run, descriptor)


# --- sets / projects / records -------------------------------------------


@router.get(PREFIX + "/sets")
def list_sets(request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    page, limit = _page(request)
    control = _control(request)
    result = control.list_sets(page=page, limit=limit)
    protection = admin._protection_map(control)  # noqa: SLF001
    return {
        "items": [admin.set_payload(item, protection.get(item.set_id, [])) for item in result.items],
        "total": result.total,
        "page": result.page,
        "limit": result.limit,
    }


@router.get(PREFIX + "/sets/{set_id}")
def get_set(request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    _strict_query(request, set())
    set_id = _hex32(request, "set_id")
    control = _control(request)
    descriptor = admin._descriptor(control, set_id)  # noqa: SLF001
    protection = admin._protection_map(control).get(set_id, [])  # noqa: SLF001
    return {"set": admin.set_payload(descriptor, protection)}


@router.get(PREFIX + "/sets/{set_id}/projects")
def list_set_projects(request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    page, limit = _page(request)
    set_id = _hex32(request, "set_id")
    package, _descriptor = admin.open_verified(get_config(), _control(request), set_id)
    try:
        return admin.projects_page(package, page=page, limit=limit)
    finally:
        package.close()


@router.get(PREFIX + "/sets/{set_id}/projects/{project_id}/records")
def list_project_records(request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    page, limit = _page(request)
    set_id = _hex32(request, "set_id")
    project_id = _path_int(request, "project_id")
    package, _descriptor = admin.open_verified(get_config(), _control(request), set_id)
    try:
        return admin.records_page(package, project_id, page=page, limit=limit)
    finally:
        package.close()


@router.get(PREFIX + "/sets/{set_id}/projects/{project_id}/records/{record_id}")
def get_record(request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    _strict_query(request, set())
    set_id = _hex32(request, "set_id")
    project_id = _path_int(request, "project_id")
    record_id = str(request.path_params.get("record_id", ""))
    package, _descriptor = admin.open_verified(get_config(), _control(request), set_id)
    try:
        return admin.record_detail(package, project_id, record_id)
    finally:
        package.close()


@router.get(PREFIX + "/sets/{set_id}/projects/{project_id}/records/{record_id}/originals/{kind}")
def download_original(request: Request, actor=Depends(admin_scope)) -> StreamingResponse:
    _strict_query(request, set())
    set_id = _hex32(request, "set_id")
    project_id = _path_int(request, "project_id")
    record_id = str(request.path_params.get("record_id", ""))
    kind = str(request.path_params.get("kind", ""))
    if kind not in {"ecrf", "acrf"}:
        raise SystemBackupError(SYSTEM_BACKUP_NOT_FOUND, "备份原件不存在", 404)
    package, _descriptor = admin.open_verified(get_config(), _control(request), set_id)
    try:
        descriptor = admin.original_descriptor(package, project_id, record_id, kind)
    except BaseException:
        package.close()
        raise
    try:
        return StreamingResponse(
            admin.original_stream(descriptor),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={
                "Content-Disposition": f'attachment; filename="system-backup-{record_id}-{kind}.docx"',
                "X-CRF-Original-SHA256": descriptor.sha256,
                "Cache-Control": "no-store",
            },
        )
    finally:
        # The generator's own ``finally`` closes the stream and the lease; on an early
        # framing failure this still releases the pin without a second retained read.
        pass


def _comparison_query(request: Request) -> dict[str, Any]:
    params = _strict_query(request, {"before_id", "after_id", "form_id", "category", "result_hash"})
    return params


def _parse_selector(params: dict[str, str], name: str) -> str:
    """Exact full-string lower-hex32; no strip/case coercion."""
    value = params.get(name, "")
    if not _LOWER_HEX32.fullmatch(value):
        raise SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, "记录编号不合法", 400)
    return value


def _parse_filters(params: dict[str, str]) -> tuple[int | None, str | None]:
    """Shared compare/report filters: canonical positive integer form id, closed category."""
    form_id = None
    if "form_id" in params:
        raw = params["form_id"]
        if not _POSITIVE_INT.fullmatch(raw) or int(raw) >= 2**63:
            raise SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, "表单编号不合法", 400)
        form_id = int(raw)
    category = params.get("category")
    if category is not None and category not in _CATEGORIES:
        raise SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, "比较类别不合法", 400)
    return form_id, category


@router.get(PREFIX + "/sets/{set_id}/projects/{project_id}/comparison")
def compare_records(request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    params = _comparison_query(request)
    set_id = _hex32(request, "set_id")
    project_id = _path_int(request, "project_id")
    before_id = _parse_selector(params, "before_id")
    after_id = _parse_selector(params, "after_id")
    form_id, category = _parse_filters(params)
    package, _descriptor = admin.open_verified(get_config(), _control(request), set_id)
    try:
        result = admin.comparison_result(
            package, project_id, before_id=before_id, after_id=after_id, form_id=form_id, category=category
        )
        return result.model_dump()
    finally:
        package.close()


@router.get(PREFIX + "/sets/{set_id}/projects/{project_id}/comparison/report")
def comparison_report(request: Request, actor=Depends(admin_scope)) -> Response:
    params = _comparison_query(request)
    set_id = _hex32(request, "set_id")
    project_id = _path_int(request, "project_id")
    before_id = _parse_selector(params, "before_id")
    after_id = _parse_selector(params, "after_id")
    result_hash = params.get("result_hash", "")
    if not _LOWER_HEX64.fullmatch(result_hash):
        raise SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, "请先查看比较结果，再下载对应的修订说明", 400)
    form_id, category = _parse_filters(params)
    package, _descriptor = admin.open_verified(get_config(), _control(request), set_id)
    try:
        content = admin.report_bytes(
            package,
            project_id,
            before_id=before_id,
            after_id=after_id,
            form_id=form_id,
            category=category,
            result_hash=result_hash,
        )
    finally:
        package.close()
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": 'attachment; filename="system-backup-comparison.docx"',
            "X-CRF-Original-SHA256": hashlib.sha256(content).hexdigest(),
            "Cache-Control": "no-store",
        },
    )


# --- full-set transport ---------------------------------------------------


@router.get(PREFIX + "/sets/{set_id}/download")
def download_set(request: Request, actor=Depends(admin_scope)) -> StreamingResponse:
    _strict_query(request, set())
    set_id = _hex32(request, "set_id")
    config = get_config()
    package, descriptor = admin.open_verified(config, _control(request), set_id)
    transport_id = os.urandom(16).hex()
    try:
        target = admin.spool_transport(config, package, transport_id)
    except BaseException:
        package.close()
        raise
    size = target.stat().st_size
    if not 0 < size <= 16 * 1024**3 + admin.TRANSPORT_OVERHEAD_BYTES:
        admin.cleanup_transport(target)
        package.close()
        raise SystemBackupError("SYSTEM_BACKUP_STORAGE_FULL", "备份包超出传输上限", 507)
    return StreamingResponse(
        admin.stream_spool(target, package),
        media_type="application/zip",
        headers={
            "Content-Length": str(size),
            "Content-Disposition": f'attachment; filename="system-backup-{set_id}.zip"',
            "Cache-Control": "no-store",
        },
    )


# --- cleanup / delete -----------------------------------------------------


@router.post(PREFIX + "/cleanup/preview")
def cleanup_preview(data: EmptyRequest, request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    _strict_query(request, set())
    control = _control(request)
    state = control.get_policy()
    policy = retention.CleanupPolicy(
        age_enabled=state.policy.age_enabled,
        age_days=state.policy.age_days,
        size_enabled=state.policy.size_enabled,
        size_bytes=state.policy.size_bytes,
    )
    preview = retention.build_preview(control, policy, actor=actor, operation="cleanup")
    return preview.to_payload()


@router.post(PREFIX + "/cleanup")
def cleanup(data: CleanupConfirmRequest, request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    _strict_query(request, set())
    return retention.cleanup(
        get_config(),
        _control(request),
        actor=actor,
        preview_id=data.preview_id,
        preview_hash_value=data.preview_hash,
        operation="cleanup",
    )


@router.post(PREFIX + "/sets/{set_id}/delete/preview")
def delete_preview(data: EmptyRequest, request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    _strict_query(request, set())
    set_id = _hex32(request, "set_id")
    control = _control(request)
    state = control.get_policy()
    policy = retention.CleanupPolicy(
        age_enabled=state.policy.age_enabled,
        age_days=state.policy.age_days,
        size_enabled=state.policy.size_enabled,
        size_bytes=state.policy.size_bytes,
    )
    preview = retention.build_preview(control, policy, actor=actor, operation="delete", target_set_id=set_id)
    return preview.to_payload()


@router.delete(PREFIX + "/sets/{set_id}")
def delete_set(data: DeleteConfirmRequest, request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    _strict_query(request, set())
    set_id = _hex32(request, "set_id")
    return retention.cleanup(
        get_config(),
        _control(request),
        actor=actor,
        preview_id=data.preview_id,
        preview_hash_value=data.preview_hash,
        operation="delete",
        target_set_id=set_id,
    )
