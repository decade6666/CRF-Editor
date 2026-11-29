"""Raw-client management identity matrix over actual file-backed SQLite sessions."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.orm import Session

from main import app
from src.database import get_plain_session
from src.models.codelist import CodeList, CodeListOption
from src.models.field_definition import FieldDefinition
from src.models.form import Form
from src.models.project import Project
from src.models.unit import Unit
from src.models.visit import Visit
from src.models.visit_form import VisitForm
from src.services import design_revision_service as revisions
from src.services.design_snapshot_service import capture_project_design
from test_design_revision import HEADER, design_context, load_state, write_headers

pytestmark = pytest.mark.integration
BEFORE = "X-CRF-Design-Before-Revision"

# Independent published matrix: do not derive these expected routes from production.
IDENTITY_CASES = [
    ("N01", "PUT", "/projects/{project_id}/profile", "profile", 200),
    ("N02", "PUT", "/projects/{project_id}/visits/{visit_id}", "visit", 200),
    ("N03", "DELETE", "/visits/{visit_id}", None, 204),
    ("N04", "POST", "/projects/{project_id}/visits/batch-delete", "visits", 200),
    ("N05", "POST", "/projects/{project_id}/visits/reorder", "visits-order", 200),
    ("N06", "POST", "/visits/{visit_id}/copy", None, 201),
    ("N07", "POST", "/visits/{visit_id}/forms/{form_id:int}", None, 201),
    ("N08", "PUT", "/visits/{visit_id}/forms/{form_id:int}", "sequence", 200),
    ("N09", "POST", "/visits/{visit_id}/forms/reorder", "relations-order", 204),
    ("N10", "DELETE", "/visits/{visit_id}/forms/{form_id:int}", None, 204),
    ("N11", "POST", "/projects/{project_id}/codelists/{cl_id}/copy", None, 201),
    ("N12", "PUT", "/projects/{project_id}/codelists/{cl_id}", "codelist", 200),
    ("N13", "PUT", "/projects/{project_id}/codelists/{cl_id}/snapshot", "snapshot", 200),
    ("N14", "DELETE", "/projects/{project_id}/codelists/{cl_id}", None, 204),
    ("N15", "POST", "/projects/{project_id}/codelists/batch-delete", "codelists", 200),
    ("N16", "POST", "/projects/{project_id}/codelists/{cl_id}/options", "new-option", 201),
    ("N17", "PUT", "/projects/{project_id}/codelists/{cl_id}/options/{opt_id}", "option", 200),
    ("N18", "DELETE", "/projects/{project_id}/codelists/{cl_id}/options/{opt_id}", None, 204),
    ("N19", "POST", "/projects/{project_id}/codelists/{cl_id}/options/batch-delete", "options", 200),
    ("N20", "POST", "/projects/{project_id}/codelists/{cl_id}/options/reorder", "options-order", 200),
    ("N21", "POST", "/projects/{project_id}/codelists/reorder", "codelists-order", 200),
    ("N22", "PUT", "/units/{unit_id}", "unit", 200),
    ("N23", "DELETE", "/units/{unit_id}", None, 204),
    ("N24", "POST", "/projects/{project_id}/units/batch-delete", "units", 200),
    ("N25", "POST", "/projects/{project_id}/units/reorder", "units-order", 200),
    ("N26", "POST", "/forms/{form_id}/copy", None, 201),
]


@pytest.fixture
def management_context(design_context: Any) -> Iterator[Any]:
    client, engine, context = design_context
    with Session(engine) as session:
        visit = Visit(project_id=context["project_id"], name="既有访视", code="VISIT", sequence=1)
        unit = Unit(project_id=context["project_id"], symbol="kg", code="UNIT", order_index=1)
        codelist = CodeList(project_id=context["project_id"], name="既有字典", code="CL", order_index=1)
        session.add_all([visit, unit, codelist])
        session.flush()
        option = CodeListOption(codelist_id=codelist.id, code="1", decode="是", order_index=1)
        session.add_all([option, VisitForm(visit_id=visit.id, form_id=context["form_id"], sequence=1)])
        session.flush()
        context = {**context, "visit_id": visit.id, "unit_id": unit.id, "cl_id": codelist.id, "opt_id": option.id}
        session.commit()

    def plain_session() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    previous = app.dependency_overrides[get_plain_session]
    app.dependency_overrides[get_plain_session] = plain_session
    try:
        yield client, engine, context
    finally:
        app.dependency_overrides[get_plain_session] = previous


def management_write(client: Any, context: dict[str, Any], case: tuple, headers: dict[str, str]) -> Any:
    _, method, path, kind, _ = case
    payloads = {
        "visit": {"name": "访视已修改"},
        "visits": {"ids": [context["visit_id"]]},
        "visits-order": [context["visit_id"]],
        "sequence": {"sequence": 1},
        "relations-order": [context["form_id"]],
        "codelist": {"name": "字典已修改"},
        "snapshot": {"name": "新字典快照", "options": [{"id": context["opt_id"], "code": "1", "decode": "新值"}]},
        "codelists": {"ids": [context["cl_id"]]},
        "codelists-order": [context["cl_id"]],
        "new-option": {"code": "2", "decode": "否"},
        "option": {"decode": "修改选项"},
        "options": {"ids": [context["opt_id"]]},
        "options-order": [context["opt_id"]],
        "unit": {"symbol": "mg"},
        "units": {"ids": [context["unit_id"]]},
        "units-order": [context["unit_id"]],
    }
    url = "/api" + path.replace("{form_id:int}", "{form_id}").format(**context)
    if kind == "profile":
        return client.put(
            url,
            data={"metadata": json.dumps({"name": "新项目信息", "version": "1"}), "logo_action": "keep"},
            headers=headers,
        )
    kwargs = {"json": payloads[kind]} if kind is not None else {}
    return client.request(method, url, headers=headers, **kwargs)


def persisted_design(engine: Any, project_id: int) -> tuple[str, str]:
    with Session(engine) as session:
        return capture_project_design(session, project_id).payload_json, revisions.read_design_revision(
            session, project_id
        )


def invalid_tag(kind: str, tag: str, context: dict[str, Any]) -> str | None:
    if kind == "missing":
        return None
    if kind == "malformed":
        return '"crf-design-v1:bad"'
    if kind == "foreign":
        return tag.replace(f"p{context['project_id']}:", "p999999:")
    if kind == "rotated":
        return tag.replace(tag.split(":")[2], "f" * 32 if "f" * 32 not in tag else "e" * 32)
    return {"wildcard": "*", "weak": "W/" + tag, "list": tag + ", " + tag}[kind]


@pytest.mark.parametrize("case", IDENTITY_CASES, ids=lambda case: case[0])
@pytest.mark.parametrize("tag_kind", ["missing", "malformed", "foreign", "rotated", "wildcard", "weak", "list"])
def test_should_reject_invalid_identity_on_all_twenty_six_writers(
    management_context: Any, case: tuple, tag_kind: str
) -> None:
    client, engine, context = management_context
    before = persisted_design(engine, context["project_id"])
    tag = invalid_tag(tag_kind, before[1], context)
    headers = context["headers"] if tag is None else write_headers(context, tag)
    response = management_write(client, context, case, headers)
    assert response.status_code == (428 if tag_kind == "missing" else 409), response.text
    assert response.json()["code"] == ("PRECONDITION_REQUIRED" if tag_kind == "missing" else "STALE_STATE")
    assert HEADER not in response.headers and BEFORE not in response.headers
    assert response.headers["Cache-Control"] == "no-store"
    assert persisted_design(engine, context["project_id"]) == before


@pytest.mark.parametrize("case", IDENTITY_CASES, ids=lambda case: case[0])
def test_should_refuse_repeated_if_match_header_lines_as_a_list(management_context: Any, case: tuple) -> None:
    client, engine, context = management_context
    before = persisted_design(engine, context["project_id"])
    headers = [*context["headers"].items(), ("If-Match", before[1]), ("If-Match", before[1])]
    response = management_write(client, context, case, headers)
    assert response.status_code == 409 and response.json()["code"] == "STALE_STATE", response.text
    assert HEADER not in response.headers and BEFORE not in response.headers
    assert persisted_design(engine, context["project_id"]) == before


@pytest.mark.parametrize("case", IDENTITY_CASES, ids=lambda case: case[0])
def test_should_allow_old_revision_in_same_incarnation_on_all_management_writers(
    management_context: Any, case: tuple
) -> None:
    client, engine, context = management_context
    loaded = load_state(client, context).headers[HEADER]
    with engine.begin() as connection:
        connection.execute(text("UPDATE form SET design_notes='普通外部编辑' WHERE id=:id"), {"id": context["form_id"]})
    actual_before = persisted_design(engine, context["project_id"])[1]
    assert actual_before != loaded
    response = management_write(client, context, case, write_headers(context, loaded))
    assert response.status_code == case[4], response.text
    assert response.headers[HEADER] == persisted_design(engine, context["project_id"])[1]
    assert response.headers["Cache-Control"] == "no-store"
    if case[0] == "N26":
        assert response.headers[BEFORE] == actual_before
    else:
        assert BEFORE not in response.headers


@pytest.mark.parametrize("case", IDENTITY_CASES, ids=lambda case: case[0])
@pytest.mark.parametrize("state", ["missing", "rotated", "current"])
def test_should_preserve_recycled_owner_behavior_without_identity_bypass(
    management_context: Any, case: tuple, state: str
) -> None:
    client, engine, context = management_context
    with engine.begin() as connection:
        connection.exec_driver_sql("UPDATE project SET deleted_at=datetime('now')")
    loaded = load_state(client, context).headers[HEADER]
    supplied = loaded if state == "current" else invalid_tag(state, loaded, context)
    response = management_write(
        client, context, case, context["headers"] if supplied is None else write_headers(context, supplied)
    )
    assert response.status_code == {"missing": 428, "rotated": 409, "current": case[4]}[state], response.text


@pytest.mark.parametrize("case", IDENTITY_CASES, ids=lambda case: case[0])
@pytest.mark.parametrize("auth_change,status", [("anonymous", 401), ("revoked", 401), ("owner", 403)])
def test_should_reauthorize_all_management_writers_before_missing_state_disclosure(
    management_context: Any, case: tuple, auth_change: str, status: int
) -> None:
    from src.models.user import User

    client, engine, context = management_context
    headers = context["headers"]
    if auth_change == "anonymous":
        headers = {}
    elif auth_change == "revoked":
        with engine.begin() as writer:
            writer.exec_driver_sql("UPDATE user SET auth_version=auth_version+1")
    else:
        with Session(engine) as session:
            foreign = User(username="management-other-owner", auth_version=0)
            session.add(foreign)
            session.flush()
            session.get(Project, context["project_id"]).owner_id = foreign.id
            session.commit()
    before = persisted_design(engine, context["project_id"])
    response = management_write(client, context, case, headers)
    assert response.status_code == status, response.text
    assert HEADER not in response.headers and BEFORE not in response.headers
    assert "crf-design" not in response.text
    assert persisted_design(engine, context["project_id"]) == before


@pytest.mark.parametrize("case", IDENTITY_CASES[1:], ids=lambda case: case[0])
def test_should_publish_no_management_data_or_tag_when_commit_fails(management_context: Any, case: tuple) -> None:
    client, engine, context = management_context
    before = persisted_design(engine, context["project_id"])

    def fail_commit(session: Session) -> None:
        raise RuntimeError("synthetic management commit failure")

    event.listen(Session, "before_commit", fail_commit)
    try:
        response = management_write(client, context, case, write_headers(context, before[1]))
    finally:
        event.remove(Session, "before_commit", fail_commit)
    assert response.status_code == 500, response.text
    assert HEADER not in response.headers and BEFORE not in response.headers
    assert persisted_design(engine, context["project_id"]) == before


@pytest.mark.parametrize("case", IDENTITY_CASES[1:], ids=lambda case: case[0])
def test_should_begin_identity_writer_before_current_authentication(management_context: Any, case: tuple) -> None:
    client, engine, context = management_context
    tag = load_state(client, context).headers[HEADER]
    statements = []

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        response = management_write(client, context, case, write_headers(context, tag))
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert response.status_code == case[4], response.text
    assert statements[0] == "BEGIN IMMEDIATE"
    assert next(i for i, sql in enumerate(statements) if "FROM user" in sql) > 0


@pytest.mark.parametrize("resource", ["", "/visits", "/visit-form-matrix"])
def test_should_pair_new_editable_reads_with_physical_snapshot(management_context: Any, resource: str) -> None:
    client, engine, context = management_context
    url = f"/api/projects/{context['project_id']}" + resource
    before = client.get(url, headers=context["headers"])
    statements = []
    changed = False

    def change_after_authorization(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        nonlocal changed
        statements.append(statement)
        if not changed and "FROM user" in statement:
            changed = True
            with engine.begin() as writer:
                writer.exec_driver_sql("UPDATE project SET name='新项目内容'")
                writer.exec_driver_sql("UPDATE visit SET name='新访视内容'")

    event.listen(engine, "after_cursor_execute", change_after_authorization)
    try:
        paired = client.get(url, headers=context["headers"])
    finally:
        event.remove(engine, "after_cursor_execute", change_after_authorization)
    latest = client.get(url, headers=context["headers"])
    assert changed and statements[0] == "BEGIN"
    assert paired.status_code == 200, paired.text
    assert paired.json() == before.json()
    assert paired.headers[HEADER] == before.headers[HEADER]
    assert latest.headers[HEADER] != paired.headers[HEADER]
    assert latest.json() != paired.json()
    assert paired.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("path", ["/visits/reorder", "/units/reorder", "/codelists/reorder", "/visits/batch-delete"])
def test_should_keep_missing_body_validation_with_current_identity(management_context: Any, path: str) -> None:
    client, _, context = management_context
    loaded = load_state(client, context).headers[HEADER]
    response = client.post(f"/api/projects/{context['project_id']}" + path, headers=write_headers(context, loaded))
    assert response.status_code == 422, response.text
    assert HEADER not in response.headers


REORDER_CASES = [
    (IDENTITY_CASES[index], key)
    for index, key in [(4, "visit_id"), (8, "form_id"), (19, "opt_id"), (20, "cl_id"), (24, "unit_id")]
]
BATCH_CASES = [
    (IDENTITY_CASES[index], key) for index, key in [(3, "visit_id"), (14, "cl_id"), (18, "opt_id"), (23, "unit_id")]
]


def _add_reorder_member(session: Session, context: dict[str, Any], case_id: str) -> None:
    if case_id == "N05":
        session.add(Visit(project_id=context["project_id"], name="另一访视", code="MORE_VISIT", sequence=2))
    elif case_id == "N09":
        form = Form(project_id=context["project_id"], name="另一表单", code="MORE_FORM", order_index=2)
        session.add(form)
        session.flush()
        session.add(VisitForm(visit_id=context["visit_id"], form_id=form.id, sequence=2))
    elif case_id == "N20":
        session.add(CodeListOption(codelist_id=context["cl_id"], code="MORE", decode="另一选项", order_index=2))
    elif case_id == "N21":
        session.add(CodeList(project_id=context["project_id"], name="另一字典", code="MORE_CL", order_index=2))
    else:
        session.add(Unit(project_id=context["project_id"], symbol="g", code="MORE_UNIT", order_index=2))


@pytest.mark.parametrize("case,key", REORDER_CASES, ids=[case[0] for case, _ in REORDER_CASES])
@pytest.mark.parametrize("invalid", ["duplicate", "outside", "incomplete", "empty"])
@pytest.mark.parametrize("tag_kind", ["missing", "rotated", "current"])
def test_should_report_reorder_member_errors_precede_identity(
    management_context: Any,
    case: tuple,
    key: str,
    invalid: str,
    tag_kind: str,
) -> None:
    client, engine, context = management_context
    with Session(engine) as session:
        _add_reorder_member(session, context, case[0])
        session.commit()
    before = persisted_design(engine, context["project_id"])
    body = {
        "duplicate": [str(context[key]), context[key]],
        "outside": [999999],
        "incomplete": [context[key]],
        "empty": [],
    }[invalid]
    if invalid == "duplicate":
        expected = "ID 列表包含重复项"
    elif case[0] == "N09":
        expected = "ID 列表不能为空" if invalid == "empty" else "ID 列表不完整，必须包含访视内所有表单"
    elif invalid == "outside":
        expected = "ID 列表包含不属于当前作用域的记录"
    else:
        expected = "ID 列表不完整，必须包含作用域内所有记录"
    supplied = before[1] if tag_kind == "current" else invalid_tag(tag_kind, before[1], context)
    headers = context["headers"] if supplied is None else write_headers(context, supplied)
    response = client.post("/api" + case[2].format(**context), json=body, headers=headers)
    assert response.status_code == 400, response.text
    assert response.json() == {"detail": expected}
    assert HEADER not in response.headers and BEFORE not in response.headers
    assert persisted_design(engine, context["project_id"]) == before


@pytest.mark.parametrize(
    "case,key", [(IDENTITY_CASES[14], "cl_id"), (IDENTITY_CASES[23], "unit_id")], ids=["codelist", "unit"]
)
@pytest.mark.parametrize("tag_kind", ["missing", "rotated", "current"])
def test_should_report_batch_reference_errors_precede_identity(
    management_context: Any,
    case: tuple,
    key: str,
    tag_kind: str,
) -> None:
    client, engine, context = management_context
    with Session(engine) as session:
        definition = session.get(FieldDefinition, context["fd_id"])
        setattr(definition, "codelist_id" if key == "cl_id" else "unit_id", context[key])
        session.commit()
    before = persisted_design(engine, context["project_id"])
    supplied = before[1] if tag_kind == "current" else invalid_tag(tag_kind, before[1], context)
    headers = context["headers"] if supplied is None else write_headers(context, supplied)
    response = client.post("/api" + case[2].format(**context), json={"ids": [context[key]]}, headers=headers)
    assert response.status_code == 409, response.text
    assert response.json() == {
        "detail": "部分字典被字段引用，无法删除" if key == "cl_id" else "部分单位被字段引用，无法删除"
    }
    assert HEADER not in response.headers and BEFORE not in response.headers
    assert persisted_design(engine, context["project_id"]) == before


def _foreign_batch_member(session: Session, context: dict[str, Any], key: str) -> int:
    from src.models.user import User

    owner = User(username="batch-foreign-owner", auth_version=0)
    session.add(owner)
    session.flush()
    project = Project(name="外部项目", version="1", owner_id=owner.id)
    session.add(project)
    session.flush()
    if key == "visit_id":
        row = Visit(project_id=project.id, name="外部访视", sequence=1)
    elif key == "unit_id":
        row = Unit(project_id=project.id, symbol="foreign", order_index=1)
    else:
        row = CodeList(project_id=project.id, name="外部字典", order_index=1)
    session.add(row)
    session.flush()
    if key in {"unit_id", "cl_id", "opt_id"}:
        definition = FieldDefinition(
            project_id=project.id, variable_name="FOREIGN", label="外部引用", field_type="文本", order_index=1
        )
        setattr(definition, "unit_id" if key == "unit_id" else "codelist_id", row.id)
        session.add(definition)
    if key == "opt_id":
        row = CodeListOption(codelist_id=row.id, code="foreign", decode="外部选项", order_index=1)
        session.add(row)
        session.flush()
    return row.id


@pytest.mark.parametrize("case,key", BATCH_CASES, ids=[case[0] for case, _ in BATCH_CASES])
@pytest.mark.parametrize("selection", ["foreign-only", "mixed"])
@pytest.mark.parametrize("tag_kind", ["missing", "rotated", "current"])
def test_should_keep_batch_filtered_counts_and_foreign_existence_nondisclosure(
    management_context: Any,
    case: tuple,
    key: str,
    selection: str,
    tag_kind: str,
) -> None:
    client, engine, context = management_context
    with Session(engine) as session:
        foreign_id = _foreign_batch_member(session, context, key)
        session.commit()
    before = persisted_design(engine, context["project_id"])
    supplied = before[1] if tag_kind == "current" else invalid_tag(tag_kind, before[1], context)
    headers = context["headers"] if supplied is None else write_headers(context, supplied)
    ids = [foreign_id] if selection == "foreign-only" else [context[key], context[key], foreign_id, 999999]
    response = client.post("/api" + case[2].format(**context), json={"ids": ids}, headers=headers)
    if tag_kind == "current":
        assert response.status_code == 200 and response.json() == {"deleted": int(selection == "mixed")}, response.text
    else:
        assert response.status_code == (428 if tag_kind == "missing" else 409), response.text
        assert response.json()["code"] == ("PRECONDITION_REQUIRED" if tag_kind == "missing" else "STALE_STATE")
        assert persisted_design(engine, context["project_id"]) == before
    if selection == "foreign-only":
        absent = client.post("/api" + case[2].format(**context), json={"ids": [999999]}, headers=headers)
        assert (response.status_code, response.json()) == (absent.status_code, absent.json())
    model = {"visit_id": Visit, "unit_id": Unit, "cl_id": CodeList, "opt_id": CodeListOption}[key]
    with Session(engine) as session:
        assert session.get(model, foreign_id) is not None
        assert (session.get(model, context[key]) is None) == (tag_kind == "current" and selection == "mixed")


@pytest.mark.parametrize("case,key", REORDER_CASES, ids=[case[0] for case, _ in REORDER_CASES])
def test_should_keep_authorization_before_reorder_member_error(management_context: Any, case: tuple, key: str) -> None:
    from src.models.user import User

    client, engine, context = management_context
    with Session(engine) as session:
        owner = User(username="reorder-other-owner", auth_version=0)
        session.add(owner)
        session.flush()
        session.get(Project, context["project_id"]).owner_id = owner.id
        session.commit()
    response = client.post(
        "/api" + case[2].format(**context), json=[context[key], context[key]], headers=context["headers"]
    )
    assert response.status_code == 403, response.text
    assert HEADER not in response.headers and BEFORE not in response.headers
    assert "crf-design" not in response.text


def test_should_leave_bulk_project_list_untagged(management_context: Any) -> None:
    client, _, context = management_context
    response = client.get("/api/projects", headers=context["headers"])
    assert response.status_code == 200
    assert HEADER not in response.headers
