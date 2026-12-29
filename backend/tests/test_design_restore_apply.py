"""C6 S3b-2b restore apply: committed outcome, replay, review gates, rechecks, admission and exact rollback."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import insert
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from src.models.design_quick import DesignQuickReview, DesignQuickSnapshot
from src.services import design_quick_storage_service
from src.services import design_baseline_state_service as baseline_state
from src.services import design_restore_apply_service as apply
from src.services import design_restore_preview_service as preview
from src.services.design_baseline_state_service import c6_heavy_slot, project_history_access, project_history_removal
from src.services.design_quick_capture_service import MIN_FREE_BYTES
from src.services.design_quick_codec import encode_quick_design
from src.services.design_quick_reader import decode_stored_quick_design
from src.services.design_restore_plan import DESIGN_TABLES, RESTORE_CONTRACT_VERSION, RestorePlan
from src.services.design_revision_service import design_trigger_statements
from src.services.design_snapshot_service import SnapshotError, capture_project_design
from tests.restore_apply_helpers import (
    ADMIN,
    ADMIN_2,
    OTHER,
    PROJECT,
    REQUEST,
    between_phases,
    current_design,
    design_triggers,
    expected_plan,
    input_hash,
    live_max,
    proposals,
    proved_hash,
    quick_rows,
    receipts,
    refused,
    restore_db,
    review,
    revision,
    revision_tag,
    run_apply,
    scalars,
    silent_form_rename,
    snapshot,
    sql,
    state,
    stored_review,
)

pytestmark = pytest.mark.integration

EXPECTED_TRIGGERS = sorted(re.match(r'CREATE TRIGGER "([^"]+)"', item).group(1) for item in design_trigger_statements())
FAULT_STEPS = (
    "insert_quick_snapshot",
    "suspend_design_triggers",
    "_park",
    "_delete_obsolete_leaves",
    "_insert_target_non_leaves",
    "_finalize_survivors",
    "_insert_target_leaves",
    "_detach_private_pointers",
    "_delete_obsolete_non_leaves",
    "_retire_proposals",
    "_prove",
    "reinstall_design_triggers",
    "rotate_project_design_identity",
    "_consume_review",
    "_insert_receipt",
)
TABLE_WRITES = {
    "project": "UPDATE project SET version='2' WHERE id=11",
    "unit": "UPDATE unit SET symbol='g' WHERE id=101",
    "codelist": "UPDATE codelist SET name='性别分类' WHERE id=201",
    "codelist_option": "UPDATE codelist_option SET decode='男性' WHERE id=301",
    "field_definition": "UPDATE field_definition SET label='年龄（岁）' WHERE id=401",
    "form": "UPDATE form SET design_notes='备注' WHERE id=501",
    "form_field": "UPDATE form_field SET required=1 WHERE id=601",
    "field": "UPDATE field SET label='旧版年龄（岁）' WHERE id=701",
    "visit": "UPDATE visit SET name='筛选期' WHERE id=801",
    "visit_form": "UPDATE visit_form SET sequence=5 WHERE id=903",
}
STALE_SQL = {
    "design_write": "UPDATE form SET name='改名表单' WHERE id=501",
    "owner_cleared": "UPDATE project SET owner_id=NULL WHERE id=11",
    "owner_changed": "UPDATE project SET owner_id=3 WHERE id=11",
    "contract_drift": "CREATE INDEX ix_synthetic_form_name ON form(name)",
}


@dataclass(frozen=True)
class Restored:
    target: str
    pinned: dict[str, str]
    plan: RestorePlan
    live: dict[str, int]
    before_revision: tuple[str, int]
    before_design: dict[str, Any]
    receipt: dict[str, Any]


def _drift(engine: Engine) -> None:
    """After the snapshot: an S rename, an S scalar change and a removed visit form (a T row to re-add)."""
    sql(engine, "UPDATE form SET name='人口学资料' WHERE id=501")
    sql(engine, "UPDATE unit SET symbol='千克' WHERE id=101")
    sql(engine, "DELETE FROM visit_form WHERE id=903")


def _restore(engine: Engine) -> Restored:
    target = snapshot(engine)
    _drift(engine)
    pinned = review(engine, target)
    plan = expected_plan(engine, target)
    live = live_max(engine)
    before_revision = revision(engine)
    before_design = current_design(engine)
    receipt = run_apply(engine, target, pinned)
    return Restored(target, pinned, plan, live, before_revision, before_design, receipt)


def _rich_review(engine: Engine) -> tuple[str, dict[str, str]]:
    """A review whose apply does real work in every phase: parking, O/T leaves and non-leaves, detach, retirement."""
    target = snapshot(engine)
    sql(engine, "UPDATE form SET name='人口学资料' WHERE id=501")
    sql(engine, "UPDATE form SET order_index=-9 WHERE id=501")
    sql(engine, "UPDATE form SET order_index=1 WHERE id=502")
    sql(engine, "UPDATE form SET order_index=2 WHERE id=501")
    sql(engine, "DELETE FROM visit_form WHERE id=903")
    sql(engine, "INSERT INTO visit_form (id, visit_id, form_id, sequence) VALUES (904, 802, 502, 1)")
    sql(engine, "DELETE FROM codelist WHERE id=202")
    sql(engine, "INSERT INTO unit (id, project_id, symbol, code, order_index) VALUES (103, 11, 'g', 'G', 3)")
    sql(
        engine,
        "INSERT INTO field_definition (id, project_id, variable_name, label, field_type, order_index, "
        "is_multi_record, table_type) VALUES (404, 11, 'HT', '身高', '数值', 4, 0, '固定行')",
    )
    proposals(engine, [{"definition_id": 404}])
    return target, review(engine, target)


def _expired_copy(engine: Engine, pinned: dict[str, str]) -> dict[str, str]:
    """An otherwise identical review row of this actor whose expiry has already passed."""
    row = stored_review(engine, pinned["id"])
    token = "d" * 64
    now = datetime.utcnow()
    copy = {
        **row,
        "id": "d" * 32,
        "token_hash": hashlib.sha256(token.encode("ascii")).hexdigest(),
        "created_at": now - timedelta(minutes=20),
        "expires_at": now - timedelta(minutes=10),
    }
    with engine.begin() as connection:
        connection.execute(insert(DesignQuickReview.__table__).values(**copy))
    return {"id": copy["id"], "token": token}


def test_should_restore_the_reviewed_logical_graph_with_fresh_target_ids(restore_db: Engine) -> None:
    restored = _restore(restore_db)

    assert proved_hash(restore_db, restored.plan, restored.live) == restored.plan.logical_result_hash
    assert scalars(restore_db, "SELECT id FROM visit_form WHERE visit_id IN (801, 802) ORDER BY id") == [901, 902, 1902]
    assert scalars(restore_db, "SELECT name FROM form WHERE id=501") == ["人口学"]
    assert scalars(restore_db, "SELECT symbol FROM unit WHERE id=101") == ["kg"]


def test_should_leave_exactly_the_fixed_revision_triggers_installed(restore_db: Engine) -> None:
    _restore(restore_db)

    installed = scalars(
        restore_db, "SELECT sql FROM sqlite_master WHERE type='trigger' AND name LIKE 'crf_design_v1_%'"
    )
    assert design_triggers(restore_db) == EXPECTED_TRIGGERS
    assert sorted(installed) == sorted(design_trigger_statements())


def test_should_rotate_identity_and_advance_the_revision_exactly_once(restore_db: Engine) -> None:
    restored = _restore(restore_db)

    incarnation, counter = revision(restore_db)
    assert incarnation != restored.before_revision[0]
    assert counter == restored.before_revision[1] + 1
    assert restored.receipt["resulting_revision"] == revision_tag(restore_db)


def test_should_store_the_pre_restore_design_as_an_immutable_protection(restore_db: Engine) -> None:
    restored = _restore(restore_db)

    rows = quick_rows(restore_db)
    protection = rows[1]
    bound = stored_review(restore_db, restored.pinned["id"])
    assert [(row["capture_seq"], row["origin"]) for row in rows] == [(1, "scheduled"), (2, "restore_protection")]
    assert protection["id"] == restored.receipt["protection"]["id"]
    assert protection["content_hash"] == bound["current_hash"] == restored.receipt["protection"]["content_hash"]
    assert (protection["label"], protection["creator_user_id"], protection["creator_name"]) == (
        "恢复前保护",
        1,
        ADMIN[1],
    )
    assert protection["source_revision"] == bound["source_revision"]
    with Session(restore_db) as session:
        decoded = decode_stored_quick_design(session.get(DesignQuickSnapshot, protection["id"]), PROJECT)
    assert decoded.to_dict() == restored.before_design
    with pytest.raises(IntegrityError):
        sql(restore_db, "UPDATE design_quick_snapshot SET label='改' WHERE id=:id", id=protection["id"])


def test_should_consume_the_review_and_commit_one_receipt_bound_to_the_request(restore_db: Engine) -> None:
    restored = _restore(restore_db)

    [row] = receipts(restore_db)
    bound = stored_review(restore_db, restored.pinned["id"])
    assert bound["consumed_at"] is not None
    assert row["input_hash"] == input_hash(restored.pinned["id"], restored.pinned["token"], restored.target)
    assert (row["project_id"], row["actor_user_id"], row["actor_username"], row["request_id"]) == (
        PROJECT,
        ADMIN[0],
        ADMIN[1],
        REQUEST,
    )
    assert (row["target_id"], row["target_origin"], row["target_hash"]) == (
        restored.target,
        "scheduled",
        bound["target_hash"],
    )
    assert (row["protection_hash"], row["retired_proposals"]) == (bound["current_hash"], 0)


def test_should_return_the_receipt_view_of_the_committed_row(restore_db: Engine) -> None:
    restored = _restore(restore_db)

    [row] = receipts(restore_db)
    bound = stored_review(restore_db, restored.pinned["id"])
    assert restored.receipt == {
        "request_id": REQUEST,
        "committed_at": row["committed_at"].isoformat(timespec="microseconds") + "Z",
        "actor_username": ADMIN[1],
        "target": {"id": restored.target, "origin": "scheduled", "content_hash": bound["target_hash"]},
        "protection": {"id": row["protection_id"], "content_hash": bound["current_hash"]},
        "resulting_revision": revision_tag(restore_db),
        "retired_proposals": 0,
        "detail": json.loads(row["receipt_json"]),
    }


def test_should_store_a_closed_receipt_detail(restore_db: Engine) -> None:
    restored = _restore(restore_db)

    [row] = receipts(restore_db)
    bound = stored_review(restore_db, restored.pinned["id"])
    plan = restored.plan
    assert json.loads(row["receipt_json"]) == {
        "receipt_version": 1,
        "restore_contract_version": RESTORE_CONTRACT_VERSION,
        "review_id": restored.pinned["id"],
        "source_revision": bound["source_revision"],
        "protection_capture_seq": 2,
        "logical_result_hash": plan.logical_result_hash,
        "detached_pointers": 0,
        "tables": {
            table: {
                "survivors": len(plan.tables[table].survivors),
                "targets": len(plan.tables[table].targets),
                "obsolete": len(plan.tables[table].obsolete),
                "rebound": len(plan.tables[table].rebound),
            }
            for table in DESIGN_TABLES
        },
    }


def test_should_rotate_identity_and_protect_even_for_a_no_op_restore(restore_db: Engine) -> None:
    target = snapshot(restore_db)
    pinned = review(restore_db, target)
    before_design, before_revision = current_design(restore_db), revision(restore_db)

    receipt = run_apply(restore_db, target, pinned)

    incarnation, counter = revision(restore_db)
    assert current_design(restore_db) == before_design
    assert incarnation != before_revision[0] and counter == before_revision[1] + 1
    assert [row["origin"] for row in quick_rows(restore_db)] == ["scheduled", "restore_protection"]
    assert {counts["targets"] + counts["obsolete"] for counts in receipt["detail"]["tables"].values()} == {0}


REPLAY_AFTERMATH: dict[str, Callable[[Engine, Restored], Any]] = {
    "none": lambda engine, restored: None,
    "target_deleted": lambda engine, restored: sql(
        engine, "DELETE FROM design_quick_snapshot WHERE id=:id", id=restored.target
    ),
    "protection_deleted": lambda engine, restored: sql(
        engine, "DELETE FROM design_quick_snapshot WHERE id=:id", id=restored.receipt["protection"]["id"]
    ),
    "proposals_over_cap": lambda engine, restored: proposals(engine, [{}] * 5001),
}


@pytest.mark.parametrize("aftermath", sorted(REPLAY_AFTERMATH))
def test_should_replay_a_committed_request_without_writing(restore_db: Engine, aftermath: str) -> None:
    restored = _restore(restore_db)
    REPLAY_AFTERMATH[aftermath](restore_db, restored)
    before = state(restore_db)

    replayed = run_apply(restore_db, restored.target, restored.pinned)

    assert replayed == restored.receipt
    assert state(restore_db) == before


def test_should_refuse_a_request_id_reused_for_a_different_restore(restore_db: Engine) -> None:
    restored = _restore(restore_db)
    again = review(restore_db, restored.target)
    before = state(restore_db)

    assert refused(restore_db, restored.target, again) == (409, "RESTORE_REQUEST_CONFLICT")
    assert state(restore_db) == before


def test_should_scope_request_identity_to_the_acting_administrator(restore_db: Engine) -> None:
    restored = _restore(restore_db)
    other = review(restore_db, restored.target, ADMIN_2)

    receipt = run_apply(restore_db, restored.target, other, actor=ADMIN_2)

    assert (receipt["actor_username"], receipt["request_id"]) == (ADMIN_2[1], REQUEST)
    assert [(row["actor_user_id"], row["request_id"]) for row in receipts(restore_db)] == [
        (ADMIN[0], REQUEST),
        (ADMIN_2[0], REQUEST),
    ]


@pytest.mark.parametrize("case", ["unknown_id", "wrong_token", "other_actor", "other_target", "other_project"])
def test_should_answer_one_not_found_for_any_unbound_review(restore_db: Engine, case: str) -> None:
    target = snapshot(restore_db)
    other_target = snapshot(restore_db)
    pinned = review(restore_db, target)
    used, path, options = {
        "unknown_id": ({**pinned, "id": "e" * 32}, target, {}),
        "wrong_token": ({**pinned, "token": "e" * 64}, target, {}),
        "other_actor": (pinned, target, {"actor": ADMIN_2}),
        "other_target": (pinned, other_target, {}),
        "other_project": (pinned, target, {"project_id": OTHER}),
    }[case]
    before = state(restore_db)

    assert refused(restore_db, path, used, **options) == (404, "RESTORE_REVIEW_NOT_FOUND")
    assert state(restore_db) == before


@pytest.mark.parametrize("case", ["consumed", "expired"])
def test_should_refuse_a_consumed_or_expired_review(restore_db: Engine, case: str) -> None:
    target = snapshot(restore_db)
    pinned = review(restore_db, target)
    if case == "consumed":
        sql(
            restore_db,
            "UPDATE design_quick_review SET consumed_at=:now WHERE id=:id",
            now=datetime.utcnow(),
            id=pinned["id"],
        )
    used = pinned if case == "consumed" else _expired_copy(restore_db, pinned)
    before = state(restore_db)

    assert refused(restore_db, target, used) == (409, "RESTORE_REVIEW_UNUSABLE")
    assert state(restore_db) == before


def test_should_refuse_a_review_gone_stale_before_the_apply_starts(restore_db: Engine) -> None:
    target = snapshot(restore_db)
    pinned = review(restore_db, target)
    sql(restore_db, STALE_SQL["design_write"])
    before = state(restore_db)

    assert refused(restore_db, target, pinned) == (409, "RESTORE_REVIEW_STALE")
    assert state(restore_db) == before


@pytest.mark.parametrize(
    "change", ["design_write", "owner_cleared", "owner_changed", "proposal_added", "contract_drift"]
)
def test_should_refuse_a_review_gone_stale_between_the_read_and_the_writer(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    target = snapshot(restore_db)
    pinned = review(restore_db, target)

    def action() -> None:
        if change == "proposal_added":
            proposals(restore_db, [{}])
        else:
            sql(restore_db, STALE_SQL[change])

    recorded = between_phases(monkeypatch, restore_db, action)

    assert refused(restore_db, target, pinned) == (409, "RESTORE_REVIEW_STALE")
    assert state(restore_db) == recorded[0]


@pytest.mark.parametrize("table", sorted(TABLE_WRITES))
def test_should_refuse_a_design_write_to_any_table_between_the_read_and_the_writer(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch, table: str
) -> None:
    target = snapshot(restore_db)
    pinned = review(restore_db, target)
    recorded = between_phases(monkeypatch, restore_db, lambda: sql(restore_db, TABLE_WRITES[table]))

    assert refused(restore_db, target, pinned) == (409, "RESTORE_REVIEW_STALE")
    assert state(restore_db) == recorded[0]


def test_should_catch_a_trigger_free_design_change_with_the_in_lock_capture(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = snapshot(restore_db)
    pinned = review(restore_db, target)
    recorded = between_phases(monkeypatch, restore_db, lambda: silent_form_rename(restore_db))

    assert refused(restore_db, target, pinned) == (409, "RESTORE_REVIEW_STALE")
    assert state(restore_db) == recorded[0]


def test_should_refuse_more_than_5000_retirable_proposals_with_apply_wording(restore_db: Engine) -> None:
    target = snapshot(restore_db)
    pinned = review(restore_db, target)
    proposals(restore_db, [{}] * 5001)
    before = state(restore_db)

    with pytest.raises(SnapshotError) as caught:
        run_apply(restore_db, target, pinned)

    assert (caught.value.status_code, caught.value.code) == (413, "RESTORE_PROPOSAL_LIMIT_EXCEEDED")
    assert "不能执行恢复" in str(caught.value)
    assert state(restore_db) == before


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ('UPDATE "user" SET is_admin=0 WHERE id=1', 403),
        ("UPDATE project SET deleted_at='2026-12-03 00:00:00' WHERE id=11", 404),
    ],
)
def test_should_reauthorize_the_writer(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch, change: str, status: int
) -> None:
    target = snapshot(restore_db)
    pinned = review(restore_db, target)
    recorded = between_phases(monkeypatch, restore_db, lambda: sql(restore_db, change))

    assert refused(restore_db, target, pinned) == (status, "HTTP")
    assert state(restore_db) == recorded[0]


@pytest.fixture(autouse=True)
def _short_manual_slot_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(baseline_state, "MANUAL_SLOT_WAIT_SECONDS", 0.05)


@pytest.mark.parametrize("hold", ["removal", "reader", "slot"])
def test_should_refuse_write_free_while_history_admission_is_held(restore_db: Engine, hold: str) -> None:
    target = snapshot(restore_db)
    pinned = review(restore_db, target)
    holders = {
        "removal": lambda: project_history_removal(PROJECT),
        "reader": lambda: project_history_access(PROJECT),
        "slot": c6_heavy_slot,
    }
    before = state(restore_db)

    with holders[hold]():
        result = refused(restore_db, target, pinned)

    assert result == (409, "BASELINE_BUSY")
    assert state(restore_db) == before


def test_should_report_a_non_busy_writer_start_failure_as_apply_failed(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = snapshot(restore_db)
    pinned = review(restore_db, target)
    begin = preview.begin_snapshot

    def failing(session: Session, *, write: bool) -> None:
        if write:
            raise OperationalError("BEGIN IMMEDIATE", {}, sqlite3.OperationalError("disk I/O error"))
        begin(session, write=write)

    monkeypatch.setattr(preview, "begin_snapshot", failing)
    before = state(restore_db)

    assert refused(restore_db, target, pinned) == (500, "RESTORE_APPLY_FAILED")
    assert state(restore_db) == before


def _protection_bytes(engine: Engine) -> int:
    with Session(engine) as session:
        return encode_quick_design(capture_project_design(session, PROJECT)).stored_bytes


def _space_review(engine: Engine, monkeypatch: pytest.MonkeyPatch, margin: int) -> tuple[str, dict[str, str]]:
    """A drifted review whose volume has ``margin`` bytes over the 1 GiB + twice-the-protection reserve."""
    target = snapshot(engine)
    _drift(engine)
    pinned = review(engine, target)
    free = MIN_FREE_BYTES + 2 * _protection_bytes(engine) + margin
    monkeypatch.setattr(apply, "database_free_bytes", lambda _session: free)
    return target, pinned


def test_should_refuse_write_free_one_byte_short_of_the_protection_reserve(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, pinned = _space_review(restore_db, monkeypatch, -1)
    before = state(restore_db)

    assert refused(restore_db, target, pinned) == (507, "RESTORE_STORAGE_FULL")
    assert state(restore_db) == before


def test_should_apply_with_exactly_the_protection_reserve_free(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, pinned = _space_review(restore_db, monkeypatch, 0)

    assert run_apply(restore_db, target, pinned)["request_id"] == REQUEST


@pytest.mark.parametrize("step", FAULT_STEPS)
def test_should_roll_back_everything_when_a_fault_follows_any_step(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    target, pinned = _rich_review(restore_db)
    before = state(restore_db)
    original = getattr(apply, step)
    calls: list[str] = []

    def faulty(*args: Any, **kwargs: Any) -> Any:
        original(*args, **kwargs)
        calls.append(step)
        raise RuntimeError("synthetic fault")

    monkeypatch.setattr(apply, step, faulty)

    assert refused(restore_db, target, pinned) == (500, "RESTORE_APPLY_FAILED")
    assert calls == [step]
    assert state(restore_db) == before
    assert design_triggers(restore_db) == EXPECTED_TRIGGERS


def test_should_refuse_and_roll_back_when_the_reinstalled_triggers_do_not_match(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, pinned = _rich_review(restore_db)
    before = state(restore_db)
    statements = design_trigger_statements()

    def partial(connection: Any) -> None:
        for statement in statements[:-1]:
            connection.exec_driver_sql(statement)

    monkeypatch.setattr(apply, "reinstall_design_triggers", partial)

    assert refused(restore_db, target, pinned) == (500, "RESTORE_SCHEMA_UNSUPPORTED")
    assert state(restore_db) == before


def test_should_report_an_unknown_outcome_when_the_commit_raises(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target, pinned = _rich_review(restore_db)
    before = state(restore_db)

    def failing_commit() -> None:
        raise OperationalError("COMMIT", {}, sqlite3.OperationalError("disk I/O error"))

    with Session(restore_db) as session:
        monkeypatch.setattr(session, "commit", failing_commit)
        with pytest.raises(SnapshotError) as caught:
            run_apply(restore_db, target, pinned, session=session)

    assert (caught.value.status_code, caught.value.code) == (500, "RESTORE_OUTCOME_UNKNOWN")
    assert state(restore_db) == before


def test_should_delete_no_file_and_no_quick_history(restore_db: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    target, pinned = _rich_review(restore_db)
    existing = {row["id"] for row in quick_rows(restore_db)}
    calls: list[str] = []
    for owner, name in (
        (os, "remove"),
        (os, "unlink"),
        (shutil, "rmtree"),
        (design_quick_storage_service, "delete_quick_snapshots"),
    ):
        original = getattr(owner, name)

        def recording(*args: Any, _name: str = name, _original: Any = original, **kwargs: Any) -> Any:
            calls.append(_name)
            return _original(*args, **kwargs)

        monkeypatch.setattr(owner, name, recording)

    run_apply(restore_db, target, pinned)

    assert calls == []
    assert existing < {row["id"] for row in quick_rows(restore_db)}


def test_should_keep_the_closed_receipt_within_4096_bytes_at_maximal_values() -> None:
    counts = {
        table: {"survivors": 50_000, "targets": 50_000, "obsolete": 50_000, "rebound": 50_000}
        for table in DESIGN_TABLES
    }

    encoded = apply._receipt_json(
        review_id="f" * 32,
        source_revision="r" * 160,
        capture_seq=2**63 - 1,
        result_hash="f" * 64,
        detached=2**63 - 1,
        counts=counts,
    )

    assert len(encoded.encode("utf-8")) <= 4096
    assert set(json.loads(encoded)) == {
        "receipt_version",
        "restore_contract_version",
        "review_id",
        "source_revision",
        "protection_capture_seq",
        "logical_result_hash",
        "detached_pointers",
        "tables",
    }


def test_should_keep_receipts_and_audit_rows_after_the_administrator_is_deleted(restore_db: Engine) -> None:
    target, pinned = _rich_review(restore_db)
    run_apply(restore_db, target, pinned)
    kept = receipts(restore_db), scalars(restore_db, "SELECT id FROM agent_audit_event ORDER BY id")

    sql(restore_db, 'DELETE FROM "user" WHERE id=1')

    assert (receipts(restore_db), scalars(restore_db, "SELECT id FROM agent_audit_event ORDER BY id")) == kept
    assert len(kept[0]) == 1 and len(kept[1]) == 1


def test_should_restore_from_a_protection_snapshot_and_return_a_to_b_to_a(restore_db: Engine) -> None:
    a = snapshot(restore_db)
    sql(restore_db, "UPDATE form SET name='B 版表单' WHERE id=501")
    b_design = current_design(restore_db)

    first = run_apply(restore_db, a, review(restore_db, a), request_id="1" * 32)
    a_design = current_design(restore_db)
    protection = first["protection"]["id"]
    run_apply(restore_db, protection, review(restore_db, protection), request_id="2" * 32)
    restored_b = current_design(restore_db)
    run_apply(restore_db, a, review(restore_db, a), request_id="3" * 32)

    assert scalars(restore_db, "SELECT name FROM form WHERE id=501") == ["人口学"]
    assert restored_b == b_design and current_design(restore_db) == a_design
    assert [row["target_origin"] for row in receipts(restore_db)] == ["scheduled", "restore_protection", "scheduled"]
    assert [row["capture_seq"] for row in quick_rows(restore_db)] == [1, 2, 3, 4]
    assert len({row["resulting_revision"] for row in receipts(restore_db)}) == 3


def test_should_log_identifiers_and_counts_but_no_design_values_or_tokens(
    restore_db: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    target, pinned = _rich_review(restore_db)

    with caplog.at_level(logging.INFO, logger=apply.__name__):
        run_apply(restore_db, target, pinned)

    [message] = [record.getMessage() for record in caplog.records if record.name == apply.__name__]
    assert f"project_id={PROJECT}" in message and f"request_id={REQUEST}" in message
    assert pinned["token"] not in message
    assert not any(value in message for value in ("人口学", "身高", "HT", "kg"))
