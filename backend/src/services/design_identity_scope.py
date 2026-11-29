"""Actual management targets resolved before identity disclosure, in one Session.

These checks retain each route's owner-visible membership errors. Batch deletes
still ignore foreign/missing IDs; scoped membership reads must never turn those
IDs into an existence/reference oracle. Business validation remains in routers.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, Request
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.dependencies import verify_form_owner, verify_project_owner
from src.models.codelist import CodeList, CodeListOption
from src.models.field_definition import FieldDefinition
from src.models.project import Project
from src.models.unit import Unit
from src.models.user import User
from src.models.visit import Visit
from src.models.visit_form import VisitForm
from src.schemas import BatchDeleteRequest

_MEMBER_IDS = TypeAdapter(list[int])


def _normalized_member_ids(values: Any) -> list[int] | None:
    if not isinstance(values, list):
        return None
    try:
        return _MEMBER_IDS.validate_python(values)
    except ValidationError:
        # Invalid inputs still reach the endpoint schema's normal 422 boundary.
        return None


def _visit_project(request: Request, user: User, session: Session, project: Project | None) -> Project:
    visit = session.get(Visit, int(request.path_params["visit_id"]))
    if visit is None:
        raise HTTPException(404, "访视不存在")
    if project is not None and visit.project_id != project.id:
        raise HTTPException(403, "无权修改该项目的访视")
    project = project or verify_project_owner(visit.project_id, user, session)
    if "form_id" in request.path_params:
        form_id = int(request.path_params["form_id"])
        form = verify_form_owner(form_id, user, session)
        if form.project_id != project.id:
            raise HTTPException(403, "无权跨项目关联访视与表单")
        if (
            request.method == "PUT"
            and session.scalar(select(VisitForm.id).where(VisitForm.visit_id == visit.id, VisitForm.form_id == form.id))
            is None
        ):
            raise HTTPException(404, "关联不存在")
    elif request.url.path.endswith(("/copy", "/forms/reorder")):
        # Copy/reorder carries existing relations too, not just the visit parent.
        for form_id in session.scalars(select(VisitForm.form_id).where(VisitForm.visit_id == visit.id)):
            if verify_form_owner(form_id, user, session).project_id != project.id:
                raise HTTPException(403, "无权跨项目关联访视与表单")
    return project


def resolve_identity_project(request: Request, user: User, session: Session) -> Project:
    """Called after BEGIN IMMEDIATE/current auth, before any design-state check."""
    params = request.path_params
    project = verify_project_owner(int(params["project_id"]), user, session) if "project_id" in params else None
    if "visit_id" in params:
        return _visit_project(request, user, session, project)
    if "unit_id" in params:
        unit = session.get(Unit, int(params["unit_id"]))
        if unit is None:
            raise HTTPException(404, "单位不存在")
        return verify_project_owner(unit.project_id, user, session)
    if "cl_id" in params:
        codelist = session.get(CodeList, int(params["cl_id"]))
        if codelist is None:
            raise HTTPException(404, "编码字典不存在")
        if codelist.project_id != project.id:
            raise HTTPException(403, "无权操作该字典")
        if "opt_id" in params:
            option = session.get(CodeListOption, int(params["opt_id"]))
            if option is None:
                raise HTTPException(404, "选项不存在")
            if option.codelist_id != codelist.id:
                raise HTTPException(404, "选项不属于该字典")
    if project is None:
        form = verify_form_owner(int(params["form_id"]), user, session)
        project = verify_project_owner(form.project_id, user, session)
    return project


def _validate_reorder_members(ids: list[int], actual: set[int], *, visit_forms: bool = False) -> None:
    if visit_forms and not ids:
        raise HTTPException(400, "ID 列表不能为空")
    requested = set(ids)
    if len(requested) != len(ids):
        raise HTTPException(400, "ID 列表包含重复项")
    if not visit_forms and not requested.issubset(actual):
        raise HTTPException(400, "ID 列表包含不属于当前作用域的记录")
    if requested != actual:
        detail = "ID 列表不完整，必须包含访视内所有表单" if visit_forms else "ID 列表不完整，必须包含作用域内所有记录"
        raise HTTPException(400, detail)


def _check_batch_references(session: Session, model: type[Any], own_ids: set[int]) -> None:
    # Foreign/missing IDs stay filtered; they must never enter the reference query.
    references = {
        CodeList: (FieldDefinition.codelist_id, "字典"),
        Unit: (FieldDefinition.unit_id, "单位"),
    }
    if not own_ids or model not in references:
        return
    column, label = references[model]
    if session.scalar(select(FieldDefinition.id).where(column.in_(own_ids)).limit(1)) is not None:
        raise HTTPException(409, f"部分{label}被字段引用，无法删除")


def read_identity_members(request: Request, project: Project, payload: Any, session: Session) -> None:
    """Resolve actual scoped batch/option members, preserving filtering semantics.

    This is not a second input schema. Invalid body shapes remain the framework's
    responsibility; well-shaped ids are resolved before the identity assertion.
    """
    params, path = request.path_params, request.url.path
    if path.endswith("/snapshot") and isinstance(payload, dict):
        options = payload.get("options")
        if not isinstance(options, list) or not all(isinstance(item, dict) for item in options):
            return
        ids = _normalized_member_ids([item["id"] for item in options if item.get("id") is not None])
        if ids is None:
            return
        actual = set(
            session.scalars(select(CodeListOption.id).where(CodeListOption.codelist_id == int(params["cl_id"])))
        )
        if len(set(ids)) != len(ids):
            raise HTTPException(400, "选项 ID 包含重复项")
        if not set(ids) <= actual:
            raise HTTPException(400, "存在不属于该字典的选项")
        return
    if not path.endswith(("/batch-delete", "/reorder")):
        return
    if path.endswith("/batch-delete"):
        try:
            ids = BatchDeleteRequest.model_validate(payload).ids
        except ValidationError:
            return
    else:
        ids = _normalized_member_ids(payload)
        if ids is None:
            return
    if "cl_id" in params:
        model, scope = CodeListOption, CodeListOption.codelist_id == int(params["cl_id"])
    elif "visit_id" in params:
        # The relation route carries form ids, not visit_form row ids.
        relations = session.scalars(select(VisitForm).where(VisitForm.visit_id == int(params["visit_id"])))
        _validate_reorder_members(ids, {relation.form_id for relation in relations}, visit_forms=True)
        return
    elif "/codelists/" in path:
        model, scope = CodeList, CodeList.project_id == project.id
    elif "/units/" in path:
        model, scope = Unit, Unit.project_id == project.id
    else:
        model, scope = Visit, Visit.project_id == project.id
    statement = select(model.id).where(scope)
    if path.endswith("/batch-delete"):
        own_ids = set(session.scalars(statement.where(model.id.in_(ids))))
        _check_batch_references(session, model, own_ids)
    else:
        _validate_reorder_members(ids, set(session.scalars(statement)))
