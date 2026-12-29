"""H3 recycled-project quick-history pre-cleanup API: exact batches and one confirmation."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Iterator

import pytest
from sqlalchemy import event, insert, select, update
from sqlalchemy.orm import Session

from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.models.design_baseline import DesignBaseline, DesignBaselineArtifact
from src.models.design_quick import (
    QUICK_ACCOUNTING_COLUMNS,
    DesignQuickReview,
    DesignQuickSafetyState,
    DesignQuickSnapshot,
    DesignQuickStatus,
    DesignRestoreRequest,
)
from src.models.field_definition import FieldDefinition
from src.models.form import Form
from src.models.form_field import FormField
from src.models.project import Project
from src.models.user import User
from src.models.visit import Visit
from src.models.visit_form import VisitForm
from src.routers import recycled_quick_history as recycled_routes
from src.services import design_baseline_storage_service as history_storage
from src.services import logo_storage_service
from src.services import project_purge_service
from src.services import recycled_quick_history_service as recycled_service
from src.services.auth_service import create_access_token
from src.services.design_baseline_state_service import initialize_design_baselines, project_history_removal
from src.services.design_quick_state_service import initialize_design_quick_history
from src.services.design_revision_service import read_design_revision
from test_design_baselines import ArchiveApi
from test_design_quick_cleanup_preview_api import _pin, _sql
from test_design_quick_history_api import _other_project, _quick
from tests.quick_history_helpers import configure_budgets, restore_request_values

pytestmark = pytest.mark.integration
PROJECT = 11
GET_PATH = f"/api/admin/recycled-projects/{PROJECT}/quick-history"
POST_PATH = f"/api/admin/recycled-projects/{PROJECT}/quick-history/cleanup"
CONFIRM = {"confirm_history_loss": True}
REFUSAL = "快速历史清理请求格式不正确，请检查快照编号和确认项"
PROBE = "synthetic-h3-probe-must-remain-private"
CONTROL_LIMIT = 64 * 1024


@pytest.fixture
def recycled_api(raw_client: Any, engine: Any, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> ArchiveApi:
    initialize_design_baselines(engine)
    initialize_design_quick_history(engine)
    configure_budgets(engine)
    config = AppConfig(
        database=DatabaseConfig(path=str(tmp_path / "data.db")),
        storage=StorageConfig(upload_path=str(tmp_path / "uploads")),
    )
    monkeypatch.setattr(recycled_routes, "get_config", lambda: config)
    with Session(engine) as session:
        session.add_all(
            [
                User(id=1, username="synthetic-archive-admin", is_admin=True),
                User(id=2, username="synthetic-archive-owner", is_admin=False),
            ]
        )
        session.flush()
        session.add(Project(id=PROJECT, name="设计留档测试", version="1", owner_id=2))
        session.flush()
        session.add_all(
            [
                Form(id=21, project_id=PROJECT, code="F1", name="冻结表单"),
                Visit(id=31, project_id=PROJECT, name="基线", sequence=1),
                FieldDefinition(id=41, project_id=PROJECT, variable_name="FIELD", label="原始标签", field_type="文本"),
            ]
        )
        session.flush()
        session.add_all(
            [
                FormField(id=51, form_id=21, field_definition_id=41, order_index=1),
                VisitForm(visit_id=31, form_id=21, sequence=1),
            ]
        )
        session.commit()
    admin = {"Authorization": "Bearer " + create_access_token(1, "synthetic-archive-admin", 0)}
    owner = {"Authorization": "Bearer " + create_access_token(2, "synthetic-archive-owner", 0)}
    return ArchiveApi(client=raw_client, engine=engine, config=config, admin=admin, owner=owner)


def _recycle(archive: ArchiveApi, project_id: int = PROJECT, when: datetime = datetime(2026, 12, 1)) -> None:
    with archive.engine.begin() as connection:
        connection.execute(update(Project).where(Project.id == project_id).values(deleted_at=when))


def _get(
    archive: ArchiveApi, *, project_id: int = PROJECT, headers: dict[str, str] | None = None, **kwargs: Any
) -> Any:
    return archive.client.get(
        f"/api/admin/recycled-projects/{project_id}/quick-history",
        headers=archive.admin if headers is None else headers,
        **kwargs,
    )


def _cleanup(
    archive: ArchiveApi,
    body: Any = None,
    *,
    project_id: int = PROJECT,
    headers: dict[str, str] | None = None,
    **kwargs: Any,
) -> Any:
    if body is not None and "json" not in kwargs and "content" not in kwargs:
        kwargs["json"] = body
    return archive.client.post(
        f"/api/admin/recycled-projects/{project_id}/quick-history/cleanup",
        headers=archive.admin if headers is None else headers,
        **kwargs,
    )


def _metadata(archive: ArchiveApi, target: str) -> dict[str, Any] | None:
    table = DesignQuickSnapshot.__table__
    with archive.engine.connect() as connection:
        row = (
            connection.execute(
                select(table.c.id, table.c.capture_seq, table.c.origin, table.c.stored_bytes).where(
                    table.c.id == target
                )
            )
            .mappings()
            .one_or_none()
        )
    return dict(row) if row is not None else None


def _add_receipt(archive: ArchiveApi, request_id: str, *, project_id: int = PROJECT, target: str = "a" * 32) -> None:
    values = restore_request_values(
        archive.engine,
        source_project_id=project_id,
        request_id=request_id,
        actor_user_id=8,
        target_id=target,
        protection_id=target,
    )
    with archive.engine.begin() as connection:
        connection.execute(insert(DesignRestoreRequest.__table__).values(**values))


def _add_formal(archive: ArchiveApi, baseline_id: str = "a" * 32) -> None:
    with archive.engine.begin() as connection:
        for kind in ("ecrf", "acrf"):
            connection.execute(
                insert(DesignBaselineArtifact.__table__).values(
                    baseline_id=baseline_id, kind=kind, relative_name=f"{kind}.docx", byte_count=1, sha256="e" * 64
                )
            )
        connection.execute(
            insert(DesignBaseline.__table__).values(
                id=baseline_id,
                project_id=PROJECT,
                creator_user_id=1,
                creator_name="synthetic-archive-admin",
                label="formal-keep",
                remark="",
                source_revision='"test"',
                snapshot_schema=1,
                snapshot_json="{}",
                content_hash="c" * 64,
                layout_json="{}",
                layout_hash="d" * 64,
                storage_key="e" * 32,
                app_version="test",
                render_version="frozen-word-v1",
            )
        )


def _accounting(archive: ArchiveApi) -> tuple[tuple[int, ...], ...]:
    with archive.engine.connect() as connection:
        return tuple(
            tuple(
                connection.execute(select(*(table.c[name] for name in QUICK_ACCOUNTING_COLUMNS)).where(condition)).one()
            )
            for table, condition in (
                (DesignQuickSafetyState.__table__, DesignQuickSafetyState.id == 1),
                (DesignQuickStatus.__table__, DesignQuickStatus.project_id == PROJECT),
            )
        )


def _rows(archive: ArchiveApi) -> dict[str, list[Any]]:
    names = (
        "project",
        "design_quick_snapshot",
        "design_quick_review",
        "design_restore_request",
        "design_quick_status",
        "design_quick_safety_state",
        "design_baseline",
    )
    from src.models import Base

    with archive.engine.connect() as connection:
        return {
            name: connection.execute(
                select(Base.metadata.tables[name]).order_by(*Base.metadata.tables[name].primary_key.columns)
            ).all()
            for name in names
        }


def _revision(archive: ArchiveApi) -> str:
    with Session(archive.engine) as session:
        return read_design_revision(session, PROJECT)


# ── authorization ──────────────────────────────────────────


@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize("identity,expected", [("anonymous", 401), ("agent", 401), ("owner", 403)])
def test_should_authorize_before_any_disclosure(
    recycled_api: ArchiveApi, method: str, identity: str, expected: int
) -> None:
    target = _quick(recycled_api)
    _recycle(recycled_api)
    headers = {"anonymous": {}, "agent": {"Authorization": "Bearer crfag_synthetic"}, "owner": recycled_api.owner}
    body = {"snapshot_ids": [target], **CONFIRM} if method == "POST" else None
    response = (
        _get(recycled_api, headers=headers[identity])
        if method == "GET"
        else _cleanup(recycled_api, body, headers=headers[identity])
    )
    assert response.status_code == expected
    assert response.headers["Cache-Control"] == "no-store"
    if identity == "anonymous":
        assert response.headers["WWW-Authenticate"] == "Bearer"
    assert _metadata(recycled_api, target) is not None


@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize("state", ["active", "missing"])
def test_should_refuse_active_or_missing_projects_with_404(recycled_api: ArchiveApi, method: str, state: str) -> None:
    target = _quick(recycled_api)
    project_id = PROJECT if state == "active" else 999
    body = {"snapshot_ids": [target], **CONFIRM} if method == "POST" else None
    response = (
        _get(recycled_api, project_id=project_id)
        if method == "GET"
        else _cleanup(recycled_api, body, project_id=project_id)
    )
    assert response.status_code == 404
    assert response.headers["Cache-Control"] == "no-store"
    assert _metadata(recycled_api, target) is not None


@pytest.mark.parametrize("identity,expected", [("anonymous", 401), ("owner", 403)])
def test_should_authenticate_before_disclosing_removal_lease_state(
    recycled_api: ArchiveApi, identity: str, expected: int
) -> None:
    target = _quick(recycled_api)
    _recycle(recycled_api)
    headers = {} if identity == "anonymous" else recycled_api.owner
    with project_history_removal(PROJECT):
        get_response = _get(recycled_api, headers=headers)
        post_response = _cleanup(recycled_api, {"snapshot_ids": [target], **CONFIRM}, headers=headers)
        busy = _get(recycled_api)
    assert get_response.status_code == expected and post_response.status_code == expected
    assert busy.status_code == 409 and busy.json()["code"] == "BASELINE_BUSY"
    assert all(response.headers["Cache-Control"] == "no-store" for response in (get_response, post_response, busy))


def test_should_allow_admin_on_another_owners_recycled_project(recycled_api: ArchiveApi) -> None:
    target = _quick(recycled_api)
    _recycle(recycled_api)
    assert _get(recycled_api).status_code == 200
    response = _cleanup(recycled_api, {"snapshot_ids": [target], **CONFIRM})
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"


# ── GET view and batch ─────────────────────────────────────


def test_should_return_metadata_counts_limits_and_oldest_unpinned_batch(recycled_api: ArchiveApi) -> None:
    first = _quick(recycled_api, created_at=datetime(2026, 11, 1))
    second = _quick(recycled_api, created_at=datetime(2026, 11, 2))
    third = _quick(recycled_api, created_at=datetime(2026, 11, 3))
    fourth = _quick(recycled_api, origin="restore_protection", created_at=datetime(2026, 11, 4))
    _pin(recycled_api, second, 123)
    _pin(recycled_api, third, 124, expired=True)
    _pin(recycled_api, first, 125, consumed=True)
    _add_receipt(recycled_api, "1" * 32, target=first)
    _recycle(recycled_api)

    with (
        _sql(recycled_api) as statements,
        pytest.MonkeyPatch.context() as patch,
    ):
        patch.setattr(history_storage, "history_root", lambda *_args: (_ for _ in ()).throw(AssertionError("no files")))
        response = _get(recycled_api)

    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    body = response.json()
    rows = [_metadata(recycled_api, key) for key in (first, second, third, fourth)]
    assert body["project_id"] == PROJECT
    assert body["project_name"] == "设计留档测试"
    assert body["snapshots"] == 4
    assert body["reviews"] == 3
    assert body["receipts"] == 1
    assert body["stored_bytes"] == sum(row["stored_bytes"] for row in rows)
    assert body["limit_bytes"] == project_purge_service.PURGE_MAX_HISTORY_BYTES
    assert body["limit_rows"] == project_purge_service.PURGE_MAX_HISTORY_ROWS
    assert body["purge_block_reason"] is None
    assert body["pinned_count"] == 1
    assert body["scheduled_count"] == 3
    assert body["protection_count"] == 1
    assert body["last_capture_seq"] == 4
    batch = body["batch"]
    assert batch["snapshot_ids"] == [first, third, fourth]
    assert batch["count"] == 3
    assert batch["stored_bytes"] == sum(row["stored_bytes"] for row in (rows[0], rows[2], rows[3]))
    assert batch["scheduled_count"] == 2
    assert batch["protection_count"] == 1
    assert batch["first_capture_seq"] == 1
    assert batch["last_capture_seq"] == 4
    assert statements[0] == "begin" and "begin immediate" not in statements
    assert not any(sql.lstrip().startswith(("insert", "update", "delete")) for sql in statements)
    assert all(".payload" not in sql for sql in statements)


def test_should_return_empty_batch_for_a_recycled_project_without_history(recycled_api: ArchiveApi) -> None:
    _recycle(recycled_api)
    response = _get(recycled_api)
    assert response.status_code == 200
    body = response.json()
    assert (body["snapshots"], body["reviews"], body["receipts"], body["stored_bytes"]) == (0, 0, 0, 0)
    assert (body["scheduled_count"], body["protection_count"], body["last_capture_seq"]) == (0, 0, None)
    assert body["pinned_count"] == 0 and body["purge_block_reason"] is None
    assert body["batch"] == {
        "snapshot_ids": [],
        "count": 0,
        "stored_bytes": 0,
        "scheduled_count": 0,
        "protection_count": 0,
        "first_capture_seq": None,
        "last_capture_seq": None,
    }


def test_should_bound_batch_by_existing_row_and_byte_limits(
    recycled_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services import design_quick_storage_service as quick_storage

    first = _quick(recycled_api)
    second = _quick(recycled_api)
    _quick(recycled_api)
    _recycle(recycled_api)

    monkeypatch.setattr(quick_storage, "MAX_DELETE_ROWS", 2)
    body = _get(recycled_api).json()
    assert body["batch"]["snapshot_ids"] == [first, second]
    assert body["batch"]["count"] == 2 and body["batch"]["last_capture_seq"] == 2
    assert body["scheduled_count"] == 3 and body["protection_count"] == 0
    assert body["last_capture_seq"] == 3
    assert body["batch"]["scheduled_count"] == 2
    assert body["last_capture_seq"] > body["batch"]["last_capture_seq"]

    monkeypatch.setattr(quick_storage, "MAX_DELETE_ROWS", 500)
    first_bytes = _metadata(recycled_api, first)["stored_bytes"]
    monkeypatch.setattr(quick_storage, "MAX_DELETE_BYTES", first_bytes)
    body = _get(recycled_api).json()
    assert body["batch"]["snapshot_ids"] == [first]
    assert body["batch"]["count"] == 1 and body["batch"]["stored_bytes"] == first_bytes


def test_should_keep_project_last_capture_seq_after_a_batch_is_deleted(recycled_api: ArchiveApi) -> None:
    first = _quick(recycled_api)
    second = _quick(recycled_api)
    third = _quick(recycled_api)
    fourth = _quick(recycled_api)
    _recycle(recycled_api)
    assert _get(recycled_api).json()["last_capture_seq"] == 4

    response = _cleanup(recycled_api, {"snapshot_ids": [first, second], **CONFIRM})
    assert response.status_code == 200 and response.json()["deleted_count"] == 2

    body = _get(recycled_api).json()
    assert body["last_capture_seq"] == 4
    assert body["snapshots"] == 2 and body["scheduled_count"] == 2 and body["protection_count"] == 0
    assert body["batch"]["snapshot_ids"] == [third, fourth]
    assert body["batch"]["first_capture_seq"] == 3 and body["batch"]["last_capture_seq"] == 4


@pytest.mark.parametrize("reason", ["history_rows", "history_bytes"])
def test_should_report_purge_block_reason_in_view(
    recycled_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    target = _quick(recycled_api)
    _add_receipt(recycled_api, "1" * 32, target=target)
    _recycle(recycled_api)
    with Session(recycled_api.engine) as session:
        work = project_purge_service.measure_purge_work(session, [PROJECT])[PROJECT]
    if reason == "history_rows":
        monkeypatch.setattr(project_purge_service, "PURGE_MAX_HISTORY_ROWS", 1)
    else:
        monkeypatch.setattr(project_purge_service, "PURGE_MAX_HISTORY_BYTES", work.stored_bytes - 1)
    body = _get(recycled_api).json()
    assert body["purge_block_reason"] == reason
    assert (body["snapshots"], body["reviews"], body["receipts"]) == (1, 0, 1)


def test_should_show_receipts_keep_the_view_blocked_after_all_snapshots_are_deleted(
    recycled_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _quick(recycled_api)
    row = _metadata(recycled_api, target)
    assert row is not None
    for index in range(3):
        _add_receipt(recycled_api, f"{index + 1:032x}", target=target)
    _recycle(recycled_api)
    monkeypatch.setattr(project_purge_service, "PURGE_MAX_HISTORY_ROWS", 2)
    assert _get(recycled_api).json()["purge_block_reason"] == "history_rows"
    response = _cleanup(recycled_api, {"snapshot_ids": [target], **CONFIRM})
    assert response.status_code == 200
    assert response.json() == {
        "deleted_count": 1,
        "deleted_bytes": row["stored_bytes"],
        "purge_block_reason": "history_rows",
    }
    view = _get(recycled_api).json()
    assert view["snapshots"] == 0 and view["receipts"] == 3
    assert view["purge_block_reason"] == "history_rows"


# ── POST cleanup ───────────────────────────────────────────


def test_should_delete_exact_snapshots_and_keep_receipts_highwater_files_and_formal_rows(
    recycled_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _quick(recycled_api)
    second = _quick(recycled_api)
    protection = _quick(recycled_api, origin="restore_protection")
    _pin(recycled_api, first, 123, expired=True)
    _add_receipt(recycled_api, "1" * 32, target=first)
    _add_formal(recycled_api)
    _recycle(recycled_api)
    first_row = _metadata(recycled_api, first)
    assert first_row is not None
    revision_before = _revision(recycled_api)
    accounting_before = _accounting(recycled_api)
    rows_before = _rows(recycled_api)

    with (
        _sql(recycled_api) as statements,
        pytest.MonkeyPatch.context() as patch,
    ):
        patch.setattr(history_storage, "history_root", lambda *_args: (_ for _ in ()).throw(AssertionError("no files")))
        patch.setattr(
            logo_storage_service, "delete_file", lambda *_args: (_ for _ in ()).throw(AssertionError("no files"))
        )
        response = _cleanup(recycled_api, {"snapshot_ids": [first], **CONFIRM})

    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "deleted_count": 1,
        "deleted_bytes": first_row["stored_bytes"],
        "purge_block_reason": None,
    }
    assert _metadata(recycled_api, first) is None
    assert _metadata(recycled_api, second) is not None and _metadata(recycled_api, protection) is not None
    assert "begin immediate" in statements
    assert statements[0] == "begin"
    assert sum(sql.lstrip().startswith("delete from design_quick_snapshot") for sql in statements) == 1
    assert all(".payload" not in sql for sql in statements if sql.lstrip().startswith("select"))
    with Session(recycled_api.engine) as session:
        assert session.get(DesignQuickReview, f"{123:032x}") is None
        assert session.get(Project, PROJECT).deleted_at is not None
        assert session.get(DesignBaseline, "a" * 32) is not None
        status = session.get(DesignQuickStatus, f"project:{PROJECT}")
        assert status.last_capture_seq == 3
    rows_after = _rows(recycled_api)
    assert rows_after["design_restore_request"] == rows_before["design_restore_request"]
    assert rows_after["design_baseline"] == rows_before["design_baseline"]
    assert rows_after["project"] == rows_before["project"]
    delta = (first_row["stored_bytes"], 0, 1, 0)
    accounting_after = _accounting(recycled_api)
    assert accounting_after == tuple(
        tuple(value - change for value, change in zip(row, delta)) for row in accounting_before
    )
    assert _revision(recycled_api) == revision_before

    protection_row = _metadata(recycled_api, protection)
    assert protection_row is not None
    second_response = _cleanup(recycled_api, {"snapshot_ids": [protection], **CONFIRM})
    assert second_response.status_code == 200
    assert second_response.json()["deleted_count"] == 1
    assert _metadata(recycled_api, protection) is None
    accounting_after_protection = _accounting(recycled_api)
    protection_delta = (0, protection_row["stored_bytes"], 0, 1)
    assert accounting_after_protection == tuple(
        tuple(value - change for value, change in zip(row, protection_delta)) for row in accounting_after
    )


def test_should_refuse_foreign_or_changed_ids_without_deleting_any(
    recycled_api: ArchiveApi,
) -> None:
    local = _quick(recycled_api)
    _other_project(recycled_api)
    foreign = _quick(recycled_api, project_id=12)
    _recycle(recycled_api)
    _recycle(recycled_api, project_id=12)
    before = _rows(recycled_api)

    for ids in ([local, foreign], [local, "f" * 32], [foreign], ["f" * 32]):
        response = _cleanup(recycled_api, {"snapshot_ids": ids, **CONFIRM})
        assert response.status_code == 409
        assert response.json() == {"detail": "快速历史已变化，请重新读取后再清理", "code": "RECYCLED_HISTORY_CHANGED"}
        assert response.headers["Cache-Control"] == "no-store"
        assert _rows(recycled_api) == before
    assert _metadata(recycled_api, local) is not None and _metadata(recycled_api, foreign) is not None


def test_should_refuse_an_active_pin_with_409_and_leave_rows_unchanged(recycled_api: ArchiveApi) -> None:
    target = _quick(recycled_api)
    _pin(recycled_api, target, 123)
    _recycle(recycled_api)
    before = _rows(recycled_api)
    with _sql(recycled_api) as statements:
        response = _cleanup(recycled_api, {"snapshot_ids": [target], **CONFIRM})
    assert response.status_code == 409
    assert response.json()["code"] == "BASELINE_BUSY"
    assert response.headers["Cache-Control"] == "no-store"
    assert f"{123:032x}" not in response.text
    assert not any(sql.lstrip().startswith(("insert", "update", "delete")) for sql in statements)
    assert _rows(recycled_api) == before


def test_should_translate_the_real_pin_trigger_when_precheck_is_bypassed(
    recycled_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _quick(recycled_api)
    _pin(recycled_api, target, 123)
    _recycle(recycled_api)
    before = _rows(recycled_api)
    monkeypatch.setattr(recycled_service, "active_pin_ids", lambda *_args: frozenset())
    response = _cleanup(recycled_api, {"snapshot_ids": [target], **CONFIRM})
    assert response.status_code == 409 and response.json()["code"] == "BASELINE_BUSY"
    assert response.headers["Cache-Control"] == "no-store"
    assert _rows(recycled_api) == before


@pytest.mark.parametrize(
    "body",
    [
        {"snapshot_ids": [], **CONFIRM},
        {"snapshot_ids": ["f" * 32] * 2, **CONFIRM},
        {"snapshot_ids": ["f" * 32] * 501, **CONFIRM},
        {"snapshot_ids": ["f" * 32], "confirm_history_loss": "true"},
        {"snapshot_ids": ["f" * 32], "confirm_history_loss": 1},
        {"snapshot_ids": ["f" * 32], "confirm_history_loss": False},
        {"snapshot_ids": ["f" * 32]},
        {"snapshot_ids": ["f" * 32], **CONFIRM, "extra": PROBE},
        {"snapshot_ids": ["A" * 32], **CONFIRM},
        {"snapshot_ids": ["f" * 31], **CONFIRM},
        {"snapshot_ids": "f" * 32, **CONFIRM},
        [],
        None,
    ],
    ids=[
        "zero",
        "duplicate",
        "over-500",
        "string-true",
        "one",
        "false",
        "missing-confirm",
        "extra",
        "upper",
        "short",
        "not-list",
        "array",
        "null",
    ],
)
def test_should_accept_only_the_closed_cleanup_body(recycled_api: ArchiveApi, body: Any) -> None:
    _quick(recycled_api)
    _recycle(recycled_api)
    before = _rows(recycled_api)
    response = _cleanup(recycled_api, body)
    assert response.status_code == 422
    assert response.json() == {"detail": REFUSAL}
    assert response.headers["Cache-Control"] == "no-store"
    assert PROBE not in response.text
    assert _rows(recycled_api) == before


@pytest.mark.parametrize("size,status", [(CONTROL_LIMIT, 200), (CONTROL_LIMIT + 1, 413)])
def test_should_cap_the_cleanup_body_at_64_kib(recycled_api: ArchiveApi, size: int, status: int) -> None:
    target = _quick(recycled_api)
    _recycle(recycled_api)
    content = json.dumps({"snapshot_ids": [target], **CONFIRM}).encode("utf-8")
    headers = {**recycled_api.admin, "Content-Type": "application/json"}
    response = _cleanup(recycled_api, content=content + b" " * (size - len(content)), headers=headers)
    assert response.status_code == status, response.text
    assert response.headers["Cache-Control"] == "no-store"
    if status == 413:
        assert response.json()["code"] == "BASELINE_LIMIT_EXCEEDED"
        assert _metadata(recycled_api, target) is not None
    else:
        assert _metadata(recycled_api, target) is None


@pytest.mark.parametrize("stage", ["delete", "commit"])
def test_should_report_unknown_outcome_and_leave_rows_on_cleanup_failure(
    recycled_api: ArchiveApi,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    stage: str,
) -> None:
    target = _quick(recycled_api)
    _recycle(recycled_api)
    before = _rows(recycled_api)
    accounting_before = _accounting(recycled_api)
    original_commit = Session.commit
    failures: list[str] = []

    def fail_delete(_c: Any, _cur: Any, sql: str, *_args: Any) -> None:
        if sql.lower().lstrip().startswith("delete from design_quick_snapshot"):
            failures.append("delete")
            raise RuntimeError(PROBE)

    def fail_commit(self: Session) -> None:
        failures.append("commit")
        raise RuntimeError(PROBE)

    caplog.clear()
    with monkeypatch.context() as faults:
        if stage == "delete":
            event.listen(recycled_api.engine, "before_cursor_execute", fail_delete)
        else:
            faults.setattr(Session, "commit", fail_commit)
        try:
            response = _cleanup(recycled_api, {"snapshot_ids": [target], **CONFIRM})
        finally:
            if stage == "delete":
                event.remove(recycled_api.engine, "before_cursor_execute", fail_delete)
            else:
                faults.setattr(Session, "commit", original_commit)

    assert failures == [stage]
    assert response.status_code == 500
    assert response.json()["code"] == "RECYCLED_HISTORY_CLEANUP_FAILED"
    assert "重新读取" in response.json()["detail"] and "不要自动重试" in response.json()["detail"]
    assert response.headers["Cache-Control"] == "no-store"
    assert PROBE not in response.text + caplog.text
    assert _rows(recycled_api) == before
    assert _accounting(recycled_api) == accounting_before
    records = [record for record in caplog.records if record.name == "src.services.recycled_quick_history_service"]
    assert len(records) == 1 and records[0].levelno == logging.ERROR


@pytest.mark.parametrize("change,status", [("role", 403), ("auth_version", 401), ("active", 404)])
def test_should_reauthorize_and_recheck_recycled_under_the_write_lock(
    recycled_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch, change: str, status: int
) -> None:
    target = _quick(recycled_api)
    _recycle(recycled_api)
    before = _rows(recycled_api)
    original = recycled_service.project_history_removal

    from contextlib import contextmanager

    @contextmanager
    def interleave(project_id: int) -> Iterator[None]:
        with Session(recycled_api.engine) as writer:
            if change == "active":
                writer.execute(update(Project).where(Project.id == PROJECT).values(deleted_at=None))
            else:
                values = {"is_admin": False} if change == "role" else {"auth_version": 1}
                writer.execute(update(User).where(User.id == 1).values(**values))
            writer.commit()
        with original(project_id):
            yield

    monkeypatch.setattr(recycled_service, "project_history_removal", interleave)
    response = _cleanup(recycled_api, {"snapshot_ids": [target], **CONFIRM})
    assert response.status_code == status
    assert response.headers["Cache-Control"] == "no-store"
    assert _metadata(recycled_api, target) is not None
    if change == "active":
        assert _rows(recycled_api)["design_quick_snapshot"] == before["design_quick_snapshot"]
