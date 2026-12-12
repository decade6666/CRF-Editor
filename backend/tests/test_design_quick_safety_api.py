"""H2 global safety budget API: strict closed DTO, writer-owned save and truthful view."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from src.models.design_quick import DesignQuickSnapshot, DesignQuickStatus
from src.models.project import Project
from src.models.user import User
from src.routers import design_baselines as routes
from src.services.agent_state_service import compute_project_fingerprint
from src.services.design_revision_service import read_design_revision
from src.services.design_quick_state_service import initialize_design_quick_history
from test_design_baselines import ArchiveApi, api as api, wal_api as wal_api

pytestmark = pytest.mark.integration
PATH = "/api/admin/quick-history/safety"
SAFETY_DETAIL = "安全预算请求格式不正确，请完整填写两项预算字节数与确认项"
MIB = 1024 * 1024
BODY = {
    "scheduled_limit_bytes": 10 * MIB,
    "protection_limit_bytes": 10 * MIB,
    "confirm_over_usage_pause": False,
}
HEADERS = ("accounting_state", "configured", "capture_admission", "restore_admission")


@pytest.fixture
def history_api(api: ArchiveApi) -> ArchiveApi:
    """Quick history installed with the installed NULL budget default; no synthetic configuration."""
    initialize_design_quick_history(api.engine)
    return api


@pytest.fixture
def wal_history_api(wal_api: ArchiveApi) -> ArchiveApi:
    """WAL copy of the same unconfigured ledger for separate-connection busy/read cases."""
    initialize_design_quick_history(wal_api.engine)
    return wal_api


def _limits(api: ArchiveApi) -> tuple[Any, Any]:
    with api.engine.connect() as connection:
        return connection.exec_driver_sql(
            "SELECT scheduled_limit_bytes,protection_limit_bytes FROM design_quick_safety_state WHERE id=1"
        ).one()


def _get(api: ArchiveApi, *, headers: dict[str, str] | None = None, **kwargs: Any) -> httpx.Response:
    return api.client.get(PATH, headers=api.admin if headers is None else headers, **kwargs)


def _put(api: ArchiveApi, body: Any = BODY, *, headers: dict[str, str] | None = None, **kwargs: Any) -> httpx.Response:
    return api.client.put(PATH, headers=api.admin if headers is None else headers, json=body, **kwargs)


def _fingerprint(api: ArchiveApi) -> str:
    with Session(api.engine) as session:
        return compute_project_fingerprint(session, 11)


def _snapshots(api: ArchiveApi) -> list[Any]:
    with api.engine.connect() as connection:
        return connection.execute(select(DesignQuickSnapshot.__table__)).all()


def _statuses(api: ArchiveApi) -> list[Any]:
    with api.engine.connect() as connection:
        return connection.execute(select(DesignQuickStatus.__table__)).all()


@pytest.mark.parametrize("identity,expected", [("anonymous", 401), ("agent", 401), ("owner", 403)])
def test_should_refuse_both_safety_verbs_before_disclosure(
    history_api: ArchiveApi, identity: str, expected: int
) -> None:
    headers = {} if identity == "anonymous" else history_api.owner
    if identity == "agent":
        headers = {"Authorization": "Bearer synthetic-not-a-browser-token"}
    get = _get(history_api, headers=headers)
    put = _put(history_api, headers=headers)
    assert (get.status_code, put.status_code) == (expected, expected)
    assert get.headers["Cache-Control"] == "no-store"
    assert put.headers["Cache-Control"] == "no-store"
    assert _limits(history_api) == (None, None)


def test_should_read_the_unconfigured_default_without_repairing_or_capturing(history_api: ArchiveApi) -> None:
    before = (_fingerprint(history_api), _snapshots(history_api), _statuses(history_api))

    response = _get(history_api)

    assert response.status_code == 200
    result = response.json()
    assert response.headers["Cache-Control"] == "no-store"
    assert result["accounting_state"] == "valid"
    assert result["configured"] is False
    assert (result["scheduled_limit_bytes"], result["protection_limit_bytes"]) == (None, None)
    assert (result["scheduled_headroom_bytes"], result["protection_headroom_bytes"]) == (None, None)
    assert (result["capture_admission"], result["restore_admission"]) == ("unconfigured", "unconfigured")
    assert result["observed_capture_pauses"] == {
        "scheduled_limit_count": 0,
        "protection_reserve_count": 0,
        "latest_checked_at": None,
    }
    assert (_fingerprint(history_api), _snapshots(history_api), _statuses(history_api)) == before


def test_should_save_both_limits_atomically_and_return_the_committed_view(history_api: ArchiveApi) -> None:
    with Session(history_api.engine) as session:
        before_revision = read_design_revision(session, 11)

    response = _put(history_api)

    assert response.status_code == 200
    result = response.json()
    assert response.headers["Cache-Control"] == "no-store"
    assert (result["scheduled_limit_bytes"], result["protection_limit_bytes"]) == (10 * MIB, 10 * MIB)
    assert result["configured"] is True
    assert result["scheduled_stored_bytes"] == result["protection_stored_bytes"] == 0
    assert result["scheduled_headroom_bytes"] == result["protection_headroom_bytes"] == 10 * MIB
    assert _limits(history_api) == (10 * MIB, 10 * MIB)
    assert _get(history_api).json() == result
    with Session(history_api.engine) as session:
        assert read_design_revision(session, 11) == before_revision


@pytest.mark.parametrize(
    "body",
    [
        {},
        {**BODY, "scheduled_limit_bytes": None},
        {**BODY, "scheduled_limit_bytes": 0},
        {**BODY, "scheduled_limit_bytes": -1},
        {**BODY, "scheduled_limit_bytes": 1.5},
        {**BODY, "scheduled_limit_bytes": "12345678"},
        {**BODY, "scheduled_limit_bytes": True},
        {**BODY, "scheduled_limit_bytes": 2**53},
        {**BODY, "protection_limit_bytes": 0},
        {**BODY, "confirm_over_usage_pause": "true"},
        {**BODY, "confirm_over_usage_pause": 1},
        {**BODY, "confirm_over_usage_pause": None},
        {**BODY, "confirm_over_usage_pause": 0},
        {**BODY, "force": True},
        {**BODY, "unexpected": 1},
        {**BODY, "age": {"enabled": True, "days": 7}},
    ],
)
def test_should_refuse_any_malformed_or_extended_safety_body(history_api: ArchiveApi, body: Any) -> None:
    response = _put(history_api, body)
    assert response.status_code == 422
    assert response.json() == {"detail": SAFETY_DETAIL}
    assert response.headers["Cache-Control"] == "no-store"
    assert _limits(history_api) == (None, None)


def test_should_refuse_an_oversize_safety_body_before_parsing(history_api: ArchiveApi) -> None:
    response = _put(history_api, BODY, content=b"{" + b"a" * (64 * 1024))
    assert response.status_code == 413
    assert response.headers["Cache-Control"] == "no-store"
    assert _limits(history_api) == (None, None)


@pytest.mark.parametrize("query", ["x=1", "x=1&x=2"])
def test_should_refuse_unknown_safety_query_parameters(history_api: ArchiveApi, query: str) -> None:
    response = history_api.client.put(PATH + "?" + query, headers=history_api.admin, json=BODY)
    assert response.status_code == 422
    assert _get(history_api, params=None).status_code == 200
    assert history_api.client.get(PATH + "?" + query, headers=history_api.admin).status_code == 422
    assert _limits(history_api) == (None, None)


def test_should_require_literal_confirmation_when_a_limit_is_below_current_usage(
    history_api: ArchiveApi,
) -> None:
    with Session(history_api.engine) as session:
        from src.services.design_quick_codec import encode_quick_design
        from src.services.design_quick_storage_service import insert_quick_snapshot
        from src.services.design_snapshot_service import capture_project_design

        from src.services.design_baseline_access_service import begin_snapshot

        begin_snapshot(session, write=True)
        design = capture_project_design(session, 11)
        identity = insert_quick_snapshot(
            session,
            11,
            encode_quick_design(design),
            "scheduled",
            source_revision=read_design_revision(session, 11),
        )
        session.commit()
        used = encode_quick_design(design).stored_bytes
    assert identity.capture_seq == 1
    below = {**BODY, "scheduled_limit_bytes": used - 1}

    refused = _put(history_api, {**below, "confirm_over_usage_pause": False})

    assert refused.status_code == 409
    assert refused.json()["code"] == "QUICK_SAFETY_CONFIRMATION_REQUIRED"
    assert _limits(history_api) == (None, None)
    # Equality is never below usage.
    equal = {**BODY, "scheduled_limit_bytes": used}
    assert _put(history_api, {**equal, "confirm_over_usage_pause": False}).status_code == 200


def test_should_confirm_an_initial_over_budget_legacy_database(history_api: ArchiveApi) -> None:
    with Session(history_api.engine) as session:
        from src.services.design_baseline_access_service import begin_snapshot
        from src.services.design_quick_codec import encode_quick_design
        from src.services.design_quick_storage_service import insert_quick_snapshot
        from src.services.design_snapshot_service import capture_project_design

        begin_snapshot(session, write=True)
        design = capture_project_design(session, 11)
        insert_quick_snapshot(
            session, 11, encode_quick_design(design), "scheduled", source_revision=read_design_revision(session, 11)
        )
        session.commit()
        used = encode_quick_design(design).stored_bytes

    unconfirmed = _put(history_api, {**BODY, "scheduled_limit_bytes": 1, "confirm_over_usage_pause": False})
    assert unconfirmed.status_code == 409
    confirmed = _put(history_api, {**BODY, "scheduled_limit_bytes": 1, "confirm_over_usage_pause": True})
    assert confirmed.status_code == 200
    assert _limits(history_api) == (1, 10 * MIB)
    result = confirmed.json()
    assert result["capture_admission"] == "scheduled_limit"
    assert result["scheduled_headroom_bytes"] == 0
    assert result["scheduled_stored_bytes"] == used


def test_should_use_writer_current_usage_for_the_90_110_proposed_100_race(history_api: ArchiveApi) -> None:
    with Session(history_api.engine) as session:
        from src.services.design_baseline_access_service import begin_snapshot
        from src.services.design_quick_codec import encode_quick_design
        from src.services.design_quick_storage_service import insert_quick_snapshot
        from src.services.design_snapshot_service import capture_project_design

        begin_snapshot(session, write=True)
        design = capture_project_design(session, 11)
        insert_quick_snapshot(
            session, 11, encode_quick_design(design), "scheduled", source_revision=read_design_revision(session, 11)
        )
        session.commit()
        single = encode_quick_design(design).stored_bytes
    # A client saw 100 and proposes 100; a second capture lands before the save, so usage is 2x.
    proposed = single
    propose = {**BODY, "scheduled_limit_bytes": proposed, "confirm_over_usage_pause": False}
    with Session(history_api.engine) as session:
        from src.services.design_baseline_access_service import begin_snapshot
        from src.services.design_quick_codec import encode_quick_design
        from src.services.design_quick_storage_service import insert_quick_snapshot
        from src.services.design_snapshot_service import capture_project_design

        begin_snapshot(session, write=True)
        design = capture_project_design(session, 11)
        insert_quick_snapshot(
            session, 11, encode_quick_design(design), "scheduled", source_revision=read_design_revision(session, 11)
        )
        session.commit()
        usage = 2 * single

    refused = _put(history_api, propose)

    assert refused.status_code == 409
    assert refused.json()["code"] == "QUICK_SAFETY_CONFIRMATION_REQUIRED"
    assert _limits(history_api) == (None, None)
    assert usage > proposed


def test_should_keep_both_limits_paired_on_a_busy_writer(wal_history_api: ArchiveApi) -> None:
    wal_api = wal_history_api
    import sqlite3

    from test_design_baselines import api as _fixture  # noqa: F401  (import for the fixture name)

    holder = sqlite3.connect(wal_api.config.db_path, isolation_level=None, timeout=0.1)
    try:
        holder.execute("BEGIN IMMEDIATE")
        refused = _put(wal_api)
    finally:
        holder.execute("ROLLBACK")
        holder.close()

    assert refused.status_code == 409
    assert refused.json()["code"] == "QUICK_SAFETY_BUSY"
    assert _limits(wal_api) == (None, None)


def test_should_validate_a_change_to_an_already_configured_paid_pair(history_api: ArchiveApi) -> None:
    assert _put(history_api).status_code == 200
    changed = {**BODY, "scheduled_limit_bytes": 12 * MIB, "protection_limit_bytes": 8 * MIB}
    assert _put(history_api, changed).status_code == 200
    assert _limits(history_api) == (12 * MIB, 8 * MIB)
    same = _get(history_api).json()
    assert (same["scheduled_headroom_bytes"], same["protection_headroom_bytes"]) == (12 * MIB, 8 * MIB)


def test_should_return_a_fixed_unconfirmed_error_when_commit_raises(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing_commit() -> None:
        raise RuntimeError("synthetic commit fault")

    real = __import__("src.services.design_quick_safety_service", fromlist=["save_safety"])

    original = real.save_safety

    class BrokenSession:
        def __init__(self, session: Any) -> None:
            self.session = session

        def __getattr__(self, name: str) -> Any:
            return getattr(self.session, name)

        def commit(self) -> None:
            failing_commit()

    monkeypatch.setattr(routes.quick_safety, "read_safety_state", real.read_safety_state)

    def wrap(scope: Any, data: Any, **kwargs: Any) -> Any:
        scope.session.commit = failing_commit
        return original(scope, data, **kwargs)

    monkeypatch.setattr(routes.quick_safety, "save_safety", wrap)
    response = _put(history_api)

    assert response.status_code == 500
    assert response.json()["code"] == "QUICK_SAFETY_SAVE_UNCONFIRMED"
    assert _limits(history_api) == (None, None)


def test_should_report_unavailable_accounting_instead_of_partial_numbers(wal_api: ArchiveApi) -> None:
    with wal_api.engine.begin() as connection:
        connection.exec_driver_sql("DROP TABLE design_quick_safety_state")

    response = _get(wal_api)

    assert response.status_code == 200
    result = response.json()
    assert result["accounting_state"] == "unavailable"
    assert result["configured"] is None
    assert all(result[name] is None for name in ("scheduled_limit_bytes", "protection_limit_bytes"))
    assert (result["capture_admission"], result["restore_admission"]) == (
        "accounting_unavailable",
        "accounting_unavailable",
    )
    assert result["observed_capture_pauses"] is None


def test_should_refuse_a_safety_save_when_the_ledger_is_missing(wal_api: ArchiveApi) -> None:
    with wal_api.engine.begin() as connection:
        connection.exec_driver_sql("DROP TABLE design_quick_safety_state")
    response = _put(wal_api)
    assert response.status_code == 409
    assert response.json()["code"] == "QUICK_SAFETY_ACCOUNTING_UNAVAILABLE"


def test_should_show_observed_pauses_for_active_owned_projects_only(wal_history_api: ArchiveApi) -> None:
    wal_api = wal_history_api
    with Session(wal_api.engine) as session:
        session.add(User(id=5, username="synthetic-safety-owner", is_admin=False))
        session.commit()
    with Session(wal_api.engine) as session:
        session.add(Project(id=21, name="观测暂停", version="1", owner_id=5))
        session.add(Project(id=22, name="回收暂停", version="1", owner_id=5, deleted_at=datetime(2026, 1, 1)))
        session.commit()
    history_api = wal_api
    checked = datetime(2026, 12, 7, 3, 0, 0)
    with history_api.engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO design_quick_status(key,project_id,last_capture_seq,capture_status,cleanup_status,"
            "cleanup_reason,checked_at) VALUES ('project:21',21,0,NULL,'cleanup_suspended',"
            "'safety_scheduled_limit',?)",
            (checked,),
        )
        connection.exec_driver_sql(
            "INSERT INTO design_quick_status(key,project_id,last_capture_seq,capture_status,cleanup_status,"
            "cleanup_reason,checked_at) VALUES ('project:22',22,0,NULL,'cleanup_suspended',"
            "'safety_scheduled_limit',?)",
            (checked,),
        )
    assert _put(history_api, {**BODY, "scheduled_limit_bytes": 1, "confirm_over_usage_pause": True}).status_code == 200

    result = _get(history_api).json()

    assert result["observed_capture_pauses"] == {
        "scheduled_limit_count": 1,
        "protection_reserve_count": 0,
        "latest_checked_at": "2026-12-07T03:00:00.000000Z",
    }
    assert result["capture_admission"] == "observed_scheduled_limit"


def test_should_sample_free_space_without_exposing_paths(wal_history_api: ArchiveApi) -> None:
    history_api = wal_history_api
    assert _put(history_api).status_code == 200
    result = _get(history_api).json()
    assert set(result) == {
        "accounting_state",
        "configured",
        "scheduled_limit_bytes",
        "protection_limit_bytes",
        "scheduled_stored_bytes",
        "protection_stored_bytes",
        "scheduled_snapshot_count",
        "protection_snapshot_count",
        "scheduled_headroom_bytes",
        "protection_headroom_bytes",
        "capture_admission",
        "restore_admission",
        "observed_capture_pauses",
    }
    assert result["capture_admission"] == "advisory_ready"
    assert result["restore_admission"] == "advisory_ready"
    assert "uploads" not in json.dumps(result) and "path" not in json.dumps(result)


def test_should_mark_storage_unavailable_when_free_space_cannot_be_measured(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unavailable(_session: Any) -> int:
        raise OSError("synthetic failure")

    monkeypatch.setattr(routes.quick_safety, "database_free_bytes", unavailable)
    assert _put(history_api).status_code == 200
    result = _get(history_api).json()
    assert (result["capture_admission"], result["restore_admission"]) == (
        "storage_unavailable",
        "storage_unavailable",
    )


def test_should_reauthorize_the_current_admin_inside_the_save_writer(history_api: ArchiveApi) -> None:
    with Session(history_api.engine) as session:
        session.execute(update(User).where(User.id == 1).values(is_admin=False))
        session.commit()

    response = _put(history_api)

    assert response.status_code == 403
    assert _limits(history_api) == (None, None)


def test_should_report_observed_protection_reserve_pauses(wal_history_api: ArchiveApi) -> None:
    wal_api = wal_history_api
    with Session(wal_api.engine) as session:
        session.add(User(id=5, username="synthetic-safety-owner-2", is_admin=False))
        session.commit()
    with Session(wal_api.engine) as session:
        session.add(Project(id=23, name="保护预留暂停", version="1", owner_id=5))
        session.commit()
    with wal_api.engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO design_quick_status(key,project_id,last_capture_seq,capture_status,cleanup_status,"
            "cleanup_reason,checked_at) VALUES ('project:23',23,0,NULL,'cleanup_suspended',"
            "'safety_protection_reserve_latest_unusable',?)",
            (datetime(2026, 12, 7, 4, 0, 0),),
        )
    assert _put(wal_api).status_code == 200
    result = _get(wal_api).json()
    assert result["observed_capture_pauses"]["protection_reserve_count"] == 1
    assert result["capture_admission"] == "observed_protection_reserve"


def test_should_return_unconfirmed_and_busy_free_on_an_unexpected_writer_error(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services.design_quick_safety_service import SnapshotError

    def failing_begin(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("synthetic unexpected begin fault")

    monkeypatch.setattr("src.services.design_quick_safety_service.begin_snapshot", failing_begin)
    response = _put(history_api)
    # An unexpected error opening the writer is an unhandled sanitized 500, never a silent save.
    assert response.status_code == 500
    assert "code" not in response.json()
    assert _limits(history_api) == (None, None)
    assert SnapshotError  # keep the import meaningful for readers


def test_should_expose_no_schema_or_private_values(history_api: ArchiveApi) -> None:
    response = _get(history_api)
    assert hashlib.sha256(b"synthetic").hexdigest()[:8]  # deterministic marker, not a secret
    assert "design_quick" not in response.text
    assert "synthetic-archive" not in response.text


def test_should_refuse_both_verbs_on_a_recycled_project_path(history_api: ArchiveApi) -> None:
    """The global safety route never exposes a per-project identifier or decoded status."""
    response = _get(history_api, params={"project_id": "11"})
    assert response.status_code == 422
    assert _put(history_api, BODY, params={"project_id": "11"}).status_code == 422


def test_should_treat_a_missing_singleton_row_as_unavailable(wal_history_api: ArchiveApi) -> None:
    """A ledger dropped without its retention triggers is read as damaged, never as trusted numbers."""
    with wal_history_api.engine.begin() as connection:
        connection.exec_driver_sql("DROP TRIGGER crf_baseline_v1_quick_safety_ledger_delete")
        connection.exec_driver_sql("DELETE FROM design_quick_safety_state")

    result = _get(wal_history_api).json()

    assert result["accounting_state"] == "unavailable"
    assert result["capture_admission"] == result["restore_admission"] == "accounting_unavailable"


def test_should_propagate_a_non_busy_dbapi_begin_error_without_a_silent_save(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A DBAPI begin failure that is not a busy marker is logged and re-raised, never saved."""
    import sqlite3

    from sqlalchemy.exc import OperationalError

    def disk_begin(*_args: Any, **_kwargs: Any) -> None:
        raise OperationalError("BEGIN IMMEDIATE", {}, sqlite3.OperationalError("disk I/O error"))

    monkeypatch.setattr("src.services.design_quick_safety_service.begin_snapshot", disk_begin)
    response = _put(history_api)

    assert response.status_code == 500
    assert "code" not in response.json()
    assert _limits(history_api) == (None, None)


def test_should_roll_back_and_escape_a_plain_http_exception_inside_the_writer(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An HTTPException raised after the writer opened keeps its own status, not a 500 unconfirmed."""
    from fastapi import HTTPException

    def recycled(_session: Any) -> Any:
        raise HTTPException(404, "项目不存在或已回收")

    monkeypatch.setattr("src.services.design_quick_safety_service.read_safety_state", recycled)
    with Session(history_api.engine) as session:
        session.execute(select(1))
        monkeypatch.setattr(type(session), "in_transaction", lambda self: True, raising=False)

    response = _put(history_api)

    assert response.status_code == 404
    assert "code" not in response.json()
    assert _limits(history_api) == (None, None)


def test_should_roll_back_and_return_unconfirmed_on_an_unexpected_writer_exception(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unexpected error after the writer opened rolls back and answers the fixed 500 code."""

    def broken(_session: Any) -> Any:
        raise RuntimeError("synthetic unexpected read fault")

    monkeypatch.setattr("src.services.design_quick_safety_service.read_safety_state", broken)
    response = _put(history_api)

    assert response.status_code == 500
    assert response.json()["code"] == "QUICK_SAFETY_SAVE_UNCONFIRMED"
    assert _limits(history_api) == (None, None)


def test_should_keep_capture_admissible_when_protection_is_exhausted(wal_history_api: ArchiveApi) -> None:
    """Coherent GET: real protection usage at R leaves reserve 0; a roomy scheduled budget admits capture."""
    from src.services.design_baseline_access_service import begin_snapshot
    from src.services.design_quick_codec import encode_quick_design
    from src.services.design_quick_storage_service import insert_quick_snapshot
    from src.services.design_snapshot_service import capture_project_design

    with Session(wal_history_api.engine) as session:
        begin_snapshot(session, write=True)
        encoded = encode_quick_design(capture_project_design(session, 11))
        insert_quick_snapshot(
            session, 11, encoded, "restore_protection", source_revision=read_design_revision(session, 11)
        )
        session.commit()
        protection_used = encoded.stored_bytes
    # R equals the actual protection usage, so the unused protection reserve is exactly zero.
    assert (
        _put(
            wal_history_api,
            {**BODY, "scheduled_limit_bytes": BODY["scheduled_limit_bytes"], "protection_limit_bytes": protection_used},
        ).status_code
        == 200
    )

    result = _get(wal_history_api).json()

    assert result["protection_stored_bytes"] == protection_used == result["protection_limit_bytes"]
    assert result["protection_headroom_bytes"] == 0
    assert result["capture_admission"] == "advisory_ready"
    assert result["restore_admission"] == "protection_limit"
    # The exact scheduler agrees a positive payload fits the roomy scheduled budget.
    from src.services.design_quick_safety_service import read_safety_state, scheduled_refusal

    with Session(wal_history_api.engine) as session:
        state = read_safety_state(session)
        assert scheduled_refusal(state, 1, 1 << 40) is None
