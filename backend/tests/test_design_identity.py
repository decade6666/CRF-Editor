"""Identity assertion and caller-owned rotation, without a restore endpoint."""

from __future__ import annotations

import re
from typing import Any

import pytest
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from src.models.project import Project
from src.services import design_revision_service as revisions

pytestmark = pytest.mark.unit


@pytest.fixture
def project_id(engine: Any) -> int:
    with Session(engine) as session:
        project = Project(name="合成轮换项目", version="1")
        session.add(project)
        session.flush()
        identifier = project.id
        session.commit()
        return identifier


@pytest.mark.parametrize("suffix", ["0", "0000", "999999999999999999999999999999"])
def test_should_syntax_validate_but_not_order_management_revision(engine: Any, project_id: int, suffix: str) -> None:
    with Session(engine) as session:
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        tag = revisions.read_design_revision(session, project_id)
        loaded = tag.rsplit(":r", 1)[0] + ":r" + suffix + '"'
        revisions.assert_design_identity(session, project_id, loaded)


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "",
        "*",
        '"*"',
        "W/{tag}",
        "{tag}, {tag}",
        "{tag} ",
        " {tag}",
        "{tag}\n",
        "x" * 161,
        '"crf-design-v1:p0:{inc}:r0"',
        '"crf-design-v1:p01:{inc}:r0"',
        '"crf-design-v1:p999:{inc}:r0"',
        '"crf-design-v1:p1:{inc}:r-1"',
        '"crf-design-v1:p1:{inc}:r1.0"',
        '"crf-design-v1:p1:{inc}:r١"',
        '"crf-design-v1:p1:{inc}:r"',
        '"crf-design-v1:p1:invalid:r0"',
        '"crf-design-v1:p1:{inc}:r0":extra',
    ],
)
def test_should_refuse_missing_or_noncanonical_complete_identity(engine: Any, project_id: int, bad: str | None) -> None:
    with Session(engine) as session:
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        tag = revisions.read_design_revision(session, project_id)
        expected = bad.format(tag=tag, inc=tag.split(":")[2]) if bad else bad
        with pytest.raises(revisions.DesignStateError) as failure:
            revisions.assert_design_identity(session, project_id, expected)
        assert failure.value.status == (428 if not expected else 409)
        assert failure.value.code == ("PRECONDITION_REQUIRED" if not expected else "STALE_STATE")
        assert not expected or expected not in str(failure.value)


def test_should_rotate_and_advance_in_one_update_without_committing(engine: Any, project_id: int) -> None:
    with Session(engine) as session:
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        before = revisions.read_design_revision(session, project_id)
        statements = []

        def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
            statements.append(statement)

        event.listen(engine, "before_cursor_execute", record)
        try:
            revisions.rotate_project_design_identity(session, project_id)
        finally:
            event.remove(engine, "before_cursor_execute", record)
        after = revisions.read_design_revision(session, project_id)
        assert len(statements) == 1 and statements[0].startswith("UPDATE project_design_state")
        assert session.in_transaction()
        assert re.fullmatch(r'"crf-design-v1:p[1-9][0-9]*:[0-9a-f]{32}:r[0-9]+"', after)
        assert before.split(":")[2] != after.split(":")[2]
        assert int(after.rsplit(":r", 1)[1][:-1]) == int(before.rsplit(":r", 1)[1][:-1]) + 1
        session.commit()
    with Session(engine) as observer:
        assert revisions.read_design_revision(observer, project_id) == after


def test_should_rollback_graph_edit_and_identity_rotation_together(engine: Any, project_id: int) -> None:
    with Session(engine) as session:
        before = revisions.read_design_revision(session, project_id)
        session.rollback()
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        session.execute(text("UPDATE project SET name='待回滚替换' WHERE id=:id"), {"id": project_id})
        revisions.rotate_project_design_identity(session, project_id)
        assert revisions.read_design_revision(session, project_id) != before
        session.rollback()
    with Session(engine) as observer:
        assert observer.get(Project, project_id).name == "合成轮换项目"
        assert revisions.read_design_revision(observer, project_id) == before


def test_should_reject_missing_online_row_without_silently_creating_state(engine: Any) -> None:
    with Session(engine) as session:
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        with pytest.raises(RuntimeError, match="未初始化"):
            revisions.rotate_project_design_identity(session, 999999)
        assert session.execute(text("SELECT count(*) FROM project_design_state")).scalar_one() == 0
