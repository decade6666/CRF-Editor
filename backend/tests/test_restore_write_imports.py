"""Behavior, not declaration counts, justifies source-only additive import exemptions."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from docx import Document
import pytest
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from src.models import Base
from src.models.codelist import CodeList, CodeListOption
from src.models.field_definition import FieldDefinition
from src.models.form import Form
from src.models.form_field import FormField
from src.models.project import Project
from src.models.unit import Unit
from src.services.design_snapshot_service import capture_project_design
from src.services.docx_import_service import DocxImportService
from src.services.import_service import ImportService
from test_design_revision import design_context
from test_restore_write_guard import management_context, persisted_design

pytestmark = pytest.mark.integration


def snapshot(engine: Any, project_id: int) -> dict[str, Any]:
    with Session(engine) as session:
        return json.loads(capture_project_design(session, project_id).payload_json)


def assert_retained(before: dict[str, Any], after: dict[str, Any]) -> None:
    assert after["project"] == before["project"]
    for table, rows in before["tables"].items():
        current = {row["id"]: row for row in after["tables"][table]}
        for row in rows:
            assert current[row["id"]] == row, f"existing {table}/{row['id']} changed"


def source_template(path: Path) -> tuple[int, int]:
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as source:
            project = Project(name="源模板项目", version="1")
            source.add(project)
            source.flush()
            unit = Unit(project_id=project.id, symbol="mg", code="SOURCE_UNIT", order_index=1)
            codelist = CodeList(project_id=project.id, name="当前共享字典", code="SOURCE_CL", order_index=1)
            form = Form(project_id=project.id, name="初始名称", code="SOURCE_FORM", order_index=1)
            source.add_all([unit, codelist, form])
            source.flush()
            source.add(CodeListOption(codelist_id=codelist.id, code="1", decode="当前选项", order_index=1))
            definition = FieldDefinition(
                project_id=project.id,
                variable_name="FIELD",
                label="导入字段",
                field_type="单选",
                unit_id=unit.id,
                codelist_id=codelist.id,
                order_index=1,
            )
            source.add(definition)
            source.flush()
            source.add(FormField(form_id=form.id, field_definition_id=definition.id, order_index=1))
            result = project.id, form.id
            source.commit()
            return result
    finally:
        engine.dispose()


def test_should_import_template_additively_into_nonempty_target_using_current_libraries(
    management_context: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    client, engine, context = management_context
    template = tmp_path / "source-template.db"
    source_project, source_form = source_template(template)
    config = SimpleNamespace(
        db_path=str(tmp_path / "test-only.db"), upload_path=str(tmp_path / "uploads"), template_path=str(template)
    )
    monkeypatch.setattr("src.services.import_service.get_config", lambda: config)
    monkeypatch.setattr("src.routers.import_template.get_config", lambda: config)
    # These live changes happen after the old page/target ids existed. Only the
    # source selection is submitted; current server library lookup decides reuse.
    with engine.begin() as writer:
        writer.execute(text("UPDATE unit SET symbol='mg' WHERE id=:id"), {"id": context["unit_id"]})
        writer.execute(text("UPDATE codelist SET name='当前共享字典' WHERE id=:id"), {"id": context["cl_id"]})
        writer.execute(text("UPDATE codelist_option SET decode='当前选项' WHERE id=:id"), {"id": context["opt_id"]})
        writer.execute(
            text("UPDATE field_definition SET unit_id=:unit,codelist_id=:cl WHERE id=:id"),
            {"unit": context["unit_id"], "cl": context["cl_id"], "id": context["fd_id"]},
        )
    before = snapshot(engine, context["project_id"])
    response = client.post(
        f"/api/projects/{context['project_id']}/import-template/execute",
        json={
            "source_project_id": source_project,
            "form_ids": [source_form],
            "target_form_id": context["form_id"],
            "overwrite": True,
        },
        headers=context["headers"],
    )
    assert response.status_code == 200, response.text
    imported_id = response.json()["imported_form_ids"][0]
    assert imported_id != context["form_id"]
    assert_retained(before, snapshot(engine, context["project_id"]))
    with Session(engine) as observer:
        new_field = observer.scalar(
            select(FieldDefinition)
            .join(FormField, FormField.field_definition_id == FieldDefinition.id)
            .where(FormField.form_id == imported_id)
        )
        assert new_field.unit_id == context["unit_id"]
        assert new_field.codelist_id == context["cl_id"]
        assert observer.get(Unit, context["unit_id"]).code == "UNIT"
        assert observer.get(CodeList, context["cl_id"]).code == "CL"
        assert len(observer.scalars(select(Form)).all()) == 2


def test_should_import_word_source_additively_without_rebinding_existing_rows(
    management_context: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    client, engine, context = management_context
    directory = tmp_path / "source-word"
    directory.mkdir()
    monkeypatch.setattr(DocxImportService, "TEMP_DIR", str(directory))
    with Session(engine) as observer:
        owner_id = observer.get(Project, context["project_id"]).owner_id
    identifier, filename = DocxImportService.build_owned_filename(
        "source.docx", user_id=owner_id, project_id=context["project_id"]
    )
    document = Document()
    for title in ["封面信息表", "访视分布图"]:
        table = document.add_table(rows=1, cols=2)
        table.cell(0, 0).text = title
        table.cell(0, 1).text = "SYNTHETIC"
    document.add_paragraph("初始名称", style="List Paragraph")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "来源选择", "○源文档值 ○另一选项"
    table.cell(1, 0).text, table.cell(1, 1).text = "来源数值", "|__|__|.|__|mg"
    document.save(directory / filename)
    with engine.begin() as writer:
        writer.execute(text("UPDATE unit SET symbol='mg' WHERE id=:id"), {"id": context["unit_id"]})
        writer.execute(text("UPDATE codelist SET name='来源选择_选项' WHERE id=:id"), {"id": context["cl_id"]})
        writer.execute(text("UPDATE codelist_option SET decode='当前选项' WHERE id=:id"), {"id": context["opt_id"]})
        writer.execute(
            text("UPDATE field_definition SET unit_id=:unit,codelist_id=:cl WHERE id=:id"),
            {"unit": context["unit_id"], "cl": context["cl_id"], "id": context["fd_id"]},
        )
    before = snapshot(engine, context["project_id"])
    response = client.post(
        f"/api/projects/{context['project_id']}/import-docx/execute",
        json={"temp_id": identifier, "form_indices": [0], "target_form_id": context["form_id"], "overwrite": True},
        headers=context["headers"],
    )
    assert response.status_code == 200 and response.json()["imported_form_count"] == 1, response.text
    imported_id = response.json()["detail"][0]["form_id"]
    assert imported_id != context["form_id"]
    assert_retained(before, snapshot(engine, context["project_id"]))
    with Session(engine) as observer:
        imported = observer.scalars(
            select(FieldDefinition)
            .join(FormField, FormField.field_definition_id == FieldDefinition.id)
            .where(FormField.form_id == imported_id)
        ).all()
        by_label = {row.label: row for row in imported}
        assert by_label["来源选择"].codelist_id == context["cl_id"]
        assert by_label["来源数值"].unit_id == context["unit_id"]
        assert observer.get(CodeListOption, context["opt_id"]).decode == "当前选项"
        assert observer.get(Form, imported_id).name != "初始名称"


def test_should_keep_import_request_models_source_only() -> None:
    from src.routers.import_docx import DocxExecuteRequest
    from src.schemas.template_import import ImportExecuteRequest

    assert set(ImportExecuteRequest.model_fields) == {"source_project_id", "form_ids", "field_ids"}
    assert set(DocxExecuteRequest.model_fields) == {"temp_id", "form_indices"}


def _prepare_direct_import(
    flavor: str, engine: Any, context: dict[str, Any], directory: Path, monkeypatch: Any
) -> Callable[[Session], dict[str, Any]]:
    # Lazy import reuses the actual DB/DOCX fixtures without a module-load cycle.
    from test_restore_write_import_races import _prepare_source, _seed_reusable_target

    _, payload, codelist = _prepare_source(flavor, engine, context, directory, monkeypatch)
    _seed_reusable_target(engine, context, codelist)

    def run(session: Session) -> dict[str, Any]:
        if flavor == "template":
            return ImportService(session).import_forms(
                context["project_id"],
                str(directory / "source-template.db"),
                payload["source_project_id"],
                payload["form_ids"],
            )
        return DocxImportService(session).import_forms(
            context["project_id"], str(directory / "source-word-evidence.docx"), payload["form_indices"]
        )

    return run


@pytest.mark.parametrize("flavor", ["template", "word"])
def test_should_keep_flushed_caller_work_and_import_inside_one_caller_rollback(
    management_context: Any, flavor: str, tmp_path: Path, monkeypatch: Any
) -> None:
    _, engine, context = management_context
    run = _prepare_direct_import(flavor, engine, context, tmp_path, monkeypatch)
    before = persisted_design(engine, context["project_id"])
    statements, terminal = [], []

    def record(conn: Any, cursor: Any, sql: str, *args: Any) -> None:
        statements.append(sql)

    with Session(engine) as caller:
        caller.begin()
        own_form = Form(project_id=context["project_id"], name="调用方已flush行", code="CALLER", order_index=2)
        caller.add(own_form)
        caller.flush()
        driver = caller.connection().connection.driver_connection
        assert driver.in_transaction
        own_form.name = "调用方未提交属性"
        event.listen(caller, "after_commit", lambda session: terminal.append("commit"))
        event.listen(caller, "after_rollback", lambda session: terminal.append("rollback"))
        event.listen(engine, "before_cursor_execute", record)
        try:
            imported = run(caller)
        finally:
            event.remove(engine, "before_cursor_execute", record)
        assert imported["imported_form_count"] == 1
        assert not [sql for sql in statements if sql.startswith("BEGIN")]
        assert terminal == [] and driver.in_transaction
        assert own_form.name == "调用方未提交属性"
        assert len(caller.scalars(select(Form.id).where(Form.project_id == context["project_id"])).all()) == 3
        assert persisted_design(engine, context["project_id"]) == before
        caller.rollback()
        assert terminal == ["rollback"]
    assert persisted_design(engine, context["project_id"]) == before


@pytest.mark.parametrize("flavor", ["template", "word"])
def test_should_refuse_stale_deferred_snapshot_upgrade_without_service_retry_or_transaction_reset(
    management_context: Any, flavor: str, tmp_path: Path, monkeypatch: Any
) -> None:
    from test_restore_write_import_races import _replace_synthetic_semantics

    _, engine, context = management_context
    run = _prepare_direct_import(flavor, engine, context, tmp_path, monkeypatch)
    statements, explicit = [], []
    with Session(engine) as caller:
        connection = caller.connection()
        connection.exec_driver_sql("BEGIN DEFERRED")
        driver = connection.connection.driver_connection
        assert caller.scalar(select(Unit.symbol).where(Unit.id == context["unit_id"])) == "mg"
        with Session(engine) as replacement:
            replacement.connection().exec_driver_sql("BEGIN IMMEDIATE")
            assert replacement.connection().connection.driver_connection is not driver
            _replace_synthetic_semantics(replacement, context)
            replacement.commit()
        expected = persisted_design(engine, context["project_id"])
        assert caller.scalar(select(Unit.symbol).where(Unit.id == context["unit_id"])) == "mg"
        original_rollback, original_commit = caller.rollback, caller.commit

        def rollback() -> None:
            explicit.append("rollback")
            original_rollback()

        def commit() -> None:
            explicit.append("commit")
            original_commit()

        def record(conn: Any, cursor: Any, sql: str, *args: Any) -> None:
            statements.append(sql)

        monkeypatch.setattr(caller, "rollback", rollback)
        monkeypatch.setattr(caller, "commit", commit)
        event.listen(engine, "before_cursor_execute", record)
        try:
            with pytest.raises(OperationalError) as rejected:
                run(caller)
        finally:
            event.remove(engine, "before_cursor_execute", record)
        assert "locked" in str(rejected.value.orig).lower()
        assert explicit == []
        assert not [sql for sql in statements if sql.startswith("BEGIN")]
        assert len([sql for sql in statements if sql.startswith(("INSERT", "UPDATE", "DELETE"))]) == 1
        assert persisted_design(engine, context["project_id"]) == expected
        observed = {
            "flavor": flavor,
            "logical_transaction_after_failure": caller.in_transaction(),
            "physical_transaction_after_failure": driver.in_transaction,
            "explicit_service_terminal_calls": list(explicit),
            "attempted_dml": 1,
            "external_graph_unchanged": True,
        }
        caller.rollback()
        assert explicit == ["rollback"]
        assert not driver.in_transaction
    with Session(engine) as released:
        released.connection().exec_driver_sql("BEGIN IMMEDIATE")
        released.rollback()
    assert persisted_design(engine, context["project_id"]) == expected
    (tmp_path / "deferred-snapshot-evidence.json").write_text(json.dumps(observed, indent=2), encoding="utf-8")


def test_should_return_empty_word_selection_without_starting_writer(
    management_context: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    from test_restore_write_import_races import _prepare_source

    client, engine, context = management_context
    suffix, payload, _ = _prepare_source("word", engine, context, tmp_path, monkeypatch)
    before = persisted_design(engine, context["project_id"])
    statements = []

    def record(conn: Any, cursor: Any, sql: str, *args: Any) -> None:
        statements.append(sql)

    event.listen(engine, "before_cursor_execute", record)
    try:
        response = client.post(
            f"/api/projects/{context['project_id']}" + suffix,
            json={**payload, "form_indices": [999999]},
            headers=context["headers"],
        )
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert response.status_code == 200 and response.json() == {"imported_form_count": 0, "detail": []}
    assert not [sql for sql in statements if sql.startswith(("BEGIN", "INSERT", "UPDATE", "DELETE"))]
    assert persisted_design(engine, context["project_id"]) == before
    assert not list((tmp_path / "owned-word").glob("*.docx"))


def test_should_refuse_missing_word_target_before_any_import_dml(
    management_context: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    from test_restore_write_import_races import _prepare_source

    _, engine, context = management_context
    _prepare_source("word", engine, context, tmp_path, monkeypatch)
    before = persisted_design(engine, context["project_id"])
    statements = []

    def record(conn: Any, cursor: Any, sql: str, *args: Any) -> None:
        statements.append(sql)

    with Session(engine) as caller:
        event.listen(engine, "before_cursor_execute", record)
        try:
            with pytest.raises(ValueError, match="目标项目设置已变化，本次未导入任何内容"):
                DocxImportService(caller).import_forms(999999, str(tmp_path / "source-word-evidence.docx"), [0])
        finally:
            event.remove(engine, "before_cursor_execute", record)
        assert not [sql for sql in statements if sql.startswith(("INSERT", "UPDATE", "DELETE"))]
        caller.rollback()
    assert persisted_design(engine, context["project_id"]) == before
