"""Current-admin cleanup projections are coherent reads, never cleanup execution."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any, Iterator
from unittest.mock import patch

import pytest
from sqlalchemy import event, func, insert, select, text, update
from sqlalchemy.orm import Session

from src.config import DesignHistoryConfig
from src.models.design_quick import DesignQuickReview, DesignQuickSnapshot, DesignQuickStatus
from src.models.project import Project
from src.models.user import User
from src.routers import design_baselines as routes
from src.services.agent_state_service import compute_project_fingerprint
from src.services.design_revision_service import read_design_revision
from src.services.design_snapshot_service import SnapshotError
from test_design_baselines import ArchiveApi, api as api, wal_api as wal_api
from test_design_quick_history_api import _get, _other_project, _quick, history_api as history_api

pytestmark = pytest.mark.integration
PREVIEW = "/api/admin/projects/11/quick-history/cleanup-preview"


def _policy(api: ArchiveApi, monkeypatch: pytest.MonkeyPatch, **quick: Any) -> None:
    config = api.config.model_copy(update={"design_history": DesignHistoryConfig.model_validate({"quick": quick})})
    monkeypatch.setattr(routes, "get_config", lambda: config)


@contextmanager
def _sql(api: ArchiveApi) -> Iterator[list[str]]:
    statements: list[str] = []

    def observe(_c: Any, _cur: Any, sql: str, *_args: Any) -> None:
        statements.append(sql.lower())

    event.listen(api.engine, "before_cursor_execute", observe)
    try:
        yield statements
    finally:
        event.remove(api.engine, "before_cursor_execute", observe)


def _pin(api: ArchiveApi, target: str, marker: int, *, expired: bool = False, consumed: bool = False) -> None:
    now = datetime.utcnow()
    with Session(api.engine) as session:
        session.execute(
            insert(DesignQuickReview).values(
                id=f"{marker:032x}",
                project_id=11,
                actor_user_id=1,
                owner_id=2,
                target_id=target,
                token_hash=f"{marker:064x}",
                target_hash="a" * 64,
                source_revision="synthetic",
                current_hash="b" * 64,
                result_hash="c" * 64,
                contract_hash="d" * 64,
                proposal_digest="e" * 64,
                proposal_count=0,
                created_at=now,
                expires_at=now + timedelta(days=-1 if expired else 1),
                consumed_at=now if consumed else None,
            )
        )
        session.commit()


@pytest.mark.parametrize("identity,expected", [("anonymous", 401), ("agent", 401), ("owner", 403)])
def test_should_refuse_non_admin_cleanup_previews_before_disclosure(
    history_api: ArchiveApi, identity: str, expected: int
) -> None:
    headers = {} if identity == "anonymous" else history_api.owner
    if identity == "agent":
        headers = {"Authorization": "Bearer " + "crfag_" + "not-a-browser-token"}
    with routes.project_history_removal(11):
        response = history_api.client.get(PREVIEW, headers=headers)
    assert response.status_code == expected
    assert response.headers["Cache-Control"] == "no-store"


def _clear_budgets(api: ArchiveApi) -> None:
    with api.engine.begin() as connection:
        connection.execute(
            text("UPDATE design_quick_safety_state SET scheduled_limit_bytes=NULL,protection_limit_bytes=NULL")
        )


def _damage_budgets(api: ArchiveApi) -> None:
    with api.engine.begin() as connection:
        connection.execute(text("PRAGMA ignore_check_constraints=ON"))
        connection.execute(text("UPDATE design_quick_safety_state SET scheduled_limit_bytes=0"))
        connection.execute(text("PRAGMA ignore_check_constraints=OFF"))


@pytest.mark.parametrize("damage", ["unconfigured", "unavailable"])
def test_should_suspend_the_preview_for_null_or_broken_accounting(history_api: ArchiveApi, damage: str) -> None:
    _quick(history_api, created_at=datetime(2020, 1, 1))
    latest = _quick(history_api, created_at=datetime(2020, 1, 1))
    _clear_budgets(history_api) if damage == "unconfigured" else _damage_budgets(history_api)
    with (
        _sql(history_api) as statements,
        patch(
            "src.services.design_quick_reader.decode_stored_quick_design", side_effect=AssertionError("no decode")
        ) as decode,
    ):
        response = _get(history_api, PREVIEW)
    assert response.status_code == 200
    result = response.json()
    reason = "safety_unconfigured" if damage == "unconfigured" else "accounting_unavailable"
    assert result["exclusion_reason"] == result["projected_cleanup_reason"] == reason
    assert result["projected_cleanup_status"] == "cleanup_suspended"
    assert result["limits_unmet"] == {"age": None, "size": None}
    assert result["full_plan"] == {"count": 0, "stored_bytes": 0}
    assert result["next_batch"] == {
        "count": 0,
        "stored_bytes": 0,
        "first_capture_seq": None,
        "last_capture_seq": None,
        "partial": False,
    }
    scheduled = sum(row["stored_bytes"] for row in [result["origins"]["scheduled"]])
    assert result["scheduled_bytes_after_plan"] == result["scheduled_bytes_after_batch"] == scheduled
    assert scheduled > 0
    assert result["latest_scheduled"] == {"id": latest, "capture_seq": 2, "verification": "not_checked"}
    assert result["automatic_cleanup_available"] is False
    assert not any(".payload" in sql for sql in statements)
    decode.assert_not_called()


def test_should_allow_admin_on_another_owners_empty_history(history_api: ArchiveApi) -> None:
    response = _get(history_api, PREVIEW)
    assert response.status_code == 200
    result = response.json()
    assert result["projected_cleanup_status"] == "cleanup_complete"
    assert result["latest_scheduled"] is None
    assert result["full_plan"] == {"count": 0, "stored_bytes": 0}
    assert result["automatic_cleanup_available"] is False
    assert result["evaluated_at"].endswith("Z")
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("query,status", [("x=1", 422), ("x=1&x=2", 422), ("x=" + "z" * 4097, 413)])
def test_should_close_preview_query_and_avoid_echoing_values(history_api: ArchiveApi, query: str, status: int) -> None:
    response = _get(history_api, PREVIEW + "?" + query)
    assert response.status_code == status
    assert response.headers["Cache-Control"] == "no-store"
    assert "zzzzzz" not in response.text


@pytest.mark.parametrize("recycled", [False, True])
def test_should_keep_missing_and_recycled_project_previews_unavailable(history_api: ArchiveApi, recycled: bool) -> None:
    if recycled:
        with Session(history_api.engine) as session:
            session.execute(update(Project).where(Project.id == 11).values(deleted_at=datetime(2026, 12, 1)))
            session.commit()
    path = PREVIEW if recycled else PREVIEW.replace("/11/", "/99/")
    response = _get(history_api, path)
    assert response.status_code == 404
    assert response.headers["Cache-Control"] == "no-store"


def test_should_project_age_plan_without_mutations_files_or_runtime_outcomes(history_api: ArchiveApi) -> None:
    _quick(history_api, created_at=datetime(2020, 1, 1))
    latest = _quick(history_api, created_at=datetime(2020, 1, 1))
    _quick(history_api, origin="restore_protection", created_at=datetime(2020, 1, 1))
    with Session(history_api.engine) as session:
        before = read_design_revision(session, 11), compute_project_fingerprint(session, 11)
        status = session.execute(select(DesignQuickStatus.__table__)).all()
    with (
        _sql(history_api) as statements,
        patch("src.services.design_baseline_storage_service.history_root", side_effect=AssertionError("no files")),
        patch(
            "src.services.design_quick_storage_service.delete_quick_snapshots", side_effect=AssertionError("no delete")
        ),
    ):
        response = _get(history_api, PREVIEW)
    assert response.status_code == 200
    result = response.json()
    assert result["full_plan"]["count"] == result["next_batch"]["count"] == 1
    assert result["latest_scheduled"] == {"id": latest, "capture_seq": 2, "verification": "valid"}
    assert result["limits_unmet"] == {"age": False, "size": None}
    assert result["origins"]["scheduled"]["past_age_count"] == 2
    assert result["origins"]["restore_protection"]["count"] == 1
    assert "ids" not in result["next_batch"] and "snapshot" not in result
    assert statements[0].strip() == "begin"
    assert not any(sql.lstrip().startswith(("insert", "update", "delete", "replace", "vacuum")) for sql in statements)
    assert sum(".payload" in sql for sql in statements) == 1
    with Session(history_api.engine) as session:
        assert (read_design_revision(session, 11), compute_project_fingerprint(session, 11)) == before
        assert session.execute(select(DesignQuickStatus.__table__)).all() == status
        assert session.scalar(select(func.count()).select_from(DesignQuickSnapshot)) == 3


@pytest.mark.parametrize(
    "disabled,unowned,reason", [(True, False, "disabled"), (False, True, "unowned"), (True, True, "disabled")]
)
def test_should_skip_payload_verification_when_disabled_or_unowned(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch, disabled: bool, unowned: bool, reason: str
) -> None:
    _quick(history_api)
    if disabled:
        _policy(history_api, monkeypatch, age={"enabled": False})
    if unowned:
        with Session(history_api.engine) as session:
            session.execute(update(Project).where(Project.id == 11).values(owner_id=None))
            session.commit()
    with (
        _sql(history_api) as statements,
        patch(
            "src.services.design_quick_reader.decode_quick_design", side_effect=AssertionError("no decode")
        ) as decode,
    ):
        response = _get(history_api, PREVIEW)
    assert response.status_code == 200
    result = response.json()
    assert result["projected_cleanup_status"] is None and result["exclusion_reason"] == reason
    assert result["latest_scheduled"]["verification"] == "not_checked"
    assert not any(".payload" in sql for sql in statements)
    decode.assert_not_called()


def test_should_verify_corrupt_latest_even_when_there_are_no_candidates(history_api: ArchiveApi) -> None:
    _quick(history_api, created_at=datetime(2099, 1, 1), changes={"content_hash": "0" * 64})
    response = _get(history_api, PREVIEW)
    assert response.status_code == 200
    result = response.json()
    assert result["projected_cleanup_status"] == "cleanup_suspended"
    assert result["projected_cleanup_reason"] == "latest_unusable"
    assert result["latest_scheduled"]["verification"] == "unusable"
    assert result["full_plan"]["count"] == 0


def test_should_not_decode_older_corrupt_rows_or_use_protection_as_anchor(history_api: ArchiveApi) -> None:
    _quick(history_api, created_at=datetime(2020, 1, 1), changes={"content_hash": "0" * 64})
    latest = _quick(history_api)
    _quick(history_api, origin="restore_protection", changes={"content_hash": "0" * 64})
    with _sql(history_api) as statements:
        response = _get(history_api, PREVIEW)
    assert response.status_code == 200
    assert response.json()["latest_scheduled"]["id"] == latest
    assert response.json()["latest_scheduled"]["verification"] == "valid"
    assert response.json()["full_plan"]["count"] == 1
    assert sum(".payload" in sql for sql in statements) == 1


@pytest.mark.parametrize(
    "error",
    [
        SnapshotError("synthetic invalid"),
        SnapshotError("synthetic limit", "SNAPSHOT_LIMIT_EXCEEDED", 413),
        SnapshotError("synthetic schema", "SNAPSHOT_SCHEMA_UNSUPPORTED", 409),
    ],
)
def test_should_suspend_only_deterministic_latest_decode_failures(
    history_api: ArchiveApi, error: SnapshotError
) -> None:
    _quick(history_api)
    with patch("src.services.design_quick_reader.decode_quick_design", side_effect=error) as decode:
        response = _get(history_api, PREVIEW)
    assert response.status_code == 200
    assert response.json()["projected_cleanup_status"] == "cleanup_suspended"
    decode.assert_called_once()


def test_should_propagate_unexpected_decode_failure_instead_of_returning_success(history_api: ArchiveApi) -> None:
    _quick(history_api)
    with patch("src.services.design_quick_reader.decode_quick_design", side_effect=MemoryError("synthetic")):
        response = _get(history_api, PREVIEW)
    assert response.status_code == 500
    assert "projected_cleanup_status" not in response.json()


def test_should_match_guard_pins_and_preserve_typed_microsecond_storage(history_api: ArchiveApi) -> None:
    targets = [_quick(history_api, created_at=datetime(2020, 1, 1)) for _ in range(4)]
    _pin(history_api, targets[0], 1001)
    _pin(history_api, targets[1], 1002, expired=True)
    _pin(history_api, targets[2], 1003, consumed=True)
    with _sql(history_api) as statements:
        response = _get(history_api, PREVIEW)
    assert response.status_code == 200
    result = response.json()
    assert result["full_plan"]["count"] == 2
    assert result["limits_unmet"]["age"] is True
    pin_sql = next(sql for sql in statements if "design_quick_review.target_id" in sql)
    assert "consumed_at is null" in pin_sql and "expires_at > current_timestamp" in pin_sql
    with Session(history_api.engine) as session:
        assert set(session.execute(text("SELECT length(expires_at) FROM design_quick_review")).scalars()) == {26}
        boundary = session.execute(
            text(
                "SELECT strftime('%Y-%m-%d %H:%M:%S','now')||'.000000' > CURRENT_TIMESTAMP, "
                "strftime('%Y-%m-%d %H:%M:%S','now','-1 seconds')||'.999999' > CURRENT_TIMESTAMP"
            )
        ).one()
        assert tuple(boundary) == (1, 0)


@pytest.mark.parametrize("change,expected", [("role", 403), ("auth_version", 401), ("recycle", 404)])
def test_should_reauthorize_preview_after_shared_lease_admission(
    wal_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch, change: str, expected: int
) -> None:
    original = routes.project_history_access

    @contextmanager
    def interleave(project_id: int) -> Iterator[None]:
        with Session(wal_api.engine) as writer:
            if change == "recycle":
                writer.execute(update(Project).where(Project.id == 11).values(deleted_at=datetime(2026, 12, 1)))
            else:
                writer.execute(
                    update(User)
                    .where(User.id == 1)
                    .values(**({"is_admin": False} if change == "role" else {"auth_version": 1}))
                )
            writer.commit()
        with original(project_id):
            yield

    monkeypatch.setattr(routes, "project_history_access", interleave)
    response = _get(wal_api, PREVIEW)
    assert response.status_code == expected
    assert response.headers["Cache-Control"] == "no-store"
    with routes.project_history_removal(11):
        pass


def test_should_keep_foreign_history_out_of_preview_accounting(history_api: ArchiveApi) -> None:
    _other_project(history_api)
    _quick(history_api, project_id=12)
    response = _get(history_api, PREVIEW)
    assert response.status_code == 200
    assert response.json()["origins"]["scheduled"]["count"] == 0


def test_should_project_size_only_quota_without_counting_protection(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    _quick(history_api)
    latest = _quick(history_api)
    _quick(history_api, origin="restore_protection")
    with Session(history_api.engine) as session:
        quota = session.scalar(select(DesignQuickSnapshot.stored_bytes).where(DesignQuickSnapshot.id == latest))
    _policy(history_api, monkeypatch, age={"enabled": False}, size={"enabled": True, "bytes": quota})
    result = _get(history_api, PREVIEW).json()
    assert result["full_plan"]["count"] == 1
    assert result["next_batch"]["first_capture_seq"] == result["next_batch"]["last_capture_seq"] == 1
    assert result["scheduled_bytes_after_plan"] == result["scheduled_bytes_after_batch"] == quota
    assert result["limits_unmet"] == {"age": None, "size": False}


def test_should_not_load_any_payload_for_protection_only_history(history_api: ArchiveApi) -> None:
    _quick(history_api, origin="restore_protection")
    with _sql(history_api) as statements:
        response = _get(history_api, PREVIEW)
    assert response.status_code == 200
    assert response.json()["latest_scheduled"] is None
    assert response.json()["projected_cleanup_status"] == "cleanup_complete"
    assert not any(".payload" in sql for sql in statements)


def test_should_suspend_a_payload_whose_project_disagrees_with_the_row(history_api: ArchiveApi) -> None:
    _other_project(history_api)
    _quick(history_api, source_project_id=12)
    response = _get(history_api, PREVIEW)
    assert response.status_code == 200
    assert response.json()["projected_cleanup_reason"] == "latest_unusable"
    assert response.json()["full_plan"]["count"] == 0
    assert "外部合成项目" not in response.text


def test_should_not_translate_a_read_failure_into_an_unusable_payload(history_api: ArchiveApi) -> None:
    _quick(history_api)
    with patch(
        "src.services.design_quick_reader.ComposedHistoryReader._quick",
        side_effect=SnapshotError("synthetic read failure"),
    ):
        response = _get(history_api, PREVIEW)
    assert response.status_code == 422
    assert "projected_cleanup_status" not in response.json()
