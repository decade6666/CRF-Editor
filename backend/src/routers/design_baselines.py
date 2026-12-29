"""Dedicated administrator archive API; ordinary project ownership is unchanged."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Coroutine, Iterator
from contextlib import nullcontext
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.background_jobs import quick_history_available
from src.config import ConfigUpdateError, get_config, update_config
from src.database import get_plain_session
from src.dependencies import _oauth2_scheme, get_current_user, require_admin
from src.models.design_baseline import DesignBaselineArtifact
from src.schemas.design_baseline import (
    ArchiveProjectList,
    BaselineCreate,
    BaselineDelete,
    BaselineDetail,
    BaselineList,
    BaselineResponse,
    CaptureContext,
    CaptureResponse,
    DeleteResponse,
    OpaqueId,
)
from src.schemas.design_comparison import ComparisonQuery, ComparisonResult
from src.schemas.design_quick_history import (
    DesignHistoryList,
    HistoryDetail,
    QuickCleanupPreview,
    QuickHistoryDelete,
    QuickHistoryDeleteResponse,
    QuickHistoryPolicyResponse,
    QuickHistoryPolicyUpdate,
    QuickHistorySafetyUpdate,
    QuickHistorySafetyView,
    QuickHistoryStatus,
)
from src.schemas.design_quick_restore import (
    ProposalRetirementRequest,
    ProposalRetirementResponse,
    RestoreApplyRequest,
    RestorePreviewRequest,
    RestorePreviewResponse,
    RestoreReceipt,
    RestoreReceiptList,
)
from src.services import design_proposal_retirement_service as proposal_retirement
from src.services import design_quick_deletion_service as quick_deletion
from src.services import design_quick_reader as quick_reads
from src.services import design_quick_safety_service as quick_safety
from src.services import design_restore_apply_service as restore_apply
from src.services import design_restore_preview_service as restore_preview
from src.services import design_restore_receipt_service as restore_receipts
from src.services import design_baseline_access_service as access
from src.services import design_baseline_service as service
from src.services import design_baseline_storage_service as storage
from src.services.design_baseline_state_service import project_history_access, project_history_removal
from src.services.design_history_reader import LiveBaselineReader, compare_history_records
from src.services.design_revision_report_service import render_revision_report
from src.services.design_revision_service import REVISION_HEADER, DesignStateError
from src.services.design_snapshot_service import SnapshotError

MAX_REQUEST_BYTES = 256 * 1024
MAX_POLICY_REQUEST_BYTES = 64 * 1024
# Control requests (design.md:26) share the 64 KiB cap with the policy PUT; each has its own refusal.
RESTORE_PREVIEW_SUFFIX = "/restore-preview"
PROPOSAL_RETIREMENT_SUFFIX = "/proposal-retirement"
RESTORE_APPLY_SUFFIX = "/restore"
SAFETY_SUFFIX = "/quick-history/safety"
CONTROL_REFUSALS = {
    RESTORE_PREVIEW_SUFFIX: "恢复预览请求格式不正确，请检查快照编号并提交空请求体",
    PROPOSAL_RETIREMENT_SUFFIX: "过期提案作废请求格式不正确，请提交空请求体",
    RESTORE_APPLY_SUFFIX: "恢复确认请求格式不正确，请检查审阅编号、确认凭据和请求编号",
    SAFETY_SUFFIX: "安全预算请求格式不正确，请完整填写两项预算字节数与确认项",
    "/quick-history/cleanup": "快速历史清理请求格式不正确，请检查快照编号和确认项",
}


class BaselineRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()
        control = next((detail for suffix, detail in CONTROL_REFUSALS.items() if self.path.endswith(suffix)), None)

        async def guarded(request: Request) -> Response:
            try:
                if request.method in {"POST", "DELETE", "PUT"}:
                    maximum = (
                        MAX_POLICY_REQUEST_BYTES
                        if request.method == "PUT" or control is not None
                        else MAX_REQUEST_BYTES
                    )
                    length = request.headers.get("Content-Length")
                    if length is not None:
                        try:
                            declared = int(length)
                        except ValueError as exc:
                            raise HTTPException(400, "请求长度无效") from exc
                        if declared < 0:
                            raise HTTPException(400, "请求长度无效")
                        if declared > maximum:
                            raise SnapshotError("留档请求超过处理上限", "BASELINE_LIMIT_EXCEEDED", 413)
                    body = bytearray()
                    async for chunk in request.stream():
                        if len(body) + len(chunk) > maximum:
                            raise SnapshotError("留档请求超过处理上限", "BASELINE_LIMIT_EXCEEDED", 413)
                        body.extend(chunk)
                    request._body = bytes(body)
                response = await original(request)
            except SnapshotError as exc:
                response = JSONResponse({"detail": str(exc), "code": exc.code}, status_code=exc.status_code)
            except DesignStateError as exc:
                response = JSONResponse({"detail": str(exc), "code": exc.code}, status_code=exc.status)
            except StarletteHTTPException as exc:
                response = JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)
            except RequestValidationError:
                if control is not None:
                    detail = control
                elif request.method == "PUT":
                    detail = "快速历史策略格式不正确，请完整填写年龄和容量规则"
                else:
                    detail = "留档请求格式不正确，请检查编号、标签、备注和确认项"
                response = JSONResponse({"detail": detail}, status_code=422)
            response.headers["Cache-Control"] = "no-store"
            return response

        return guarded


router = APIRouter(tags=["admin-design-baselines"], route_class=BaselineRoute)


def _path_project_id(request: Request) -> int | None:
    raw_id = request.path_params.get("project_id")
    if raw_id is None:
        return None
    try:
        project_id = int(raw_id)
    except ValueError as exc:
        raise HTTPException(422, "项目编号无效") from exc
    if not 0 < project_id < 2**63:
        raise HTTPException(422, "项目编号无效")
    return project_id


def archive_scope(
    request: Request,
    response: Response,
    token: str = Depends(_oauth2_scheme),
    session: Session = Depends(get_plain_session),
) -> Iterator[access.AdminArchiveScope]:
    access.begin_snapshot(session, write=False)
    user = get_current_user(token=token, session=session, response=response)
    require_admin(user)
    project_id = _path_project_id(request)
    scope = access.AdminArchiveScope(session, user.id, user.username, get_config(), token, project_id)
    # Preflight authentication must not disclose lease state to unauthorized callers.
    # Discard its snapshot: only a fresh snapshot under the lease may read history.
    session.rollback()
    context = (
        (project_history_removal(project_id) if request.method == "DELETE" else project_history_access(project_id))
        if project_id is not None
        else nullcontext()
    )
    with context:
        try:
            access.begin_snapshot(session, write=request.method in {"POST", "DELETE"})
            scope.authorize(response=response)
            yield scope
        finally:
            if session.in_transaction():
                session.rollback()


@router.get("/admin/design-baseline-projects", response_model=ArchiveProjectList)
def projects(
    scope: access.AdminArchiveScope = Depends(archive_scope),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    return access.list_archive_projects(scope, limit, offset)


@router.get("/admin/projects/{project_id}/design-baselines/capture-context", response_model=CaptureContext)
def capture_context(response: Response, scope: access.AdminArchiveScope = Depends(archive_scope)) -> dict[str, Any]:
    result = access.capture_context(scope)
    response.headers[REVISION_HEADER] = result["source_revision"]
    return result


@router.get("/admin/projects/{project_id}/design-baselines/requests/{request_id}", response_model=CaptureResponse)
def request_status(request_id: OpaqueId, scope: access.AdminArchiveScope = Depends(archive_scope)) -> dict[str, Any]:
    return access.capture_status(scope, request_id)


@router.get("/admin/projects/{project_id}/design-baselines", response_model=BaselineList)
def list_baselines(
    scope: access.AdminArchiveScope = Depends(archive_scope),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    return access.list_baselines(scope, limit, offset)


@router.post("/admin/projects/{project_id}/design-baselines", response_model=BaselineResponse, status_code=201)
def create_baseline(
    data: BaselineCreate,
    response: Response,
    scope: access.AdminArchiveScope = Depends(archive_scope),
    if_match: str | None = Header(default=None, alias="If-Match"),
) -> dict[str, Any]:
    result, replay = service.create_baseline(scope, data, if_match)
    response.status_code = 200 if replay else 201
    return result


def comparison_query(request: Request) -> ComparisonQuery:
    if len(request.scope.get("query_string", b"")) > 4096:
        raise SnapshotError("比较请求超出处理上限", "COMPARISON_LIMIT_EXCEEDED", 413)
    parameters = list(request.query_params.multi_items())
    if len({key for key, _value in parameters}) != len(parameters):
        raise HTTPException(422, "比较请求不能重复指定参数")
    try:
        return ComparisonQuery.model_validate(dict(parameters))
    except ValidationError as exc:
        raise HTTPException(422, "比较请求格式不正确，请检查记录编号和筛选范围") from exc


def compared_result(scope: access.AdminArchiveScope, query: ComparisonQuery) -> ComparisonResult:
    result = compare_history_records(
        LiveBaselineReader(scope),
        query.before_id,
        query.after_id,
        project_id=scope.project_id,
        form_id=query.form_id,
        category=query.category,
    )
    if query.result_hash is not None and query.result_hash != result.result_hash:
        raise SnapshotError("比较结果或契约已变化，请重新查看后下载修订说明", "COMPARISON_RESULT_CHANGED", 409)
    return result


@router.get("/admin/projects/{project_id}/design-baselines/comparison", response_model=ComparisonResult)
def compare_baselines(
    scope: access.AdminArchiveScope = Depends(archive_scope),
    query: ComparisonQuery = Depends(comparison_query),
) -> ComparisonResult:
    return compared_result(scope, query)


@router.get("/admin/projects/{project_id}/design-baselines/comparison/report")
def revision_summary(
    scope: access.AdminArchiveScope = Depends(archive_scope),
    query: ComparisonQuery = Depends(comparison_query),
) -> Response:
    if query.result_hash is None:
        raise HTTPException(422, "请先查看比较结果，再下载对应的修订说明")
    content = render_revision_report(compared_result(scope, query))
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": f'attachment; filename="design-revision-{query.before_id[:8]}-{query.after_id[:8]}.docx"',
            "X-CRF-Original-SHA256": hashlib.sha256(content).hexdigest(),
            "Cache-Control": "no-store",
        },
    )


@router.get("/admin/projects/{project_id}/design-baselines/{baseline_id}", response_model=BaselineDetail)
def detail(baseline_id: OpaqueId, scope: access.AdminArchiveScope = Depends(archive_scope)) -> dict[str, Any]:
    return access.baseline_detail(scope, baseline_id)


@router.get("/admin/projects/{project_id}/design-baselines/{baseline_id}/originals/{kind}")
def download(
    baseline_id: OpaqueId, kind: Literal["ecrf", "acrf"], scope: access.AdminArchiveScope = Depends(archive_scope)
) -> Response:
    row = access.find_baseline(scope, baseline_id)
    artifact = scope.session.scalars(
        select(DesignBaselineArtifact).where(
            DesignBaselineArtifact.baseline_id == row.id, DesignBaselineArtifact.kind == kind
        )
    ).one_or_none()
    if artifact is None:
        raise SnapshotError("原件索引不完整，不能下载", "BASELINE_INTEGRITY_FAILED", 500)
    root = storage.history_root(scope.config)
    content = storage.read_original(root, row.storage_key, kind, artifact.sha256, artifact.byte_count)
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": f'attachment; filename="baseline-{baseline_id}-{kind}.docx"',
            "X-CRF-Original-SHA256": artifact.sha256,
            "Cache-Control": "no-store",
        },
    )


@router.delete("/admin/projects/{project_id}/design-baselines/{baseline_id}", response_model=DeleteResponse)
def remove(
    baseline_id: OpaqueId, data: BaselineDelete, scope: access.AdminArchiveScope = Depends(archive_scope)
) -> dict[str, Any]:
    return service.delete_baseline(scope, baseline_id)


def _history_query(request: Request, allowed: set[str]) -> None:
    if len(request.scope.get("query_string", b"")) > 4096:
        raise SnapshotError("历史查询超出处理上限", "BASELINE_LIMIT_EXCEEDED", 413)
    keys = [key for key, _value in request.query_params.multi_items()]
    if len(set(keys)) != len(keys) or not set(keys) <= allowed:
        raise HTTPException(422, "历史查询参数无效，请检查分页或筛选范围")


def history_page(
    request: Request,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, lt=2**63),
) -> tuple[int, int]:
    _history_query(request, {"limit", "offset"})
    return limit, offset


@router.get("/admin/projects/{project_id}/design-history", response_model=DesignHistoryList)
def composed_history_list(
    scope: access.AdminArchiveScope = Depends(archive_scope),
    page: tuple[int, int] = Depends(history_page),
) -> dict[str, Any]:
    return quick_reads.ComposedHistoryReader(scope).list(*page)


@router.get("/admin/projects/{project_id}/design-history/comparison", response_model=ComparisonResult)
def composed_history_comparison(
    scope: access.AdminArchiveScope = Depends(archive_scope),
    query: ComparisonQuery = Depends(comparison_query),
) -> ComparisonResult:
    return quick_reads.compare_history(scope, query)


@router.get("/admin/projects/{project_id}/design-history/{record_id}", response_model=HistoryDetail)
def composed_history_detail(
    request: Request, record_id: OpaqueId, scope: access.AdminArchiveScope = Depends(archive_scope)
) -> dict[str, Any]:
    _history_query(request, set())
    return quick_reads.ComposedHistoryReader(scope).detail(record_id)


@router.get("/admin/quick-history/status", response_model=QuickHistoryStatus)
def quick_history_status(
    request: Request,
    scope: access.AdminArchiveScope = Depends(archive_scope),
    page: tuple[int, int] = Depends(history_page),
) -> dict[str, Any]:
    return quick_reads.history_status(scope, *page, automatic=quick_history_available(request.app))


@router.get("/admin/quick-history/safety", response_model=QuickHistorySafetyView)
def quick_history_safety(
    request: Request,
    response: Response,
    scope: access.AdminArchiveScope = Depends(archive_scope),
) -> dict[str, Any]:
    _history_query(request, set())
    return quick_safety.safety_view(scope, response=response)


@router.get("/admin/quick-history/policy", response_model=QuickHistoryPolicyResponse)
def quick_history_policy(request: Request, scope: access.AdminArchiveScope = Depends(archive_scope)) -> dict[str, Any]:
    _history_query(request, set())
    return quick_reads.policy_view(scope)


@router.put("/admin/quick-history/policy", response_model=QuickHistoryPolicyResponse)
def save_quick_history_policy(
    request: Request,
    data: QuickHistoryPolicyUpdate,
    scope: access.AdminArchiveScope = Depends(archive_scope),
) -> dict[str, Any]:
    _history_query(request, set())
    try:
        saved = update_config({"design_history": {"quick": data.model_dump()}}, validate_before_publish=True)
    except ConfigUpdateError as exc:
        invalid = exc.kind == "config_invalid"
        code = "QUICK_POLICY_CONFIG_INVALID" if invalid else "QUICK_POLICY_SAVE_FAILED"
        detail = "现有配置无效，无法保存快速历史策略" if invalid else "快速历史策略保存失败"
        raise SnapshotError(detail + "；请重新读取策略并核查，不要自动重试", code, 500) from None
    policy = saved.design_history.quick
    return {"age": policy.age.model_dump(), "size": policy.size.model_dump(), "interval_seconds": 300}


@router.get("/admin/projects/{project_id}/quick-history/cleanup-preview", response_model=QuickCleanupPreview)
def quick_cleanup_preview(request: Request, scope: access.AdminArchiveScope = Depends(archive_scope)) -> dict[str, Any]:
    _history_query(request, set())
    return quick_reads.cleanup_preview(scope, automatic=quick_history_available(request.app))


def receipt_page(
    request: Request,
    limit: int = Query(20, ge=1, le=100),
    before: int | None = Query(None, ge=1, lt=2**63),
) -> tuple[int, int | None]:
    _history_query(request, {"limit", "before"})
    return limit, before


@router.get("/admin/projects/{project_id}/quick-history/restores", response_model=RestoreReceiptList)
def quick_restore_receipts(
    scope: access.AdminArchiveScope = Depends(archive_scope),
    page: tuple[int, int | None] = Depends(receipt_page),
) -> dict[str, Any]:
    """Every current admin sees the project's receipts; a running apply makes this a 409 busy."""
    return restore_receipts.list_receipts(scope, *page)


@router.get("/admin/projects/{project_id}/quick-history/restores/{request_id}", response_model=RestoreReceipt)
def quick_restore_receipt(
    request: Request, request_id: OpaqueId, scope: access.AdminArchiveScope = Depends(archive_scope)
) -> dict[str, Any]:
    """Actor-bound outcome lookup: a 404 means not committed and never authorizes an automatic reapply."""
    _history_query(request, set())
    return restore_receipts.find_receipt(scope, request_id)


@router.delete("/admin/projects/{project_id}/quick-history/{snapshot_id}", response_model=QuickHistoryDeleteResponse)
def delete_quick_history(
    request: Request,
    snapshot_id: OpaqueId,
    data: QuickHistoryDelete,
    scope: access.AdminArchiveScope = Depends(archive_scope),
) -> dict[str, Any]:
    _history_query(request, set())
    return quick_deletion.delete_snapshot(scope, snapshot_id)


def control_scope(
    request: Request,
    response: Response,
    token: str = Depends(_oauth2_scheme),
    session: Session = Depends(get_plain_session),
) -> Iterator[access.AdminArchiveScope]:
    """Preflight authentication only; each control service owns its lease, slot and transactions."""
    access.begin_snapshot(session, write=False)
    user = get_current_user(token=token, session=session, response=response)
    require_admin(user)
    scope = access.AdminArchiveScope(session, user.id, user.username, get_config(), token, _path_project_id(request))
    session.rollback()
    try:
        yield scope
    finally:
        if session.in_transaction():
            session.rollback()


@router.put("/admin/quick-history/safety", response_model=QuickHistorySafetyView)
def save_quick_history_safety(
    request: Request,
    response: Response,
    data: QuickHistorySafetyUpdate,
    scope: access.AdminArchiveScope = Depends(control_scope),
) -> dict[str, Any]:
    """The safety service owns one fresh physical writer, reauthorization, comparison and COMMIT."""
    _history_query(request, set())
    return quick_safety.save_safety(scope, data, response=response)


@router.post(
    "/admin/projects/{project_id}/quick-history/{snapshot_id}" + RESTORE_PREVIEW_SUFFIX,
    response_model=RestorePreviewResponse,
)
def quick_restore_preview(
    request: Request,
    response: Response,
    data: RestorePreviewRequest,
    snapshot_id: str = Path(min_length=1, max_length=64),
    scope: access.AdminArchiveScope = Depends(control_scope),
) -> dict[str, Any]:
    """A bounded ``str`` path: non-quick references reach the resolver and get the one 404."""
    _history_query(request, set())
    return restore_preview.preview_restore(scope, snapshot_id, response=response)


@router.post(
    "/admin/projects/{project_id}/quick-history/{snapshot_id}" + RESTORE_APPLY_SUFFIX,
    response_model=RestoreReceipt,
)
def quick_restore_apply(
    request: Request,
    response: Response,
    data: RestoreApplyRequest,
    snapshot_id: str = Path(min_length=1, max_length=64),
    scope: access.AdminArchiveScope = Depends(control_scope),
) -> dict[str, Any]:
    """The engine owns the exclusive lease, the heavy slot and both transactions; a replay never reapplies."""
    _history_query(request, set())
    return restore_apply.apply_restore(
        scope, snapshot_id, review_id=data.review_id, token=data.token, request_id=data.request_id, response=response
    )


@router.post(
    "/admin/projects/{project_id}/quick-history" + PROPOSAL_RETIREMENT_SUFFIX,
    response_model=ProposalRetirementResponse,
)
def quick_proposal_retirement(
    request: Request,
    response: Response,
    data: ProposalRetirementRequest,
    scope: access.AdminArchiveScope = Depends(control_scope),
) -> dict[str, Any]:
    """Rejects at most 5000 long-expired Agent proposals of the restore's retirement set per call."""
    _history_query(request, set())
    return proposal_retirement.retire_expired_proposals(scope, response=response)
