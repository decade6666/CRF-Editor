"""C6 S3b-2b restore apply graph mechanics: parking, rebinding, ID map, inbound references, Agent pointers."""

from __future__ import annotations

import itertools
import json
import random
import re
from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from src.agent_dependencies import AgentToolError
from src.models.agent_access import AgentAuditEvent, AgentCredential, AgentOperation
from src.models.form import Form
from src.models.project import Project
from src.schemas.agent_tools import CODE_APPROVAL_REJECTED, ApplySharedDefinitionChangeInput
from src.services import design_restore_apply_service as apply
from src.services.agent_shared_change_service import apply_shared_definition_change
from src.services.auth_service import create_access_token
from src.services.design_restore_plan import PARK_PREFIX
from src.services.design_revision_service import design_trigger_statements
from tests.restore_apply_helpers import (
    ADMIN,
    OTHER,
    OWNER,
    PROJECT,
    REQUEST,
    between_phases,
    design_triggers,
    expected_plan,
    live_max,
    proposals,
    proved_hash,
    refused,
    restore_db,
    review,
    run_apply,
    scalars,
    snapshot,
    sql,
    state,
)

pytestmark = pytest.mark.integration

EXPECTED_TRIGGERS = sorted(re.match(r'CREATE TRIGGER "([^"]+)"', item).group(1) for item in design_trigger_statements())
SENTINEL = re.compile(rf"{re.escape(PARK_PREFIX)}([0-9a-f]{{32}})_(\d+)")
PROPOSAL_STAMP = datetime(2026, 1, 1)
OBSOLETE_DEFINITION = (
    "INSERT INTO field_definition (id, project_id, variable_name, label, field_type, order_index, "
    "is_multi_record, table_type) VALUES (404, 11, 'HT', '身高', '数值', 4, 0, '固定行')"
)


def _swap_values(connection: Connection, table: str, column: str, first: int, second: int, temporary: Any) -> None:
    """Swap one column between two rows through a temporary value, as an editor would."""
    select_value = f'SELECT "{column}" FROM "{table}" WHERE id=?'
    a = connection.exec_driver_sql(select_value, (first,)).scalar()
    b = connection.exec_driver_sql(select_value, (second,)).scalar()
    for row_id, value in ((first, temporary), (second, a), (first, b)):
        connection.exec_driver_sql(f'UPDATE "{table}" SET "{column}"=? WHERE id=?', (value, row_id))


def _swap_unique_values(engine: Engine) -> None:
    with engine.begin() as connection:
        _swap_values(connection, "form", "order_index", 501, 502, -99)
        _swap_values(connection, "visit", "sequence", 801, 802, 99)
        _swap_values(connection, "unit", "code", 101, 102, "TMP")
        _swap_values(connection, "codelist_option", "decode", 301, 302, "临时")


def _rows(connection: Connection, statement: str) -> dict[int, Any]:
    return dict(connection.exec_driver_sql(statement).all())


def test_should_park_swapped_unique_values_with_minted_values_then_restore_them(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _swap_unique_values(restore_db)
    target = snapshot(restore_db)
    _swap_unique_values(restore_db)
    pinned = review(restore_db, target)
    plan, live = expected_plan(restore_db, target), live_max(restore_db)
    parked: dict[str, dict[int, Any]] = {}
    park = apply._park

    def spying(connection: Connection, *args: Any, **kwargs: Any) -> None:
        park(connection, *args, **kwargs)
        parked["form"] = _rows(connection, "SELECT id, order_index FROM form WHERE project_id=11")
        parked["visit"] = _rows(connection, "SELECT id, sequence FROM visit WHERE project_id=11")
        parked["unit"] = _rows(connection, "SELECT id, code FROM unit WHERE project_id=11")
        parked["option"] = _rows(connection, "SELECT id, code FROM codelist_option WHERE codelist_id=201")

    monkeypatch.setattr(apply, "_park", spying)

    run_apply(restore_db, target, pinned)

    assert parked["form"] == {501: -2, 502: -1}
    assert parked["visit"] == {801: 4, 802: 3}
    matches = {row_id: SENTINEL.fullmatch(value) for row_id, value in {**parked["unit"], **parked["option"]}.items()}
    assert all(match is not None and int(match.group(2)) == row_id for row_id, match in matches.items())
    assert len({match.group(1) for match in matches.values()}) == 1
    assert next(iter(matches.values())).group(1) != "0" * 32
    assert proved_hash(restore_db, plan, live) == plan.logical_result_hash


def test_should_park_a_form_field_definition_swap_as_null(restore_db: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    with restore_db.begin() as connection:
        _swap_values(connection, "form_field", "field_definition_id", 601, 602, None)
    target = snapshot(restore_db)
    with restore_db.begin() as connection:
        _swap_values(connection, "form_field", "field_definition_id", 601, 602, None)
    pinned = review(restore_db, target)
    parked: dict[int, Any] = {}
    park = apply._park

    def spying(connection: Connection, *args: Any, **kwargs: Any) -> None:
        park(connection, *args, **kwargs)
        parked.update(_rows(connection, "SELECT id, field_definition_id FROM form_field WHERE form_id=501"))

    monkeypatch.setattr(apply, "_park", spying)

    run_apply(restore_db, target, pinned)

    assert parked == {601: None, 602: None}
    assert scalars(restore_db, "SELECT field_definition_id FROM form_field WHERE form_id=501 ORDER BY id") == [402, 401]


def test_should_replace_a_visit_form_whose_form_changed_under_the_same_id(restore_db: Engine) -> None:
    sql(restore_db, "DELETE FROM visit_form WHERE id IN (901, 902)")
    sql(
        restore_db,
        "INSERT INTO visit_form (id, visit_id, form_id, sequence) VALUES (901, 801, 502, 1), (902, 801, 501, 2)",
    )
    target = snapshot(restore_db)
    sql(restore_db, "DELETE FROM visit_form WHERE id IN (901, 902)")
    sql(
        restore_db,
        "INSERT INTO visit_form (id, visit_id, form_id, sequence) VALUES (901, 801, 501, 1), (902, 801, 502, 2)",
    )
    pinned = review(restore_db, target)
    plan, live = expected_plan(restore_db, target), live_max(restore_db)

    run_apply(restore_db, target, pinned)

    with restore_db.connect() as connection:
        rows = connection.exec_driver_sql(
            "SELECT id, form_id, sequence FROM visit_form WHERE visit_id=801 ORDER BY id"
        ).all()
    assert plan.tables["visit_form"].rebound == (901, 902)
    assert [tuple(row) for row in rows] == [(1902, 502, 1), (1903, 501, 2)]
    assert proved_hash(restore_db, plan, live) == plan.logical_result_hash


def test_should_give_a_re_added_instance_a_fresh_id_after_deleting_its_successor(restore_db: Engine) -> None:
    target = snapshot(restore_db)
    sql(restore_db, "DELETE FROM form_field WHERE id=603")
    sql(
        restore_db,
        "INSERT INTO form_field (id, form_id, field_definition_id, is_log_row, order_index, required, inline_mark) "
        "VALUES (604, 502, 403, 0, 1, 0, 0)",
    )
    pinned = review(restore_db, target)
    plan = expected_plan(restore_db, target)

    run_apply(restore_db, target, pinned)

    assert (plan.tables["form_field"].targets, plan.tables["form_field"].obsolete) == ((603,), (604,))
    assert scalars(restore_db, "SELECT id FROM form_field WHERE form_id=502") == [1602]


def test_should_allocate_target_ids_above_the_live_maximum_read_under_the_lock(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = snapshot(restore_db)
    sql(restore_db, "DELETE FROM visit_form WHERE id=903")
    pinned = review(restore_db, target)

    def grow_other_project() -> None:
        sql(restore_db, "INSERT INTO visit (id, project_id, name, code, sequence) VALUES (7000, 12, '后加', 'OV2', 2)")
        sql(restore_db, "INSERT INTO visit_form (id, visit_id, form_id, sequence) VALUES (7001, 7000, 1501, 1)")

    between_phases(monkeypatch, restore_db, grow_other_project)

    run_apply(restore_db, target, pinned)

    assert scalars(restore_db, "SELECT id FROM visit_form WHERE visit_id=802") == [7002]


def test_should_refuse_write_free_when_the_id_space_is_exhausted_under_the_lock(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = snapshot(restore_db)
    sql(restore_db, "DELETE FROM visit WHERE id=802")
    pinned = review(restore_db, target)
    exhaust = (
        "INSERT INTO visit (id, project_id, name, code, sequence) VALUES (9223372036854775807, 12, '极限', 'OVX', 2)"
    )
    recorded = between_phases(monkeypatch, restore_db, lambda: sql(restore_db, exhaust))

    assert refused(restore_db, target, pinned) == (422, "RESTORE_PLAN_INVALID")
    assert state(restore_db) == recorded[0]


def test_should_refuse_a_forged_id_map_before_any_insert(restore_db: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    target = snapshot(restore_db)
    sql(restore_db, "DELETE FROM visit_form WHERE id=903")
    pinned = review(restore_db, target)
    monkeypatch.setattr(apply, "_fresh_map", lambda *args, **kwargs: {"visit_form": {903: 901}})
    before = state(restore_db)

    assert refused(restore_db, target, pinned) == (500, "RESTORE_MAP_INVALID")
    assert state(restore_db) == before


def test_should_catch_a_target_row_inserted_under_its_logical_id(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = snapshot(restore_db)
    sql(restore_db, "DELETE FROM visit_form WHERE id=903")
    pinned = review(restore_db, target)
    insert_leaves = apply._insert_target_leaves

    def unmapped(connection: Connection, writes: Any, id_map: dict[str, dict[int, int]]) -> None:
        insert_leaves(connection, writes, {**id_map, "visit_form": {}})

    monkeypatch.setattr(apply, "_insert_target_leaves", unmapped)
    before = state(restore_db)

    assert refused(restore_db, target, pinned) == (500, "RESTORE_APPLY_INVALID")
    assert state(restore_db) == before


def test_should_catch_a_final_graph_that_differs_from_the_reviewed_plan(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = snapshot(restore_db)
    sql(restore_db, "UPDATE form SET name='人口学资料' WHERE id=501")
    pinned = review(restore_db, target)
    finalize = apply._finalize_survivors

    def drifting(connection: Connection, *args: Any, **kwargs: Any) -> None:
        finalize(connection, *args, **kwargs)
        connection.exec_driver_sql("UPDATE form SET design_notes='漂移' WHERE id=502")

    monkeypatch.setattr(apply, "_finalize_survivors", drifting)
    before = state(restore_db)

    assert refused(restore_db, target, pinned) == (500, "RESTORE_APPLY_INVALID")
    assert state(restore_db) == before


def test_should_catch_an_unmapped_link_that_lands_on_another_projects_reused_id(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Form 501 is deleted and its ID reused by project 12, so an unmapped T link still satisfies the FK."""
    target = snapshot(restore_db)
    sql(restore_db, "DELETE FROM form WHERE id=501")
    with Session(restore_db) as session:
        session.add(Form(id=501, project_id=OTHER, name="借用编号的表单", code="REUSED", order_index=2))
        session.commit()
    pinned = review(restore_db, target)
    mapped = apply._mapped

    def unmapped_visit_forms(table: str, values: Any, id_map: Any) -> dict[str, Any]:
        item = mapped(table, values, id_map)
        if table == "visit_form" and "form_id" in values:
            item["form_id"] = values["form_id"]
        return item

    monkeypatch.setattr(apply, "_mapped", unmapped_visit_forms)
    before = state(restore_db)

    assert refused(restore_db, target, pinned) == (500, "RESTORE_APPLY_INVALID")
    assert state(restore_db) == before


def test_should_leave_design_row_timestamps_to_the_database(restore_db: Engine) -> None:
    stamp = "2001-02-03 04:05:06"
    sql(restore_db, "UPDATE field_definition SET created_at=:stamp, updated_at=:stamp WHERE id=401", stamp=stamp)
    target = snapshot(restore_db)
    sql(restore_db, "UPDATE field_definition SET label='改过的年龄' WHERE id=401")
    pinned = review(restore_db, target)

    run_apply(restore_db, target, pinned)

    statement = "SELECT label || '|' || created_at || '|' || updated_at FROM field_definition WHERE id=401"
    assert scalars(restore_db, statement) == [f"年龄|{stamp}|{stamp}"]


def _unit_reference_review(engine: Engine, table: str = "synthetic_ref") -> tuple[str, dict[str, str]]:
    """An obsolete unit 103 plus an unregistered table whose cascading FK points into unit."""
    target = snapshot(engine)
    sql(engine, "INSERT INTO unit (id, project_id, symbol, code, order_index) VALUES (103, 11, 'g', 'G', 3)")
    sql(
        engine,
        f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, unit_id INTEGER REFERENCES unit(id) ON DELETE CASCADE)",
    )
    return target, review(engine, target)


@pytest.mark.parametrize("table", ["synthetic_ref", "sqliteaudit"])
def test_should_refuse_an_unhandled_inbound_reference_to_an_obsolete_row(restore_db: Engine, table: str) -> None:
    """`sqliteaudit` is a legal table name that a `LIKE 'sqlite_%'` filter would skip."""
    target, pinned = _unit_reference_review(restore_db, table)
    sql(restore_db, f"INSERT INTO {table} (id, unit_id) VALUES (1, 103)")
    before = state(restore_db)

    assert refused(restore_db, target, pinned) == (500, "RESTORE_APPLY_INVALID")
    assert state(restore_db) == before


def test_should_delete_an_obsolete_row_that_an_unregistered_table_does_not_reference(restore_db: Engine) -> None:
    target, pinned = _unit_reference_review(restore_db)

    run_apply(restore_db, target, pinned)

    assert scalars(restore_db, "SELECT id FROM unit WHERE project_id=11 ORDER BY id") == [101, 102]


INBOUND_SHAPES = {
    "non_id_parent": "CREATE TABLE synthetic_code_ref (id INTEGER PRIMARY KEY, form_code TEXT REFERENCES form(code))",
    "composite": (
        "CREATE TABLE synthetic_pair_ref (id INTEGER PRIMARY KEY, form_id INTEGER, project_id INTEGER, "
        "FOREIGN KEY (form_id, project_id) REFERENCES form(id, project_id))"
    ),
}


@pytest.mark.parametrize("shape", sorted(INBOUND_SHAPES))
def test_should_refuse_a_composite_or_non_id_inbound_reference(restore_db: Engine, shape: str) -> None:
    target = snapshot(restore_db)
    sql(restore_db, "DELETE FROM visit_form WHERE id=903")
    sql(restore_db, INBOUND_SHAPES[shape])
    pinned = review(restore_db, target)
    before = state(restore_db)

    assert refused(restore_db, target, pinned) == (500, "RESTORE_SCHEMA_UNSUPPORTED")
    assert state(restore_db) == before


def test_should_refuse_a_foreign_project_agent_pointer_to_an_obsolete_definition(
    restore_db: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = snapshot(restore_db)
    sql(restore_db, OBSOLETE_DEFINITION)
    proposals(restore_db, [{"project_id": OTHER, "definition_id": 404, "approval_state": "rejected"}])
    pinned = review(restore_db, target)
    before = state(restore_db)
    suspend = apply.suspend_design_triggers
    suspended: list[Any] = []

    def recording(connection: Any) -> None:
        suspended.append(connection)
        suspend(connection)

    monkeypatch.setattr(apply, "suspend_design_triggers", recording)

    assert refused(restore_db, target, pinned) == (500, "RESTORE_APPLY_INVALID")
    assert suspended == [], "P6 refuses before any trigger suspension or graph DML"
    assert state(restore_db) == before


def _detached(engine: Engine) -> tuple[int, int, dict[str, Any]]:
    """An applied and a pending same-project change on obsolete definition 404, then the restore."""
    target = snapshot(engine)
    sql(engine, OBSOLETE_DEFINITION)
    applied, pending = proposals(
        engine,
        [
            {"definition_id": 404, "approval_state": "approved", "after_fingerprint": "f" * 64},
            {"definition_id": 404},
        ],
    )
    receipt = run_apply(engine, target, review(engine, target))
    return applied, pending, receipt


def _operations(engine: Engine) -> dict[int, dict[str, Any]]:
    table = AgentOperation.__table__
    with engine.connect() as connection:
        return {row["id"]: dict(row) for row in connection.execute(select(table)).mappings()}


def test_should_detach_same_project_agent_pointers_without_other_changes(restore_db: Engine) -> None:
    applied, pending, receipt = _detached(restore_db)

    rows = _operations(restore_db)
    assert set(rows) == {applied, pending}
    assert (rows[applied]["definition_id"], rows[applied]["approval_state"]) == (None, "approved")
    assert rows[applied]["after_fingerprint"] == "f" * 64
    assert rows[applied]["updated_at"] != PROPOSAL_STAMP
    assert (rows[pending]["definition_id"], rows[pending]["approval_state"]) == (None, "rejected")
    assert (receipt["detail"]["detached_pointers"], receipt["retired_proposals"]) == (2, 1)
    assert scalars(restore_db, "SELECT id FROM field_definition WHERE project_id=11 ORDER BY id") == [401, 402, 403]


def test_should_keep_owner_change_views_working_for_detached_pointers(restore_db: Engine, raw_client: Any) -> None:
    applied, pending, _receipt = _detached(restore_db)
    owner = {"Authorization": "Bearer " + create_access_token(OWNER[0], OWNER[1], 0)}

    listing = raw_client.get(f"/api/projects/{PROJECT}/agent-access/changes", headers=owner)
    detail = raw_client.get(f"/api/projects/{PROJECT}/agent-access/changes/{applied}", headers=owner)

    assert listing.status_code == 200 and detail.status_code == 200
    assert {item["change_id"]: item["definition_id"] for item in listing.json()["changes"]} == {applied: 0, pending: 0}
    assert detail.json()["definition_id"] == 0


def test_should_keep_agent_replay_and_rejection_semantics_for_detached_pointers(restore_db: Engine) -> None:
    applied, pending, _receipt = _detached(restore_db)

    with Session(restore_db) as session:
        project = session.get(Project, PROJECT)
        credential = session.get(AgentCredential, session.get(AgentOperation, applied).credential_id)
        replay = apply_shared_definition_change(
            session, credential, project, ApplySharedDefinitionChangeInput(project_id=PROJECT, change_id=applied)
        )
        with pytest.raises(AgentToolError) as rejected:
            apply_shared_definition_change(
                session, credential, project, ApplySharedDefinitionChangeInput(project_id=PROJECT, change_id=pending)
            )

    assert replay == {"change_id": applied, "applied": True, "replay": True, "project_fingerprint": "f" * 64}
    assert (rejected.value.status_code, rejected.value.domain_code) == (409, CODE_APPROVAL_REJECTED)


def test_should_retire_exactly_the_reviewed_proposals_with_one_audit_row_each(restore_db: Engine) -> None:
    target = snapshot(restore_db)
    sql(restore_db, "UPDATE form SET name='人口学资料' WHERE id=501")
    ids = proposals(
        restore_db,
        [
            {},
            {"approval_state": "approved"},
            {"expires_at": None},
            {"approval_state": "approved", "after_fingerprint": "e" * 64},
            {"approval_state": "rejected"},
            {"change_kind": None, "approval_state": None},
            {"project_id": OTHER},
        ],
    )
    before = _operations(restore_db)

    receipt = run_apply(restore_db, target, review(restore_db, target))

    after = _operations(restore_db)
    for row_id in ids[:3]:
        assert after[row_id] == {
            **before[row_id],
            "approval_state": "rejected",
            "updated_at": after[row_id]["updated_at"],
        }
        assert after[row_id]["updated_at"] != PROPOSAL_STAMP
    assert all(after[row_id] == before[row_id] for row_id in ids[3:])
    assert receipt["retired_proposals"] == 3


def test_should_write_exact_restore_retirement_audit_rows(restore_db: Engine) -> None:
    target = snapshot(restore_db)
    ids = proposals(restore_db, [{}, {"approval_state": "approved"}])
    credential = _operations(restore_db)[ids[0]]["credential_id"]

    run_apply(restore_db, target, review(restore_db, target))

    table = AgentAuditEvent.__table__
    with restore_db.connect() as connection:
        audits = connection.execute(select(table).order_by(table.c.id)).mappings().all()
    summary = {"admin_id": ADMIN[0], "admin_username": ADMIN[1], "reason": "restore_retire", "request_id": REQUEST}
    assert [
        (
            row["operation_id"],
            row["credential_id"],
            row["project_id"],
            row["actor_user_id"],
            row["tool_name"],
            row["result_code"],
            json.loads(row["summary_json"]),
        )
        for row in audits
    ] == [(row_id, credential, PROJECT, None, "shared_change.restore_retire", "rejected", summary) for row_id in ids]


def test_should_restore_legacy_check_boundaries_and_annotations_byte_exact(restore_db: Engine) -> None:
    sql(
        restore_db,
        "INSERT INTO field (id, form_id, variable_name, label, field_type, integer_digits, decimal_digits, "
        "precision, is_multi_record, table_type) VALUES "
        "(702, 502, 'LOW', '下界', '数值', 1, 0, 0, 0, '固定行'), "
        "(703, 502, 'HIGH', '上界', '数值', 20, 15, 15, 0, '固定行')",
    )
    sql(restore_db, "UPDATE form SET annotation_positions=:value WHERE id=502", value='{ "_form": {"y": -18} }')
    probe = (
        "SELECT variable_name, integer_digits, typeof(integer_digits), decimal_digits, precision, typeof(precision) "
        "FROM field WHERE form_id IN (501, 502) ORDER BY variable_name"
    )
    annotations = "SELECT id, annotation_positions FROM form WHERE project_id=11 ORDER BY id"
    with restore_db.connect() as connection:
        expected = connection.exec_driver_sql(probe).all(), connection.exec_driver_sql(annotations).all()
    target = snapshot(restore_db)
    sql(restore_db, "DELETE FROM field WHERE id IN (702, 703)")
    sql(restore_db, "UPDATE form SET annotation_positions=NULL WHERE project_id=11")

    run_apply(restore_db, target, review(restore_db, target))

    with restore_db.connect() as connection:
        assert (connection.exec_driver_sql(probe).all(), connection.exec_driver_sql(annotations).all()) == expected


def test_should_restore_only_the_project_allowlist(restore_db: Engine) -> None:
    sql(restore_db, "UPDATE project SET version='2', sponsor='申办方', crf_version_date='2026-01-02' WHERE id=11")
    target = snapshot(restore_db)
    sql(
        restore_db,
        "UPDATE project SET version='3', sponsor=NULL, crf_version_date=NULL, order_index=7, "
        "company_logo_path='logo.png', owner_id=3 WHERE id=11",
    )
    retained = "SELECT owner_id, order_index, company_logo_path, created_at, deleted_at FROM project WHERE id=11"
    with restore_db.connect() as connection:
        kept = connection.exec_driver_sql(retained).one()

    run_apply(restore_db, target, review(restore_db, target))

    with restore_db.connect() as connection:
        restored = connection.exec_driver_sql(
            "SELECT version, sponsor, crf_version_date FROM project WHERE id=11"
        ).one()
        assert connection.exec_driver_sql(retained).one() == kept
    assert tuple(restored) == ("2", "申办方", "2026-01-02")


# ---- O-1: generated valid targets and current states ------------------------------------------------------


def _project_ids(connection: Connection, statement: str) -> list[int]:
    return [row[0] for row in connection.exec_driver_sql(statement)]


def _swap_order(connection: Connection, rng: random.Random, names: Iterator[int]) -> None:
    table = rng.choice(["unit", "codelist", "field_definition", "form"])
    ids = _project_ids(connection, f"SELECT id FROM {table} WHERE project_id=11 ORDER BY id")
    if len(ids) >= 2:
        _swap_values(connection, table, "order_index", *rng.sample(ids, 2), -1_000_000)


def _swap_sequence(connection: Connection, rng: random.Random, names: Iterator[int]) -> None:
    ids = _project_ids(connection, "SELECT id FROM visit WHERE project_id=11 ORDER BY id")
    if len(ids) >= 2:
        _swap_values(connection, "visit", "sequence", *rng.sample(ids, 2), 1_000_000)


def _swap_code(connection: Connection, rng: random.Random, names: Iterator[int]) -> None:
    table = rng.choice(["unit", "codelist", "form", "visit"])
    ids = _project_ids(connection, f"SELECT id FROM {table} WHERE project_id=11 ORDER BY id")
    if len(ids) >= 2:
        _swap_values(connection, table, "code", *rng.sample(ids, 2), "__TMP__")


def _swap_decode(connection: Connection, rng: random.Random, names: Iterator[int]) -> None:
    lists = _project_ids(
        connection,
        "SELECT codelist_id FROM codelist_option o JOIN codelist c ON c.id=o.codelist_id WHERE c.project_id=11 "
        "GROUP BY codelist_id HAVING count(*) >= 2 ORDER BY codelist_id",
    )
    if lists:
        ids = _project_ids(
            connection, f"SELECT id FROM codelist_option WHERE codelist_id={rng.choice(lists)} ORDER BY id"
        )
        _swap_values(connection, "codelist_option", "decode", *rng.sample(ids, 2), "临时值")


def _rename(connection: Connection, rng: random.Random, names: Iterator[int]) -> None:
    table, column = rng.choice(
        [("form", "name"), ("codelist", "name"), ("field_definition", "label"), ("visit", "name"), ("unit", "symbol")]
    )
    ids = _project_ids(connection, f"SELECT id FROM {table} WHERE project_id=11 ORDER BY id")
    if ids:
        connection.exec_driver_sql(f"UPDATE {table} SET {column}=? WHERE id=?", (f"名称{next(names)}", rng.choice(ids)))


def _drop_visit_form(connection: Connection, rng: random.Random, names: Iterator[int]) -> None:
    ids = _project_ids(
        connection,
        "SELECT vf.id FROM visit_form vf JOIN visit v ON v.id=vf.visit_id WHERE v.project_id=11 ORDER BY vf.id",
    )
    if ids:
        connection.exec_driver_sql("DELETE FROM visit_form WHERE id=?", (rng.choice(ids),))


def _add_visit_form(connection: Connection, rng: random.Random, names: Iterator[int]) -> None:
    pairs = connection.exec_driver_sql(
        "SELECT v.id, f.id FROM visit v JOIN form f ON f.project_id=v.project_id WHERE v.project_id=11 "
        "AND NOT EXISTS (SELECT 1 FROM visit_form vf WHERE vf.visit_id=v.id AND vf.form_id=f.id) ORDER BY v.id, f.id"
    ).all()
    if pairs:
        visit_id, form_id = rng.choice(pairs)
        sequence = connection.exec_driver_sql(
            "SELECT coalesce(max(sequence), 0) + 1 FROM visit_form WHERE visit_id=?", (visit_id,)
        ).scalar()
        connection.exec_driver_sql(
            "INSERT INTO visit_form (visit_id, form_id, sequence) VALUES (?, ?, ?)", (visit_id, form_id, sequence)
        )


def _swap_definitions(connection: Connection, rng: random.Random, names: Iterator[int]) -> None:
    forms = _project_ids(
        connection,
        "SELECT ff.form_id FROM form_field ff JOIN form f ON f.id=ff.form_id WHERE f.project_id=11 "
        "AND ff.field_definition_id IS NOT NULL GROUP BY ff.form_id HAVING count(*) >= 2 ORDER BY ff.form_id",
    )
    if forms:
        ids = _project_ids(
            connection,
            f"SELECT id FROM form_field WHERE form_id={rng.choice(forms)} AND field_definition_id IS NOT NULL ORDER BY id",
        )
        _swap_values(connection, "form_field", "field_definition_id", *rng.sample(ids, 2), None)


def _readd_form_field(connection: Connection, rng: random.Random, names: Iterator[int]) -> None:
    rows = connection.exec_driver_sql(
        "SELECT ff.id, ff.form_id, ff.field_definition_id, ff.order_index FROM form_field ff JOIN form f "
        "ON f.id=ff.form_id WHERE f.project_id=11 AND ff.field_definition_id IS NOT NULL ORDER BY ff.id"
    ).all()
    if rows:
        row_id, form_id, definition_id, order_index = rng.choice(rows)
        connection.exec_driver_sql("DELETE FROM form_field WHERE id=?", (row_id,))
        connection.exec_driver_sql(
            "INSERT INTO form_field (form_id, field_definition_id, is_log_row, order_index, required, inline_mark) "
            "VALUES (?, ?, 0, ?, 0, 0)",
            (form_id, definition_id, order_index),
        )


def _add_unit(connection: Connection, rng: random.Random, names: Iterator[int]) -> None:
    number = next(names)
    order = connection.exec_driver_sql(
        "SELECT coalesce(max(order_index), 0) + 1 FROM unit WHERE project_id=11"
    ).scalar()
    connection.exec_driver_sql(
        "INSERT INTO unit (project_id, symbol, code, order_index) VALUES (11, ?, ?, ?)",
        (f"u{number}", f"U{number}", order),
    )


def _drop_free_unit(connection: Connection, rng: random.Random, names: Iterator[int]) -> None:
    ids = _project_ids(
        connection,
        "SELECT id FROM unit u WHERE project_id=11 AND NOT EXISTS (SELECT 1 FROM field_definition d WHERE d.unit_id=u.id) "
        "AND NOT EXISTS (SELECT 1 FROM field l WHERE l.unit_id=u.id) ORDER BY id",
    )
    if ids:
        connection.exec_driver_sql("DELETE FROM unit WHERE id=?", (rng.choice(ids),))


def _relink_unit(connection: Connection, rng: random.Random, names: Iterator[int]) -> None:
    definitions = _project_ids(connection, "SELECT id FROM field_definition WHERE project_id=11 ORDER BY id")
    units = [None, *_project_ids(connection, "SELECT id FROM unit WHERE project_id=11 ORDER BY id")]
    if definitions:
        connection.exec_driver_sql(
            "UPDATE field_definition SET unit_id=? WHERE id=?", (rng.choice(units), rng.choice(definitions))
        )


def _drop_codelist(connection: Connection, rng: random.Random, names: Iterator[int]) -> None:
    ids = _project_ids(connection, "SELECT id FROM codelist WHERE project_id=11 ORDER BY id")
    if ids:
        connection.exec_driver_sql("DELETE FROM codelist WHERE id=?", (rng.choice(ids),))


def _drop_form(connection: Connection, rng: random.Random, names: Iterator[int]) -> None:
    ids = _project_ids(connection, "SELECT id FROM form WHERE project_id=11 ORDER BY id")
    if ids:
        connection.exec_driver_sql("DELETE FROM form WHERE id=?", (rng.choice(ids),))


MUTATIONS: tuple[Callable[[Connection, random.Random, Iterator[int]], None], ...] = (
    _swap_order,
    _swap_sequence,
    _swap_code,
    _swap_decode,
    _rename,
    _drop_visit_form,
    _add_visit_form,
    _swap_definitions,
    _readd_form_field,
    _add_unit,
    _drop_free_unit,
    _relink_unit,
    _drop_codelist,
    _drop_form,
)


def _mutate(engine: Engine, rng: random.Random, names: Iterator[int]) -> None:
    for mutation in rng.choices(MUTATIONS, k=rng.randint(1, 5)):
        with engine.begin() as connection:
            mutation(connection, rng, names)


@pytest.mark.parametrize("seed_value", range(16))
def test_should_reach_the_reviewed_graph_for_generated_valid_states(restore_db: Engine, seed_value: int) -> None:
    rng, names = random.Random(seed_value), itertools.count()
    _mutate(restore_db, rng, names)
    target = snapshot(restore_db)
    _mutate(restore_db, rng, names)
    pinned = review(restore_db, target)
    plan, live = expected_plan(restore_db, target), live_max(restore_db)

    run_apply(restore_db, target, pinned)

    assert proved_hash(restore_db, plan, live) == plan.logical_result_hash
    assert scalars(restore_db, "PRAGMA foreign_key_check") == []
    assert design_triggers(restore_db) == EXPECTED_TRIGGERS
