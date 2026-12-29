"""Final purge loads the design graph in bulk, so the write lock does not grow by one lookup per field."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from src.models.field_definition import FieldDefinition
from src.models.form import Form
from src.models.form_field import FormField
from src.models.project import Project
from src.services import project_purge_service
from tests.test_design_baseline_purge import PurgeCase, _purge
from tests.test_design_baseline_purge import purge_case as purge_case

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("fields", [3, 60])
def test_should_load_the_design_graph_in_bulk_while_the_purge_holds_the_write_lock(
    purge_case: PurgeCase, fields: int
) -> None:
    """One lookup per field would keep every other user's save waiting on large projects."""
    with Session(purge_case.engine) as session:
        form = Form(project_id=81, name="大表单", code="BIG", order_index=1)
        session.add(form)
        session.flush()
        for index in range(1, fields + 1):
            definition = FieldDefinition(
                project_id=81, variable_name=f"BIG_{index}", label=f"字段{index}", field_type="文本", order_index=index
            )
            session.add(definition)
            session.flush()
            session.add(FormField(form_id=form.id, field_definition_id=definition.id, order_index=index))
        session.commit()
    selects: list[str] = []

    def record(_connection: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        if statement.lstrip().upper().startswith("SELECT"):
            selects.append(statement)

    event.listen(purge_case.engine, "after_cursor_execute", record)
    try:
        assert _purge(purge_case, "admin") == 204
    finally:
        event.remove(purge_case.engine, "after_cursor_execute", record)

    assert len(selects) <= 40
    with Session(purge_case.engine) as session:
        assert session.get(Project, 81) is None
        assert session.scalar(select(func.count()).select_from(FormField)) == 0
        assert session.scalar(select(func.count()).select_from(FieldDefinition)) == 0


@pytest.mark.parametrize("bulk", [True, False], ids=["bulk", "lazy"])
def test_should_delete_the_same_rows_as_lazy_loading_across_a_foreign_project_link(
    purge_case: PurgeCase, monkeypatch: pytest.MonkeyPatch, bulk: bool
) -> None:
    """A legacy field instance in another project may point at this project's definition."""
    with Session(purge_case.engine) as session:
        other = Project(name="另一个项目", version="1")
        session.add(other)
        session.flush()
        form = Form(project_id=other.id, name="外部表单", code="EXT", order_index=1)
        linked = FieldDefinition(
            project_id=81, variable_name="LINKED", label="被引用", field_type="文本", order_index=1
        )
        own = FieldDefinition(project_id=other.id, variable_name="OWN", label="自有", field_type="文本", order_index=1)
        session.add_all([form, linked, own])
        session.flush()
        session.add(FormField(form_id=form.id, field_definition_id=linked.id, order_index=1))
        kept = FormField(form_id=form.id, field_definition_id=own.id, order_index=2)
        session.add(kept)
        session.commit()
        other_id, form_id, own_id, kept_id = other.id, form.id, own.id, kept.id
    if not bulk:
        monkeypatch.setattr(project_purge_service, "_load_design_graph", lambda _session, _project: None)

    assert _purge(purge_case, "admin") == 204

    with Session(purge_case.engine) as session:
        assert session.get(Project, 81) is None
        assert session.get(Project, other_id) is not None and session.get(Form, form_id) is not None
        assert session.scalars(select(FieldDefinition.id)).all() == [own_id]
        assert session.scalars(select(FormField.id)).all() == [kept_id]
