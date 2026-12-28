"""Word 导出提速、合并行结构与错误处理回归测试。"""

from __future__ import annotations

import logging
import os
import tempfile
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from docx import Document
from docx.table import Table
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from helpers import auth_headers, login_as
from main import app
from src.database import get_read_session
from src.models import Base
from src.models.field_definition import FieldDefinition
from src.models.form import Form
from src.models.form_field import FormField
from src.models.project import Project
from src.models.visit import Visit
from src.models.visit_form import VisitForm
from src.services.export_service import ExportService


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn: Any, _: Any) -> None:
        dbapi_conn.execute("PRAGMA foreign_keys = ON")

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db_session:
        yield db_session
    engine.dispose()


@pytest.fixture
def _override_read_session(engine: Engine) -> Iterator[None]:
    def _override() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_read_session] = _override
    yield
    app.dependency_overrides.pop(get_read_session, None)


def _create_project(session: Session, name: str = "项目") -> Project:
    project = Project(name=name, version="1.0")
    session.add(project)
    session.flush()
    return project


def _create_form(session: Session, project_id: int, *, name: str, order_index: int = 1) -> Form:
    form = Form(project_id=project_id, name=name, code=f"FORM_{order_index}", order_index=order_index)
    session.add(form)
    session.flush()
    return form


def _create_visit(session: Session, project_id: int, *, name: str, sequence: int = 1) -> Visit:
    visit = Visit(project_id=project_id, name=name, code=f"VISIT_{sequence}", sequence=sequence)
    session.add(visit)
    session.flush()
    return visit


def _create_field_def(
    session: Session,
    project_id: int,
    variable_name: str,
    label: str,
    *,
    field_type: str = "文本",
) -> FieldDefinition:
    definition = FieldDefinition(
        project_id=project_id,
        variable_name=variable_name,
        label=label,
        field_type=field_type,
    )
    session.add(definition)
    session.flush()
    return definition


def _create_form_field(
    session: Session,
    form_id: int,
    field_definition_id: int | None,
    *,
    order_index: int,
    default_value: str | None = None,
    is_log_row: int = 0,
    label_override: str | None = None,
) -> FormField:
    form_field = FormField(
        form_id=form_id,
        field_definition_id=field_definition_id,
        order_index=order_index,
        default_value=default_value,
        is_log_row=is_log_row,
        label_override=label_override,
    )
    session.add(form_field)
    session.flush()
    return form_field


class _TableCellScanCounter:
    """统计 python-docx 重建整表单元格布局列表（Table._cells）的次数。"""

    def __enter__(self) -> "_TableCellScanCounter":
        self.count = 0
        self._original = Table._cells
        original_getter = Table._cells.fget
        counter = self

        def _counting_getter(table: Table) -> Any:
            counter.count += 1
            return original_getter(table)

        Table._cells = property(_counting_getter)
        return self

    def __exit__(self, *exc_info: Any) -> None:
        Table._cells = self._original


def test_should_preserve_merged_log_and_label_row_structure(session: Session, tmp_path: Path) -> None:
    project = _create_project(session)
    form = _create_form(session, project.id, name="合并结构表")
    visit = _create_visit(session, project.id, name="访视1")
    session.add(VisitForm(visit_id=visit.id, form_id=form.id, sequence=1))
    systolic = _create_field_def(session, project.id, "SYSBP", "收缩压")
    label_def = _create_field_def(session, project.id, "SECTION", "分区标签", field_type="标签")
    diastolic = _create_field_def(session, project.id, "DIABP", "舒张压")
    _create_form_field(session, form.id, systolic.id, order_index=1, default_value="120")
    _create_form_field(session, form.id, None, order_index=2, is_log_row=1, label_override="日志记录")
    _create_form_field(session, form.id, label_def.id, order_index=3)
    _create_form_field(session, form.id, diastolic.id, order_index=4, default_value="80")
    session.flush()

    output = tmp_path / "merged.docx"
    assert ExportService(session).export_project_to_word(project.id, str(output), bake_toc_page_numbers=False) is True

    doc = Document(output)
    form_table = doc.tables[2]
    assert len(form_table.rows) == 4
    for row in (form_table.rows[1], form_table.rows[2]):
        tcs = row._tr.tc_lst
        assert len(tcs) == 1
        assert tcs[0].grid_span == 2
        cells = row.cells
        assert cells[0]._tc is cells[1]._tc
    assert "日志记录" in form_table.rows[1].cells[0].text
    assert "分区标签" in form_table.rows[2].cells[0].text
    assert len(form_table.rows[3]._tr.tc_lst) == 2
    assert "舒张压" in form_table.rows[3].cells[0].text


def _build_export_project(session: Session, *, name: str, normal_rows: int, inline_lines: int) -> int:
    project = _create_project(session, name)
    form = _create_form(session, project.id, name="表单1")
    visit = _create_visit(session, project.id, name="访视1")
    session.add(VisitForm(visit_id=visit.id, form_id=form.id, sequence=1))
    for index in range(normal_rows):
        definition = _create_field_def(session, project.id, f"FIELD_{index}", f"字段{index}")
        _create_form_field(session, form.id, definition.id, order_index=index + 1)
    inline_def = _create_field_def(session, project.id, "INLINE", "横向字段")
    inline_field = _create_form_field(
        session,
        form.id,
        inline_def.id,
        order_index=normal_rows + 1,
        default_value="\n".join(f"行{index}" for index in range(inline_lines)),
    )
    inline_field.inline_mark = 1
    session.flush()
    return project.id


def test_should_not_grow_full_cell_scans_with_row_count(session: Session, tmp_path: Path) -> None:
    small_project_id = _build_export_project(session, name="小项目", normal_rows=2, inline_lines=2)
    large_project_id = _build_export_project(session, name="大项目", normal_rows=20, inline_lines=20)
    service = ExportService(session)

    with _TableCellScanCounter() as small_counter:
        assert (
            service.export_project_to_word(small_project_id, str(tmp_path / "small.docx"), bake_toc_page_numbers=False)
            is True
        )
    with _TableCellScanCounter() as large_counter:
        assert (
            service.export_project_to_word(large_project_id, str(tmp_path / "large.docx"), bake_toc_page_numbers=False)
            is True
        )

    assert large_counter.count == small_counter.count


def test_should_not_grow_visit_flow_full_cell_scans_with_row_count(session: Session) -> None:
    def _scans_for_form_count(form_count: int) -> int:
        service = ExportService(session)
        doc = Document()
        service._apply_document_style(doc)
        forms = [
            SimpleNamespace(id=index, name=f"表单{index}", order_index=index) for index in range(1, form_count + 1)
        ]
        visit = SimpleNamespace(
            id=1,
            name="访视1",
            sequence=1,
            visit_forms=[SimpleNamespace(form=form) for form in forms],
        )
        project = SimpleNamespace(visits=[visit])
        with _TableCellScanCounter() as counter:
            service._add_visit_flow_diagram(doc, project)
        return counter.count

    assert _scans_for_form_count(2) == _scans_for_form_count(20)


def test_should_warn_and_continue_when_ordinary_header_logo_fails(
    session: Session,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    logo_dir = tmp_path / "logos"
    logo_dir.mkdir()
    (logo_dir / "broken.png").write_bytes(b"not-a-bitmap")
    monkeypatch.setattr("src.config.get_config", lambda: SimpleNamespace(upload_path=str(tmp_path)))
    project = Project(name="logo", version="1", company_logo_path="broken.png")
    service = ExportService(session)

    def _raise_logo(*args: Any, **kwargs: Any) -> None:
        raise ValueError("invalid logo")

    monkeypatch.setattr(service, "_add_header_logo", _raise_logo)
    with caplog.at_level(logging.WARNING, logger="src.services.export_service"):
        service._apply_header_to_section(Document().sections[0], project)

    assert any(record.levelno == logging.WARNING and "Logo" in record.getMessage() for record in caplog.records)


def test_should_fail_frozen_header_logo_insertion(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    project = Project(name="logo", version="1", company_logo_path="broken.png")
    service = ExportService(session, logo_resolver=lambda _project: b"frozen-logo")

    def _raise_logo(*args: Any, **kwargs: Any) -> None:
        raise ValueError("invalid logo")

    monkeypatch.setattr(service, "_add_header_logo", _raise_logo)
    with pytest.raises(ValueError, match="invalid logo"):
        service._apply_header_to_section(Document().sections[0], project)


def test_should_return_existing_500_and_remove_temp_file_when_export_fails(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    _override_read_session: None,
) -> None:
    token = login_as(client, "alice")
    response = client.post(
        "/api/projects",
        json={"name": "导出失败项目", "version": "1.0", "db_type": "其他", "trial_name": "测试项目"},
        headers=auth_headers(token),
    )
    assert response.status_code == 201, response.text
    project_id = response.json()["id"]

    def _fail_save(_self: Any, _document: Any, _output_path: str) -> None:
        raise RuntimeError("合成保存失败")

    monkeypatch.setattr(ExportService, "_save_document", _fail_save)
    created: list[str] = []
    real_named_temporary_file = tempfile.NamedTemporaryFile

    def _spy_named_temporary_file(*args: Any, **kwargs: Any) -> Any:
        handle = real_named_temporary_file(*args, **kwargs)
        created.append(handle.name)
        return handle

    monkeypatch.setattr("src.routers.export.tempfile.NamedTemporaryFile", _spy_named_temporary_file)

    response = client.post(f"/api/projects/{project_id}/export/word", json={}, headers=auth_headers(token))

    assert response.status_code == 500, response.text
    assert response.json()["detail"] == "导出失败，请检查项目数据是否完整"
    assert created and all(name.endswith(".docx") for name in created)
    assert all(not os.path.exists(name) for name in created)
