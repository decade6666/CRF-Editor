"""S1b reads compose history without producing, repairing or deleting it."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, Iterator
from unittest.mock import patch

import pytest
from sqlalchemy import event, insert, select, update
from sqlalchemy.orm import Session

from src.models.design_quick import DesignQuickSnapshot, DesignQuickStatus
from src.models.project import Project
from src.models.user import User
from src.routers import design_baselines as routes
from src.services.design_baseline_access_service import begin_snapshot
from src.services.design_quick_codec import encode_quick_design
from src.services.design_quick_state_service import initialize_design_quick_history
from src.services.design_quick_storage_service import insert_quick_snapshot
from src.services.design_revision_service import read_design_revision
from src.services.design_snapshot_service import capture_project_design
from test_design_baselines import BASE, ArchiveApi, _create, api, wal_api
from tests.quick_history_helpers import configure_budgets

pytestmark = pytest.mark.integration
HISTORY = "/api/admin/projects/11/design-history"
STATUS = "/api/admin/quick-history/status"
POLICY = "/api/admin/quick-history/policy"


@pytest.fixture
def history_api(api: ArchiveApi) -> ArchiveApi:
    initialize_design_quick_history(api.engine)
    configure_budgets(api.engine)
    return api


def _quick(
    api: ArchiveApi,
    *,
    project_id: int = 11,
    source_project_id: int | None = None,
    origin: str = "scheduled",
    created_at: datetime = datetime(2026, 11, 30),
    changes: dict[str, Any] | None = None,
) -> str:
    with Session(api.engine) as session:
        begin_snapshot(session, write=False)
        design = capture_project_design(session, source_project_id or project_id)
        revision = read_design_revision(session, project_id)
        encoded = replace(encode_quick_design(design), **(changes or {}))
    with Session(api.engine) as session:
        begin_snapshot(session, write=True)
        identity = insert_quick_snapshot(
            session, project_id, encoded, origin, source_revision=revision, created_at=created_at
        )
        session.commit()
    return identity.id


def _get(api: ArchiveApi, path: str = HISTORY, **kwargs: Any) -> Any:
    return api.client.get(path, headers=api.admin, **kwargs)


def _other_project(api: ArchiveApi) -> None:
    with Session(api.engine) as session:
        session.add(Project(id=12, name="外部合成项目", version="1", owner_id=2))
        session.commit()


@pytest.mark.parametrize("path", [HISTORY, HISTORY + "/" + "f" * 32, HISTORY + "/comparison", STATUS, POLICY])
@pytest.mark.parametrize("identity,expected", [("anonymous", 401), ("agent", 401), ("owner", 403)])
def test_should_authorize_every_new_history_read_before_disclosure(
    history_api: ArchiveApi, path: str, identity: str, expected: int
) -> None:
    headers = {} if identity == "anonymous" else history_api.owner
    if identity == "agent":
        headers = {"Authorization": "Bearer " + "crfag_" + "not-a-browser-token"}
    response = history_api.client.get(path, headers=headers)
    assert response.status_code == expected
    assert response.headers["Cache-Control"] == "no-store"


def test_should_read_another_owners_project_without_owner_privileges(history_api: ArchiveApi) -> None:
    response = _get(history_api)
    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "formal_total": 0, "quick_total": 0, "limit": 20, "offset": 0}


def test_should_allow_current_admin_on_an_unowned_active_project(history_api: ArchiveApi) -> None:
    with Session(history_api.engine) as session:
        session.execute(update(Project).where(Project.id == 11).values(owner_id=None))
        session.commit()
    assert _get(history_api).status_code == 200


def test_should_group_formal_first_then_quick_sequence_across_pagination(history_api: ArchiveApi) -> None:
    formal = _create(history_api).json()["id"]
    first = _quick(history_api, created_at=datetime(2026, 11, 30))
    second = _quick(history_api, created_at=datetime(2026, 11, 1))
    third = _quick(history_api, origin="restore_protection", created_at=datetime(2026, 11, 1))
    page = _get(history_api, params={"limit": 2}).json()
    assert [row["id"] for row in page["items"]] == [formal, third]
    tail = _get(history_api, params={"limit": 2, "offset": 2}).json()
    assert [row["id"] for row in tail["items"]] == [second, first]
    assert (tail["total"], tail["formal_total"], tail["quick_total"]) == (4, 1, 3)
    assert _get(history_api, params={"offset": 99}).json()["items"] == []


def test_should_not_select_either_payload_in_a_composed_list(history_api: ArchiveApi) -> None:
    _create(history_api)
    _quick(history_api)
    statements: list[str] = []

    def observe(_c: Any, _cur: Any, sql: str, *_args: Any) -> None:
        statements.append(sql.lower())

    event.listen(history_api.engine, "before_cursor_execute", observe)
    try:
        response = _get(history_api)
    finally:
        event.remove(history_api.engine, "before_cursor_execute", observe)
    assert response.status_code == 200
    selected = "\n".join(sql for sql in statements if sql.lstrip().startswith("select"))
    assert all(name not in selected for name in ("snapshot_json", "layout_json", ".payload"))
    quick = response.json()["items"][1]
    assert quick["kind"] == "data_only" and quick["created_at"].endswith("Z")
    assert not {"payload", "snapshot", "column_widths", "artifacts"} & quick.keys()
    assert quick["capabilities"]["originals"] == []
    assert quick["capabilities"]["layout"] is False
    assert quick["capabilities"]["assets"] is False


def test_should_return_quick_design_without_reading_original_files(history_api: ArchiveApi) -> None:
    target = _quick(history_api)
    with patch("src.services.design_baseline_storage_service.history_root", side_effect=AssertionError("no files")):
        response = _get(history_api, HISTORY + "/" + target)
    assert response.status_code == 200
    with Session(history_api.engine) as session:
        expected = capture_project_design(session, 11).to_dict()
    assert response.json()["snapshot"] == expected
    assert "column_widths" not in response.json()


def test_should_preserve_existing_formal_detail_shape(history_api: ArchiveApi) -> None:
    target = _create(history_api).json()["id"]
    assert _get(history_api, HISTORY + "/" + target).json() == _get(history_api, BASE + "/" + target).json()


@pytest.mark.parametrize("cross_project", [False, True])
def test_should_refuse_corrupt_or_foreign_payload_without_disclosing_it(
    history_api: ArchiveApi, cross_project: bool
) -> None:
    _other_project(history_api)
    target = _quick(
        history_api,
        source_project_id=12 if cross_project else 11,
        changes={} if cross_project else {"content_hash": "0" * 64},
    )
    response = _get(history_api, HISTORY + "/" + target)
    assert response.status_code == 422
    assert response.json()["code"] == "SNAPSHOT_INVALID"
    assert "snapshot" not in response.json()


def test_should_not_distinguish_a_foreign_id_from_a_missing_id(history_api: ArchiveApi) -> None:
    _other_project(history_api)
    foreign = _quick(history_api, project_id=12)
    responses = [_get(history_api, HISTORY + "/" + key) for key in (foreign, "f" * 32)]
    assert all(response.status_code == 404 for response in responses)
    assert responses[0].json() == responses[1].json()


def test_should_compare_quick_records_without_any_original_storage(history_api: ArchiveApi) -> None:
    before, after = _quick(history_api), _quick(history_api)
    with patch("src.services.design_baseline_storage_service.history_root", side_effect=AssertionError("no files")):
        response = _get(history_api, HISTORY + "/comparison", params={"before_id": before, "after_id": after})
    assert response.status_code == 200
    assert response.json()["before"]["kind"] == "data_only"
    assert response.json()["warnings"]
    assert _get(history_api, BASE + "/comparison", params={"before_id": before, "after_id": after}).status_code == 404


@pytest.mark.parametrize("reverse", [False, True])
def test_should_compare_formal_and_quick_without_changing_selection_direction(
    history_api: ArchiveApi, reverse: bool
) -> None:
    formal = _create(history_api).json()["id"]
    quick = _quick(history_api)
    before, after = (quick, formal) if reverse else (formal, quick)
    response = _get(history_api, HISTORY + "/comparison", params={"before_id": before, "after_id": after})
    assert response.status_code == 200
    assert (response.json()["before"]["id"], response.json()["after"]["id"]) == (before, after)
    assert all(item["category"] != "delivery" for item in response.json()["changes"])


def test_should_preserve_formal_pair_comparison_hash(history_api: ArchiveApi) -> None:
    first, second = _create(history_api).json()["id"], _create(history_api).json()["id"]
    params = {"before_id": first, "after_id": second}
    old = _get(history_api, BASE + "/comparison", params=params)
    new = _get(history_api, HISTORY + "/comparison", params=params)
    assert new.status_code == 200
    assert new.json() == old.json()


@pytest.mark.parametrize("suffix", ["", "/detail", "/comparison"])
def test_should_refuse_a_same_project_cross_table_id_collision(history_api: ArchiveApi, suffix: str) -> None:
    formal = _create(history_api).json()["id"]
    with patch("src.services.design_quick_storage_service.uuid4") as mint:
        mint.return_value.hex = formal
        _quick(history_api)
    path = HISTORY + ("/" + formal if suffix == "/detail" else suffix)
    params = {"before_id": formal, "after_id": formal} if suffix == "/comparison" else {}
    response = _get(history_api, path, params=params)
    assert response.status_code == 500
    assert response.json()["code"] == "BASELINE_INTEGRITY_FAILED"
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize(
    "query", ["limit=0", "limit=101", "offset=-1", "offset=9223372036854775808", "x=1", "limit=1&limit=2"]
)
def test_should_reject_invalid_or_open_ended_list_queries(history_api: ArchiveApi, query: str) -> None:
    response = _get(history_api, HISTORY + "?" + query)
    assert response.status_code == 422
    assert response.headers["Cache-Control"] == "no-store"


def test_should_return_no_invented_round_or_capture_outcome(history_api: ArchiveApi) -> None:
    response = _get(history_api, STATUS)
    assert response.status_code == 200
    assert response.json()["automatic_capture_available"] is False
    assert response.json()["round"] == {"recorded": False, "status": None, "checked_at": None}
    assert response.json()["items"] == []


def test_should_report_independent_persisted_outcomes_and_excluded_capacity(history_api: ArchiveApi) -> None:
    _quick(history_api)
    _quick(history_api, origin="restore_protection")
    with Session(history_api.engine) as session:
        session.execute(update(Project).where(Project.id == 11).values(deleted_at=datetime(2026, 12, 1)))
        session.execute(
            update(DesignQuickStatus)
            .where(DesignQuickStatus.project_id == 11)
            .values(
                capture_status="failed_storage", cleanup_status="cleanup_suspended", cleanup_reason="latest_unusable"
            )
        )
        session.execute(insert(DesignQuickStatus).values(key="round", round_status="completed"))
        session.commit()
    response = _get(history_api, STATUS)
    assert response.status_code == 200
    row = response.json()["items"][0]
    assert row["capture_status"] == "failed_storage" and row["cleanup_status"] == "cleanup_suspended"
    assert row["lifecycle"] == "recycled"
    assert row["origins"]["scheduled"]["count"] == 1
    assert row["origins"]["restore_protection"]["stored_bytes"] > 0
    assert response.json()["round"]["status"] == "completed"
    assert _get(history_api).status_code == 404


def test_should_expose_only_file_policy_defaults_without_enabling_capture(history_api: ArchiveApi) -> None:
    response = _get(history_api, POLICY)
    assert response.status_code == 200
    assert response.json() == {
        "age": {"enabled": True, "days": 7},
        "size": {"enabled": False, "bytes": None},
        "interval_seconds": 300,
    }
    assert history_api.client.put(POLICY, headers=history_api.admin, json={}).status_code == 422
    assert history_api.client.post(POLICY, headers=history_api.admin, json={}).status_code == 405


@pytest.mark.parametrize("path", [HISTORY, STATUS, POLICY])
def test_should_take_a_physical_snapshot_before_auth_and_never_write(history_api: ArchiveApi, path: str) -> None:
    statements: list[str] = []

    def observe(_c: Any, _cur: Any, sql: str, *_args: Any) -> None:
        statements.append(sql.strip().upper())

    event.listen(history_api.engine, "before_cursor_execute", observe)
    try:
        response = _get(history_api, path)
    finally:
        event.remove(history_api.engine, "before_cursor_execute", observe)
    assert response.status_code == 200
    assert statements[0] == "BEGIN"
    assert not any(sql.startswith(("INSERT", "UPDATE", "DELETE", "REPLACE", "VACUUM")) for sql in statements)
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("change,expected", [("role", 403), ("auth_version", 401), ("recycle", 404)])
def test_should_reauthorize_after_wal_lease_admission_changes(
    wal_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch, change: str, expected: int
) -> None:
    original = routes.project_history_access

    @contextmanager
    def interleave(project_id: int) -> Iterator[None]:
        with Session(wal_api.engine) as session:
            if change == "recycle":
                session.execute(update(Project).where(Project.id == 11).values(deleted_at=datetime(2026, 12, 1)))
            else:
                values = {"is_admin": False} if change == "role" else {"auth_version": 1}
                session.execute(update(User).where(User.id == 1).values(**values))
            session.commit()
        with original(project_id):
            yield

    monkeypatch.setattr(routes, "project_history_access", interleave)
    response = _get(wal_api)
    assert response.status_code == expected
    with routes.project_history_removal(11):
        pass


def test_should_not_treat_other_project_id_overlap_as_a_local_collision(history_api: ArchiveApi) -> None:
    formal = _create(history_api).json()["id"]
    _other_project(history_api)
    with patch("src.services.design_quick_storage_service.uuid4") as mint:
        mint.return_value.hex = formal
        _quick(history_api, project_id=12)
    response = _get(history_api)
    assert response.status_code == 200
    assert response.json()["formal_total"] == 1 and response.json()["quick_total"] == 0


def test_should_preserve_exact_original_verification_in_mixed_comparison(history_api: ArchiveApi) -> None:
    from src.services.design_snapshot_service import SnapshotError

    formal, quick = _create(history_api).json()["id"], _quick(history_api)
    error = SnapshotError("合成原件损坏", "BASELINE_INTEGRITY_FAILED", 500)
    with patch("src.services.design_baseline_storage_service.read_original", side_effect=error):
        response = _get(history_api, HISTORY + "/comparison", params={"before_id": formal, "after_id": quick})
    assert response.status_code == 500
    assert response.json()["code"] == "BASELINE_INTEGRITY_FAILED"


@pytest.mark.parametrize("path", [HISTORY, HISTORY + "/" + "f" * 32, STATUS, POLICY])
def test_should_not_disclose_values_from_duplicate_unknown_or_oversize_query(
    history_api: ArchiveApi, path: str
) -> None:
    response = _get(history_api, path + "?unexpected=synthetic-private-value")
    assert response.status_code == 422
    assert "synthetic-private-value" not in response.text
    assert _get(history_api, path + "?unexpected=" + "x" * 4097).status_code == 413


def test_should_keep_unknown_comparison_hash_a_definite_read_only_conflict(history_api: ArchiveApi) -> None:
    first, second = _quick(history_api), _quick(history_api)
    response = _get(
        history_api, HISTORY + "/comparison", params={"before_id": first, "after_id": second, "result_hash": "0" * 64}
    )
    assert response.status_code == 409
    assert response.json()["code"] == "COMPARISON_RESULT_CHANGED"


def test_should_report_unowned_capacity_and_the_persisted_highwater(history_api: ArchiveApi) -> None:
    _quick(history_api, created_at=datetime(2020, 1, 1))
    with Session(history_api.engine) as session:
        session.execute(update(Project).where(Project.id == 11).values(owner_id=None))
        expected = session.scalar(select(DesignQuickSnapshot.stored_bytes).where(DesignQuickSnapshot.project_id == 11))
        session.commit()
    response = _get(history_api, STATUS)
    row = response.json()["items"][0]
    assert row["lifecycle"] == "unowned" and row["last_capture_seq"] == 1
    assert row["origins"]["scheduled"]["stored_bytes"] == expected
    assert row["origins"]["scheduled"]["past_age_count"] == 1
    assert row["capture_status"] is None and row["cleanup_status"] is None
    assert row["recorded"] is True  # The allocator persisted highwater, not a job outcome.
    assert row["checked_at"] is None and row["last_captured_at"] is None


@pytest.mark.parametrize("disabled", [True, False])
def test_should_report_disabled_or_underflowing_age_without_loading_payload(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch, disabled: bool
) -> None:
    from src.config import DesignHistoryConfig

    _quick(history_api)
    changed = history_api.config.model_copy(
        update={
            "design_history": DesignHistoryConfig.model_validate(
                {"quick": {"age": {"enabled": not disabled, "days": 10**12}}}
            )
        }
    )
    monkeypatch.setattr(routes, "get_config", lambda: changed)
    statements: list[str] = []

    def observe(_c: Any, _cur: Any, sql: str, *_args: Any) -> None:
        statements.append(sql.lower())

    event.listen(history_api.engine, "before_cursor_execute", observe)
    try:
        response = _get(history_api, STATUS)
    finally:
        event.remove(history_api.engine, "before_cursor_execute", observe)
    assert response.status_code == 200
    selected = "\n".join(sql for sql in statements if sql.lstrip().startswith("select"))
    assert ".payload" not in selected
    age_count = response.json()["items"][0]["origins"]["scheduled"]["past_age_count"]
    assert age_count is None if disabled else age_count == 0


def test_should_authorize_before_disclosing_exclusive_history_busy_state(history_api: ArchiveApi) -> None:
    with routes.project_history_removal(11):
        response = history_api.client.get(HISTORY, headers=history_api.owner)
        assert response.status_code == 403
        assert _get(history_api).status_code == 409
    assert _get(history_api).status_code == 200


@pytest.mark.parametrize("scenario", ["detail", "comparison"])
def test_should_make_no_design_or_history_writes_during_validated_payload_reads(
    history_api: ArchiveApi, scenario: str
) -> None:
    first, second = _quick(history_api), _quick(history_api)
    statements: list[str] = []

    def observe(_c: Any, _cur: Any, sql: str, *_args: Any) -> None:
        statements.append(sql.strip().upper())

    event.listen(history_api.engine, "before_cursor_execute", observe)
    try:
        path = HISTORY + ("/comparison" if scenario == "comparison" else "/" + first)
        params = {"before_id": first, "after_id": second} if scenario == "comparison" else {}
        response = _get(history_api, path, params=params)
    finally:
        event.remove(history_api.engine, "before_cursor_execute", observe)
    assert response.status_code == 200
    assert not any(sql.startswith(("INSERT", "UPDATE", "DELETE", "REPLACE", "VACUUM")) for sql in statements)


@pytest.mark.parametrize("foreign_side", ["before_id", "after_id"])
def test_should_not_distinguish_foreign_and_missing_comparison_records(
    history_api: ArchiveApi, foreign_side: str
) -> None:
    local = _quick(history_api)
    _other_project(history_api)
    foreign = _quick(history_api, project_id=12)
    responses = []
    for target in (foreign, "f" * 32):
        params = {"before_id": local, "after_id": local, foreign_side: target}
        responses.append(_get(history_api, HISTORY + "/comparison", params=params))
    assert all(response.status_code == 404 for response in responses)
    assert responses[0].json() == responses[1].json()
    assert responses[0].json()["code"] == "COMPARISON_RECORD_NOT_FOUND"
    assert all(response.headers["Cache-Control"] == "no-store" for response in responses)


@pytest.mark.parametrize("path", [STATUS, POLICY])
@pytest.mark.parametrize("change,expected", [("role", 403), ("auth_version", 401)])
def test_should_reauthorize_global_reads_after_discarding_the_preflight_snapshot(
    wal_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch, path: str, change: str, expected: int
) -> None:
    original = routes.access.begin_snapshot
    calls = 0

    def interleave(session: Session, *, write: bool) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            assert not session.in_transaction()
            with Session(wal_api.engine) as writer:
                values = {"is_admin": False} if change == "role" else {"auth_version": 1}
                writer.execute(update(User).where(User.id == 1).values(**values))
                writer.commit()
        original(session, write=write)

    monkeypatch.setattr(routes.access, "begin_snapshot", interleave)
    response = _get(wal_api, path)
    assert calls == 2
    assert response.status_code == expected
    assert response.headers["Cache-Control"] == "no-store"
    assert "items" not in response.json() and "age" not in response.json()


@pytest.mark.parametrize("origin", ["scheduled", "restore_protection"])
def test_should_count_only_timestamps_strictly_before_the_utc_age_cutoff(history_api: ArchiveApi, origin: str) -> None:
    now = datetime(2026, 12, 1, 12, 0, 0, 123456)
    cutoff = now - timedelta(days=7)
    for delta in (-1, 0, 1):
        _quick(history_api, origin=origin, created_at=cutoff + timedelta(microseconds=delta))
    with patch("src.services.design_quick_reader.datetime") as clock:
        clock.utcnow.return_value = now
        response = _get(history_api, STATUS)
    assert response.status_code == 200
    statistics = response.json()["items"][0]["origins"][origin]
    assert statistics["count"] == 3
    assert statistics["past_age_count"] == 1


@pytest.mark.parametrize("path", [HISTORY, STATUS])
def test_should_accept_the_maximum_sqlite_offset_and_return_an_empty_page(history_api: ArchiveApi, path: str) -> None:
    _quick(history_api)
    response = _get(history_api, path, params={"offset": 2**63 - 1})
    assert response.status_code == 200
    assert response.json()["items"] == []
    assert response.json()["total"] == 1
    assert response.json()["offset"] == 2**63 - 1


def test_should_not_treat_a_persisted_round_row_as_a_success_outcome(history_api: ArchiveApi) -> None:
    with Session(history_api.engine) as session:
        session.execute(insert(DesignQuickStatus).values(key="round"))
        session.commit()
    response = _get(history_api, STATUS)
    assert response.status_code == 200
    assert response.json()["round"] == {"recorded": True, "status": None, "checked_at": None}
    assert response.json()["automatic_capture_available"] is False
