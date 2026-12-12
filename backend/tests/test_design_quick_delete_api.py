"""Explicit quick-history loss needs current-admin admission and preserves replay identity."""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterator
from unittest.mock import patch

import httpx
import pytest
from sqlalchemy import event, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.models.design_baseline import DesignBaseline
from src.models.design_quick import (
    QUICK_ACCOUNTING_COLUMNS,
    DesignQuickReview,
    DesignQuickSafetyState,
    DesignQuickSnapshot,
    DesignQuickStatus,
    DesignRestoreRequest,
)
from src.models.project import Project
from src.models.user import User
from src.routers import design_baselines as routes
from src.services.agent_state_service import compute_project_fingerprint
from src.services.design_baseline_state_service import project_history_access, project_history_removal
from src.services.design_quick_state_service import initialize_design_quick_history
from src.services.design_revision_service import read_design_revision
from test_design_baselines import ArchiveApi, _create, api, wal_api
from test_design_quick_cleanup_preview_api import _pin, _sql
from test_design_quick_history_api import HISTORY, _get, _other_project, _quick, history_api
from tests.quick_history_helpers import restore_request_values

pytestmark = pytest.mark.integration
CONFIRM = {"confirm_history_loss": True}
PROBE = "synthetic-db-context-must-remain-private"


def _delete(
    api: ArchiveApi, target: str, *, project_id: int = 11, headers: dict[str, str] | None = None, **kwargs: Any
) -> httpx.Response:
    if "json" not in kwargs and "content" not in kwargs:
        kwargs["json"] = CONFIRM
    return api.client.request(
        "DELETE",
        f"/api/admin/projects/{project_id}/quick-history/{target}",
        headers=api.admin if headers is None else headers,
        **kwargs,
    )


def _metadata(api: ArchiveApi, target: str) -> dict[str, Any] | None:
    table = DesignQuickSnapshot.__table__
    with api.engine.connect() as connection:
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


def _bookkeeping(api: ArchiveApi) -> tuple[Any, ...]:
    with Session(api.engine) as session:
        return (
            read_design_revision(session, 11),
            compute_project_fingerprint(session, 11),
            session.execute(
                select(
                    *(column for column in DesignQuickStatus.__table__.c if column.name not in QUICK_ACCOUNTING_COLUMNS)
                )
            ).all(),
        )


def _accounting(api: ArchiveApi) -> tuple[tuple[int, ...], ...]:
    with api.engine.connect() as connection:
        return tuple(
            tuple(
                connection.execute(select(*(table.c[name] for name in QUICK_ACCOUNTING_COLUMNS)).where(condition)).one()
            )
            for table, condition in (
                (DesignQuickSafetyState.__table__, DesignQuickSafetyState.id == 1),
                (DesignQuickStatus.__table__, DesignQuickStatus.project_id == 11),
            )
        )


def _assert_accounted_delete(api: ArchiveApi, before: tuple[tuple[int, ...], ...], stored_bytes: int) -> None:
    delta = (stored_bytes, 0, 1, 0)
    assert _accounting(api) == tuple(tuple(value - change for value, change in zip(row, delta)) for row in before)


@pytest.fixture
def quick_wal_api(wal_api: ArchiveApi) -> ArchiveApi:
    initialize_design_quick_history(wal_api.engine)
    return wal_api


def test_should_delete_only_the_confirmed_snapshot_and_keep_design_formal_and_highwater(
    history_api: ArchiveApi, caplog: pytest.LogCaptureFixture
) -> None:
    formal = _create(history_api).json()["id"]
    target = _quick(history_api)
    row = _metadata(history_api, target)
    before = _bookkeeping(history_api)
    accounting_before = _accounting(history_api)
    caplog.clear()
    caplog.set_level(logging.INFO, logger="src.services.design_quick_deletion_service")

    with (
        _sql(history_api) as statements,
        patch("src.services.design_baseline_storage_service.history_root", side_effect=AssertionError("no files")),
        patch("src.services.design_quick_reader.decode_stored_quick_design", side_effect=AssertionError("no decode")),
    ):
        response = _delete(history_api, target)

    assert response.status_code == 200
    assert response.json() == {"deleted": True, **row}
    assert response.headers["Cache-Control"] == "no-store"
    assert _metadata(history_api, target) is None
    assert _bookkeeping(history_api) == before
    _assert_accounted_delete(history_api, accounting_before, row["stored_bytes"])
    assert statements[0] == "begin" and "begin immediate" in statements
    mutations = [sql for sql in statements if sql.lstrip().startswith(("delete", "update", "insert", "replace"))]
    assert len(mutations) == 1 and mutations[0].startswith("delete from design_quick_snapshot")
    selected = "\n".join(sql for sql in statements if sql.lstrip().startswith("select"))
    assert all(name not in selected for name in (".payload", "snapshot_json", "layout_json"))
    assert _get(history_api).json()["quick_total"] == 0
    assert _get(history_api, HISTORY + "/" + target).status_code == 404
    assert _get(history_api).json()["items"][0]["id"] == formal
    records = [r for r in caplog.records if r.name == "src.services.design_quick_deletion_service"]
    assert len(records) == 1 and records[0].levelno == logging.INFO
    assert records[0].args == (11, row["capture_seq"], "scheduled", 1)
    assert target not in records[0].getMessage() and "自动快照" not in records[0].getMessage()
    next_id = _quick(history_api)
    assert _metadata(history_api, next_id)["capture_seq"] == row["capture_seq"] + 1


def test_should_retain_committed_receipt_after_explicit_protection_payload_loss(history_api: ArchiveApi) -> None:
    target = _quick(history_api, origin="restore_protection")
    values = restore_request_values(
        history_api.engine,
        source_project_id=11,
        target_id=target,
        protection_id=target,
        target_origin="restore_protection",
        actor_user_id=1,
    )
    table = DesignRestoreRequest.__table__
    with history_api.engine.begin() as connection:
        connection.execute(insert(table).values(**values))
        before = connection.execute(select(table)).all()

    response = _delete(history_api, target)

    assert response.status_code == 200 and response.json()["origin"] == "restore_protection"
    assert _metadata(history_api, target) is None
    with history_api.engine.connect() as connection:
        assert connection.execute(select(table)).all() == before


def test_should_allow_explicit_admin_deletion_of_unowned_active_history(history_api: ArchiveApi) -> None:
    target = _quick(history_api)
    with history_api.engine.begin() as connection:
        connection.execute(update(Project).where(Project.id == 11).values(owner_id=None))
    assert _delete(history_api, target).status_code == 200
    assert _metadata(history_api, target) is None


def test_should_allow_explicit_corrupt_latest_deletion_without_payload_validation(history_api: ArchiveApi) -> None:
    older = _quick(history_api)
    target = _quick(history_api, changes={"content_hash": "0" * 64})
    with (
        patch("src.services.design_quick_codec.decode_quick_design", side_effect=AssertionError("no decode")),
        patch(
            "src.services.design_quick_reader.decode_stored_quick_design",
            side_effect=AssertionError("no reader decode"),
        ),
    ):
        response = _delete(history_api, target)
    assert response.status_code == 200
    assert _metadata(history_api, older) is not None and _metadata(history_api, target) is None


def test_should_refuse_an_active_review_pin_without_exposing_review_identity(history_api: ArchiveApi) -> None:
    target = _quick(history_api)
    _pin(history_api, target, 123)
    before = _bookkeeping(history_api)
    with _sql(history_api) as statements:
        response = _delete(history_api, target)
    assert response.status_code == 409 and response.json()["code"] == "BASELINE_BUSY"
    assert response.headers["Cache-Control"] == "no-store"
    assert f"{123:032x}" not in response.text
    assert not any(sql.lstrip().startswith(("delete", "update", "insert")) for sql in statements)
    assert _metadata(history_api, target) is not None and _bookkeeping(history_api) == before
    with project_history_access(11):
        pass


def test_should_delete_an_unpinned_target_without_removing_another_snapshots_active_review(
    history_api: ArchiveApi,
) -> None:
    target, retained = _quick(history_api), _quick(history_api)
    _pin(history_api, retained, 126)
    with history_api.engine.connect() as connection:
        reviews_before = connection.execute(select(DesignQuickReview.__table__)).all()
    before = _bookkeeping(history_api)
    accounting_before = _accounting(history_api)
    target_bytes = _metadata(history_api, target)["stored_bytes"]

    response = _delete(history_api, target)

    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    assert _metadata(history_api, target) is None and _metadata(history_api, retained) is not None
    assert _bookkeeping(history_api) == before
    _assert_accounted_delete(history_api, accounting_before, target_bytes)
    with history_api.engine.connect() as connection:
        assert connection.execute(select(DesignQuickReview.__table__)).all() == reviews_before


@pytest.mark.parametrize("state", ["expired", "consumed"])
def test_should_cascade_only_nonactive_reviews_with_explicit_payload_deletion(
    history_api: ArchiveApi, state: str
) -> None:
    target = _quick(history_api)
    _pin(history_api, target, 124, expired=state == "expired", consumed=state == "consumed")
    response = _delete(history_api, target)
    assert response.status_code == 200
    with Session(history_api.engine) as session:
        assert session.scalar(select(DesignQuickReview.id)) is None


def test_should_translate_the_real_pin_trigger_when_the_service_precheck_is_bypassed(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _quick(history_api)
    _pin(history_api, target, 125)
    original = Session.scalar
    bypassed: list[str] = []

    def skip_pin(self: Session, statement: Any, *args: Any, **kwargs: Any) -> Any:
        if "design_quick_review" in str(statement):
            bypassed.append(str(statement))
            return None
        return original(self, statement, *args, **kwargs)

    with monkeypatch.context() as faults, _sql(history_api) as statements:
        faults.setattr(Session, "scalar", skip_pin)
        response = _delete(history_api, target)

    assert bypassed and any(sql.lstrip().startswith("delete from design_quick_snapshot") for sql in statements)
    assert response.status_code == 409 and response.json()["code"] == "BASELINE_BUSY"
    assert "数据已存在" not in response.text and response.headers["Cache-Control"] == "no-store"
    assert _metadata(history_api, target) is not None
    with project_history_access(11):
        pass


def test_should_make_missing_foreign_and_formal_only_targets_indistinguishable(history_api: ArchiveApi) -> None:
    _other_project(history_api)
    foreign = _quick(history_api, project_id=12)
    formal = _create(history_api).json()["id"]
    responses = [_delete(history_api, key) for key in ("f" * 32, foreign, formal)]
    assert all(r.status_code == 404 and r.headers["Cache-Control"] == "no-store" for r in responses)
    assert all(
        r.json() == {"detail": "快速快照不存在或不属于本项目", "code": "QUICK_SNAPSHOT_NOT_FOUND"} for r in responses
    )
    assert _metadata(history_api, foreign) is not None
    with Session(history_api.engine) as session:
        assert session.get(DesignBaseline, formal) is not None


def test_should_refuse_same_project_cross_table_identity_collision_without_dml(history_api: ArchiveApi) -> None:
    formal = _create(history_api).json()["id"]
    with patch("src.services.design_quick_storage_service.uuid4") as mint:
        mint.return_value.hex = formal
        target = _quick(history_api)
    with _sql(history_api) as statements:
        response = _delete(history_api, target)
    assert response.status_code == 500 and response.json()["code"] == "BASELINE_INTEGRITY_FAILED"
    assert response.headers["Cache-Control"] == "no-store"
    assert not any(sql.lstrip().startswith(("delete", "update", "insert")) for sql in statements)
    assert _metadata(history_api, target) is not None


def test_should_not_treat_a_formal_id_in_another_project_as_a_collision(history_api: ArchiveApi) -> None:
    formal = _create(history_api).json()["id"]
    _other_project(history_api)
    with patch("src.services.design_quick_storage_service.uuid4") as mint:
        mint.return_value.hex = formal
        target = _quick(history_api, project_id=12)
    assert _delete(history_api, target, project_id=12).status_code == 200
    with Session(history_api.engine) as session:
        assert session.get(DesignBaseline, formal) is not None


@pytest.mark.parametrize(
    "body",
    [
        None,
        {},
        {"confirm_history_loss": False},
        {"confirm_history_loss": 1},
        {"confirm_history_loss": "true"},
        {"confirm_history_loss": None},
        {**CONFIRM, "force": PROBE},
        {"confirm_pair_loss": True},
        [],
        True,
    ],
)
def test_should_require_closed_literal_true_confirmation_without_deleting_or_echoing_input(
    history_api: ArchiveApi, body: Any
) -> None:
    target = _quick(history_api)
    response = _delete(history_api, target, json=body)
    assert response.status_code == 422 and response.headers["Cache-Control"] == "no-store"
    assert response.json() == {"detail": "留档请求格式不正确，请检查编号、标签、备注和确认项"}
    assert PROBE not in response.text and _metadata(history_api, target) is not None


@pytest.mark.parametrize("identity,status", [("anonymous", 401), ("agent", 401), ("owner", 403)])
@pytest.mark.parametrize("body", [CONFIRM, {}])
def test_should_authenticate_and_authorize_before_confirmation_validation(
    history_api: ArchiveApi, identity: str, status: int, body: dict[str, Any]
) -> None:
    target = _quick(history_api)
    headers = {} if identity == "anonymous" else history_api.owner
    if identity == "agent":
        headers = {"Authorization": "Bearer " + "crfag_" + "not-a-browser-token"}
    response = _delete(history_api, target, headers=headers, json=body)
    assert response.status_code == status and response.headers["Cache-Control"] == "no-store"
    if identity == "anonymous":
        assert response.headers["WWW-Authenticate"] == "Bearer"
    assert _metadata(history_api, target) is not None


@pytest.mark.parametrize("change,status", [("role", 403), ("auth_version", 401), ("recycle", 404)])
def test_should_discard_preflight_and_reauthorize_after_exclusive_wal_admission(
    quick_wal_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch, change: str, status: int
) -> None:
    target = _quick(quick_wal_api)
    original = routes.project_history_removal
    admitted: list[bool] = []

    @contextmanager
    def interleave(project_id: int) -> Iterator[None]:
        with Session(quick_wal_api.engine) as writer:
            if change == "recycle":
                writer.execute(update(Project).where(Project.id == 11).values(deleted_at=datetime(2026, 12, 1)))
            else:
                values = {"is_admin": False} if change == "role" else {"auth_version": 1}
                writer.execute(update(User).where(User.id == 1).values(**values))
            writer.commit()
        with original(project_id):
            admitted.append(True)
            yield

    monkeypatch.setattr(routes, "project_history_removal", interleave)
    response = _delete(quick_wal_api, target)
    assert admitted == [True] and response.status_code == status
    assert response.headers["Cache-Control"] == "no-store" and _metadata(quick_wal_api, target) is not None
    with project_history_access(11):
        pass


@pytest.mark.parametrize("recycled", [False, True])
def test_should_refuse_missing_or_recycled_projects(history_api: ArchiveApi, recycled: bool) -> None:
    target = _quick(history_api)
    if recycled:
        with history_api.engine.begin() as connection:
            connection.execute(update(Project).where(Project.id == 11).values(deleted_at=datetime(2026, 12, 1)))
    response = _delete(history_api, target, project_id=11 if recycled else 99)
    assert response.status_code == 404 and response.headers["Cache-Control"] == "no-store"
    assert _metadata(history_api, target) is not None


@pytest.mark.parametrize("lease", [project_history_access, project_history_removal])
def test_should_refuse_busy_projects_but_authenticate_before_disclosing_lease_state(
    history_api: ArchiveApi, lease: Any
) -> None:
    target = _quick(history_api)
    with lease(11):
        busy = _delete(history_api, target)
        anonymous = _delete(history_api, target, headers={})
        owner = _delete(history_api, target, headers=history_api.owner)
    assert busy.status_code == 409 and busy.json()["code"] == "BASELINE_BUSY"
    assert anonymous.status_code == 401 and owner.status_code == 403
    assert all(r.headers["Cache-Control"] == "no-store" for r in (busy, anonymous, owner))
    assert _metadata(history_api, target) is not None


@pytest.mark.parametrize("query,status", [("force=" + PROBE, 422), ("x=1&x=2", 422), ("x=" + "z" * 4095, 413)])
def test_should_close_and_bound_queries_without_deletion(history_api: ArchiveApi, query: str, status: int) -> None:
    target = _quick(history_api)
    response = _delete(history_api, target + "?" + query)
    assert response.status_code == status and response.headers["Cache-Control"] == "no-store"
    assert PROBE not in response.text and _metadata(history_api, target) is not None


@pytest.mark.parametrize("target", ["A" * 32, "f" * 31, "g" * 32])
def test_should_reject_nonopaque_target_ids(history_api: ArchiveApi, target: str) -> None:
    response = _delete(history_api, target)
    assert response.status_code == 422 and response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("stage", ["delete", "integrity", "commit", "after_commit"])
def test_should_rollback_db_failures_and_never_claim_an_uncertain_commit_succeeded(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, stage: str
) -> None:
    target = _quick(history_api)
    original = Session.commit
    failures: list[str] = []

    def fail_delete(_c: Any, _cur: Any, sql: str, *_args: Any) -> None:
        if sql.lower().lstrip().startswith("delete from design_quick_snapshot"):
            failures.append(stage)
            if stage == "integrity":
                raise IntegrityError(PROBE, {}, sqlite3.IntegrityError(PROBE))
            raise RuntimeError(PROBE)

    def fail_commit(self: Session) -> None:
        failures.append(stage)
        if stage == "after_commit":
            original(self)
        raise RuntimeError(PROBE)

    caplog.clear()
    with monkeypatch.context() as faults:
        if stage in {"delete", "integrity"}:
            event.listen(history_api.engine, "before_cursor_execute", fail_delete)
        else:
            faults.setattr(Session, "commit", fail_commit)
        try:
            response = _delete(history_api, target)
        finally:
            if stage in {"delete", "integrity"}:
                event.remove(history_api.engine, "before_cursor_execute", fail_delete)

    assert failures == [stage]
    assert response.status_code == 500 and response.json()["code"] == "QUICK_SNAPSHOT_DELETE_FAILED"
    assert "结果未确认" in response.json()["detail"] and "不要自动重试" in response.json()["detail"]
    assert response.headers["Cache-Control"] == "no-store" and PROBE not in response.text + caplog.text
    records = [record for record in caplog.records if record.name == "src.services.design_quick_deletion_service"]
    assert len(records) == 1 and records[0].levelno == logging.ERROR and records[0].exc_info is None
    assert records[0].args == (11, "IntegrityError" if stage == "integrity" else "RuntimeError")
    assert (_metadata(history_api, target) is None) == (stage == "after_commit")
    with project_history_access(11):
        pass


@pytest.mark.parametrize("size,status", [(256 * 1024, 200), (256 * 1024 + 1, 413)])
def test_should_keep_existing_delete_stream_budget_without_content_length(
    history_api: ArchiveApi, size: int, status: int
) -> None:
    from main import app

    target = _quick(history_api)
    raw = json.dumps(CONFIRM).encode()

    async def send() -> httpx.Response:
        async def chunks() -> Any:
            yield raw
            yield b" " * (size - len(raw))

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            return await client.request(
                "DELETE", f"/api/admin/projects/11/quick-history/{target}", headers=history_api.admin, content=chunks()
            )

    response = asyncio.run(send())
    assert response.status_code == status and response.headers["Cache-Control"] == "no-store"
    assert (_metadata(history_api, target) is None) == (status == 200)
