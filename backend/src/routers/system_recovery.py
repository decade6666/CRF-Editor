"""C8-E current-admin system-recovery API.

Prefix ``/api/admin/system-recovery``. Same guards as the C7 backup routes: every
operation re-authorizes the current browser administrator, bodies and queries are
closed, and every response is ``no-store`` with a fixed detail. Acceptance is durable
before the restore thread starts; an exact repeat never starts a second one. The
restore code itself is imported on use, so an ordinary start does not depend on it.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import threading
from collections.abc import Callable, Coroutine, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.config import get_config
from src.routers.system_backups import _hex32, _reject_duplicate_keys, _strict_query, admin_scope
from src.schemas.system_recovery import MAX_REQUEST_BYTES, RecoveryConfirmRequest, RecoveryPreviewRequest
from src.services import system_recovery_auth as recovery_auth
from src.services import system_recovery_errors as errors
from src.services import system_recovery_types as recovery_types
from src.services.system_backup_errors import SystemBackupError
from src.services.system_recovery_bootstrap import configuration_binding, recovery_coordinator
from src.services.system_recovery_errors import SystemRecoveryError

logger = logging.getLogger("src.routers.system_recovery")

PREFIX = "/admin/system-recovery"
INPUT_DETAIL = "系统恢复请求格式不正确，请检查所选备份、编号和确认项"
INTERNAL_DETAIL = "系统恢复内部错误，请先查询结果，不要重复提交"
PROOF_DENIED = "SYSTEM_RECOVERY_PROOF_DENIED"
UNAVAILABLE = "SYSTEM_RECOVERY_UNAVAILABLE"
# The contract version this process serves; preview and confirm bind it into contract_digest.
CONTRACT_VERSION = recovery_types.CONTRACT_VERSION
# Acceptance and start are one step: an accepted request without a thread is unowned.
_confirm_lock = threading.Lock()


def _failure(code: str, detail: str, status: int) -> JSONResponse:
    return JSONResponse({"detail": detail, "code": code}, status_code=status)


def _translate(exc: Exception) -> JSONResponse:
    if isinstance(exc, SystemRecoveryError):
        return _failure(exc.code, exc.detail, exc.status)
    if isinstance(exc, recovery_auth.RecoveryAuthError):
        # Never 401: the page would treat it as the loss of the current session.
        if exc.code == recovery_auth.RECOVERY_AUTH_PROOF_DENIED:
            return _failure(PROOF_DENIED, "备份时期的管理员账号或密码不正确", 422)
        if exc.code == recovery_auth.RECOVERY_AUTH_PROOF_INPUT_INVALID:
            return _failure(errors.SYSTEM_RECOVERY_INVALID_INPUT, INPUT_DETAIL, 400)
        return _failure(UNAVAILABLE, "系统恢复当前不可用", 409)
    if isinstance(exc, SystemBackupError):
        if exc.status in {400, 404, 413}:
            code = errors.SYSTEM_RECOVERY_NOT_FOUND if exc.status == 404 else errors.SYSTEM_RECOVERY_INVALID_INPUT
            return _failure(code, "恢复请求不存在" if exc.status == 404 else INPUT_DETAIL, exc.status)
        return _failure(errors.SYSTEM_RECOVERY_BUSY, "备份库当前不可用，请稍后重试", 409)
    if isinstance(exc, RequestValidationError):
        return _failure(errors.SYSTEM_RECOVERY_INVALID_INPUT, INPUT_DETAIL, 400)
    if isinstance(exc, StarletteHTTPException):
        code = {401: "UNAUTHORIZED", 403: "ADMIN_REQUIRED"}.get(exc.status_code, UNAVAILABLE)
        response = _failure(code, str(exc.detail), exc.status_code)
        response.headers.update(exc.headers or {})
        return response
    logger.error("system recovery request failed: %s", type(exc).__name__)
    return _failure(errors.SYSTEM_RECOVERY_INTERNAL, INTERNAL_DETAIL, 500)


class _RecoveryRoute(APIRoute):
    """Bound the body, translate failures, and force ``no-store`` on every response."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            try:
                body = bytearray()
                async for chunk in request.stream():
                    if len(body) + len(chunk) > MAX_REQUEST_BYTES:
                        raise SystemRecoveryError(errors.SYSTEM_RECOVERY_INVALID_INPUT, INPUT_DETAIL, 413)
                    body.extend(chunk)
                if request.method == "POST":
                    _reject_duplicate_keys(bytes(body))
                elif bytes(body).strip() not in {b"", b"{}"}:
                    raise SystemRecoveryError(errors.SYSTEM_RECOVERY_INVALID_INPUT, INPUT_DETAIL, 400)
                request._body = bytes(body)
                response = await original(request)
            except Exception as exc:  # noqa: BLE001 - route boundary: fixed safe details only
                response = _translate(exc)
            response.headers["Cache-Control"] = "no-store"
            return response

        return guarded


router = APIRouter(tags=["admin-system-recovery"], route_class=_RecoveryRoute)


@contextmanager
def _control() -> Iterator[Any]:
    from src.services.system_recovery_control import SystemRecoveryControl

    control = SystemRecoveryControl(get_config())
    try:
        yield control
    finally:
        control.close()


def _session_reason(request: Request) -> str | None:
    """Why this process cannot restore at all; ``None`` when it can."""
    session = getattr(request.app.state, "recovery_session", None)
    if session is None or session.mode == "blocked":
        return "unavailable"
    if session.mode == "recovery_audit":
        return "restart_required"
    if session.mode == "normal_unavailable":
        return session.reason_code
    if not session.capability.available:
        return "not_production"
    if getattr(request.app.state, "recovery_loop", None) is None:
        return "unavailable"
    # The restore runs with the settings of this start; the next engine would open the new paths.
    if configuration_binding(get_config()) != configuration_binding(session.config):
        return "config_changed"
    return None


def _app_version_known() -> bool:
    from src.services.system_recovery_verify import current_app_version

    try:
        current_app_version()
    except SystemRecoveryError:
        return False
    return True


def _usable_session(request: Request) -> Any:
    reason = _session_reason(request)
    if reason == "restart_required":
        raise SystemRecoveryError(errors.SYSTEM_RECOVERY_RESTART_REQUIRED, "上次恢复中断后需要先重启应用", 409)
    if reason == "config_changed":
        raise SystemRecoveryError(
            errors.SYSTEM_RECOVERY_RESTART_REQUIRED, "存储路径或内置管理员配置已改动，请先重启应用", 409
        )
    if reason is not None:
        raise SystemRecoveryError(errors.SYSTEM_RECOVERY_UNSUPPORTED, "当前运行环境不支持系统恢复", 409)
    return request.app.state.recovery_session


def _require_app_version() -> None:
    if not _app_version_known():
        raise SystemRecoveryError(UNAVAILABLE, "无法确认当前应用版本，暂时不能回档", 409)


def _coordinator(request: Request, session: Any) -> Any:
    coordinator = recovery_coordinator(request.app, session)
    if coordinator is None:
        raise SystemRecoveryError(errors.SYSTEM_RECOVERY_UNSUPPORTED, "当前运行环境不支持系统恢复", 409)
    return coordinator


def _service(session: Any, control: Any) -> Any:
    from src.services.system_recovery_service import RecoverySecurityCallbacks, SystemRecoveryService

    return SystemRecoveryService(
        get_config(),
        session=session,
        control=control,
        callbacks=RecoverySecurityCallbacks(
            soft_revoke_agent_credentials=_refused_readiness, verify_admin_readiness=_refused_readiness
        ),
    )


def _actor(principal: Any, session: Any) -> recovery_types.RecoveryActor:
    return recovery_types.RecoveryActor(
        user_id=principal.user_id,
        username=principal.username,
        auth_version=principal.auth_version,
        generation=session.provider.snapshot().generation,
    )


def _digests(replaced_pair_id: str | None = None) -> dict[str, str]:
    from src.services.system_recovery_verify import current_app_version, runtime_schema_fingerprint

    config = get_config()
    compatibility = {
        "app_version": current_app_version(),
        "schema": runtime_schema_fingerprint(config),
        "configuration": configuration_binding(config),
    }
    return {
        "compatibility_digest": hashlib.sha256(recovery_types.canonical_bytes(compatibility)).hexdigest(),
        "contract_digest": recovery_types.recovery_contract_digest(replaced_pair_id, contract=CONTRACT_VERSION),
    }


@router.get(PREFIX + "/capability")
def get_capability(request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    _strict_query(request, set())
    reason = _session_reason(request)
    used = None
    if reason is None:
        with _control() as control:
            used = control.count_retained_pairs()
            unfinished_removal = any(row.removed_at is None for row in control.list_pair_removals())
            if unfinished_removal or used > recovery_types.MAX_RETENTION_PAIRS:
                reason = "retained_limit"
            elif control.maintenance_status() != recovery_types.MAINTENANCE_NORMAL or control.full_backup_active():
                reason = "restart_required" if _unowned(request, control) else "busy"
    if reason is None and not _app_version_known():
        reason = "version_unknown"
    return {
        "available": reason is None,
        "reason": reason,
        "retained_pairs": used,
        "retained_pairs_limit": recovery_types.MAX_RETENTION_PAIRS,
    }


def _unowned(request: Request, control: Any) -> bool:
    """An accepted request that no thread runs; only its own confirmation or a restart can end it."""
    with _confirm_lock:
        coordinator = getattr(request.app.state, "recovery_coordinator", None)
        return any(
            item.phase == "accepted" and not (coordinator is not None and coordinator.runs(item.request_id))
            for item in control.list_requests(limit=recovery_types.MAX_PROJECTION_PAGE).items
        )


@router.get(PREFIX + "/protections")
def list_protections(request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    _strict_query(request, set())
    _usable_session(request)
    with _control() as control:
        sources = control.list_protection_sources()
    return {
        "items": [
            {
                "id": item.protection_id,
                "manifest_sha256": item.manifest_sha256,
                "request_id": item.producer_request_id,
                "outcome": item.producer_outcome,
                "created_at": item.created_at,
                "total_bytes": item.total_bytes,
            }
            for item in sources
        ]
    }


def _refused_readiness(_context: Any) -> Any:
    raise SystemRecoveryError(errors.SYSTEM_RECOVERY_INTERNAL, INTERNAL_DETAIL, 500)


@router.post(PREFIX + "/preview")
def preview(data: RecoveryPreviewRequest, request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    _strict_query(request, set())
    session = _usable_session(request)
    _require_app_version()
    with _control() as control:
        service = _service(session, control)
        # Read first: after the publication nothing may fail before the client knows the review.
        used = control.count_retained_pairs()
        victim = control.replaced_pair_record(data.target_kind, data.target_id)
        replaced_protection = None if victim is None else {"created_at": victim.created_at}
        recycle_bin = get_config().recycle_bin
        created = service.create_review(
            _actor(actor, session),
            **data.model_dump(),
            **_digests(None if victim is None else victim.pair_id),
        )
    review, report = created.publication.review, created.preview.report
    budget = report.h2
    expires_in_seconds = _seconds_until(review.expires_at)
    return {
        "review_id": review.review_id,
        "token": created.publication.token,
        "expires_at": review.expires_at,
        "expires_in_seconds": expires_in_seconds,
        "target_kind": review.target_kind,
        "target_id": review.target_id,
        "expected_manifest_sha256": review.expected_manifest_sha256,
        "compatibility_digest": review.compatibility_digest,
        "contract_digest": review.contract_digest,
        "login_username": review.proof.target_username,
        "impact": {
            "project_count": len(created.preview.projects),
            "database_bytes": report.database_bytes,
            # An observation only: both values describe the volume with the least room left.
            "free_bytes": created.space.free_bytes,
            "required_bytes": created.space.required_bytes,
            "quick_history_paused": not budget.configured or budget.scheduled_stored_bytes >= budget.scheduled_limit,
            "quick_restore_paused": not budget.configured or budget.protection_stored_bytes >= budget.protection_limit,
            # The next cleanup judges restored projects by their old deletion time.
            "recycle_cleanup_enabled": recycle_bin.age.enabled or recycle_bin.size.enabled,
            "retained_pairs": used,
            "retained_pairs_limit": recovery_types.MAX_RETENTION_PAIRS,
            "replaced_protection": replaced_protection,
        },
    }


def _seconds_until(moment: str) -> int:
    """Server-side remaining seconds until an ISO expiry timestamp, never negative."""
    try:
        parsed = datetime.fromisoformat(moment.replace("Z", "+00:00"))
    except ValueError:
        return 0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return max(int((parsed - datetime.now(timezone.utc)).total_seconds()), 0)


@router.delete(PREFIX + "/reviews/{review_id}")
def cancel_review(request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    _strict_query(request, set())
    review_id = _hex32(request, "review_id")
    session = _usable_session(request)
    with _control() as control:
        return {"cancelled": control.cancel_review(review_id, _actor(actor, session))}


@router.post(PREFIX + "/confirm", status_code=202)
def confirm(
    data: RecoveryConfirmRequest, request: Request, response: Response, actor=Depends(admin_scope)
) -> dict[str, Any]:
    _strict_query(request, set())
    session = _usable_session(request)
    _require_app_version()
    values = data.model_dump(exclude={"confirmed"})
    if values["compatibility_digest"] != _digests()["compatibility_digest"]:
        raise SystemRecoveryError(errors.SYSTEM_RECOVERY_REVIEW_MISMATCH, "应用或数据库结构已变化，请重新预览", 409)
    recovery_actor = _actor(actor, session)
    with _confirm_lock, _control() as control:
        # Created before the acceptance: a failure here leaves nothing behind.
        coordinator = _coordinator(request, session)
        _service(session, control).check_actor(recovery_actor)
        if not control.has_request(values["request_id"]):
            victim = control.replaced_pair_record(values["target_kind"], values["target_id"])
            expected = recovery_types.recovery_contract_digest(
                None if victim is None else victim.pair_id, contract=CONTRACT_VERSION
            )
            if not hmac.compare_digest(values["contract_digest"], expected):
                raise SystemRecoveryError(
                    errors.SYSTEM_RECOVERY_REVIEW_MISMATCH,
                    "应用、数据库结构或将被删除的保护已变化，请重新预览",
                    409,
                )
        view = _accept(control, recovery_actor, values)
        response.status_code = 200
        if not coordinator.runs(view.request_id):
            # Read again: a thread that has just ended also left a final phase.
            with _accepted_or_unknown():
                view = control.get_request(view.request_id)
            if view.phase == "accepted":
                _start(coordinator, control, view.request_id)
                response.status_code = 202
        with _accepted_or_unknown():
            removed = control.removed_request_ids()
    return _request_payload(view, removed)


@contextmanager
def _accepted_or_unknown() -> Iterator[None]:
    """The acceptance may be stored: a failure here must not look like a refusal."""
    try:
        yield
    except Exception as exc:  # noqa: BLE001 - the client keeps the request id and looks the result up
        raise errors.outcome_unknown() from exc


def _accept(control: Any, actor: recovery_types.RecoveryActor, values: dict[str, Any]) -> Any:
    try:
        return control.accept_request(actor, **values).request
    except SystemRecoveryError as exc:
        if exc.code != errors.SYSTEM_RECOVERY_OUTCOME_UNKNOWN:
            raise
    # The commit may have happened: the same input is answered from the record or accepted now.
    with _accepted_or_unknown():
        return control.accept_request(actor, **values).request


def _start(coordinator: Any, control: Any, request_id: str) -> None:
    """Start the accepted restore; end the request when no thread can own it."""
    try:
        coordinator.start(request_id)
    except Exception as exc:  # noqa: BLE001 - an accepted request must not stay without an owner
        if coordinator.runs(request_id):
            return
        logger.error("system recovery was not started: %s", type(exc).__name__)
        try:
            control.transition_request(request_id, to_phase="aborted_before_switch")
        except Exception:  # noqa: BLE001 - the next start of the application ends it
            raise errors.outcome_unknown() from exc
        raise SystemRecoveryError(UNAVAILABLE, "系统恢复未能启动，数据没有变化", 409) from exc


def _request_payload(view: recovery_types.RecoveryRequestView, removed: frozenset[str]) -> dict[str, Any]:
    return {
        "request_id": view.request_id,
        "target_kind": view.target_kind,
        "target_id": view.target_id,
        "actor_username": view.actor_username,
        "phase": view.phase,
        "outcome": view.outcome,
        "created_at": view.created_at,
        "updated_at": view.updated_at,
        "protection_removed": view.request_id in removed,
    }


@router.get(PREFIX + "/requests")
def list_requests(request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    _strict_query(request, set())
    with _control() as control:
        page = control.list_requests(limit=recovery_types.MAX_PROJECTION_PAGE)
        removed = control.removed_request_ids()
    return {"items": [_request_payload(item, removed) for item in page.items], "total": page.total}


@router.get(PREFIX + "/requests/{request_id}")
def get_request(request: Request, actor=Depends(admin_scope)) -> dict[str, Any]:
    _strict_query(request, set())
    request_id = _hex32(request, "request_id")
    with _control() as control:
        view = control.get_request(request_id)
        removed = control.removed_request_ids()
    return _request_payload(view, removed)
