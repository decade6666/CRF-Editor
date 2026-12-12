"""C6 S3a-1: restore plan derivation, final-state shadow check and parking feasibility.

Schema-sensitive cases run on an ``init_db()`` schema so the migration-only order uniques exist.
"""

from __future__ import annotations

import copy
import json
import random
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from src import database
from src.models import CodeList, CodeListOption, FieldDefinition, Form, FormField, Project, Unit, User, Visit, VisitForm
from src.models.field import Field
from src.services import design_restore_plan as plan
from src.services import design_snapshot_service
from src.services.design_revision_service import (
    design_trigger_statements,
    drop_design_triggers,
    reinstall_design_triggers,
)
from src.services.design_snapshot_service import (
    FrozenProjectDesign,
    SnapshotError,
    capture_project_design,
    decode_project_design,
)

PROJECT = 7
OTHER = 8
ANNOTATIONS = '{"AGE":{"y":10},"_form":{"y":-5}}'
INT64_MAX = 2**63 - 1
CHILD_TABLES = ("codelist_option", "form_field", "field", "visit_form")


@pytest.fixture
def plan_engine(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Engine:
    monkeypatch.setattr(database, "get_engine", lambda: engine)
    database.init_db()
    with Session(engine) as session:
        owner = User(username="synthetic-plan-owner", is_admin=False)
        session.add(owner)
        session.flush()
        session.add_all(
            [
                Project(id=PROJECT, name="恢复计划测试", version="1", owner_id=owner.id),
                Project(id=OTHER, name="其他项目", version="1", owner_id=owner.id),
            ]
        )
        session.flush()
        session.add_all(
            [
                Unit(id=101, project_id=PROJECT, symbol="kg", code="KG", order_index=1),
                Unit(id=102, project_id=PROJECT, symbol="cm", code="CM", order_index=2),
                CodeList(id=201, project_id=PROJECT, name="性别", code="SEX", order_index=1),
                CodeList(id=202, project_id=PROJECT, name="是否", code="YN", order_index=2),
                Form(
                    id=501,
                    project_id=PROJECT,
                    name="人口学",
                    code="DM",
                    order_index=1,
                    annotation_positions=ANNOTATIONS,
                ),
                Form(id=502, project_id=PROJECT, name="生命体征", code="VS", order_index=2),
                Visit(id=801, project_id=PROJECT, name="筛选", code="V1", sequence=1),
                Visit(id=802, project_id=PROJECT, name="基线", code="V2", sequence=2),
            ]
        )
        session.flush()
        session.add_all(
            [
                CodeListOption(id=301, codelist_id=201, code="M", decode="男", order_index=1),
                CodeListOption(id=302, codelist_id=201, code="F", decode="女", order_index=2),
                CodeListOption(id=303, codelist_id=202, code="Y", decode="是", order_index=1),
                FieldDefinition(
                    id=401, project_id=PROJECT, variable_name="AGE", label="年龄", field_type="数值", unit_id=101
                ),
                FieldDefinition(
                    id=402, project_id=PROJECT, variable_name="SEX", label="性别", field_type="单选", codelist_id=201
                ),
                FieldDefinition(
                    id=403, project_id=PROJECT, variable_name="WT", label="体重", field_type="数值", unit_id=101
                ),
            ]
        )
        session.flush()
        session.add_all(
            [
                FormField(id=601, form_id=501, field_definition_id=401, order_index=1),
                FormField(id=602, form_id=501, field_definition_id=402, order_index=2),
                FormField(id=603, form_id=502, field_definition_id=403, order_index=1),
                Field(id=701, form_id=501, variable_name="OLD", label="旧版", field_type="文本"),
                VisitForm(id=901, visit_id=801, form_id=501, sequence=1),
                VisitForm(id=902, visit_id=801, form_id=502, sequence=2),
                VisitForm(id=903, visit_id=802, form_id=501, sequence=1),
            ]
        )
        session.commit()
    return engine


def _sql(engine: Engine, *statements: str) -> None:
    with engine.begin() as connection:
        for statement in statements:
            connection.exec_driver_sql(statement)


def _capture(engine: Engine, project_id: int = PROJECT) -> FrozenProjectDesign:
    with Session(engine) as session:
        return capture_project_design(session, project_id)


def _build(engine: Engine, target: FrozenProjectDesign) -> plan.RestorePlan:
    with Session(engine) as session:
        current = capture_project_design(session, PROJECT)
        return plan.build_restore_plan(session, current=current, target=target)


def _refused(engine: Engine, target: FrozenProjectDesign, code: str) -> SnapshotError:
    with pytest.raises(SnapshotError) as caught:
        _build(engine, target)
    assert caught.value.code == code
    return caught.value


def _edited(design: FrozenProjectDesign, edit: Callable[[dict[str, Any]], None]) -> FrozenProjectDesign:
    payload = design.to_dict()
    edit(payload)
    return decode_project_design(json.dumps(payload, ensure_ascii=False))


def _row(payload: dict[str, Any], table: str, row_id: int) -> dict[str, Any]:
    return next(row for row in payload["tables"][table] if row["id"] == row_id)


def _need(result: plan.RestorePlan, table: str, column: str) -> plan.ParkingNeed | None:
    return next((need for need in result.parking if (need.table, need.column) == (table, column)), None)


def _assert_survivor_parents(result: plan.RestorePlan) -> None:
    parents = {"codelist_option": "codelist", "form_field": "form", "field": "form", "visit_form": "visit"}
    planned = result.planned.to_dict()["tables"]
    for child, parent in parents.items():
        column = plan.CHILD_PARENTS[child]
        for row_id in result.tables[child].survivors:
            assert _row({"tables": planned}, child, row_id)[column] in result.tables[parent].survivors


# --- S/T/O classification -------------------------------------------------------------


def test_should_classify_every_row_as_survivor_when_target_equals_current(plan_engine: Engine) -> None:
    target = _capture(plan_engine)

    result = _build(plan_engine, target)

    for name, table in result.tables.items():
        assert (table.targets, table.obsolete, table.rebound) == ((), (), ()), name
        assert table.survivors == tuple(sorted(row["id"] for row in target.to_dict()["tables"][name]))
    assert result.parking == ()
    _assert_survivor_parents(result)


def test_should_classify_target_only_rows_as_t_and_current_only_rows_as_o(plan_engine: Engine) -> None:
    target = _capture(plan_engine)
    _sql(
        plan_engine,
        "INSERT INTO unit(id, project_id, symbol, code, order_index) VALUES (103, 7, 'mm', 'MM', 3)",
        "DELETE FROM codelist_option WHERE id=303",
    )

    result = _build(plan_engine, target)

    assert (result.tables["unit"].obsolete, result.tables["unit"].targets) == ((103,), ())
    assert (result.tables["codelist_option"].targets, result.tables["codelist_option"].obsolete) == ((303,), ())


def test_should_plan_a_target_whose_table_is_empty(plan_engine: Engine) -> None:
    target = _edited(_capture(plan_engine), lambda payload: payload["tables"]["field"].clear())

    result = _build(plan_engine, target)

    assert result.tables["field"] == plan.TablePlan((), (), (701,), ())
    assert result.planned.to_dict()["tables"]["field"] == []


def test_should_treat_an_id_reused_by_another_project_as_target_only(plan_engine: Engine) -> None:
    target = _capture(plan_engine)
    _sql(
        plan_engine,
        "DELETE FROM visit_form WHERE form_id=502",
        "DELETE FROM form_field WHERE form_id=502",
        "DELETE FROM form WHERE id=502",
        "INSERT INTO form(id, project_id, name, paper_orientation) VALUES (502, 8, '他项目表单', 'auto')",
    )

    result = _build(plan_engine, target)

    assert 502 in result.tables["form"].targets
    assert 502 not in result.tables["form"].survivors + result.tables["form"].obsolete
    assert {603} <= set(result.tables["form_field"].targets)


@pytest.mark.parametrize(
    ("table", "row_id", "statement"),
    [
        ("codelist_option", 302, "UPDATE codelist_option SET codelist_id=202, order_index=2 WHERE id=302"),
        ("form_field", 603, "UPDATE form_field SET form_id=501 WHERE id=603"),
        ("field", 701, "UPDATE field SET form_id=502 WHERE id=701"),
        ("visit_form", 902, "UPDATE visit_form SET visit_id=802, sequence=2 WHERE id=902"),
    ],
    ids=CHILD_TABLES,
)
def test_should_rebind_a_child_whose_parent_changed(
    plan_engine: Engine, table: str, row_id: int, statement: str
) -> None:
    target = _capture(plan_engine)
    _sql(plan_engine, statement)

    result = _build(plan_engine, target)

    assert row_id in result.tables[table].obsolete
    assert row_id in result.tables[table].targets
    assert row_id in result.tables[table].rebound
    _assert_survivor_parents(result)


def test_should_rebind_a_visit_form_whose_form_changed(plan_engine: Engine) -> None:
    target = _capture(plan_engine)
    _sql(plan_engine, "UPDATE visit_form SET form_id=502 WHERE id=903")

    result = _build(plan_engine, target)

    assert result.tables["visit_form"].rebound == (903,)
    assert _need(result, "visit_form", "form_id") is None


def test_should_take_the_project_allowlist_from_the_target_and_identity_from_current(plan_engine: Engine) -> None:
    target = _capture(plan_engine)
    _sql(plan_engine, "UPDATE project SET name='改名', order_index=5, company_logo_path='logo-x.png' WHERE id=7")
    current = _capture(plan_engine)

    planned = _build(plan_engine, target).planned.to_dict()

    assert planned["project"]["name"] == "恢复计划测试"
    assert planned["project"]["order_index"] == 5
    assert planned["asset_references"] == current.to_dict()["asset_references"]
    assert planned["tables"] == target.to_dict()["tables"]


def test_should_refuse_a_target_from_another_project(plan_engine: Engine) -> None:
    _refused(plan_engine, _capture(plan_engine, OTHER), "RESTORE_PLAN_INVALID")


PARENT_TABLES = {"codelist_option": "codelist", "form_field": "form", "field": "form", "visit_form": "visit"}
GENERATED_GRAPHS = 200


def _random_graph(base: dict[str, Any], rng: random.Random) -> dict[str, Any]:
    """Drop/add parents and drop/rebind/add children, keeping every parent link closed."""
    payload = copy.deepcopy(base)
    tables = payload["tables"]
    for parent in ("codelist", "form", "visit"):
        if len(tables[parent]) > 1 and rng.random() < 0.4:
            tables[parent].remove(rng.choice(tables[parent]))
        if rng.random() < 0.4:
            tables[parent].append({**rng.choice(tables[parent]), "id": rng.choice([7001, 7002])})
    form_ids = [row["id"] for row in tables["form"]]
    for child, parent in PARENT_TABLES.items():
        column = plan.CHILD_PARENTS[child]
        parent_ids = [row["id"] for row in tables[parent]]
        kept = [row for row in tables[child] if row[column] in parent_ids and rng.random() > 0.2]
        for row in kept:
            if rng.random() < 0.3:
                row[column] = rng.choice(parent_ids)
            if child == "visit_form" and rng.random() < 0.3:
                row["form_id"] = rng.choice(form_ids)
        if rng.random() < 0.4:
            kept.append(
                {**rng.choice(base["tables"][child]), "id": rng.choice([8001, 8002]), column: rng.choice(parent_ids)}
            )
        tables[child] = kept
    return payload


def _generated_pairs(engine: Engine) -> Any:
    base = _capture(engine).to_dict()
    for seed in range(GENERATED_GRAPHS):
        rng = random.Random(seed)
        yield seed, _random_graph(base, rng), _random_graph(base, rng)


def test_should_keep_survivor_children_under_survivor_parents_on_generated_graphs(plan_engine: Engine) -> None:
    for seed, present, planned in _generated_pairs(plan_engine):
        plans = plan.classify(present, planned)

        for child, parent in PARENT_TABLES.items():
            column = plan.CHILD_PARENTS[child]
            targets = {row["id"]: row for row in planned["tables"][child]}
            parents = {targets[row_id][column] for row_id in plans[child].survivors}
            assert parents <= set(plans[parent].survivors), (seed, child)


def test_should_partition_both_graphs_on_generated_graphs(plan_engine: Engine) -> None:
    for seed, present, planned in _generated_pairs(plan_engine):
        plans = plan.classify(present, planned)

        for table, item in plans.items():
            current = {row["id"] for row in present["tables"][table]}
            target = {row["id"] for row in planned["tables"][table]}
            survivors, targets, obsolete = set(item.survivors), set(item.targets), set(item.obsolete)
            assert survivors | targets == target and not survivors & targets, (seed, table)
            assert survivors | obsolete == current and not survivors & obsolete, (seed, table)
            assert set(item.rebound) == targets & obsolete, (seed, table)


# --- Logical hash and contract digest -------------------------------------------------------


def test_should_hash_the_planned_graph_by_logical_id_regardless_of_row_order(plan_engine: Engine) -> None:
    result = _build(plan_engine, _capture(plan_engine))
    payload = result.planned.to_dict()
    for rows in payload["tables"].values():
        rows.reverse()

    assert plan.logical_result_hash(payload) == result.logical_result_hash
    assert result.logical_result_hash == plan.logical_result_hash(result.planned.to_dict())


def test_should_bind_the_contract_version_into_the_logical_hash(
    plan_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _build(plan_engine, _capture(plan_engine)).planned.to_dict()
    original = plan.logical_result_hash(payload)

    monkeypatch.setattr(plan, "RESTORE_CONTRACT_VERSION", plan.RESTORE_CONTRACT_VERSION + 1)

    assert plan.logical_result_hash(payload) != original


def test_should_change_the_contract_digest_when_the_live_schema_inventory_changes(plan_engine: Engine) -> None:
    target = _capture(plan_engine)
    first = _build(plan_engine, target).contract_digest
    assert _build(plan_engine, target).contract_digest == first

    _sql(plan_engine, "CREATE UNIQUE INDEX test_unit_symbol ON unit(project_id, symbol)")

    assert _build(plan_engine, target).contract_digest != first


def _unit_symbol_made_private(roles: Callable[[], dict[str, Any]]) -> Callable[[], dict[str, Any]]:
    def changed() -> dict[str, Any]:
        current = roles()
        unit = current["unit"]
        design = tuple(column for column in unit["design"] if column != "symbol")
        return {**current, "unit": {**unit, "design": design, "private": (*unit["private"], "symbol")}}

    return changed


def _parking_methods_swapped(choose: Callable[[Any], Any]) -> Callable[[Any], Any]:
    swapped = {"below_min": "above_max", "above_max": "below_min"}

    def changed(scope: Any) -> Any:
        choice = choose(scope)
        return choice and (choice[0], swapped.get(choice[1], choice[1]))

    return changed


@pytest.mark.parametrize(
    ("name", "changed"),
    [
        ("RESTORE_CONTRACT_VERSION", lambda value: value + 1),
        ("SNAPSHOT_SCHEMA_VERSION", lambda value: value + 1),
        ("QUICK_CODEC", lambda value: f"{value}-next"),
        ("snapshot_column_roles", _unit_symbol_made_private),
        ("_parking_column", _parking_methods_swapped),
    ],
    ids=["contract-version", "snapshot-schema-version", "codec", "column-roles", "parking-choice"],
)
def test_should_bind_every_contract_component_into_the_digest(
    plan_engine: Engine, monkeypatch: pytest.MonkeyPatch, name: str, changed: Callable[[Any], Any]
) -> None:
    target = _capture(plan_engine)
    before = _build(plan_engine, target).contract_digest

    monkeypatch.setattr(plan, name, changed(getattr(plan, name)))

    assert _build(plan_engine, target).contract_digest != before


# --- Apply-time ID map (the stub S3b extends) ------------------------------------------------

FRESH = {
    "field_definition": {404: 9404},
    "form": {503: 9503, 505: 9505},
    "form_field": {604: 9604},
    "visit_form": {904: 9904},
}


def _new_graph(payload: dict[str, Any]) -> None:
    """Target-only rows in four tables, linked to each other and from the survivor form_field 603."""
    tables = payload["tables"]
    tables["field_definition"].append(
        {**_row(payload, "field_definition", 403), "id": 404, "variable_name": "HT", "order_index": 9}
    )
    tables["form"].append({**_row(payload, "form", 502), "id": 503, "name": "新表单", "code": "NEW", "order_index": 3})
    tables["form"].append(
        {**_row(payload, "form", 502), "id": 505, "name": "另一表单", "code": "NEW2", "order_index": 4}
    )
    tables["form_field"].append({**_row(payload, "form_field", 603), "id": 604, "form_id": 503})
    _row(payload, "form_field", 603)["field_definition_id"] = 404
    tables["visit_form"].append({**_row(payload, "visit_form", 903), "id": 904, "form_id": 503, "sequence": 2})


def test_should_reproduce_the_logical_hash_after_inverse_mapping_a_fresh_id_graph(plan_engine: Engine) -> None:
    result = _build(plan_engine, _edited(_capture(plan_engine), _new_graph))
    physical = result.planned.to_dict()
    _row(physical, "field_definition", 404)["id"] = 9404
    _row(physical, "form", 505)["id"] = 9505
    _row(physical, "form", 503)["id"] = 9503
    _row(physical, "form_field", 604).update(id=9604, form_id=9503)
    _row(physical, "form_field", 603)["field_definition_id"] = 9404
    _row(physical, "visit_form", 904).update(id=9904, form_id=9503)
    for rows in physical["tables"].values():
        rows.sort(key=lambda row: -row["id"])
    assert plan.logical_result_hash(physical) != result.logical_result_hash

    logical = plan.inverse_mapped_payload(physical, FRESH)

    assert plan.logical_result_hash(logical) == result.logical_result_hash
    assert all(rows == sorted(rows, key=lambda row: row["id"]) for rows in logical["tables"].values())


def test_should_accept_an_injective_fresh_map_over_exactly_the_target_only_keys(plan_engine: Engine) -> None:
    result = _build(plan_engine, _edited(_capture(plan_engine), _new_graph))

    with plan_engine.connect() as connection:
        assert plan.validate_id_map(connection, result, FRESH) is None


@pytest.mark.parametrize(
    "forged",
    [
        {**FRESH, "form": {503: 9503, 505: 9503}},
        {**FRESH, "form": {503: 9503}},
        {**FRESH, "form": {503: 9503, 505: 9505, 501: 9501}},
        {table: mapping for table, mapping in FRESH.items() if table != "visit_form"},
        {**FRESH, "user": {1: 9001}},
        {**FRESH, "project": {7: 9007}},
        {**FRESH, "form": {503: 9500, 505: 9505}},
        {**FRESH, "form": {503: 501, 505: 9505}},
        {**FRESH, "form": {503: 505, 505: 9505}},
        {**FRESH, "form": {503: 0, 505: 9505}},
        {**FRESH, "form": {503: True, 505: 9505}},
        {**FRESH, "form": {503: 2**63, 505: 9505}},
        {**FRESH, "form": {503: "9503", 505: 9505}},
    ],
    ids=[
        "non-injective",
        "missing-key",
        "survivor-key",
        "missing-table",
        "foreign-table",
        "project-table",
        "live-other-project",
        "live-survivor",
        "target-key",
        "zero",
        "bool",
        "beyond-int64",
        "text",
    ],
)
def test_should_refuse_a_forged_id_map(plan_engine: Engine, forged: dict[str, dict[int, Any]]) -> None:
    _sql(
        plan_engine, "INSERT INTO form(id, project_id, name, paper_orientation) VALUES (9500, 8, '他项目表单', 'auto')"
    )
    result = _build(plan_engine, _edited(_capture(plan_engine), _new_graph))

    with plan_engine.connect() as connection, pytest.raises(SnapshotError) as caught:
        plan.validate_id_map(connection, result, forged)

    assert (caught.value.code, caught.value.status_code) == ("RESTORE_MAP_INVALID", 500)
    assert caught.value.__cause__ is None and caught.value.__context__ is None


def test_should_find_a_live_collision_beyond_the_first_query_chunk(plan_engine: Engine) -> None:
    def many_units(payload: dict[str, Any]) -> None:
        template = _row(payload, "unit", 102)
        extra = [{**template, "id": 1000 + i, "code": f"U{i}", "order_index": 100 + i} for i in range(501)]
        payload["tables"]["unit"].extend(extra)

    _sql(plan_engine, "INSERT INTO unit(id, project_id, symbol, code, order_index) VALUES (20500, 8, 'x', 'X', 1)")
    result = _build(plan_engine, _edited(_capture(plan_engine), many_units))
    forged = {"unit": {1000 + i: 20000 + i for i in range(501)}}

    with plan_engine.connect() as connection, pytest.raises(SnapshotError) as caught:
        plan.validate_id_map(connection, result, forged)

    assert caught.value.code == "RESTORE_MAP_INVALID"


def test_should_refuse_a_map_keyed_by_a_bool_alias_of_a_target_key(plan_engine: Engine) -> None:
    def unit_one(payload: dict[str, Any]) -> None:
        payload["tables"]["unit"].insert(0, {**_row(payload, "unit", 102), "id": 1, "code": "ONE", "order_index": 5})

    result = _build(plan_engine, _edited(_capture(plan_engine), unit_one))
    assert result.tables["unit"].targets == (1,)

    with plan_engine.connect() as connection, pytest.raises(SnapshotError) as caught:
        plan.validate_id_map(connection, result, {"unit": {True: 9001}})

    assert caught.value.code == "RESTORE_MAP_INVALID"


@pytest.mark.parametrize("logical_id", [0, -5])
def test_should_accept_a_map_for_a_target_only_row_with_a_non_positive_logical_id(
    plan_engine: Engine, logical_id: int
) -> None:
    def add_unit(payload: dict[str, Any]) -> None:
        extra = {**_row(payload, "unit", 102), "id": logical_id, "code": "LOW", "order_index": 9}
        payload["tables"]["unit"].append(extra)

    result = _build(plan_engine, _edited(_capture(plan_engine), add_unit))
    assert result.tables["unit"].targets == (logical_id,)

    with plan_engine.connect() as connection:
        assert plan.validate_id_map(connection, result, {"unit": {logical_id: 9101}}) is None


# --- Final-state shadow check ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("table", "column", "first", "second"),
    [
        ("form", "name", 501, 502),
        ("unit", "code", 101, 102),
        ("visit", "sequence", 801, 802),
        ("form", "order_index", 501, 502),
        ("codelist", "order_index", 201, 202),
    ],
)
def test_should_refuse_a_planned_graph_with_a_duplicate_unique_tuple(
    plan_engine: Engine, table: str, column: str, first: int, second: int
) -> None:
    def duplicate(payload: dict[str, Any]) -> None:
        _row(payload, table, second)[column] = _row(payload, table, first)[column]

    error = _refused(plan_engine, _edited(_capture(plan_engine), duplicate), "RESTORE_PLAN_INVALID")

    assert error.status_code == 422


def test_should_accept_duplicate_null_codes_and_order_indexes(plan_engine: Engine) -> None:
    def nulls(payload: dict[str, Any]) -> None:
        for row_id in (501, 502):
            _row(payload, "form", row_id).update(code=None, order_index=None)

    result = _build(plan_engine, _edited(_capture(plan_engine), nulls))

    assert {row["code"] for row in result.planned.to_dict()["tables"]["form"]} == {None}


@pytest.mark.parametrize(
    ("table", "row_id", "column", "value"),
    [
        ("field_definition", 401, "integer_digits", 25),
        ("field_definition", 401, "decimal_digits", 16),
        ("visit", 801, "sequence", 0),
        ("visit_form", 901, "sequence", 0),
        ("field", 701, "precision", 16),
    ],
)
def test_should_refuse_a_planned_graph_that_breaks_a_check_constraint(
    plan_engine: Engine, table: str, row_id: int, column: str, value: int
) -> None:
    def breach(payload: dict[str, Any]) -> None:
        _row(payload, table, row_id)[column] = value

    _refused(plan_engine, _edited(_capture(plan_engine), breach), "RESTORE_PLAN_INVALID")


def test_should_enforce_a_unique_index_found_only_in_the_live_schema(plan_engine: Engine) -> None:
    _sql(plan_engine, "CREATE UNIQUE INDEX test_unit_symbol ON unit(project_id, symbol)")

    def same_symbol(payload: dict[str, Any]) -> None:
        _row(payload, "unit", 102)["symbol"] = "kg"

    _refused(plan_engine, _edited(_capture(plan_engine), same_symbol), "RESTORE_PLAN_INVALID")


def test_should_keep_values_out_of_a_constraint_refusal(plan_engine: Engine) -> None:
    def duplicate(payload: dict[str, Any]) -> None:
        _row(payload, "form", 502)["name"] = "人口学"

    error = _refused(plan_engine, _edited(_capture(plan_engine), duplicate), "RESTORE_PLAN_INVALID")

    assert "人口学" not in str(error)
    assert error.__cause__ is None and error.__context__ is None


def test_should_refuse_a_target_whose_links_do_not_close(plan_engine: Engine) -> None:
    payload = _capture(plan_engine).to_dict()
    _row(payload, "form_field", 601)["field_definition_id"] = 999
    unchecked = FrozenProjectDesign(json.dumps(payload, ensure_ascii=False), "0" * 64)

    error = _refused(plan_engine, unchecked, "SNAPSHOT_INVALID")

    assert error.status_code == 422


# --- Live-schema inventory: fail closed ------------------------------------------------------


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE UNIQUE INDEX test_partial ON unit(project_id, symbol) WHERE code IS NOT NULL",
        "CREATE UNIQUE INDEX test_expression ON unit(project_id, lower(symbol))",
        "CREATE UNIQUE INDEX test_unscoped ON form(name)",
        "CREATE UNIQUE INDEX test_parent_only ON field(form_id)",
        "CREATE UNIQUE INDEX test_project_unique ON project(id, name)",
        "CREATE UNIQUE INDEX test_mixed ON field_definition(project_id, variable_name, created_at)",
        "CREATE UNIQUE INDEX test_unparkable ON visit(project_id, id)",
        "CREATE TRIGGER test_audit AFTER INSERT ON form BEGIN SELECT 1; END",
        "CREATE TRIGGER crf_design_v1_extra AFTER INSERT ON form BEGIN SELECT 1; END",
        'CREATE TRIGGER test_upper AFTER INSERT ON "FORM" BEGIN SELECT 1; END',
        "CREATE TEMP TRIGGER test_temp AFTER INSERT ON main.form BEGIN SELECT 1; END",
        "CREATE TRIGGER test_state AFTER UPDATE ON project_design_state BEGIN SELECT 1; END",
        'DROP TRIGGER "crf_design_v1_visit_form_delete"',
        "ALTER TABLE unit ADD COLUMN test_extra TEXT",
        "DROP TABLE visit_form",
    ],
    ids=[
        "partial",
        "expression",
        "unscoped",
        "parent-only",
        "project-unique",
        "non-design-unique-column",
        "unparkable",
        "foreign-trigger",
        "prefixed-extra-trigger",
        "upper-case-table-trigger",
        "temp-trigger",
        "revision-state-trigger",
        "missing-trigger",
        "unclassified-column",
        "missing-table",
    ],
)
def test_should_refuse_a_live_schema_inventory_it_cannot_reason_about(plan_engine: Engine, statement: str) -> None:
    _sql(plan_engine, statement)

    with plan_engine.connect() as connection, pytest.raises(SnapshotError) as caught:
        plan.read_schema_inventory(connection)

    assert (caught.value.code, caught.value.status_code) == ("RESTORE_SCHEMA_UNSUPPORTED", 500)


def test_should_refuse_a_revision_trigger_whose_body_drifted(plan_engine: Engine) -> None:
    _sql(
        plan_engine,
        'DROP TRIGGER "crf_design_v1_form_insert"',
        'CREATE TRIGGER "crf_design_v1_form_insert" AFTER INSERT ON "form" BEGIN SELECT 1; END',
    )

    with plan_engine.connect() as connection, pytest.raises(SnapshotError) as caught:
        plan.read_schema_inventory(connection)

    assert caught.value.code == "RESTORE_SCHEMA_UNSUPPORTED"


def _visit_form_definition(
    key: str = "id INTEGER PRIMARY KEY",
    rules: str = "UNIQUE (visit_id, form_id), UNIQUE (visit_id, sequence)",
    suffix: str = "",
    sequence: str = "sequence INTEGER NOT NULL",
) -> str:
    return (
        f"({key}, visit_id INTEGER NOT NULL REFERENCES visit(id) ON DELETE CASCADE, "
        "form_id INTEGER NOT NULL REFERENCES form(id) ON DELETE CASCADE, "
        f"{sequence}, {rules}, CHECK (sequence >= 1)){suffix}"
    )


def _rebuild_visit_form(
    engine: Engine, definition: str, copied: str = "id, visit_id, form_id, sequence", name: str = "visit_form"
) -> None:
    """Swap in a drifted visit_form table, keeping its rows and the fixed revision triggers."""
    with engine.begin() as connection:
        drop_design_triggers(connection)
        connection.exec_driver_sql("ALTER TABLE visit_form RENAME TO visit_form_old")
        connection.exec_driver_sql(f"CREATE TABLE {name} {definition}")
        connection.exec_driver_sql(f"INSERT INTO {name} ({copied}) SELECT {copied} FROM visit_form_old")
        connection.exec_driver_sql("DROP TABLE visit_form_old")
        reinstall_design_triggers(connection)


def test_should_accept_a_faithful_visit_form_rebuild(plan_engine: Engine) -> None:
    _rebuild_visit_form(plan_engine, _visit_form_definition())

    with plan_engine.connect() as connection:
        inventory = plan.read_schema_inventory(connection)

    assert {scope.columns for scope in inventory.unique_scopes if scope.table == "visit_form"} == {
        ("form_id",),
        ("sequence",),
    }


def test_should_replay_a_table_whose_stored_name_differs_in_case(plan_engine: Engine) -> None:
    target = _edited(_capture(plan_engine), lambda payload: _row(payload, "visit_form", 902).update(sequence=1))
    _rebuild_visit_form(plan_engine, _visit_form_definition(), name='"Visit_Form"')

    _refused(plan_engine, target, "RESTORE_PLAN_INVALID")
    assert _build(plan_engine, _capture(plan_engine)).tables["visit_form"].survivors == (901, 902, 903)


def test_should_accept_the_tables_left_by_the_legacy_rebuild_migrations(plan_engine: Engine) -> None:
    target = _capture(plan_engine)
    before = _build(plan_engine, target).contract_digest
    database._rebuild_codelist_option_without_trailing_underscore(plan_engine)
    with plan_engine.begin() as connection:
        # Drops every fixed revision trigger, including codelist_option's, and reinstalls all 30.
        database._rebuild_form_field_table(connection, log_message="synthetic legacy rebuild")

    result = _build(plan_engine, target)

    assert result.contract_digest != before
    assert not any(table.targets or table.obsolete for table in result.tables.values())


@pytest.mark.parametrize(
    "definition",
    [
        _visit_form_definition(suffix=" WITHOUT ROWID"),
        _visit_form_definition(key="id INTEGER NOT NULL"),
        _visit_form_definition(
            key="id INTEGER NOT NULL", rules="UNIQUE (visit_id, form_id), PRIMARY KEY (visit_id, sequence)"
        ),
        _visit_form_definition(key="id INT PRIMARY KEY"),
        _visit_form_definition(key="id INTEGER PRIMARY KEY DESC"),
    ],
    ids=["without-rowid", "no-primary-key", "composite-primary-key", "non-alias-integer-key", "descending-key-quirk"],
)
def test_should_refuse_a_table_whose_key_is_not_an_integer_rowid_alias(plan_engine: Engine, definition: str) -> None:
    _rebuild_visit_form(plan_engine, definition)

    with plan_engine.connect() as connection, pytest.raises(SnapshotError) as caught:
        plan.read_schema_inventory(connection)

    assert caught.value.code == "RESTORE_SCHEMA_UNSUPPORTED"


def test_should_bind_the_exact_revision_trigger_statements_into_the_inventory(plan_engine: Engine) -> None:
    with plan_engine.connect() as connection:
        inventory = plan.read_schema_inventory(connection)

    assert inventory.triggers == tuple(sorted(design_trigger_statements()))
    assert len(inventory.triggers) == 3 * len(plan.TABLES)


@pytest.mark.parametrize("clause", ["REPLACE", "IGNORE"])
def test_should_refuse_a_duplicate_even_when_the_live_table_resolves_conflicts_itself(
    plan_engine: Engine, clause: str
) -> None:
    rules = f"UNIQUE (visit_id, form_id), UNIQUE (visit_id, sequence) ON CONFLICT {clause}"
    _rebuild_visit_form(plan_engine, _visit_form_definition(rules=rules))
    target = _edited(_capture(plan_engine), lambda payload: _row(payload, "visit_form", 902).update(sequence=1))

    _refused(plan_engine, target, "RESTORE_PLAN_INVALID")


def test_should_refuse_a_registry_column_redefined_as_generated(plan_engine: Engine) -> None:
    sequence = "sequence INTEGER GENERATED ALWAYS AS (id - 900) STORED"
    _rebuild_visit_form(plan_engine, _visit_form_definition(sequence=sequence), copied="id, visit_id, form_id")

    with plan_engine.connect() as connection, pytest.raises(SnapshotError) as caught:
        plan.read_schema_inventory(connection)

    assert caught.value.code == "RESTORE_SCHEMA_UNSUPPORTED"


def test_should_refuse_live_ddl_that_a_private_shadow_cannot_replay(plan_engine: Engine) -> None:
    target = _capture(plan_engine)
    with plan_engine.begin() as connection:
        connection.connection.driver_connection.create_function("test_fold", 1, str.lower, deterministic=True)
        connection.exec_driver_sql("CREATE INDEX test_folded_form_name ON form(test_fold(name))")

    error = _refused(plan_engine, target, "RESTORE_SCHEMA_UNSUPPORTED")

    assert (error.status_code, error.__cause__, error.__context__) == (500, None, None)


def test_should_refuse_a_plan_when_a_live_unique_has_no_parkable_column(plan_engine: Engine) -> None:
    target = _capture(plan_engine)
    _sql(plan_engine, "CREATE UNIQUE INDEX test_unparkable ON visit(project_id, id)")

    error = _refused(plan_engine, target, "RESTORE_SCHEMA_UNSUPPORTED")

    assert error.status_code == 500


def test_should_refuse_a_foreign_key_outside_the_snapshot_registry(
    plan_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = plan.expected_foreign_keys()
    monkeypatch.setattr(plan, "expected_foreign_keys", lambda: expected - {("form_field", "form_id", "form", "id")})

    _refused(plan_engine, _capture(plan_engine), "RESTORE_SCHEMA_UNSUPPORTED")


class _Rows(list):
    def all(self) -> list[Any]:
        return list(self)

    def first(self) -> Any:
        return self[0] if self else None


class _CompositeKeyConnection:
    """The live schema, plus a second-column row (seq 1) repeating visit_form's first foreign key.

    Repeating the pair keeps the key set equal to the registry, so only the composite shape refuses.
    """

    def __init__(self, inner: Connection) -> None:
        self._inner = inner

    def exec_driver_sql(self, statement: str, *args: Any) -> _Rows:
        rows = _Rows(self._inner.exec_driver_sql(statement, *args).all())
        if statement == 'PRAGMA foreign_key_list("visit_form")':
            first = tuple(rows[0])
            rows.append((first[0], 1, *first[2:]))
        return rows


def test_should_refuse_a_composite_foreign_key(plan_engine: Engine) -> None:
    with plan_engine.connect() as connection, pytest.raises(SnapshotError) as caught:
        plan.read_schema_inventory(_CompositeKeyConnection(connection))

    assert (caught.value.code, caught.value.status_code) == ("RESTORE_SCHEMA_UNSUPPORTED", 500)


def test_should_refuse_a_project_column_the_restore_contract_does_not_classify(
    plan_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    restored = tuple(column for column in plan.PROJECT_RESTORE_COLUMNS if column != "sponsor")
    monkeypatch.setattr(plan, "PROJECT_RESTORE_COLUMNS", restored)

    error = _refused(plan_engine, _capture(plan_engine), "RESTORE_SCHEMA_UNSUPPORTED")

    assert error.status_code == 500


def test_should_refuse_a_snapshot_registry_whose_tables_differ_from_the_restore_contract(
    plan_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _capture(plan_engine)
    roles = plan.snapshot_column_roles
    extra = {"design": ("id",), "private": (), "asset": ()}
    monkeypatch.setattr(plan, "snapshot_column_roles", lambda: {**roles(), "test_extra": extra})

    _refused(plan_engine, target, "RESTORE_SCHEMA_UNSUPPORTED")


# --- Parking feasibility -----------------------------------------------------------------------


def test_should_park_survivor_names_that_swap(plan_engine: Engine) -> None:
    target = _capture(plan_engine)
    _sql(
        plan_engine,
        "UPDATE form SET name='临时' WHERE id=501",
        "UPDATE form SET name='人口学' WHERE id=502",
        "UPDATE form SET name='生命体征' WHERE id=501",
    )

    need = _need(_build(plan_engine, target), "form", "name")

    assert need is not None and (need.method, need.survivors, need.obsolete) == ("sentinel", (501, 502), ())


def test_should_park_an_option_code_on_a_decode_only_change(plan_engine: Engine) -> None:
    target = _capture(plan_engine)
    _sql(plan_engine, "UPDATE codelist_option SET decode='男性' WHERE id=301")

    need = _need(_build(plan_engine, target), "codelist_option", "code")

    assert need is not None and (need.method, need.survivors) == ("sentinel", (301,))


def test_should_park_survivor_form_field_definitions_with_null_on_a_swap(plan_engine: Engine) -> None:
    target = _capture(plan_engine)
    _sql(
        plan_engine,
        "UPDATE form_field SET field_definition_id=403 WHERE id=601",
        "UPDATE form_field SET field_definition_id=401 WHERE id=602",
        "UPDATE form_field SET field_definition_id=402 WHERE id=601",
    )

    result = _build(plan_engine, target)

    assert result.tables["form_field"].survivors == (601, 602, 603)
    need = _need(result, "form_field", "field_definition_id")
    assert need is not None and (need.method, need.survivors) == ("null", (601, 602))


def test_should_rebind_a_two_row_visit_form_swap_without_parking(plan_engine: Engine) -> None:
    target = _capture(plan_engine)
    _sql(
        plan_engine,
        "DELETE FROM visit_form WHERE id=902",
        "UPDATE visit_form SET form_id=502 WHERE id=901",
        "INSERT INTO visit_form(id, visit_id, form_id, sequence) VALUES (902, 801, 501, 2)",
    )

    result = _build(plan_engine, target)

    assert result.tables["visit_form"].rebound == (901, 902)
    assert _need(result, "visit_form", "form_id") is None
    assert _need(result, "visit_form", "sequence") is None


@pytest.mark.parametrize(
    ("table", "column", "method", "ids"),
    [("unit", "order_index", "below_min", (101, 102)), ("visit", "sequence", "above_max", (801, 802))],
)
def test_should_park_survivor_order_and_sequence_swaps(
    plan_engine: Engine, table: str, column: str, method: str, ids: tuple[int, int]
) -> None:
    target = _capture(plan_engine)
    first, second = ids
    _sql(
        plan_engine,
        f"UPDATE {table} SET {column}=100 WHERE id={first}",
        f"UPDATE {table} SET {column}=1 WHERE id={second}",
        f"UPDATE {table} SET {column}=2 WHERE id={first}",
    )

    need = _need(_build(plan_engine, target), table, column)

    assert need is not None and (need.method, need.survivors) == (method, ids)


def test_should_refuse_a_parked_value_the_live_schema_rejects(
    plan_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _capture(plan_engine)
    _sql(
        plan_engine,
        "UPDATE visit SET sequence=100 WHERE id=801",
        "UPDATE visit SET sequence=1 WHERE id=802",
        "UPDATE visit SET sequence=2 WHERE id=801",
    )
    # Fault injection: offer a parked sequence that the live CHECK (sequence >= 1) rejects.
    monkeypatch.setattr(plan, "_parking_value", lambda need, values, row_id: 0)

    error = _refused(plan_engine, target, "RESTORE_PLAN_INVALID")

    assert error.status_code == 422


def test_should_merge_parking_rows_from_every_scope_that_parks_the_same_column(plan_engine: Engine) -> None:
    target = _capture(plan_engine)
    _sql(
        plan_engine,
        "CREATE UNIQUE INDEX test_var_label ON field_definition(project_id, variable_name, label)",
        "CREATE UNIQUE INDEX test_var_type ON field_definition(project_id, variable_name, field_type)",
        "UPDATE field_definition SET label='年龄（岁）' WHERE id=401",
        "UPDATE field_definition SET field_type='文本' WHERE id=402",
    )

    need = _need(_build(plan_engine, target), "field_definition", "variable_name")

    assert need is not None and (need.method, need.survivors) == ("sentinel", (401, 402))


def test_should_park_obsolete_non_leaf_unique_values(plan_engine: Engine) -> None:
    target = _capture(plan_engine)
    _sql(
        plan_engine,
        "INSERT INTO form(id, project_id, name, code, order_index, paper_orientation) "
        "VALUES (503, 7, '额外', 'EX', 3, 'auto')",
    )

    result = _build(plan_engine, target)

    for column in ("name", "code", "order_index"):
        need = _need(result, "form", column)
        assert need is not None and need.obsolete == (503,), column


def test_should_not_park_an_obsolete_row_in_a_scope_where_its_value_is_null(plan_engine: Engine) -> None:
    target = _capture(plan_engine)
    _sql(
        plan_engine,
        "INSERT INTO form(id, project_id, name, code, order_index, paper_orientation) "
        "VALUES (503, 7, '额外', NULL, 3, 'auto')",
    )

    result = _build(plan_engine, target)

    name = _need(result, "form", "name")
    assert _need(result, "form", "code") is None
    assert name is not None and name.obsolete == (503,)


def test_should_not_park_a_survivor_whose_current_unique_value_is_null(plan_engine: Engine) -> None:
    target = _capture(plan_engine)
    _sql(plan_engine, "UPDATE unit SET code=NULL WHERE id=101")

    result = _build(plan_engine, target)

    assert _need(result, "unit", "code") is None


def test_should_accept_a_re_added_form_field_instance(plan_engine: Engine) -> None:
    target = _capture(plan_engine)
    _sql(
        plan_engine,
        "DELETE FROM form_field WHERE id=601",
        "INSERT INTO form_field(id, form_id, field_definition_id, is_log_row, order_index, required, inline_mark) "
        "VALUES (604, 501, 401, 0, 1, 0, 0)",
    )

    result = _build(plan_engine, target)

    assert (result.tables["form_field"].obsolete, result.tables["form_field"].targets) == ((604,), (601,))
    assert _need(result, "form_field", "field_definition_id") is None


@pytest.mark.parametrize("where", ["current", "target"])
def test_should_refuse_the_reserved_parking_prefix_in_a_parked_column(plan_engine: Engine, where: str) -> None:
    target = _capture(plan_engine)
    reserved = plan.PARK_PREFIX + "x"
    if where == "target":

        def mark(payload: dict[str, Any]) -> None:
            _row(payload, "form", 502)["name"] = reserved

        target = _edited(target, mark)
    _sql(plan_engine, "UPDATE form SET name='新名' WHERE id=502")
    if where == "current":
        _sql(plan_engine, f"UPDATE form SET name='{reserved}' WHERE id=502")

    _refused(plan_engine, target, "RESTORE_PLAN_INVALID")


def test_should_allow_the_reserved_prefix_in_a_column_that_is_not_parked(plan_engine: Engine) -> None:
    def swap_names_and_mark_domain(payload: dict[str, Any]) -> None:
        _row(payload, "form", 501)["name"], _row(payload, "form", 502)["name"] = "生命体征", "人口学"
        _row(payload, "form", 502)["domain"] = plan.PARK_PREFIX + "x"

    result = _build(plan_engine, _edited(_capture(plan_engine), swap_names_and_mark_domain))

    need = _need(result, "form", "name")
    assert need is not None and need.survivors == (501, 502)


@pytest.mark.parametrize(
    ("statement", "label"),
    [
        (f"UPDATE unit SET order_index={-(2**63)} WHERE id=101", "order-index-floor"),
        (f"UPDATE visit SET sequence={INT64_MAX} WHERE id=802", "sequence-ceiling"),
    ],
)
def test_should_refuse_parking_that_cannot_fit_in_int64(plan_engine: Engine, statement: str, label: str) -> None:
    target = _capture(plan_engine)
    _sql(plan_engine, statement)

    _refused(plan_engine, target, "RESTORE_PLAN_INVALID")


@pytest.mark.parametrize(
    ("statement", "table", "column", "row_id"),
    [
        (f"UPDATE unit SET order_index={-(2**63) + 1} WHERE id=101", "unit", "order_index", 101),
        (f"UPDATE visit SET sequence={INT64_MAX - 1} WHERE id=802", "visit", "sequence", 802),
    ],
    ids=["order-index-floor", "sequence-ceiling"],
)
def test_should_accept_parking_that_lands_exactly_on_the_int64_bound(
    plan_engine: Engine, statement: str, table: str, column: str, row_id: int
) -> None:
    target = _capture(plan_engine)
    _sql(plan_engine, statement)

    need = _need(_build(plan_engine, target), table, column)

    assert need is not None and need.survivors == (row_id,)


def test_should_refuse_a_target_only_row_when_its_table_has_no_id_space(plan_engine: Engine) -> None:
    target = _capture(plan_engine)
    _sql(
        plan_engine,
        "DELETE FROM unit WHERE id=102",
        f"INSERT INTO unit(id, project_id, symbol, code, order_index) VALUES ({INT64_MAX}, 8, 'x', 'X', 1)",
    )

    _refused(plan_engine, target, "RESTORE_PLAN_INVALID")


def test_should_accept_target_only_ids_that_end_exactly_at_the_int64_bound(plan_engine: Engine) -> None:
    target = _capture(plan_engine)
    _sql(
        plan_engine,
        "DELETE FROM unit WHERE id=102",
        f"INSERT INTO unit(id, project_id, symbol, code, order_index) VALUES ({INT64_MAX - 1}, 8, 'x', 'X', 1)",
    )

    assert _build(plan_engine, target).tables["unit"].targets == (102,)


def test_should_refuse_a_target_only_row_whose_logical_id_leaves_no_room(plan_engine: Engine) -> None:
    def add_unit(payload: dict[str, Any]) -> None:
        extra = {**_row(payload, "unit", 102), "id": INT64_MAX, "code": "MAX", "order_index": 9}
        payload["tables"]["unit"].append(extra)

    _refused(plan_engine, _edited(_capture(plan_engine), add_unit), "RESTORE_PLAN_INVALID")


# --- Annotation positions --------------------------------------------------------------------


def test_should_preserve_stored_annotation_strings_byte_for_byte(plan_engine: Engine) -> None:
    result = _build(plan_engine, _capture(plan_engine))

    assert _row(result.planned.to_dict(), "form", 501)["annotation_positions"] == ANNOTATIONS


@pytest.mark.parametrize(
    "value",
    ["{not json", "[1, 2]", '{"": {"y": 1}}', '{"a":' * 100_000 + "1" + "}" * 100_000],
    ids=["syntax", "not-object", "empty-key", "deep"],
)
def test_should_refuse_annotation_positions_the_shared_parser_rejects(plan_engine: Engine, value: str) -> None:
    def corrupt(payload: dict[str, Any]) -> None:
        _row(payload, "form", 501)["annotation_positions"] = value

    _refused(plan_engine, _edited(_capture(plan_engine), corrupt), "RESTORE_PLAN_INVALID")


# --- Read-only planning ----------------------------------------------------------------------


def test_should_build_a_plan_without_writing_to_the_database(plan_engine: Engine) -> None:
    target = _edited(_capture(plan_engine), _new_graph)
    with Session(plan_engine) as session:
        current = capture_project_design(session, PROJECT)
        connection = session.connection()
        driver = connection.connection.driver_connection

        def state() -> tuple[int, int, int]:
            return (
                driver.total_changes,
                connection.exec_driver_sql("PRAGMA main.schema_version").scalar(),
                connection.exec_driver_sql("PRAGMA temp.schema_version").scalar(),
            )

        before = state()

        result = plan.build_restore_plan(session, current=current, target=target)

        after = state()
    assert result.parking and result.tables["form"].targets
    assert after == before


def test_should_refuse_to_plan_outside_the_callers_read_transaction(plan_engine: Engine) -> None:
    with Session(plan_engine) as session:
        current = capture_project_design(session, PROJECT)
        session.rollback()

        with pytest.raises(RuntimeError):
            plan.build_restore_plan(session, current=current, target=current)


def test_should_refuse_a_planned_graph_over_the_snapshot_limit_as_a_plan_refusal(
    plan_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _capture(plan_engine)
    _sql(plan_engine, f"UPDATE project SET company_logo_path='{'L' * 64}.png' WHERE id={PROJECT}")
    current = _capture(plan_engine)
    monkeypatch.setattr(design_snapshot_service, "MAX_SNAPSHOT_BYTES", len(target.payload_json.encode("utf-8")) + 8)

    with pytest.raises(SnapshotError) as caught:
        plan.effective_planned_design(current, target)

    assert (caught.value.code, caught.value.status_code) == ("RESTORE_PLAN_INVALID", 422)
    assert caught.value.__cause__ is None and caught.value.__context__ is None
