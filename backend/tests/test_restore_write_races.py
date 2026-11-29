"""Real WAL connections: rotation order, actual reused ids and fresh scope checks."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import threading
from typing import Any

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.orm import Session

from src.models.codelist import CodeList, CodeListOption
from src.models.form import Form
from src.models.project import Project
from src.models.unit import Unit
from src.models.user import User
from src.models.visit import Visit
from src.services import design_revision_service as revisions
from test_design_revision import HEADER, design_context, load_state, write_headers
from test_restore_write_guard import IDENTITY_CASES, management_context, management_write, persisted_design

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("case", IDENTITY_CASES, ids=lambda case: case[0])
def test_should_refuse_actual_committed_rotation_on_every_management_writer(
    management_context: Any, case: tuple
) -> None:
    client, engine, context = management_context
    loaded = load_state(client, context).headers[HEADER]
    with Session(engine) as replacement:
        replacement.connection().exec_driver_sql("BEGIN IMMEDIATE")
        revisions.rotate_project_design_identity(replacement, context["project_id"])
        replacement.commit()
    before = persisted_design(engine, context["project_id"])
    response = management_write(client, context, case, write_headers(context, loaded))
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "STALE_STATE"
    assert HEADER not in response.headers
    assert persisted_design(engine, context["project_id"]) == before


@pytest.mark.parametrize("kind,case_index", [("visit", 1), ("unit", 21), ("codelist", 11), ("form", 25)])
def test_should_not_redirect_old_command_to_same_project_reused_child_id(
    management_context: Any, kind: str, case_index: int
) -> None:
    client, engine, context = management_context
    loaded = load_state(client, context).headers[HEADER]
    model, key = {
        "visit": (Visit, "visit_id"),
        "unit": (Unit, "unit_id"),
        "codelist": (CodeList, "cl_id"),
        "form": (Form, "form_id"),
    }[kind]
    with Session(engine) as replacement:
        replacement.connection().exec_driver_sql("BEGIN IMMEDIATE")
        replacement.delete(replacement.get(model, context[key]))
        replacement.flush()
        values = {"id": context[key], "project_id": context["project_id"]}
        if kind == "unit":
            values.update(symbol="替换后的单位", order_index=1)
        else:
            values["name"] = "替换后的对象"
            values["sequence" if kind == "visit" else "order_index"] = 1
        replacement.add(model(**values))
        replacement.flush()
        revisions.rotate_project_design_identity(replacement, context["project_id"])
        replacement.commit()
    before = persisted_design(engine, context["project_id"])
    response = management_write(client, context, IDENTITY_CASES[case_index], write_headers(context, loaded))
    assert response.status_code == 409 and response.json()["code"] == "STALE_STATE", response.text
    assert persisted_design(engine, context["project_id"]) == before


@pytest.mark.parametrize("same_owner,status", [(True, 409), (False, 403)])
def test_should_resolve_reused_unit_id_from_actual_current_project(
    management_context: Any, same_owner: bool, status: int
) -> None:
    client, engine, context = management_context
    loaded = load_state(client, context).headers[HEADER]
    with Session(engine) as replacement:
        original = replacement.get(Project, context["project_id"])
        owner_id = original.owner_id
        if not same_owner:
            owner = User(username="other-unit-owner", auth_version=0)
            replacement.add(owner)
            replacement.flush()
            owner_id = owner.id
        project = Project(name="不同项目", version="1", owner_id=owner_id)
        replacement.add(project)
        replacement.flush()
        replacement.delete(replacement.get(Unit, context["unit_id"]))
        replacement.flush()
        replacement.add(Unit(id=context["unit_id"], project_id=project.id, symbol="另一项目的替换单位", order_index=1))
        replacement.commit()
    response = management_write(client, context, IDENTITY_CASES[21], write_headers(context, loaded))
    assert response.status_code == status, response.text
    assert HEADER not in response.headers
    with Session(engine) as observer:
        assert observer.get(Unit, context["unit_id"]).symbol == "另一项目的替换单位"


def test_should_wait_for_rotation_then_refuse_old_management_seed(management_context: Any) -> None:
    client, engine, context = management_context
    loaded = load_state(client, context).headers[HEADER]
    attempted = threading.Event()
    writer_thread = threading.get_ident()

    def admission(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        if statement == "BEGIN IMMEDIATE" and threading.get_ident() != writer_thread:
            attempted.set()

    event.listen(engine, "before_cursor_execute", admission)
    try:
        with Session(engine) as replacement, ThreadPoolExecutor(max_workers=1) as pool:
            replacement.connection().exec_driver_sql("BEGIN IMMEDIATE")
            future = pool.submit(management_write, client, context, IDENTITY_CASES[21], write_headers(context, loaded))
            assert attempted.wait(3), "request did not reach physical writer admission"
            replacement.execute(text("UPDATE project SET name='合成替换' WHERE id=:id"), {"id": context["project_id"]})
            revisions.rotate_project_design_identity(replacement, context["project_id"])
            replacement.commit()
            response = future.result(timeout=5)
    finally:
        event.remove(engine, "before_cursor_execute", admission)
    assert response.status_code == 409 and response.json()["code"] == "STALE_STATE", response.text
    with Session(engine) as observer:
        assert observer.get(Unit, context["unit_id"]).symbol == "kg"
        assert observer.get(Project, context["project_id"]).name == "合成替换"


def test_should_make_earlier_full_review_stale_when_management_commits_first(management_context: Any) -> None:
    client, engine, context = management_context
    reviewed = load_state(client, context).headers[HEADER]
    management_writing, rotation_waiting = threading.Event(), threading.Event()
    rotation_thread = {"id": None}

    def coordinate(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        if statement.startswith("UPDATE unit SET"):
            management_writing.set()
            assert rotation_waiting.wait(3)
        elif statement == "BEGIN IMMEDIATE" and threading.get_ident() == rotation_thread["id"]:
            rotation_waiting.set()

    def reviewed_synthetic_caller() -> str:
        rotation_thread["id"] = threading.get_ident()
        assert management_writing.wait(3)
        with Session(engine) as replacement:
            replacement.connection().exec_driver_sql("BEGIN IMMEDIATE")
            try:
                revisions.assert_design_revision(replacement, context["project_id"], reviewed)
            except revisions.DesignStateError as exc:
                replacement.rollback()
                return exc.code
            revisions.rotate_project_design_identity(replacement, context["project_id"])
            replacement.commit()
            return "rotated"

    event.listen(engine, "before_cursor_execute", coordinate)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(reviewed_synthetic_caller)
            response = management_write(client, context, IDENTITY_CASES[21], write_headers(context, reviewed))
            result = future.result(timeout=5)
    finally:
        event.remove(engine, "before_cursor_execute", coordinate)
    assert response.status_code == 200, response.text
    assert result == "STALE_STATE"
    assert response.headers[HEADER].split(":")[2] == reviewed.split(":")[2]
    # The unconditional primitive is not a review gate: a newly reviewed caller may proceed.
    with Session(engine) as replacement:
        replacement.connection().exec_driver_sql("BEGIN IMMEDIATE")
        revisions.assert_design_revision(replacement, context["project_id"], response.headers[HEADER])
        revisions.rotate_project_design_identity(replacement, context["project_id"])
        replacement.commit()


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
def test_should_authorize_both_visit_relation_parents_before_identity_disclosure(
    management_context: Any, method: str
) -> None:
    client, engine, context = management_context
    with Session(engine) as session:
        owner_id = session.get(Project, context["project_id"]).owner_id
        project = Project(name="同用户的其他项目", version="1", owner_id=owner_id)
        session.add(project)
        session.flush()
        form = Form(project_id=project.id, name="外项目表单", order_index=1)
        session.add(form)
        session.flush()
        form_id = form.id
        session.commit()
    response = client.request(
        method, f"/api/visits/{context['visit_id']}/forms/{form_id}", json={"sequence": 1}, headers=context["headers"]
    )
    assert response.status_code == 403, response.text
    assert HEADER not in response.headers and "crf-design" not in response.text


@pytest.mark.parametrize("target", ["visit", "unit", "codelist", "option", "relation"])
def test_should_keep_missing_resource_precedence_before_missing_tag(management_context: Any, target: str) -> None:
    client, _, context = management_context
    case_index, key = {
        "visit": (1, "visit_id"),
        "unit": (21, "unit_id"),
        "codelist": (11, "cl_id"),
        "option": (16, "opt_id"),
        "relation": (7, "form_id"),
    }[target]
    missing = {**context, key: 999999}
    response = management_write(client, missing, IDENTITY_CASES[case_index], context["headers"])
    assert response.status_code == 404, response.text
    assert HEADER not in response.headers


def test_should_check_option_parent_membership_before_identity_disclosure(management_context: Any) -> None:
    client, engine, context = management_context
    with Session(engine) as session:
        other = CodeList(project_id=context["project_id"], name="另一字典", order_index=2)
        session.add(other)
        session.flush()
        option = CodeListOption(codelist_id=other.id, code="x", decode="其他", order_index=1)
        session.add(option)
        session.flush()
        wrong_option = option.id
        session.commit()
    response = management_write(client, {**context, "opt_id": wrong_option}, IDENTITY_CASES[16], context["headers"])
    assert response.status_code == 404 and response.json()["detail"] == "选项不属于该字典"
    assert HEADER not in response.headers


@pytest.mark.parametrize("option_ids", [["999999"], ["1", 1]])
def test_should_normalize_snapshot_member_ids_before_identity_check(
    management_context: Any, option_ids: list[Any]
) -> None:
    client, engine, context = management_context
    response = client.put(
        f"/api/projects/{context['project_id']}/codelists/{context['cl_id']}/snapshot",
        json={"name": "不得保存", "options": [{"id": identifier, "decode": "值"} for identifier in option_ids]},
        headers=context["headers"],
    )
    assert response.status_code == 400, response.text
    assert response.json()["detail"] == ("选项 ID 包含重复项" if len(option_ids) > 1 else "存在不属于该字典的选项")
    assert HEADER not in response.headers
    with Session(engine) as observer:
        assert observer.get(CodeList, context["cl_id"]).name == "既有字典"


@pytest.mark.parametrize(
    "case_index,key,member_select",
    [
        (3, "visit_id", "SELECT visit.id"),
        (4, "visit_id", "SELECT visit.id"),
        (8, "form_id", "SELECT visit_form.id"),
        (14, "cl_id", "SELECT codelist.id"),
        (18, "opt_id", "SELECT codelist_option.id"),
        (19, "opt_id", "SELECT codelist_option.id"),
        (20, "cl_id", "SELECT codelist.id"),
        (23, "unit_id", "SELECT unit.id"),
        (24, "unit_id", "SELECT unit.id"),
    ],
)
def test_should_resolve_normalized_batch_and_reorder_members_before_state_read(
    management_context: Any, case_index: int, key: str, member_select: str
) -> None:
    client, engine, context = management_context
    loaded = load_state(client, context).headers[HEADER]
    _, method, path, _, expected = IDENTITY_CASES[case_index]
    ids = [str(context[key])]
    body = {"ids": ids} if path.endswith("/batch-delete") else ids
    statements = []

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        response = client.request(
            method, "/api" + path.format(**context), json=body, headers=write_headers(context, loaded)
        )
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert response.status_code == expected, response.text
    member_index = next(index for index, sql in enumerate(statements) if sql.startswith(member_select))
    identity_index = next(index for index, sql in enumerate(statements) if "FROM project_design_state" in sql)
    assert member_index < identity_index


@pytest.mark.parametrize(
    "case", [IDENTITY_CASES[3], IDENTITY_CASES[14], IDENTITY_CASES[18], IDENTITY_CASES[23]], ids=lambda case: case[0]
)
def test_should_keep_batch_foreign_ids_filtered_and_resolve_members_in_writer_snapshot(
    management_context: Any, case: tuple
) -> None:
    client, engine, context = management_context
    loaded = load_state(client, context).headers[HEADER]
    # A nonexistent id has the same ordinary ignored-member semantics as a foreign id.
    keys = {"N04": "visit_id", "N15": "cl_id", "N19": "opt_id", "N24": "unit_id"}
    target = {**context, keys[case[0]]: 999999}
    response = management_write(client, target, case, write_headers(context, loaded))
    assert response.status_code == 200 and response.json() == {"deleted": 0}, response.text
