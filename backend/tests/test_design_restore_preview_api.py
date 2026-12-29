"""C6 S3a-2 restore preview: current-admin, quick-only, read-phase diff and one short review pin."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from sqlalchemy import insert, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from src.models.agent_access import AgentCredential, AgentOperation
from src.models.design_quick import DesignQuickReview, DesignQuickSnapshot, DesignQuickStatus
from src.models.form import Form
from src.models.form_field import FormField
from src.models.project import Project
from src.models.visit_form import VisitForm
from src.services import design_comparison_service as comparison
from src.services import design_restore_preview_service as preview
from src.services.agent_state_service import compute_project_fingerprint
from src.services import design_baseline_state_service as baseline_state
from src.services.design_baseline_access_service import begin_snapshot
from src.services.design_baseline_state_service import c6_heavy_slot, project_history_removal
from src.services.design_comparison_service import IDENTITY_WARNING, UNAVAILABLE_WARNING
from src.services.design_quick_reader import decode_stored_quick_design
from src.services.design_restore_plan import TABLES, RestorePlan, build_restore_plan
from src.services.design_revision_service import read_design_revision
from src.services.design_snapshot_service import SnapshotError, capture_project_design
from test_design_baselines import ArchiveApi, _create, api
from test_design_quick_cleanup_preview_api import _sql
from test_design_quick_history_api import _other_project, _quick, history_api

pytestmark = pytest.mark.integration

PREVIEW = "/api/admin/projects/{project_id}/quick-history/{target}/restore-preview"
EXCLUSIONS = [
    "list_position",
    "logo_and_files",
    "owner_and_lifecycle",
    "browser_local_layout_and_drafts",
    "online_state",
]
CONTROL_LIMIT = 64 * 1024
BODY_REFUSAL = "恢复预览请求格式不正确，请检查快照编号并提交空请求体"


@pytest.fixture(autouse=True)
def _short_manual_slot_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(baseline_state, "MANUAL_SLOT_WAIT_SECONDS", 0.05)


def _preview(
    api: ArchiveApi, target: str, *, project_id: int = 11, headers: dict[str, str] | None = None, **kwargs: Any
) -> httpx.Response:
    if "json" not in kwargs and "content" not in kwargs:
        kwargs["json"] = {}
    return api.client.post(
        PREVIEW.format(project_id=project_id, target=target),
        headers=api.admin if headers is None else headers,
        **kwargs,
    )


def _execute(api: ArchiveApi, statement: str, **params: Any) -> None:
    with api.engine.begin() as connection:
        connection.execute(text(statement), params)


def _reviews(api: ArchiveApi) -> list[dict[str, Any]]:
    table = DesignQuickReview.__table__
    with api.engine.connect() as connection:
        statement = select(table).order_by(table.c.created_at, table.c.id)
        return [dict(row) for row in connection.execute(statement).mappings()]


def _state(api: ArchiveApi) -> tuple[Any, ...]:
    """Everything a preview must leave unchanged apart from its own review rows."""
    with Session(api.engine) as session:
        return (
            read_design_revision(session, 11),
            capture_project_design(session, 11).content_hash,
            compute_project_fingerprint(session, 11),
            session.execute(select(DesignQuickSnapshot.__table__).order_by(DesignQuickSnapshot.id)).all(),
            session.execute(select(DesignQuickStatus.__table__).order_by(DesignQuickStatus.key)).all(),
            session.execute(select(AgentOperation.__table__).order_by(AgentOperation.id)).all(),
        )


def _target_row(api: ArchiveApi, target: str) -> dict[str, Any]:
    table = DesignQuickSnapshot.__table__
    with api.engine.connect() as connection:
        return dict(connection.execute(select(table).where(table.c.id == target)).mappings().one())


def _expected_plan(api: ArchiveApi, target: str) -> RestorePlan:
    with Session(api.engine) as session:
        begin_snapshot(session, write=False)
        row = session.get(DesignQuickSnapshot, target)
        current = capture_project_design(session, 11)
        return build_restore_plan(session, current=current, target=decode_stored_quick_design(row, 11))


def _credential(api: ArchiveApi, project_id: int) -> int:
    with Session(api.engine) as session:
        credential = AgentCredential(
            project_id=project_id,
            owner_id=2,
            name=f"synthetic-restore-agent-{project_id}",
            token_hash=f"{project_id:064x}",
            permission="read_write",
            expires_at=datetime(2027, 1, 1),
        )
        session.add(credential)
        session.commit()
        return credential.id


def _proposals(api: ArchiveApi, specs: list[dict[str, Any]]) -> list[int]:
    """Synthetic Agent operation rows in spec order; returns their IDs in the same order."""
    credentials: dict[int, int] = {}
    rows = []
    for number, spec in enumerate(specs):
        project_id = spec.get("project_id", 11)
        if project_id not in credentials:
            credentials[project_id] = _credential(api, project_id)
        rows.append(
            {
                "credential_id": credentials[project_id],
                "project_id": project_id,
                "request_id": f"synthetic-proposal-{number}",
                "tool_name": "crf_preview_shared_definition_change",
                "input_digest": f"{number:064x}",
                "status": "done",
                "change_kind": "shared_definition",
                "approval_state": "pending",
                "after_fingerprint": None,
                "expires_at": datetime(2027, 1, 1),
                **spec,
            }
        )
    table = AgentOperation.__table__
    with api.engine.begin() as connection:
        connection.execute(insert(table), rows)
        identities = connection.execute(select(table.c.id, table.c.request_id)).all()
    by_request = {request_id: identity for identity, request_id in identities}
    return [by_request[f"synthetic-proposal-{number}"] for number in range(len(specs))]


def _digest(ids: list[int]) -> str:
    return hashlib.sha256(json.dumps(sorted(ids), separators=(",", ":")).encode("ascii")).hexdigest()


def _stored_reviews(
    api: ArchiveApi,
    target: str,
    *,
    actor: int,
    count: int,
    expired: bool = False,
    expired_days: int = 1,
    project_id: int = 11,
    first: int = 1,
) -> None:
    now = datetime.utcnow()
    rows = [
        {
            "id": f"{marker:032x}",
            "project_id": project_id,
            "actor_user_id": actor,
            "owner_id": 2,
            "target_id": target,
            "token_hash": f"{marker:064x}",
            "target_hash": "a" * 64,
            "source_revision": "synthetic",
            "current_hash": "b" * 64,
            "result_hash": "c" * 64,
            "contract_hash": "d" * 64,
            "proposal_digest": "e" * 64,
            "proposal_count": 0,
            "created_at": now - timedelta(days=expired_days + 1),
            "expires_at": now + timedelta(days=-expired_days if expired else 1),
            "consumed_at": None,
        }
        for marker in range(first, first + count)
    ]
    if rows:
        with api.engine.begin() as connection:
            connection.execute(insert(DesignQuickReview.__table__), rows)


def _between_phases(monkeypatch: pytest.MonkeyPatch, action: Callable[[], None]) -> None:
    """Run ``action`` after the read phase rolled back and before the pin writer begins."""
    publish = preview._publish

    def interleaved(*args: Any, **kwargs: Any) -> Any:
        action()
        return publish(*args, **kwargs)

    monkeypatch.setattr(preview, "_publish", interleaved)


def _rename_form(api: ArchiveApi, name: str = "改后表单") -> None:
    _execute(api, "UPDATE form SET name=:name WHERE id=21", name=name)


@pytest.fixture
def far_timezone() -> Iterator[None]:
    """UTC+14: local-time expiry would stay pinned for 14 hours instead of 10 minutes."""
    previous = os.environ.get("TZ")
    os.environ["TZ"] = "Pacific/Kiritimati"
    time.tzset()
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = previous
        time.tzset()


@pytest.mark.parametrize("target", ["f" * 32, "c6-current"])
@pytest.mark.parametrize("identity,expected", [("anonymous", 401), ("agent", 401), ("owner", 403)])
def test_should_authorize_before_any_disclosure(
    history_api: ArchiveApi, identity: str, expected: int, target: str
) -> None:
    headers = {"anonymous": {}, "agent": {"Authorization": "Bearer crf_agent_synthetic"}, "owner": history_api.owner}
    before = _state(history_api)

    response = _preview(history_api, target, headers=headers[identity])

    assert response.status_code == expected
    assert "code" not in response.json()
    assert response.headers["Cache-Control"] == "no-store"
    assert _reviews(history_api) == [] and _state(history_api) == before


@pytest.mark.parametrize("recycled", [False, True])
def test_should_refuse_a_missing_or_recycled_project(history_api: ArchiveApi, recycled: bool) -> None:
    if recycled:
        with Session(history_api.engine) as session:
            session.add(Project(id=12, name="回收项目", version="1", owner_id=2, deleted_at=datetime(2026, 11, 30)))
            session.commit()

    response = _preview(history_api, "f" * 32, project_id=12)

    assert response.status_code == 404
    assert "code" not in response.json()
    assert _reviews(history_api) == []


def test_should_answer_one_not_found_for_every_non_quick_reference(history_api: ArchiveApi) -> None:
    _other_project(history_api)
    foreign = _quick(history_api, project_id=12)
    formal = _create(history_api).json()["id"]
    references = [formal, foreign, "f" * 32, "c6-current", "c6-planned", "F" * 32, "x"]

    responses = [_preview(history_api, reference) for reference in references]

    assert {response.status_code for response in responses} == {404}
    assert responses[0].json()["code"] == "QUICK_SNAPSHOT_NOT_FOUND"
    assert all(response.json() == responses[0].json() for response in responses)
    assert _reviews(history_api) == []


def test_should_resolve_a_nonhex_reference_without_reading_history(history_api: ArchiveApi) -> None:
    _quick(history_api)

    with _sql(history_api) as statements:
        response = _preview(history_api, "c6-current")

    assert response.status_code == 404
    joined = "\n".join(statements)
    # H2 reads only the constant-size safety ledger before resolving; snapshot/baseline/history
    # tables stay untouched and no writer is opened.
    assert "design_quick_snapshot" not in joined and "design_baseline" not in joined
    assert "design_quick_review" not in joined
    assert "begin immediate" not in statements


def test_should_refuse_an_over_long_reference_as_malformed(history_api: ArchiveApi) -> None:
    response = _preview(history_api, "a" * 65)

    assert response.status_code == 422
    assert response.json() == {"detail": BODY_REFUSAL}
    assert _reviews(history_api) == []


def test_should_refuse_a_same_project_cross_table_collision(history_api: ArchiveApi) -> None:
    formal = _create(history_api).json()["id"]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("src.services.design_quick_storage_service.uuid4", lambda: type("U", (), {"hex": formal})())
        _quick(history_api)

    response = _preview(history_api, formal)

    assert response.status_code == 500
    assert response.json()["code"] == "BASELINE_INTEGRITY_FAILED"
    assert _reviews(history_api) == []


def test_should_refuse_a_corrupt_target_with_the_invalid_record_code(history_api: ArchiveApi) -> None:
    target = _quick(history_api, changes={"content_hash": "0" * 64})

    response = _preview(history_api, target)

    assert response.status_code == 422
    assert response.json()["code"] == "SNAPSHOT_INVALID"
    assert _reviews(history_api) == []


def test_should_refuse_an_invalid_plan_without_a_pin(history_api: ArchiveApi) -> None:
    _execute(history_api, "UPDATE form SET annotation_positions='{not json' WHERE id=21")
    target = _quick(history_api)
    _execute(history_api, "UPDATE form SET annotation_positions=NULL WHERE id=21")
    before = _state(history_api)

    response = _preview(history_api, target)

    assert response.status_code == 422
    assert response.json()["code"] == "RESTORE_PLAN_INVALID"
    assert _reviews(history_api) == [] and _state(history_api) == before


@pytest.mark.parametrize("owner_id", [2, None])
def test_should_pin_one_review_bound_to_everything_it_showed(history_api: ArchiveApi, owner_id: int | None) -> None:
    _execute(history_api, "UPDATE project SET owner_id=:owner WHERE id=11", owner=owner_id)
    target = _quick(history_api)
    _rename_form(history_api)
    expected = _expected_plan(history_api, target)
    with Session(history_api.engine) as session:
        revision = read_design_revision(session, 11)
        current_hash = capture_project_design(session, 11).content_hash
    before = _state(history_api)
    started = datetime.utcnow()

    response = _preview(history_api, target)

    finished = datetime.utcnow()
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    body = response.json()
    [row] = _reviews(history_api)
    assert row == {
        "id": body["review"]["id"],
        "project_id": 11,
        "actor_user_id": 1,
        "owner_id": owner_id,
        "target_id": target,
        "token_hash": hashlib.sha256(body["review"]["token"].encode("ascii")).hexdigest(),
        "target_hash": _target_row(history_api, target)["content_hash"],
        "source_revision": revision,
        "current_hash": current_hash,
        "result_hash": expected.logical_result_hash,
        "contract_hash": expected.contract_digest,
        "proposal_digest": _digest([]),
        "proposal_count": 0,
        "created_at": row["created_at"],
        "expires_at": row["created_at"] + timedelta(seconds=600),
        "consumed_at": None,
    }
    # Allow for host wall-clock steps (about 1 s seen here); the far-timezone test catches a local clock.
    assert started - timedelta(seconds=5) <= row["created_at"] <= finished + timedelta(seconds=5)
    assert len(body["review"]["token"]) == 64 and len(body["review"]["id"]) == 32
    assert body["review"]["expires_at"] == row["expires_at"].isoformat(timespec="microseconds") + "Z"
    assert body["logical_result_hash"] == expected.logical_result_hash
    assert _state(history_api) == before


def test_should_show_roles_target_counts_and_exclusions_without_c3_record_metadata(history_api: ArchiveApi) -> None:
    target = _quick(history_api)
    stored = _target_row(history_api, target)
    _rename_form(history_api)

    response = _preview(history_api, target)

    body = response.json()
    assert set(body) == {
        "restore_contract_version",
        "project_id",
        "target",
        "logical_result_hash",
        "tables",
        "rebound",
        "retirement_count",
        "exclusions",
        "advisories",
        "comparison",
        "review",
    }
    assert (body["restore_contract_version"], body["project_id"]) == (1, 11)
    assert body["target"] == {
        "id": target,
        "origin": "scheduled",
        "capture_seq": stored["capture_seq"],
        "created_at": "2026-11-30T00:00:00.000000Z",
        "source_revision": stored["source_revision"],
        "content_hash": stored["content_hash"],
    }
    assert [entry["table"] for entry in body["tables"]] == list(TABLES[1:])
    assert all(entry["targets"] == entry["obsolete"] == entry["rebound"] == 0 for entry in body["tables"])
    assert body["rebound"] == [] and body["retirement_count"] == 0 and body["advisories"] == []
    assert body["exclusions"] == EXCLUSIONS
    view = body["comparison"]
    assert set(view) == {"roles", "summary", "overall_summary", "changes", "forms", "warnings"}
    assert view["roles"] == {"before": "current", "after": "planned"}
    assert IDENTITY_WARNING in view["warnings"] and UNAVAILABLE_WARNING not in view["warnings"]
    renamed = [item for item in view["changes"] if (item["entity"], item["attribute"]) == ("form", "name")]
    assert [(item["before"], item["after"]) for item in renamed] == [("改后表单", "冻结表单")]
    assert "c6-current" not in response.text and "c6-planned" not in response.text
    assert '"result_hash"' not in response.text


def test_should_disclose_rebound_rows_for_a_reused_instance_and_a_visit_form_swap(history_api: ArchiveApi) -> None:
    with Session(history_api.engine) as session:
        session.add(Form(id=22, project_id=11, code="F2", name="第二表单"))
        session.flush()
        session.add(VisitForm(id=2, visit_id=31, form_id=22, sequence=2))
        session.commit()
        first = session.scalar(select(VisitForm.id).where(VisitForm.form_id == 21))
    target = _quick(history_api)
    with Session(history_api.engine) as session:
        session.query(VisitForm).delete()
        session.query(FormField).filter(FormField.id == 51).delete()
        session.flush()
        session.add_all(
            [
                VisitForm(id=first, visit_id=31, form_id=22, sequence=1),
                VisitForm(id=2, visit_id=31, form_id=21, sequence=2),
                FormField(id=51, form_id=22, field_definition_id=41, order_index=1),
            ]
        )
        session.commit()

    body = _preview(history_api, target).json()

    assert body["rebound"] == [
        {"table": "form_field", "key": 51},
        {"table": "visit_form", "key": min(first, 2)},
        {"table": "visit_form", "key": max(first, 2)},
    ]
    counts = {entry.pop("table"): entry for entry in body["tables"]}
    assert counts["form_field"] == {"survivors": 0, "targets": 1, "obsolete": 1, "rebound": 1}
    assert counts["visit_form"] == {"survivors": 0, "targets": 2, "obsolete": 2, "rebound": 2}
    assert counts["form"] == {"survivors": 2, "targets": 0, "obsolete": 0, "rebound": 0}


def test_should_bind_exactly_the_retirable_proposal_set(history_api: ArchiveApi) -> None:
    _other_project(history_api)
    ids = _proposals(
        history_api,
        [
            {"approval_state": "pending"},
            {"approval_state": "approved"},
            {"approval_state": "pending", "expires_at": datetime(2020, 1, 1)},
            {"approval_state": "pending", "status": "pending"},
            {"approval_state": "approved", "after_fingerprint": "f" * 64},
            {"approval_state": "rejected"},
            {"approval_state": "pending", "change_kind": None, "tool_name": "crf_update_field"},
            {"approval_state": None, "change_kind": None, "tool_name": "crf_list_projects"},
            {"approval_state": "pending", "project_id": 12},
        ],
    )
    target = _quick(history_api)

    response = _preview(history_api, target)

    assert response.status_code == 200
    [row] = _reviews(history_api)
    assert response.json()["retirement_count"] == row["proposal_count"] == 4
    assert row["proposal_digest"] == _digest(ids[:4])


@pytest.mark.parametrize("count,status", [(5000, 200), (5001, 413)])
def test_should_bind_up_to_5000_retirable_proposals_and_refuse_more(
    history_api: ArchiveApi, count: int, status: int
) -> None:
    _proposals(history_api, [{}] * count)
    target = _quick(history_api)

    response = _preview(history_api, target)

    assert response.status_code == status
    if status == 413:
        assert response.json()["code"] == "RESTORE_PROPOSAL_LIMIT_EXCEEDED"
        assert _reviews(history_api) == []
    else:
        assert [row["proposal_count"] for row in _reviews(history_api)] == [5000]


def test_should_pass_a_c3_limit_through_without_a_pin(history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch) -> None:
    target = _quick(history_api)
    _rename_form(history_api)
    monkeypatch.setattr(comparison, "MAX_CHANGE_ITEMS", 0)

    response = _preview(history_api, target)

    assert response.status_code == 413
    assert response.json()["code"] == "COMPARISON_LIMIT_EXCEEDED"
    assert _reviews(history_api) == []


@pytest.mark.parametrize("room,status", [(0, 413), (1, 200)])
def test_should_count_rebound_keys_against_an_inclusive_item_limit(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch, room: int, status: int
) -> None:
    target = _quick(history_api)
    with Session(history_api.engine) as session:
        session.query(FormField).filter(FormField.id == 51).delete()
        session.flush()
        session.add(Form(id=22, project_id=11, code="F2", name="第二表单"))
        session.flush()
        session.add(FormField(id=51, form_id=22, field_definition_id=41, order_index=1))
        session.commit()
    unlimited = _preview(history_api, target).json()
    assert len(unlimited["rebound"]) == 1
    _execute(history_api, "DELETE FROM design_quick_review")
    monkeypatch.setattr(comparison, "MAX_CHANGE_ITEMS", len(unlimited["comparison"]["changes"]) + room)

    response = _preview(history_api, target)

    assert response.status_code == status
    if status == 413:
        assert response.json()["code"] == "COMPARISON_LIMIT_EXCEEDED"
        assert _reviews(history_api) == []
    else:
        body = response.json()
        assert len(body["comparison"]["changes"]) + len(body["rebound"]) == comparison.MAX_CHANGE_ITEMS


def test_should_bound_the_whole_preview_including_its_review_before_pinning(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _quick(history_api)
    bounded = comparison.bounded_comparison_json
    reviewed: list[dict[str, Any]] = []

    def refusing_the_preview(value: Any) -> str:
        if isinstance(value, dict) and "review" in value:
            reviewed.append(value["review"])
            raise SnapshotError("合成上限", "COMPARISON_LIMIT_EXCEEDED", 413)
        return bounded(value)

    monkeypatch.setattr(comparison, "bounded_comparison_json", refusing_the_preview)

    response = _preview(history_api, target)

    assert response.status_code == 413
    assert _reviews(history_api) == []
    [placeholder] = reviewed
    assert [len(placeholder[key]) for key in ("id", "token", "expires_at")] == [32, 64, 27]


def _stale_actions(api: ArchiveApi, target: str) -> dict[str, tuple[Callable[[], None], bool]]:
    """Each action with whether it must leave the design revision unchanged."""
    return {
        "design_write": (lambda: _rename_form(api, "并发改名"), False),
        "list_position": (lambda: _execute(api, "UPDATE project SET order_index=order_index+1 WHERE id=11"), False),
        "logo_only": (lambda: _execute(api, "UPDATE project SET company_logo_path='synthetic.png' WHERE id=11"), False),
        "owner_removed": (lambda: _execute(api, "UPDATE project SET owner_id=NULL WHERE id=11"), True),
        "proposal_set": (lambda: _proposals(api, [{}]), True),
        "target_deleted": (lambda: _execute(api, "DELETE FROM design_quick_snapshot WHERE id=:id", id=target), True),
    }


@pytest.mark.parametrize(
    "change", ["design_write", "list_position", "logo_only", "owner_removed", "proposal_set", "target_deleted"]
)
def test_should_refuse_a_review_that_went_stale_between_read_and_pin(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    target = _quick(history_api)
    action, revision_kept = _stale_actions(history_api, target)[change]
    revisions: list[str] = []

    def observed() -> None:
        with Session(history_api.engine) as session:
            revisions.append(read_design_revision(session, 11))
            session.rollback()
            action()
            revisions.append(read_design_revision(session, 11))

    _between_phases(monkeypatch, observed)

    response = _preview(history_api, target)

    assert response.status_code == 409
    assert response.json()["code"] == "RESTORE_REVIEW_STALE"
    assert _reviews(history_api) == []
    assert (revisions[0] == revisions[1]) is revision_kept


@pytest.mark.parametrize("replacement", [{"origin": "restore_protection"}, {"changes": {"content_hash": "0" * 64}}])
def test_should_refuse_a_target_replaced_under_the_same_id_between_read_and_pin(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch, replacement: dict[str, Any]
) -> None:
    reused = "ab" * 16
    monkeypatch.setattr("src.services.design_quick_storage_service.uuid4", lambda: SimpleNamespace(hex=reused))
    target = _quick(history_api)
    revisions: list[str] = []

    def replace_target() -> None:
        with Session(history_api.engine) as session:
            revisions.append(read_design_revision(session, 11))
        _execute(history_api, "DELETE FROM design_quick_snapshot WHERE id=:id", id=target)
        assert _quick(history_api, **replacement) == target
        with Session(history_api.engine) as session:
            revisions.append(read_design_revision(session, 11))

    _between_phases(monkeypatch, replace_target)

    response = _preview(history_api, target)

    assert response.status_code == 409
    assert response.json()["code"] == "RESTORE_REVIEW_STALE"
    assert _reviews(history_api) == []
    assert revisions[0] == revisions[1]


def test_should_refuse_an_owner_that_appeared_between_read_and_pin(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    _execute(history_api, "UPDATE project SET owner_id=NULL WHERE id=11")
    target = _quick(history_api)
    _between_phases(monkeypatch, lambda: _execute(history_api, "UPDATE project SET owner_id=2 WHERE id=11"))

    response = _preview(history_api, target)

    assert response.status_code == 409
    assert response.json()["code"] == "RESTORE_REVIEW_STALE"
    assert _reviews(history_api) == []


@pytest.mark.parametrize(
    "statement,status",
    [
        ('UPDATE "user" SET is_admin=0 WHERE id=1', 403),
        ("UPDATE project SET deleted_at=CURRENT_TIMESTAMP WHERE id=11", 404),
    ],
)
def test_should_reauthorize_the_pin_writer(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch, statement: str, status: int
) -> None:
    target = _quick(history_api)
    _between_phases(monkeypatch, lambda: _execute(history_api, statement))

    response = _preview(history_api, target)

    assert response.status_code == status
    assert _reviews(history_api) == []


@pytest.mark.parametrize("hold", ["slot", "removal"])
def test_should_refuse_while_the_slot_or_a_removal_lease_is_held(history_api: ArchiveApi, hold: str) -> None:
    target = _quick(history_api)
    held = c6_heavy_slot() if hold == "slot" else project_history_removal(11)

    with held:
        response = _preview(history_api, target)

    assert response.status_code == 409
    assert response.json()["code"] == "BASELINE_BUSY"
    assert _reviews(history_api) == []


def test_should_supersede_the_actors_previous_review_and_release_its_target(history_api: ArchiveApi) -> None:
    first, second = _quick(history_api), _quick(history_api)
    _stored_reviews(history_api, first, actor=7, count=1)
    old = _preview(history_api, first).json()["review"]["id"]

    new = _preview(history_api, second).json()["review"]["id"]

    assert {(row["id"], row["actor_user_id"]) for row in _reviews(history_api)} == {(f"{1:032x}", 7), (new, 1)}
    assert old != new
    released = history_api.client.request(
        "DELETE",
        f"/api/admin/projects/11/quick-history/{second}",
        headers=history_api.admin,
        json={"confirm_history_loss": True},
    )
    assert released.status_code == 409
    _execute(history_api, "DELETE FROM design_quick_review WHERE actor_user_id=7")
    deletable = history_api.client.request(
        "DELETE",
        f"/api/admin/projects/11/quick-history/{first}",
        headers=history_api.admin,
        json={"confirm_history_loss": True},
    )
    assert deletable.status_code == 200


def test_should_keep_the_actors_consumed_review_when_superseding(history_api: ArchiveApi) -> None:
    target = _quick(history_api)
    _stored_reviews(history_api, target, actor=1, count=1, first=900)
    consumed = f"{900:032x}"
    _execute(history_api, "UPDATE design_quick_review SET consumed_at=CURRENT_TIMESTAMP WHERE id=:id", id=consumed)

    response = _preview(history_api, target)

    assert response.status_code == 200
    assert {row["id"] for row in _reviews(history_api)} == {consumed, response.json()["review"]["id"]}


@pytest.mark.parametrize("others,own,status", [(100, 0, 409), (100, 1, 409), (99, 1, 200)])
def test_should_cap_live_reviews_per_project_after_superseding_its_own(
    history_api: ArchiveApi, others: int, own: int, status: int
) -> None:
    target = _quick(history_api)
    _stored_reviews(history_api, target, actor=7, count=others)
    _stored_reviews(history_api, target, actor=1, count=own, first=1000)
    before = _reviews(history_api)

    response = _preview(history_api, target)

    assert response.status_code == status
    rows = _reviews(history_api)
    if status == 409:
        assert response.json()["code"] == "RESTORE_REVIEW_LIMIT_EXCEEDED"
        assert rows == before  # The refusal rolls back the supersede too.
    else:
        assert len(rows) == 100
        assert [row["id"] for row in rows if row["actor_user_id"] == 1] == [response.json()["review"]["id"]]


def test_should_remove_at_most_100_expired_reviews_of_this_project_only(history_api: ArchiveApi) -> None:
    _other_project(history_api)
    target, foreign = _quick(history_api), _quick(history_api, project_id=12)
    _stored_reviews(history_api, target, actor=7, count=150, expired=True)
    # The foreign rows expire first, so a sweep that ignored the project would take them.
    _stored_reviews(history_api, foreign, actor=7, count=5, expired=True, expired_days=2, project_id=12, first=500)

    response = _preview(history_api, target)

    assert response.status_code == 200
    remaining = [(row["project_id"], row["actor_user_id"]) for row in _reviews(history_api)]
    assert remaining.count((11, 7)) == 50 and remaining.count((12, 7)) == 5 and remaining.count((11, 1)) == 1


def test_should_sweep_the_earliest_expired_reviews_first(history_api: ArchiveApi) -> None:
    target = _quick(history_api)
    # The later expiry has the smallest id and is inserted first, so neither id order nor
    # insertion order can stand in for expiry order.
    _stored_reviews(history_api, target, actor=7, count=1, expired=True, expired_days=1)
    _stored_reviews(history_api, target, actor=7, count=100, expired=True, expired_days=2, first=100)

    response = _preview(history_api, target)

    assert response.status_code == 200
    assert {row["id"] for row in _reviews(history_api)} == {f"{1:032x}", response.json()["review"]["id"]}


def test_should_leave_the_actors_expired_review_to_the_bounded_sweep(history_api: ArchiveApi) -> None:
    target = _quick(history_api)
    # 100 earlier and 100 later expiries of another actor: the batch of 100 never reaches the
    # actor's own expired review in either sweep order, so only a supersede could remove it.
    _stored_reviews(history_api, target, actor=7, count=100, expired=True, expired_days=3)
    _stored_reviews(history_api, target, actor=1, count=1, expired=True, expired_days=2, first=300)
    _stored_reviews(history_api, target, actor=7, count=100, expired=True, expired_days=1, first=400)

    response = _preview(history_api, target)

    assert response.status_code == 200
    rows = _reviews(history_api)
    assert f"{300:032x}" in {row["id"] for row in rows}
    assert len(rows) == 102


@pytest.mark.usefixtures("far_timezone")
def test_should_expire_reviews_on_sqlite_utc_time_under_a_far_local_timezone(history_api: ArchiveApi) -> None:
    target = _quick(history_api)

    response = _preview(history_api, target)

    assert response.status_code == 200
    guard = (
        "SELECT COUNT(*) FROM design_quick_review WHERE project_id=11 AND target_id=:target "
        "AND consumed_at IS NULL AND expires_at>{moment}"
    )
    with history_api.engine.connect() as connection:
        pinned = [
            connection.execute(text(guard.format(moment=moment)), {"target": target}).scalar_one()
            for moment in ("CURRENT_TIMESTAMP", "datetime(CURRENT_TIMESTAMP,'+590 seconds')")
        ]
        released = connection.execute(
            text(guard.format(moment="datetime(CURRENT_TIMESTAMP,'+610 seconds')")), {"target": target}
        ).scalar_one()
    # 10 s on each side absorbs host clock steps; the pin test pins exactly 600 s.
    assert pinned == [1, 1] and released == 0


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
    target = _quick(history_api)
    if "content" in body:
        body = {**body, "headers": {**history_api.admin, "Content-Type": "application/json"}}

    response = _preview(history_api, target, **body)

    assert response.status_code == 422
    assert response.json() == {"detail": detail}
    assert _reviews(history_api) == []


@pytest.mark.parametrize("size,status", [(CONTROL_LIMIT, 200), (CONTROL_LIMIT + 1, 413)])
def test_should_cap_the_preview_body_at_the_64_kib_control_limit(
    history_api: ArchiveApi, size: int, status: int
) -> None:
    target = _quick(history_api)
    headers = {**history_api.admin, "Content-Type": "application/json"}

    response = _preview(history_api, target, content=b"{}" + b" " * (size - 2), headers=headers)

    assert response.status_code == status
    if status == 413:
        assert response.json()["code"] == "BASELINE_LIMIT_EXCEEDED"
        assert _reviews(history_api) == []


def test_should_advise_a_duplicate_active_project_name_only(history_api: ArchiveApi) -> None:
    target = _quick(history_api)
    with Session(history_api.engine) as session:
        session.add(Project(id=12, name="设计留档测试", version="1", owner_id=2))
        session.commit()

    advised = _preview(history_api, target).json()["advisories"]
    _execute(history_api, "UPDATE project SET deleted_at=CURRENT_TIMESTAMP WHERE id=12")
    recycled = _preview(history_api, target).json()["advisories"]

    assert advised == ["duplicate_project_name"] and recycled == []


@pytest.mark.parametrize(
    "code,status", [("SNAPSHOT_LIMIT_EXCEEDED", 413), ("SNAPSHOT_INVALID", 422), ("SNAPSHOT_SCHEMA_UNSUPPORTED", 409)]
)
def test_should_pass_current_capture_failures_through_without_a_pin(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch, code: str, status: int
) -> None:
    target = _quick(history_api)

    def failing(_session: Session, _project_id: int) -> Any:
        raise SnapshotError("合成当前设计读取失败", code, status)

    monkeypatch.setattr(preview, "capture_project_design", failing)

    response = _preview(history_api, target)

    assert (response.status_code, response.json()["code"]) == (status, code)
    assert _reviews(history_api) == []


@pytest.mark.parametrize("failure", ["insert", "commit"])
def test_should_report_an_unconfirmed_review_without_returning_a_token(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, failure: str
) -> None:
    target = _quick(history_api)
    if failure == "insert":
        refusal = (
            "CREATE TEMP TRIGGER synthetic_review_refusal BEFORE INSERT ON main.design_quick_review "
            "BEGIN SELECT RAISE(ABORT,'synthetic refusal'); END"
        )
        _between_phases(monkeypatch, lambda: _execute(history_api, refusal))
    else:

        def failing_commit(_session: Session) -> None:
            raise OperationalError("COMMIT", {}, Exception("synthetic disk I/O error"))

        monkeypatch.setattr(Session, "commit", failing_commit)
    caplog.set_level(logging.INFO, logger=preview.__name__)

    try:
        response = _preview(history_api, target)
    finally:
        monkeypatch.undo()
        _execute(history_api, "DROP TRIGGER IF EXISTS temp.synthetic_review_refusal")

    assert response.status_code == 500
    assert response.json()["code"] == "RESTORE_REVIEW_FAILED"
    assert "review" not in response.json()
    assert _reviews(history_api) == []
    assert [record.levelno for record in caplog.records if record.name == preview.__name__] == [logging.ERROR]
    assert "synthetic" not in caplog.text


def test_should_not_report_a_non_busy_writer_start_failure_as_busy(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _quick(history_api)
    begin = preview.begin_snapshot

    def failing_writer(session: Session, *, write: bool) -> None:
        if not write:
            begin(session, write=write)
            return
        session.connection()  # The session transaction is open, as when BEGIN IMMEDIATE itself fails.
        raise OperationalError("BEGIN IMMEDIATE", {}, Exception("synthetic disk I/O error"))

    monkeypatch.setattr(preview, "begin_snapshot", failing_writer)

    response = _preview(history_api, target)
    monkeypatch.undo()

    assert response.status_code == 500
    assert "BASELINE_BUSY" not in response.text and "synthetic" not in response.text
    assert _reviews(history_api) == []
    assert _preview(history_api, target).status_code == 200


def test_should_compute_in_a_read_transaction_and_write_only_review_rows(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _quick(history_api)
    _rename_form(history_api)
    compare = comparison.compare_design_records
    compared_at: list[int] = []

    with _sql(history_api) as statements:

        def observed(*args: Any, **kwargs: Any) -> Any:
            compared_at.append(len(statements))
            return compare(*args, **kwargs)

        monkeypatch.setattr(comparison, "compare_design_records", observed)
        response = _preview(history_api, target)

    assert response.status_code == 200
    writer = statements.index("begin immediate")
    # compared_at holds how many statements ran before the compare: the index of the next one.
    assert compared_at and compared_at[0] <= writer
    mutations = [
        (position, sql)
        for position, sql in enumerate(statements)
        if sql.lstrip().startswith(("delete", "update", "insert", "replace"))
    ]
    assert all(position > writer for position, _sql_text in mutations)
    assert [sql.split()[:3] for _position, sql in mutations] == [
        ["delete", "from", "design_quick_review"],
        ["delete", "from", "design_quick_review"],
        ["insert", "into", "design_quick_review"],
    ]
    assert statements.count("begin immediate") == 1


def test_should_compare_with_no_transaction_open(history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch) -> None:
    target = _quick(history_api)
    sessions: list[Session] = []
    open_during_compare: list[bool] = []
    read_phase, compare = preview._read_phase, comparison.compare_design_records

    def capturing_read(scope: Any, *args: Any, **kwargs: Any) -> Any:
        sessions.append(scope.session)
        return read_phase(scope, *args, **kwargs)

    def observed_compare(*args: Any, **kwargs: Any) -> Any:
        open_during_compare.append(sessions[0].in_transaction())
        return compare(*args, **kwargs)

    monkeypatch.setattr(preview, "_read_phase", capturing_read)
    monkeypatch.setattr(comparison, "compare_design_records", observed_compare)

    response = _preview(history_api, target)

    assert response.status_code == 200
    assert open_during_compare == [False]


def test_should_log_identities_but_never_the_review_token(
    history_api: ArchiveApi, caplog: pytest.LogCaptureFixture
) -> None:
    target = _quick(history_api)
    caplog.set_level(logging.INFO, logger=preview.__name__)

    response = _preview(history_api, target)

    review = response.json()["review"]
    [record] = [record for record in caplog.records if record.name == preview.__name__]
    assert record.levelno == logging.INFO
    assert review["id"] in record.getMessage() and target in record.getMessage()
    assert review["token"] not in caplog.text
