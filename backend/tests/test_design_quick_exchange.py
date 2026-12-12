"""Quick history never enters product exchange, but faithful images retain it."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src.models import Base
from src.models.project import Project
from src.models.user import User
from src.services.database_export_service import (
    export_full_database,
    export_project_database,
    export_user_projects_database,
)
from src.services.design_baseline_state_service import HISTORY_PRIVATE_TABLES, HISTORY_TRIGGER_PREFIX
from src.services.design_quick_state_service import initialize_design_quick_history
from tests.quick_history_helpers import seed_quick_history
from tests.test_design_baseline_exchange import history_db as history_db

pytestmark = pytest.mark.integration
PROJECT_PRIVATE_TABLES = {
    "design_quick_snapshot",
    "design_quick_review",
    "design_restore_request",
    "design_quick_status",
}
PRIVATE_TABLES = PROJECT_PRIVATE_TABLES | {"design_quick_safety_state"}
SENTINEL = "PRIVATE_QUICK_NOT_PRODUCT_60C9E2"


@pytest.fixture
def quick_history_db(history_db: Path) -> Path:
    engine = create_engine(f"sqlite:///{history_db}")
    try:
        initialize_design_quick_history(engine)
        seed_quick_history(engine, 1, SENTINEL, global_status=True)
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "UPDATE design_quick_safety_state SET scheduled_limit_bytes=61,protection_limit_bytes=62"
            )
    finally:
        engine.dispose()
    return history_db


def _image(connection: sqlite3.Connection) -> dict[str, list[tuple]]:
    return {
        name: connection.execute(f'SELECT * FROM "{name}" ORDER BY 1').fetchall() for name in sorted(PRIVATE_TABLES)
    }


def test_should_inventory_quick_private_state_in_dependency_order_not_as_agent_state() -> None:
    assert PRIVATE_TABLES <= set(HISTORY_PRIVATE_TABLES)
    assert HISTORY_PRIVATE_TABLES.index("design_quick_review") < HISTORY_PRIVATE_TABLES.index("design_quick_snapshot")
    assert not any(name.startswith("agent_") for name in HISTORY_PRIVATE_TABLES)


@pytest.mark.parametrize("kind", ["full", "project", "user"])
def test_should_strip_quick_tables_triggers_and_bytes_without_mutating_source(
    quick_history_db: Path, kind: str
) -> None:
    exporters = {
        "full": lambda: export_full_database(str(quick_history_db)),
        "project": lambda: export_project_database(str(quick_history_db), 1, "项目"),
        "user": lambda: export_user_projects_database(str(quick_history_db), 1),
    }
    source_hash = hashlib.sha256(quick_history_db.read_bytes()).hexdigest()

    output = Path(exporters[kind]())

    with sqlite3.connect(output) as connection:
        names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}
        assert not PRIVATE_TABLES.intersection(names)
        assert not any(name.startswith(HISTORY_TRIGGER_PREFIX) for name in names)
        assert connection.execute("PRAGMA freelist_count").fetchone()[0] == 0
        assert connection.execute("SELECT name FROM project WHERE id=1").fetchone()[0] == "可交换项目"
    assert SENTINEL.encode() not in output.read_bytes()
    assert hashlib.sha256(quick_history_db.read_bytes()).hexdigest() == source_hash
    with sqlite3.connect(quick_history_db) as connection:
        assert (
            connection.execute("SELECT label FROM design_quick_snapshot WHERE capture_seq=1").fetchone()[0] == SENTINEL
        )
        assert (
            connection.execute("SELECT last_capture_seq FROM design_quick_status WHERE project_id=1").fetchone()[0] == 2
        )


def test_should_preserve_exact_quick_history_and_guards_in_a_faithful_sqlite_image(
    quick_history_db: Path, tmp_path: Path
) -> None:
    output = tmp_path / "faithful-quick-history.db"
    with sqlite3.connect(quick_history_db) as source, sqlite3.connect(output) as destination:
        before = _image(source)

        source.backup(destination)

        assert _image(destination) == before
        guards = destination.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall()
        assert any(name.startswith(HISTORY_TRIGGER_PREFIX + "quick_") for (name,) in guards)


@pytest.mark.parametrize("operation", ["project-import", "database-merge", "project-clone"])
def test_should_ignore_quick_history_in_import_merge_and_clone(
    quick_history_db: Path, engine: Engine, operation: str
) -> None:
    from src.services.project_clone_service import ProjectCloneService
    from src.services.project_import_service import DatabaseMergeService, ProjectDbImportService

    with sqlite3.connect(quick_history_db) as source:
        before = _image(source)
    target_engine = create_engine(f"sqlite:///{quick_history_db}") if operation == "project-clone" else engine
    if operation != "project-clone":
        initialize_design_quick_history(target_engine)
    ledger = Base.metadata.tables["design_quick_safety_state"]
    with target_engine.connect() as connection:
        ledger_before = connection.execute(select(ledger)).all()
    try:
        with Session(target_engine) as session:
            if operation == "project-clone":
                copied = ProjectCloneService.clone(1, 1, session)
                project_id = copied.id
            else:
                session.add(User(id=2, username="synthetic-quick-import-owner"))
                session.commit()
                if operation == "project-import":
                    ProjectDbImportService.import_single_project(str(quick_history_db), 2, session)
                else:
                    result = DatabaseMergeService.merge(str(quick_history_db), 2, session)
                    assert len(result.imported) == 1
                project_id = session.scalar(select(Project.id).where(Project.owner_id == 2))
            session.commit()
            assert project_id is not None and (operation != "project-clone" or project_id != 1)
            for name in sorted(PROJECT_PRIVATE_TABLES):
                table = Base.metadata.tables[name]
                assert (
                    session.scalar(select(func.count()).select_from(table).where(table.c.project_id == project_id)) == 0
                )
            assert session.execute(select(ledger)).all() == ledger_before
    finally:
        if target_engine is not engine:
            target_engine.dispose()
    with sqlite3.connect(quick_history_db) as source:
        assert _image(source) == before
