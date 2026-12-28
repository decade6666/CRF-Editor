"""Profile admission owns one Session; bitmap changes are compensating, not disk-atomic.

Authorize/read identity under BEGIN before preparation, discard that snapshot,
prepare outside the lock, then reauthorize under BEGIN IMMEDIATE. Stage immutable
validated output+tag before the single commit. Only confirmed success removes the
current old Logo; failed/uncertain work compensates only a known-unbound new file.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

from fastapi import HTTPException, Response
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.dependencies import _REFRESHED_TOKEN_HEADER, get_current_user, verify_project_owner
from src.models.organization_preset import OrganizationPreset
from src.models.project import Project
from src.schemas.project import ProjectProfileMetadata, ProjectResponse
from src.services import logo_storage_service as storage
from src.services.design_revision_service import assert_design_identity, read_design_revision

logger = logging.getLogger("src.project_profile")


@dataclass(frozen=True)
class ProfileWriteResult:
    body: bytes = field(repr=False)
    revision: str
    refreshed_token: str = field(repr=False)


def _parse_profile_metadata(raw: str) -> ProjectProfileMetadata:
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        raise HTTPException(400, "metadata 必须是合法 JSON") from exc
    try:
        return ProjectProfileMetadata.model_validate(data)
    except ValidationError as exc:
        messages = []
        for error in exc.errors():
            location = ".".join(str(part) for part in error["loc"]) or "metadata"
            messages.append(f"{location}: {error['msg']}")
        raise HTTPException(422, "; ".join(messages)) from exc


def _begin(session: Session, *, write: bool) -> None:
    connection = session.connection()
    if connection.connection.driver_connection.in_transaction:
        raise RuntimeError("项目信息事务必须在鉴权和数据读取前启动")
    connection.exec_driver_sql("BEGIN IMMEDIATE" if write else "BEGIN")


def _authorize(session: Session, project_id: int, token: str, expected: str | None) -> Project:
    user = get_current_user(token=token, session=session)
    project = verify_project_owner(project_id, user, session)
    # Retain the existing recycled-owner policy; identity is NOT a lifecycle bypass.
    assert_design_identity(session, project_id, expected)
    return project


def _preflight(
    session: Session,
    project_id: int,
    token: str,
    expected: str | None,
    metadata: str,
    preset_id: int | None,
    action: str,
    upload_file: Any,
) -> tuple[ProjectProfileMetadata, str | None]:
    try:
        _begin(session, write=False)
        _authorize(session, project_id, token, expected)
        parsed = _parse_profile_metadata(metadata)
        if action not in {"keep", "preset", "upload", "clear"}:
            raise HTTPException(422, "logo_action 必须是 keep/preset/upload/clear")
        if action == "upload" and upload_file is None:
            raise HTTPException(422, "logo_action=upload 需要 file")
        if action == "preset" and preset_id is None:
            raise HTTPException(422, "logo_action=preset 需要 preset_id")
        if action != "preset":
            return parsed, None
        preset = session.get(OrganizationPreset, preset_id)
        if preset is None:
            raise HTTPException(404, "机构预设不存在")
        return parsed, preset.logo_path
    finally:
        # No ORM project/current-Logo from this snapshot reaches writer admission.
        session.rollback()


def _prepare_logo(action: str, preset_logo: str | None, upload_file: Any) -> tuple[str | None, bool]:
    if action == "upload":
        content = storage.read_bounded_upload(upload_file)
        extension = storage.validate_bitmap(upload_file.filename or "logo", content)
        return storage.prepare_new_file(storage.PROJECT_NAMESPACE, content, extension), False
    if action == "preset" and preset_logo:
        return storage.copy_file_for_project(storage.ORGANIZATION_NAMESPACE, preset_logo), False
    return None, action in {"clear", "preset"}


def _compensate(session: Session, new_logo: str, *, commit_attempted: bool) -> bool:
    if commit_attempted:
        # A raised commit may have committed. Never guess that a prepared file is
        # unbound: retain it on an uncertain read or an actually persisted binding.
        try:
            _begin(session, write=False)
            bound = session.scalar(select(Project.id).where(Project.company_logo_path == new_logo).limit(1))
        except Exception:
            logger.exception("保存结果未确认，保留本次准备的 Logo 文件待核对")
            return False
        finally:
            session.rollback()
        if bound is not None:
            logger.warning("提交结果未确认，新增 Logo 已有关联；保留文件并请核对项目")
            return False
    if not storage.delete_file(storage.PROJECT_NAMESPACE, new_logo):
        logger.warning("新增 Logo 清理失败，未关联文件已保留待核对")
        return False
    return True


def update_project_profile(
    project_id: int,
    token: str,
    expected: str | None,
    metadata: str,
    logo_action: str,
    preset_id: int | None,
    upload_file: Any,
    session: Session,
) -> ProfileWriteResult:
    parsed, preset_logo = _preflight(
        session, project_id, token, expected, metadata, preset_id, logo_action, upload_file
    )
    new_logo, clear_logo = _prepare_logo(logo_action, preset_logo, upload_file)
    commit_attempted = False
    try:
        _begin(session, write=True)
        project = _authorize(session, project_id, token, expected)
        old_logo = project.company_logo_path
        for key, value in parsed.model_dump(exclude_unset=True).items():
            setattr(project, key, value)
        if new_logo or clear_logo:
            project.company_logo_path = new_logo
        session.flush()
        refreshed_channel = Response()
        get_current_user(token=token, session=session, response=refreshed_channel)
        result = ProfileWriteResult(
            body=ProjectResponse.model_validate(project).model_dump_json().encode("utf-8"),
            revision=read_design_revision(session, project_id),
            refreshed_token=refreshed_channel.headers[_REFRESHED_TOKEN_HEADER],
        )
        commit_attempted = True
        session.commit()
    except Exception as exc:
        session.rollback()
        if new_logo:
            compensated = _compensate(session, new_logo, commit_attempted=commit_attempted)
            # Cleanup residue cannot make a definite pre-commit refusal uncertain.
            if commit_attempted and not compensated:
                raise HTTPException(
                    500, "保存结果或新增 Logo 清理未确认，已保留文件待核对；请先查看项目状态，勿重复提交"
                ) from exc
        raise
    if (new_logo or clear_logo) and old_logo:
        storage.delete_file(storage.PROJECT_NAMESPACE, old_logo)
    return result
