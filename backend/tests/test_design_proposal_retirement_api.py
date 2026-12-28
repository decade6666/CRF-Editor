"""C6 S3b-1 expired-proposal retirement: current-admin, bounded, audited and design-neutral."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from sqlalchemy import event, insert, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from src.agent_dependencies import AgentToolError
from src.config import AppConfig
from src.models.agent_access import AgentAuditEvent, AgentCredential, AgentOperation
from src.models.design_quick import DesignQuickSnapshot, DesignQuickStatus
from src.models.project import Project
from src.models.user import User
from src.schemas.agent_tools import ApplySharedDefinitionChangeInput
from src.services import agent_access_service, agent_shared_change_service
from src.services import design_proposal_retirement_service as retirement
from src.services import design_restore_preview_service as preview
from src.services.agent_state_service import compute_project_fingerprint
from src.services.auth_service import create_access_token
from src.services.design_baseline_access_service import AdminArchiveScope
from src.services.design_baseline_state_service import c6_heavy_slot, project_history_access, project_history_removal
from src.services.design_revision_service import read_design_revision
from src.services.design_snapshot_service import SnapshotError, capture_project_design
from test_design_baselines import ArchiveApi, api  # noqa: F401  (fixture)
from test_design_quick_cleanup_preview_api import _sql
from test_design_quick_history_api import _other_project, _quick, history_api  # noqa: F401  (fixture)
from test_design_restore_preview_api import _execute, _preview, _proposals, _reviews
from tests.quick_capture_helpers import PROJECT, QuickDb, hold_writer, quick_db, release_writer  # noqa: F401

pytestmark = pytest.mark.integration

RETIRE = "/api/admin/projects/{project_id}/quick-history/proposal-retirement"
BODY_REFUSAL = "过期提案作废请求格式不正确，请提交空请求体"
CONTROL_LIMIT = 64 * 1024
NOW = datetime(2026, 12, 3, 12, 0, 0)
CUTOFF = NOW - timedelta(hours=2)
LONG_EXPIRED = NOW - timedelta(hours=3)
RECENTLY_EXPIRED = NOW - timedelta(hours=1)
LIVE = NOW + timedelta(minutes=10)
OLD = datetime(2026, 1, 1)
SUMMARY = '{"admin_id":1,"admin_username":"synthetic-archive-admin","reason":"expired_retire"}'
AUDIT_FIELDS = (
    "credential_id",
    "project_id",
    "operation_id",
    "actor_user_id",
    "tool_name",
    "result_code",
    "summary_json",
)


class _Clock(datetime):
    """The retirement module's ``datetime``: its local ``now()`` is the fixed NOW."""

    @classmethod
    def now(cls, tz: Any = None) -> datetime:  # type: ignore[override]
        assert tz is None
        return NOW


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(retirement, "datetime", _Clock)


def _retire(
    api: ArchiveApi, *, project_id: int = 11, headers: dict[str, str] | None = None, **kwargs: Any
) -> httpx.Response:
    if "json" not in kwargs and "content" not in kwargs:
        kwargs["json"] = {}
    return api.client.post(
        RETIRE.format(project_id=project_id),
        headers=api.admin if headers is None else headers,
        **kwargs,
    )


def _operations(api: ArchiveApi) -> dict[int, dict[str, Any]]:
    table = AgentOperation.__table__
    with api.engine.connect() as connection:
        return {row["id"]: dict(row) for row in connection.execute(select(table).order_by(table.c.id)).mappings()}


def _audits(api: ArchiveApi) -> list[dict[str, Any]]:
    table = AgentAuditEvent.__table__
    with api.engine.connect() as connection:
        return [dict(row) for row in connection.execute(select(table).order_by(table.c.id)).mappings()]


def _states(api: ArchiveApi) -> dict[int, str | None]:
    return {identity: row["approval_state"] for identity, row in _operations(api).items()}


def _sql_now(api: ArchiveApi) -> str:
    with api.engine.connect() as connection:
        return connection.execute(text("SELECT CURRENT_TIMESTAMP")).scalar_one()


def _raw_updated_at(api: ArchiveApi) -> dict[int, str]:
    """The stored text, bypassing the DateTime type."""
    with api.engine.connect() as connection:
        return dict(connection.execute(text("SELECT id, updated_at FROM agent_operation")).all())


def _second_credential(api: ArchiveApi) -> int:
    """Another project-11 credential, so each audit row must carry its own operation's credential."""
    with Session(api.engine) as session:
        credential = AgentCredential(
            project_id=11,
            owner_id=2,
            name="synthetic-retirement-agent-2",
            token_hash="9" * 64,
            permission="read_write",
            expires_at=datetime(2027, 1, 1),
        )
        session.add(credential)
        session.commit()
        return credential.id


@contextmanager
def _sql_and_commits(api: ArchiveApi) -> Iterator[list[str]]:
    """``_sql`` plus a ``"commit"`` entry for each connection COMMIT, in statement order."""
    with _sql(api) as statements:

        def committed(_connection: Any) -> None:
            statements.append("commit")

        event.listen(api.engine, "commit", committed)
        try:
            yield statements
        finally:
            event.remove(api.engine, "commit", committed)


def _design_state(api: ArchiveApi) -> tuple[Any, ...]:
    """Everything design-related a retirement must leave unchanged."""
    with Session(api.engine) as session:
        return (
            read_design_revision(session, 11),
            capture_project_design(session, 11).content_hash,
            compute_project_fingerprint(session, 11),
            session.execute(select(DesignQuickSnapshot.__table__).order_by(DesignQuickSnapshot.id)).all(),
            session.execute(select(DesignQuickStatus.__table__).order_by(DesignQuickStatus.key)).all(),
        )


def _before_writer(monkeypatch: pytest.MonkeyPatch, action: Callable[[], None]) -> None:
    """Run ``action`` after the preflight rolled back and before the retirement writer begins."""
    begin = retirement.begin_writer

    def interleaved(*args: Any, **kwargs: Any) -> Any:
        action()
        return begin(*args, **kwargs)

    monkeypatch.setattr(retirement, "begin_writer", interleaved)


@pytest.mark.parametrize("identity,expected", [("anonymous", 401), ("agent", 401), ("owner", 403)])
def test_should_authorize_before_any_disclosure(history_api: ArchiveApi, identity: str, expected: int) -> None:
    _proposals(history_api, [{"expires_at": LONG_EXPIRED}])
    headers = {"anonymous": {}, "agent": {"Authorization": "Bearer crf_agent_synthetic"}, "owner": history_api.owner}
    before = _operations(history_api)

    response = _retire(history_api, headers=headers[identity])

    assert response.status_code == expected
    assert "code" not in response.json()
    assert response.headers["Cache-Control"] == "no-store"
    assert _operations(history_api) == before and _audits(history_api) == []


@pytest.mark.parametrize("recycled", [False, True])
def test_should_refuse_a_missing_or_recycled_project(history_api: ArchiveApi, recycled: bool) -> None:
    if recycled:
        with Session(history_api.engine) as session:
            session.add(Project(id=12, name="回收项目", version="1", owner_id=2, deleted_at=datetime(2026, 11, 30)))
            session.commit()
        _proposals(history_api, [{"project_id": 12, "expires_at": LONG_EXPIRED}])
    before = _operations(history_api)

    response = _retire(history_api, project_id=12)

    assert response.status_code == 404
    assert "code" not in response.json()
    assert _operations(history_api) == before and _audits(history_api) == []


def test_should_reject_each_long_expired_proposal_and_audit_it_without_touching_other_columns(
    history_api: ArchiveApi,
) -> None:
    # Equal keys in every row: an executemany takes its columns from the first parameter set.
    # The live row has the lowest id, so an UPDATE that lost its predicate would reject it too.
    base = {"approved_by": None, "approved_at": None, "updated_at": OLD}
    other = _second_credential(history_api)
    live, *retired = _proposals(
        history_api,
        [
            {**base, "expires_at": LIVE},
            {**base, "expires_at": LONG_EXPIRED, "credential_id": other},
            {**base, "expires_at": None},
            {**base, "expires_at": LONG_EXPIRED, "approval_state": "approved", "approved_by": 2, "approved_at": OLD},
        ],
    )
    before = _operations(history_api)
    assert (before[retired[2]]["approval_state"], before[retired[2]]["approved_by"]) == ("approved", 2)
    assert len({before[identity]["credential_id"] for identity in retired}) == 2
    start = _sql_now(history_api)

    response = _retire(history_api)

    end = _sql_now(history_api)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {"retired": 3, "remaining": 0, "proposal_count": 1}
    after, raw = _operations(history_api), _raw_updated_at(history_api)
    changed = {"approval_state", "updated_at"}
    for identity in retired:
        assert after[identity]["approval_state"] == "rejected"
        # SQLite's CURRENT_TIMESTAMP text, as the ORM onupdate writes it: UTC and whole seconds.
        assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", raw[identity]) and start <= raw[identity] <= end
        assert {key: value for key, value in after[identity].items() if key not in changed} == {
            key: value for key, value in before[identity].items() if key not in changed
        }
    assert after[live] == before[live]
    assert [tuple(row[key] for key in AUDIT_FIELDS) for row in _audits(history_api)] == [
        (before[identity]["credential_id"], 11, identity, None, "shared_change.expired_retire", "rejected", SUMMARY)
        for identity in retired
    ]


@pytest.mark.parametrize(
    "spec,proposal_count",
    [
        ({"change_kind": "local_edit"}, 0),
        ({"change_kind": None}, 0),
        ({"approval_state": "rejected"}, 0),
        ({"approval_state": None}, 0),
        ({"after_fingerprint": "f" * 64}, 0),
        ({"expires_at": RECENTLY_EXPIRED}, 1),
        ({"expires_at": LIVE}, 1),
        ({"project_id": 12}, 0),
    ],
    ids=["other-kind", "no-kind", "rejected", "no-state", "applied", "within-margin", "live", "other-project"],
)
def test_should_leave_rows_outside_the_long_expired_restore_set_untouched(
    history_api: ArchiveApi, spec: dict[str, Any], proposal_count: int
) -> None:
    if spec.get("project_id") == 12:
        _other_project(history_api)
    _proposals(history_api, [{"expires_at": LONG_EXPIRED, **spec}])
    before = _operations(history_api)

    response = _retire(history_api)

    assert response.json() == {"retired": 0, "remaining": 0, "proposal_count": proposal_count}
    assert _operations(history_api) == before and _audits(history_api) == []


def test_should_retire_exactly_at_the_cutoff_but_not_one_microsecond_later(history_api: ArchiveApi) -> None:
    at, after = _proposals(history_api, [{"expires_at": CUTOFF}, {"expires_at": CUTOFF + timedelta(microseconds=1)}])

    response = _retire(history_api)

    assert response.json() == {"retired": 1, "remaining": 0, "proposal_count": 1}
    assert _states(history_api) == {at: "rejected", after: "pending"}


def test_should_retire_at_most_5000_lowest_ids_and_report_the_rest(history_api: ArchiveApi) -> None:
    # The highest id expired earliest, so an expiry order would retire it in the first batch.
    specs = [{"expires_at": LONG_EXPIRED}] * 5000 + [{"expires_at": LONG_EXPIRED - timedelta(days=30)}]
    ids = _proposals(history_api, specs + [{"expires_at": LIVE}] * 2)

    first = _retire(history_api)

    assert first.json() == {"retired": 5000, "remaining": 1, "proposal_count": 3}
    assert {identity for identity, state in _states(history_api).items() if state == "rejected"} == set(ids[:5000])
    second = _retire(history_api)
    assert second.json() == {"retired": 1, "remaining": 0, "proposal_count": 2}
    assert [row["operation_id"] for row in _audits(history_api)] == ids[:5001]


def test_should_cap_both_counts_at_5001(history_api: ArchiveApi) -> None:
    _proposals(history_api, [{"expires_at": LONG_EXPIRED}] * 10_002)

    response = _retire(history_api)

    assert response.json() == {"retired": 5000, "remaining": 5001, "proposal_count": 5001}


def test_should_retire_in_one_writer_and_read_both_counts_before_its_one_commit(history_api: ArchiveApi) -> None:
    _proposals(history_api, [{"expires_at": LONG_EXPIRED}, {"expires_at": LONG_EXPIRED}])

    with _sql_and_commits(history_api) as statements:
        response = _retire(history_api)

    assert response.json()["retired"] == 2
    writer = statements.index("begin immediate")
    mutations = [
        (position, sql.split()[:3])
        for position, sql in enumerate(statements)
        if sql.lstrip().startswith(("delete", "update", "insert", "replace"))
    ]
    assert [words for _position, words in mutations] == [
        ["update", "agent_operation", "set"],
        ["insert", "into", "agent_audit_event"],
    ]
    assert all(position > writer for position, _words in mutations)
    assert statements.count("begin immediate") == 1
    counts = [position for position, sql in enumerate(statements) if sql.lstrip().startswith("select count(*)")]
    assert len(counts) == 2 and statements.count("commit") == 1
    assert mutations[-1][0] < counts[0] and counts[-1] < statements.index("commit")


def test_should_write_nothing_when_nothing_is_long_expired(history_api: ArchiveApi) -> None:
    _proposals(history_api, [{"expires_at": RECENTLY_EXPIRED}, {"expires_at": LIVE}])
    before = _operations(history_api)

    with _sql_and_commits(history_api) as statements:
        response = _retire(history_api)

    assert response.json() == {"retired": 0, "remaining": 0, "proposal_count": 2}
    assert not [sql for sql in statements if sql.lstrip().startswith(("delete", "update", "insert", "replace"))]
    assert "commit" not in statements
    assert _operations(history_api) == before and _audits(history_api) == []


def test_should_leave_design_revision_fingerprint_and_quick_history_unchanged(history_api: ArchiveApi) -> None:
    _quick(history_api)
    _proposals(history_api, [{"expires_at": LONG_EXPIRED}])
    before = _design_state(history_api)

    response = _retire(history_api)

    assert response.json()["retired"] == 1
    assert _design_state(history_api) == before


def test_should_make_a_pinned_review_stale(history_api: ArchiveApi) -> None:
    target = _quick(history_api)
    _proposals(history_api, [{"expires_at": LONG_EXPIRED}])
    assert _preview(history_api, target).status_code == 200

    response = _retire(history_api)

    assert response.json()["retired"] == 1
    with Session(history_api.engine) as session:
        current = preview.retirable_proposal_ids(session, 11)
    [review] = _reviews(history_api)
    assert current == () and review["proposal_count"] == 1
    assert review["proposal_digest"] != preview.proposal_set_digest(current)


def test_should_keep_a_retired_proposal_rejected_for_owner_and_agent_with_a_clock_moved_back(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    approved, pending = _proposals(
        history_api,
        [
            {"expires_at": LONG_EXPIRED, "approval_state": "approved", "approved_by": 2, "approved_at": OLD},
            {"expires_at": LONG_EXPIRED, "approved_by": None, "approved_at": None},
        ],
    )
    assert _retire(history_api).json()["retired"] == 2

    class _Earlier(datetime):
        """A clock stepped back to before the expiry: only the rejection can refuse now."""

        @classmethod
        def now(cls, tz: Any = None) -> datetime:  # type: ignore[override]
            return LONG_EXPIRED - timedelta(minutes=5)

    monkeypatch.setattr(agent_access_service, "datetime", _Earlier)
    monkeypatch.setattr(agent_shared_change_service, "datetime", _Earlier)
    with Session(history_api.engine) as session:
        project, owner = session.get(Project, 11), session.get(User, 2)
        credential = session.scalars(select(AgentCredential).where(AgentCredential.project_id == 11)).one()
        with pytest.raises(AgentToolError) as decided:
            agent_access_service.decide_change(session, project, owner, pending, True, None)
        with pytest.raises(AgentToolError) as applied:
            agent_shared_change_service.apply_shared_definition_change(
                session, credential, project, ApplySharedDefinitionChangeInput(project_id=11, change_id=approved)
            )

    assert (decided.value.status_code, decided.value.domain_code) == (409, "APPROVAL_REJECTED")
    assert (applied.value.status_code, applied.value.domain_code) == (409, "APPROVAL_REJECTED")


def test_should_refuse_write_free_while_an_exclusive_removal_holds_the_project(history_api: ArchiveApi) -> None:
    _proposals(history_api, [{"expires_at": LONG_EXPIRED}])
    before = _operations(history_api)

    with project_history_removal(11):
        response = _retire(history_api)

    assert response.status_code == 409
    assert response.json()["code"] == "BASELINE_BUSY"
    assert _operations(history_api) == before and _audits(history_api) == []


@pytest.mark.parametrize("hold", ["slot", "reader"])
def test_should_not_wait_for_the_heavy_slot_or_a_shared_reader(history_api: ArchiveApi, hold: str) -> None:
    _proposals(history_api, [{"expires_at": LONG_EXPIRED}])
    held = c6_heavy_slot() if hold == "slot" else project_history_access(11)

    with held:
        response = _retire(history_api)

    assert response.status_code == 200
    assert response.json()["retired"] == 1


@pytest.mark.parametrize(
    "statement,status",
    [
        ('UPDATE "user" SET is_admin=0 WHERE id=1', 403),
        ("UPDATE project SET deleted_at=CURRENT_TIMESTAMP WHERE id=11", 404),
    ],
)
def test_should_reauthorize_under_the_writer(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch, statement: str, status: int
) -> None:
    _proposals(history_api, [{"expires_at": LONG_EXPIRED}])
    before = _operations(history_api)
    _before_writer(monkeypatch, lambda: _execute(history_api, statement))

    response = _retire(history_api)

    assert response.status_code == status
    assert _operations(history_api) == before and _audits(history_api) == []


def test_should_not_report_a_non_busy_writer_start_failure_as_busy(history_api: ArchiveApi) -> None:
    _proposals(history_api, [{"expires_at": LONG_EXPIRED}])
    begin = preview.begin_snapshot

    def failing_writer(session: Session, *, write: bool) -> None:
        if not write:
            begin(session, write=write)
            return
        session.connection()  # The session transaction is open, as when BEGIN IMMEDIATE itself fails.
        raise OperationalError("BEGIN IMMEDIATE", {}, Exception("synthetic disk I/O error"))

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(preview, "begin_snapshot", failing_writer)
        response = _retire(history_api)

    assert response.status_code == 500
    assert response.json()["code"] == "PROPOSAL_RETIREMENT_FAILED"
    assert "BASELINE_BUSY" not in response.text and "synthetic" not in response.text
    assert _audits(history_api) == []
    assert _retire(history_api).json()["retired"] == 1


@pytest.mark.parametrize(
    "fault,message",
    [
        ("guard", "Expired proposal retirement guard failed project_id=11 selected=3 changed=2"),
        ("audit", "Expired proposal retirement failed project_id=11 actor_user_id=1 exception=IntegrityError"),
        ("commit", "Expired proposal retirement failed project_id=11 actor_user_id=1 exception=OperationalError"),
    ],
    ids=["guard", "audit", "commit"],
)
def test_should_roll_back_everything_when_a_batch_fails(
    history_api: ArchiveApi, caplog: pytest.LogCaptureFixture, fault: str, message: str
) -> None:
    *_expired, live = _proposals(
        history_api, [{"expires_at": LONG_EXPIRED}, {"expires_at": LONG_EXPIRED}, {"expires_at": LIVE}]
    )
    before = _operations(history_api)
    caplog.set_level(logging.INFO, logger=retirement.__name__)

    with pytest.MonkeyPatch.context() as patch:
        if fault == "guard":
            select_batch = retirement._select_batch
            # A selected row the guarded UPDATE cannot match. It exists, so only the guard (not a
            # foreign key on the audit insert) can refuse the batch.
            stray = SimpleNamespace(id=live, credential_id=before[live]["credential_id"])
            patch.setattr(retirement, "_select_batch", lambda *args: [*select_batch(*args), stray])
        elif fault == "audit":
            refusal = (
                "CREATE TEMP TRIGGER synthetic_audit_refusal BEFORE INSERT ON main.agent_audit_event "
                "BEGIN SELECT RAISE(ABORT,'synthetic refusal'); END"
            )
            _execute(history_api, refusal)
        else:

            def failing_commit(_session: Session) -> None:
                raise OperationalError("COMMIT", {}, Exception("synthetic disk I/O error"))

            patch.setattr(Session, "commit", failing_commit)
        try:
            response = _retire(history_api)
        finally:
            _execute(history_api, "DROP TRIGGER IF EXISTS temp.synthetic_audit_refusal")

    assert response.status_code == 500
    assert response.json()["code"] == "PROPOSAL_RETIREMENT_FAILED"
    assert "synthetic" not in response.text
    assert _operations(history_api) == before and _audits(history_api) == []
    records = [record for record in caplog.records if record.name == retirement.__name__]
    assert [(record.levelno, record.getMessage()) for record in records] == [(logging.ERROR, message)]
    assert "synthetic" not in caplog.text


def test_should_log_ids_and_counts_but_no_names(history_api: ArchiveApi, caplog: pytest.LogCaptureFixture) -> None:
    _proposals(history_api, [{"expires_at": LONG_EXPIRED}])
    caplog.set_level(logging.INFO, logger=retirement.__name__)

    response = _retire(history_api)

    assert response.status_code == 200
    records = [record for record in caplog.records if record.name == retirement.__name__]
    assert [record.getMessage() for record in records] == [
        "Expired proposals retired project_id=11 actor_user_id=1 retired=1 remaining=0 proposal_count=0"
    ]
    assert "synthetic-archive-admin" not in caplog.text


@pytest.mark.parametrize(
    "body,detail",
    [
        ({"json": {"confirm": True}}, BODY_REFUSAL),
        ({"json": []}, BODY_REFUSAL),
        ({"json": None}, BODY_REFUSAL),
        ({"content": b""}, BODY_REFUSAL),
        ({"content": b"{"}, BODY_REFUSAL),
        ({"content": b"{}", "params": {"unexpected": "1"}}, "历史查询参数无效，请检查分页或筛选范围"),
    ],
)
def test_should_accept_only_an_empty_closed_body(history_api: ArchiveApi, body: dict[str, Any], detail: str) -> None:
    _proposals(history_api, [{"expires_at": LONG_EXPIRED}])
    if "content" in body:
        body = {**body, "headers": {**history_api.admin, "Content-Type": "application/json"}}
    before = _operations(history_api)

    response = _retire(history_api, **body)

    assert response.status_code == 422
    assert response.json() == {"detail": detail}
    assert _operations(history_api) == before and _audits(history_api) == []


@pytest.mark.parametrize("size,status", [(CONTROL_LIMIT, 200), (CONTROL_LIMIT + 1, 413)])
def test_should_cap_the_body_at_the_64_kib_control_limit(history_api: ArchiveApi, size: int, status: int) -> None:
    headers = {**history_api.admin, "Content-Type": "application/json"}

    response = _retire(history_api, content=b"{}" + b" " * (size - 2), headers=headers)

    assert response.status_code == status
    if status == 413:
        assert response.json()["code"] == "BASELINE_LIMIT_EXCEEDED"


def _wal_scope(session: Session) -> AdminArchiveScope:
    token = create_access_token(1, "synthetic-quick-admin", 0)
    return AdminArchiveScope(session, 1, "synthetic-quick-admin", AppConfig(), token, PROJECT)


def _wal_rows(db: QuickDb) -> tuple[list[Any], list[Any]]:
    with db.engine.connect() as connection:
        return (
            connection.execute(select(AgentOperation.__table__).order_by(AgentOperation.id)).all(),
            connection.execute(select(AgentAuditEvent.__table__)).all(),
        )


def test_should_refuse_write_free_when_another_connection_holds_the_writer(raw_client: Any, quick_db: QuickDb) -> None:
    with Session(quick_db.engine) as session:
        credential = AgentCredential(
            project_id=PROJECT,
            owner_id=2,
            name="synthetic-retirement-agent",
            token_hash="8" * 64,
            permission="read_write",
            expires_at=datetime(2027, 1, 1),
        )
        session.add(credential)
        session.commit()
        credential_id = credential.id
    with quick_db.engine.begin() as connection:
        connection.execute(
            insert(AgentOperation.__table__),
            [
                {
                    "credential_id": credential_id,
                    "project_id": PROJECT,
                    "request_id": "synthetic-retirement-0",
                    "tool_name": "crf_preview_shared_definition_change",
                    "input_digest": "0" * 64,
                    "status": "done",
                    "change_kind": "shared_definition",
                    "approval_state": "pending",
                    "after_fingerprint": None,
                    "expires_at": LONG_EXPIRED,
                }
            ],
        )
    before = _wal_rows(quick_db)
    holder = hold_writer(quick_db.path)
    try:
        with Session(quick_db.engine) as session, pytest.raises(SnapshotError) as caught:
            retirement.retire_expired_proposals(_wal_scope(session))
    finally:
        release_writer(holder)

    assert (caught.value.code, caught.value.status_code) == ("BASELINE_BUSY", 409)
    assert caught.value.__context__ is None
    assert _wal_rows(quick_db) == before
    with Session(quick_db.engine) as session:
        assert retirement.retire_expired_proposals(_wal_scope(session)) == {
            "retired": 1,
            "remaining": 0,
            "proposal_count": 0,
        }
