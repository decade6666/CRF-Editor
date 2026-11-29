"""Diagnostic RED: additive imports must not bind cached IDs to replacement semantics.

Two real WAL connections overlap a real execute request. The request pauses at
its final target-context SELECT, after library IDs have been materialized but
before any design DML. A synthetic internal caller commits changed library and
definition semantics plus identity rotation before releasing that request. This
is not a restore engine, production operation or HTTP testing hook.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace
from typing import Any

from docx import Document
import pytest
from sqlalchemy import event, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from src.models.codelist import CodeList, CodeListOption
from src.models.field_definition import FieldDefinition
from src.models.form_field import FormField
from src.models.project import Project
from src.models.unit import Unit
from src.services.design_revision_service import read_design_revision, rotate_project_design_identity
from src.services.design_snapshot_service import capture_project_design
from src.services.docx_import_service import DocxImportService
from src.services.import_service import ImportService
from test_design_revision import design_context
from test_restore_write_guard import management_context, persisted_design
from test_restore_write_imports import source_template

pytestmark = pytest.mark.integration


def _prepare_source(
    flavor: str, engine: Any, context: dict[str, Any], directory: Path, monkeypatch: Any
) -> tuple[str, dict[str, Any], str]:
    if flavor == "template":
        source_path = directory / "source-template.db"
        project_id, form_id = source_template(source_path)
        config = SimpleNamespace(
            db_path=str(directory / "isolated.db"),
            upload_path=str(directory / "uploads"),
            template_path=str(source_path),
        )
        monkeypatch.setattr("src.services.import_service.get_config", lambda: config)
        monkeypatch.setattr("src.routers.import_template.get_config", lambda: config)
        return "/import-template/execute", {"source_project_id": project_id, "form_ids": [form_id]}, "当前共享字典"
    owned_directory = directory / "owned-word"
    owned_directory.mkdir()
    monkeypatch.setattr(DocxImportService, "TEMP_DIR", str(owned_directory))
    with Session(engine) as session:
        owner_id = session.get(Project, context["project_id"]).owner_id
    identifier, filename = DocxImportService.build_owned_filename(
        "source.docx", user_id=owner_id, project_id=context["project_id"]
    )
    document = Document()
    for title in ("封面信息表", "访视分布图"):
        table = document.add_table(rows=1, cols=2)
        table.cell(0, 0).text, table.cell(0, 1).text = title, "SYNTHETIC"
    document.add_paragraph("初始名称", style="List Paragraph")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "来源选择", "○源文档值 ○另一选项"
    table.cell(1, 0).text, table.cell(1, 1).text = "来源数值", "|__|__|.|__|mg"
    document.save(directory / "source-word-evidence.docx")
    document.save(owned_directory / filename)
    return "/import-docx/execute", {"temp_id": identifier, "form_indices": [0]}, "来源选择_选项"


def _seed_reusable_target(engine: Any, context: dict[str, Any], codelist_name: str) -> str:
    with Session(engine) as session:
        session.get(Unit, context["unit_id"]).symbol = "mg"
        session.get(CodeList, context["cl_id"]).name = codelist_name
        session.get(CodeListOption, context["opt_id"]).decode = "当前选项"
        definition = session.get(FieldDefinition, context["fd_id"])
        definition.unit_id, definition.codelist_id = context["unit_id"], context["cl_id"]
        session.flush()
        revision = read_design_revision(session, context["project_id"])
        session.commit()
        return revision


def _replace_synthetic_semantics(session: Session, context: dict[str, Any]) -> None:
    session.execute(
        text("UPDATE unit SET symbol='REPLACED_UNIT',code='REPLACED_UNIT' WHERE id=:id"), {"id": context["unit_id"]}
    )
    session.execute(
        text("UPDATE codelist SET name='替换后的字典',code='REPLACED_CL' WHERE id=:id"), {"id": context["cl_id"]}
    )
    session.execute(
        text("UPDATE codelist_option SET code='R',decode='替换后的选项' WHERE id=:id"), {"id": context["opt_id"]}
    )
    session.execute(
        text("UPDATE field_definition SET variable_name='REPLACED_FIELD',label='替换后的字段' WHERE id=:id"),
        {"id": context["fd_id"]},
    )
    rotate_project_design_identity(session, context["project_id"])


def _new_bindings(engine: Any, context: dict[str, Any], imported_ids: list[int]) -> list[dict[str, Any]]:
    with Session(engine) as session:
        fields = session.scalars(
            select(FieldDefinition)
            .join(FormField, FormField.field_definition_id == FieldDefinition.id)
            .where(FormField.form_id.in_(imported_ids))
        ).all()
        return [
            {
                "definition_id": field.id,
                "label": field.label,
                "field_type": field.field_type,
                "unit_id": field.unit_id,
                "unit_symbol": session.get(Unit, field.unit_id).symbol if field.unit_id else None,
                "codelist_id": field.codelist_id,
                "codelist_name": session.get(CodeList, field.codelist_id).name if field.codelist_id else None,
                "option_decodes": [option.decode for option in session.get(CodeList, field.codelist_id).options]
                if field.codelist_id
                else [],
            }
            for field in fields
        ]


def _run_overlapping_execute(
    management_context: Any, flavor: str, rotate: bool, tmp_path: Path, monkeypatch: Any
) -> dict[str, Any]:
    client, engine, context = management_context
    suffix, payload, expected_codelist_name = _prepare_source(flavor, engine, context, tmp_path, monkeypatch)
    initial_revision = _seed_reusable_target(engine, context, expected_codelist_name)
    with engine.connect() as connection:
        journal_mode = connection.exec_driver_sql("PRAGMA journal_mode").scalar_one()
        busy_timeout = connection.exec_driver_sql("PRAGMA busy_timeout").scalar_one()
    assert journal_mode == "wal"
    path = f"/api/projects/{context['project_id']}" + suffix
    context_read, release_import = threading.Event(), threading.Event()
    owner_thread = threading.get_ident()
    caller_thread = {"id": None}
    timeline, pause = [], {}
    timeline_lock = threading.Lock()

    def record(actor: str, action: str, **data: Any) -> None:
        with timeline_lock:
            timeline.append(
                {"sequence": len(timeline) + 1, "at": time.monotonic(), "actor": actor, "event": action, **data}
            )

    def actor() -> str:
        current = threading.get_ident()
        if current == owner_thread:
            return "observer"
        return "synthetic-caller" if current == caller_thread["id"] else "import-request"

    def observe(conn: Any, cursor: Any, statement: str, parameters: Any, *args: Any) -> None:
        record(
            actor(), "sql", connection_id=id(conn.connection.driver_connection), sql=statement, parameters=parameters
        )

    def pause_context(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        if actor() == "import-request" and not pause and statement.startswith("SELECT field_definition."):
            # Both real importers have already consumed Unit/CodeList rows before
            # this final existing-definition context SELECT. No DML has run yet.
            pause.update(
                connection_id=id(conn.connection.driver_connection),
                physical_transaction=conn.connection.driver_connection.in_transaction,
                sql=statement,
            )
            record("import-request", "paused-after-target-context-select", **pause)
            context_read.set()
            if not release_import.wait(10):
                raise RuntimeError("synthetic caller did not release the import pause")
            record("import-request", "resumed-after-synthetic-terminal-state")

    def synthetic_caller() -> dict[str, Any]:
        caller_thread["id"] = threading.get_ident()
        with Session(engine) as synthetic:
            connection = synthetic.connection()
            caller_connection = id(connection.connection.driver_connection)
            assert caller_connection != pause["connection_id"]
            try:
                connection.exec_driver_sql("BEGIN IMMEDIATE")
            except OperationalError as exc:
                # A preexisting physical writer could legitimately serialize the
                # import first. Record that safe admission refusal, never bypass it.
                if "locked" not in str(exc.orig).lower():
                    raise
                record("synthetic-caller", "admission-refused", reason=str(exc.orig))
                return {
                    "committed": False,
                    "connection_id": caller_connection,
                    "reason": str(exc.orig),
                    "revision": None,
                }
            if rotate:
                _replace_synthetic_semantics(synthetic, context)
            committed_revision = read_design_revision(synthetic, context["project_id"])
            synthetic.commit()
            record("synthetic-caller", "committed", revision=committed_revision)
            return {"committed": True, "connection_id": caller_connection, "revision": committed_revision}

    listeners = [("before_cursor_execute", observe), ("after_cursor_execute", pause_context)]
    for name, listener in listeners:
        event.listen(engine, name, listener)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            future = pool.submit(client.post, path, json=payload, headers=context["headers"])
            assert context_read.wait(8), "real execute did not reach the target-context pause"
            try:
                caller_result = pool.submit(synthetic_caller).result(timeout=7)
                with Session(engine) as observer:
                    protected_after_caller = capture_project_design(observer, context["project_id"]).payload_json
            finally:
                release_import.set()
            response = future.result(timeout=12)
    finally:
        for name, listener in listeners:
            event.remove(engine, name, listener)
    body = response.json()
    imported_ids = []
    if response.status_code < 400:
        imported_ids = (
            body.get("imported_form_ids", [])
            if flavor == "template"
            else [row["form_id"] for row in body.get("detail", [])]
        )
    bindings = _new_bindings(engine, context, imported_ids)
    with Session(engine) as observer:
        after = capture_project_design(observer, context["project_id"]).payload_json
        final_revision = read_design_revision(observer, context["project_id"])
        current_definition = observer.get(FieldDefinition, context["fd_id"])
        retained_definition = {
            "id": current_definition.id,
            "variable_name": current_definition.variable_name,
            "label": current_definition.label,
        }
    evidence = {
        "flavor": flavor,
        "journal_mode": journal_mode,
        "busy_timeout": busy_timeout,
        "synthetic_rotation": rotate,
        "request": {"method": "POST", "path": path, "json": payload, "if_match_supplied": False},
        "response": {"status": response.status_code, "json": body},
        "initial_revision": initial_revision,
        "caller_committed_revision": caller_result["revision"],
        "caller_result": caller_result,
        "final_revision": final_revision,
        "pause": pause,
        "caller_connection_id": caller_result["connection_id"],
        "timeline": timeline,
        "new_bindings": bindings,
        "retained_definition": retained_definition,
        "expected_initial_ids": {"unit_id": context["unit_id"], "codelist_id": context["cl_id"]},
        "rollback_preserved_caller_graph": after == protected_after_caller,
    }
    evidence_path = tmp_path / "import-race-evidence.json"
    evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    return {**evidence, "evidence_path": str(evidence_path)}


@pytest.mark.parametrize("flavor", ["template", "word"])
@pytest.mark.parametrize("rotate", [False, True], ids=["control-no-rotation", "concurrent-rotation"])
def test_should_not_bind_cached_import_ids_to_replaced_semantics(
    management_context: Any, flavor: str, rotate: bool, tmp_path: Path, monkeypatch: Any
) -> None:
    evidence = _run_overlapping_execute(management_context, flavor, rotate, tmp_path, monkeypatch)
    timeline = evidence["timeline"]
    paused_at = next(row["sequence"] for row in timeline if row["event"] == "paused-after-target-context-select")
    terminal_at = next(row["sequence"] for row in timeline if row["event"] in {"committed", "admission-refused"})
    resumed_at = next(row["sequence"] for row in timeline if row["event"] == "resumed-after-synthetic-terminal-state")
    dml_sequences = [
        row["sequence"]
        for row in timeline
        if row["actor"] == "import-request"
        and row["event"] == "sql"
        and row["sql"].lstrip().startswith(("INSERT", "UPDATE", "DELETE"))
    ]
    assert paused_at < terminal_at < resumed_at
    assert not dml_sequences or resumed_at < min(dml_sequences)
    assert evidence["caller_connection_id"] != evidence["pause"]["connection_id"]
    if not evidence["caller_result"]["committed"]:
        assert evidence["pause"]["physical_transaction"], evidence
    assert evidence["response"]["status"] == 200 or rotate, evidence
    if evidence["response"]["status"] >= 400:
        assert evidence["rollback_preserved_caller_graph"], evidence
        return
    assert evidence["response"]["json"]["imported_form_count"] == 1
    bindings = evidence["new_bindings"]
    assert len(bindings) == (1 if flavor == "template" else 2)
    unit_fields = [row for row in bindings if row["unit_id"] is not None]
    choice_fields = [row for row in bindings if row["codelist_id"] is not None]
    assert unit_fields and choice_fields
    diagnostic = json.dumps(
        {key: evidence[key] for key in ("evidence_path", "request", "response", "pause", "new_bindings")},
        ensure_ascii=False,
    )
    assert all(row["unit_symbol"] == "mg" for row in unit_fields), diagnostic
    if rotate and evidence["caller_result"]["committed"]:
        assert evidence["initial_revision"].split(":")[2] != evidence["caller_committed_revision"].split(":")[2]
        assert evidence["retained_definition"]["label"] == "替换后的字段"
        assert all(row["codelist_id"] != evidence["expected_initial_ids"]["codelist_id"] for row in choice_fields), (
            diagnostic
        )
    else:
        assert all(row["unit_id"] == evidence["expected_initial_ids"]["unit_id"] for row in unit_fields)
        assert all(row["codelist_id"] == evidence["expected_initial_ids"]["codelist_id"] for row in choice_fields)


def test_should_hold_template_writer_through_read_only_source_loading(
    management_context: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    client, engine, context = management_context
    suffix, payload, codelist = _prepare_source("template", engine, context, tmp_path, monkeypatch)
    _seed_reusable_target(engine, context, codelist)
    source = tmp_path / "source-template.db"
    original_bytes = source.read_bytes()
    original_load = ImportService._load_template_forms
    current, observations = {}, []

    def record(conn: Any, cursor: Any, sql: str, *args: Any) -> None:
        current["driver"] = conn.connection.driver_connection

    def load(template: Session, **kwargs: Any) -> list[Any]:
        driver = current["driver"]
        readonly = template.connection().exec_driver_sql("PRAGMA query_only").scalar_one()
        assert template.connection().connection.driver_connection is not driver
        before = driver.in_transaction
        forms = original_load(template, **kwargs)
        observations.append((before, driver.in_transaction, readonly))
        return forms

    monkeypatch.setattr(ImportService, "_load_template_forms", staticmethod(load))
    event.listen(engine, "before_cursor_execute", record)
    try:
        response = client.post(
            f"/api/projects/{context['project_id']}" + suffix, json=payload, headers=context["headers"]
        )
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert response.status_code == 200 and response.json()["imported_form_count"] == 1, response.text
    assert observations == [(True, True, 1)]
    assert source.read_bytes() == original_bytes


@pytest.mark.parametrize("flavor", ["template", "word"])
def test_should_begin_physical_writer_before_first_import_context_select(
    management_context: Any, flavor: str, tmp_path: Path, monkeypatch: Any
) -> None:
    client, engine, context = management_context
    suffix, payload, codelist = _prepare_source(flavor, engine, context, tmp_path, monkeypatch)
    _seed_reusable_target(engine, context, codelist)
    statements = []

    def record(conn: Any, cursor: Any, sql: str, *args: Any) -> None:
        statements.append(
            (sql, id(conn.connection.driver_connection), conn.connection.driver_connection.in_transaction)
        )

    event.listen(engine, "before_cursor_execute", record)
    try:
        response = client.post(
            f"/api/projects/{context['project_id']}" + suffix, json=payload, headers=context["headers"]
        )
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert response.status_code == 200, response.text
    assert response.json()["imported_form_count"] == 1
    begin = [index for index, (sql, _, _) in enumerate(statements) if sql == "BEGIN IMMEDIATE"]
    cache = [
        index
        for index, (sql, _, _) in enumerate(statements)
        if sql.startswith(("SELECT form.", "SELECT unit.", "SELECT codelist.", "SELECT field_definition."))
    ]
    dml = [index for index, (sql, _, _) in enumerate(statements) if sql.startswith(("INSERT", "UPDATE", "DELETE"))]
    assert len(begin) == 1 and cache and dml, statements
    assert begin[0] < min(cache) < min(dml)
    connection = statements[begin[0]][1]
    assert all(statements[index][1:] == (connection, True) for index in cache + dml)
    if flavor == "word":
        policy = [index for index, (sql, _, _) in enumerate(statements) if sql.startswith("SELECT project.db_type")]
        assert len(policy) == 1 and begin[0] < policy[0] < min(cache)


@pytest.mark.parametrize("flavor", ["template", "word"])
def test_should_retain_existing_busy_timeout_for_competing_import_writer(
    management_context: Any, flavor: str, tmp_path: Path, monkeypatch: Any
) -> None:
    evidence = _run_overlapping_execute(management_context, flavor, False, tmp_path, monkeypatch)
    begin = next(
        row
        for row in evidence["timeline"]
        if row["actor"] == "synthetic-caller" and row.get("sql") == "BEGIN IMMEDIATE"
    )
    refused = next((row for row in evidence["timeline"] if row["event"] == "admission-refused"), None)
    assert refused is not None, evidence["caller_result"]
    assert evidence["busy_timeout"] == 5000
    assert refused["at"] - begin["at"] >= 4.0
    assert not evidence["caller_result"]["committed"]
    assert evidence["pause"]["physical_transaction"]
    assert evidence["response"]["status"] == 200
    assert evidence["new_bindings"] and all(
        row["unit_symbol"] == "mg" for row in evidence["new_bindings"] if row["unit_id"] is not None
    )


@pytest.mark.parametrize(
    "old_policy,new_policy,status",
    [("其他", "其他", 200), ("其他", "太美", 200), ("其他", "赛美斯", 400), ("赛美斯", "其他", 400)],
)
def test_should_parse_word_without_writer_and_refuse_changed_effective_policy(
    management_context: Any,
    old_policy: str,
    new_policy: str,
    status: int,
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    client, engine, context = management_context
    suffix, payload, codelist = _prepare_source("word", engine, context, tmp_path, monkeypatch)
    _seed_reusable_target(engine, context, codelist)
    with engine.begin() as writer:
        writer.execute(
            text("UPDATE project SET db_type=:policy WHERE id=:id"), {"policy": old_policy, "id": context["project_id"]}
        )
    original_parse = DocxImportService.parse_full
    calls, expected, connections = [], [], {}

    def concurrent_write() -> None:
        with engine.begin() as writer:
            assert id(writer.connection.driver_connection) != id(connections["request"])
            writer.execute(
                text("UPDATE project SET db_type=:policy,name='解析期间的合法修改' WHERE id=:id"),
                {"policy": new_policy, "id": context["project_id"]},
            )

    def parse(path: str, **kwargs: Any) -> list[dict]:
        assert not connections["request"].in_transaction
        calls.append(kwargs["allow_multiselect"])
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(concurrent_write)
            parsed = original_parse(path, **kwargs)
            pending.result(timeout=3)
        expected.append(persisted_design(engine, context["project_id"]))
        return parsed

    def capture_request(conn: Any, cursor: Any, sql: str, *args: Any) -> None:
        request_thread = connections.setdefault("request_thread", threading.get_ident())
        if threading.get_ident() == request_thread:
            connections["request"] = conn.connection.driver_connection

    monkeypatch.setattr(DocxImportService, "parse_full", staticmethod(parse))
    # Capture the HTTP request's connection before the real parser is entered.
    event.listen(engine, "before_cursor_execute", capture_request)
    try:
        response = client.post(
            f"/api/projects/{context['project_id']}" + suffix, json=payload, headers=context["headers"]
        )
    finally:
        event.remove(engine, "before_cursor_execute", capture_request)
    assert calls == [old_policy == "赛美斯"]
    assert response.status_code == status, response.text
    if status == 400:
        assert response.json() == {
            "detail": "导入失败: 目标项目设置已变化，本次未导入任何内容；请重新上传并预览后再导入"
        }
        assert persisted_design(engine, context["project_id"]) == expected[0]
    else:
        assert response.json()["imported_form_count"] == 1
    with Session(engine) as observer:
        assert observer.get(Project, context["project_id"]).db_type == new_policy
    assert not list((tmp_path / "owned-word").glob("*.docx"))


@pytest.mark.parametrize("flavor", ["template", "word"])
def test_should_rollback_import_graph_and_release_writer_after_first_dml_fault(
    management_context: Any, flavor: str, tmp_path: Path, monkeypatch: Any
) -> None:
    client, engine, context = management_context
    suffix, payload, codelist = _prepare_source(flavor, engine, context, tmp_path, monkeypatch)
    _seed_reusable_target(engine, context, codelist)
    before = persisted_design(engine, context["project_id"])
    failures = []

    def fail(conn: Any, cursor: Any, sql: str, *args: Any) -> None:
        if not failures and sql.startswith(("INSERT", "UPDATE", "DELETE")):
            failures.append({"sql": sql, "physical_transaction": conn.connection.driver_connection.in_transaction})
            raise RuntimeError("synthetic post-DML import fault")

    event.listen(engine, "after_cursor_execute", fail)
    started = time.monotonic()
    try:
        response = client.post(
            f"/api/projects/{context['project_id']}" + suffix, json=payload, headers=context["headers"]
        )
    finally:
        event.remove(engine, "after_cursor_execute", fail)
    response_seconds = time.monotonic() - started
    assert response.status_code == 500, response.text
    assert len(failures) == 1 and failures[0]["physical_transaction"]
    assert persisted_design(engine, context["project_id"]) == before
    admitted = time.monotonic()
    with Session(engine) as next_writer:
        next_writer.connection().exec_driver_sql("BEGIN IMMEDIATE")
        assert next_writer.connection().connection.driver_connection.in_transaction
        next_writer.rollback()
    evidence = {
        "flavor": flavor,
        "response_seconds": response_seconds,
        "subsequent_admission_seconds": time.monotonic() - admitted,
        "first_dml": failures[0],
        "graph_and_revision_rolled_back": True,
    }
    (tmp_path / "import-rollback-evidence.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
