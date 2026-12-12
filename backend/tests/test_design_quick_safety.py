"""H1 private accounting: genuine legacy migration, atomic deltas and fail-closed audits."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

import pytest
from sqlalchemy import create_engine, event, insert, update
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError, OperationalError

from src.models import Base
from src.models.project import Project
from src.models.design_quick import DesignQuickSnapshot
from src.services.design_quick_state_service import initialize_design_quick_history
from src.services.design_revision_service import initialize_design_state
from tests.quick_history_helpers import quick_snapshot_values, seed_quick_projects

pytestmark = pytest.mark.integration
COLUMNS = ("scheduled_stored_bytes", "protection_stored_bytes", "scheduled_snapshot_count", "protection_snapshot_count")
LEDGER = "design_quick_safety_state"
PREFIX = "crf_baseline_v1_quick_safety_"
LEGACY_STATUS = """CREATE TABLE design_quick_status (
 key VARCHAR(64) PRIMARY KEY, project_id INTEGER UNIQUE REFERENCES project(id) ON DELETE CASCADE,
 last_capture_seq INTEGER NOT NULL DEFAULT 0,
 last_checked_revision VARCHAR(160), checked_at DATETIME, last_captured_at DATETIME,
 failed_revision VARCHAR(160), capture_status VARCHAR(32), cleanup_status VARCHAR(32),
 round_status VARCHAR(32), cleanup_reason VARCHAR(48),
 CHECK(typeof(last_capture_seq)='integer' AND last_capture_seq>=0),
 CHECK((project_id IS NULL AND key='round' AND last_capture_seq=0 AND capture_status IS NULL AND cleanup_status IS NULL)
 OR(project_id IS NOT NULL AND key='project:'||project_id AND round_status IS NULL)))"""


@pytest.fixture
def legacy_engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")

    @event.listens_for(engine, "connect")
    def configure(connection: sqlite3.Connection, _: object) -> None:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")

    Base.metadata.create_all(
        engine,
        tables=[table for name, table in Base.metadata.tables.items() if name not in (LEDGER, "design_quick_status")],
    )
    with engine.begin() as connection:
        connection.exec_driver_sql(LEGACY_STATUS)
    initialize_design_state(engine)
    seed_quick_projects(engine)
    yield engine
    engine.dispose()


def seed_legacy(engine: Engine) -> tuple[int, int]:
    scheduled = quick_snapshot_values(engine)
    protection = quick_snapshot_values(engine, id="b" * 32, capture_seq=2, origin="restore_protection")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO design_quick_status(key,project_id,last_capture_seq,capture_status) VALUES ('project:1',1,50,'checked')"
        )
        connection.execute(insert(DesignQuickSnapshot), [scheduled, protection])
        connection.exec_driver_sql(
            "INSERT INTO design_quick_status(key,last_capture_seq,round_status) VALUES ('round',0,'completed')"
        )
    return scheduled["stored_bytes"], protection["stored_bytes"]


def totals(engine: Engine) -> tuple[int, int, int, int]:
    with engine.connect() as connection:
        return tuple(connection.exec_driver_sql(f"SELECT {','.join(COLUMNS)} FROM {LEDGER} WHERE id=1").one())


def projection(engine: Engine, project_id: int) -> tuple[int, int, int, int]:
    with engine.connect() as connection:
        return tuple(
            connection.exec_driver_sql(
                f"SELECT {','.join(COLUMNS)} FROM design_quick_status WHERE project_id=?", (project_id,)
            ).one()
        )


def snapshot(
    engine: Engine, *, project_id: int = 1, seq: int = 51, identity: str = "c" * 32, origin: str = "scheduled"
) -> dict:
    return quick_snapshot_values(engine, source_project_id=project_id, capture_seq=seq, id=identity, origin=origin)


def test_should_initialize_empty_legacy_database_without_configuring_budgets(legacy_engine: Engine) -> None:
    initialize_design_quick_history(legacy_engine)
    assert totals(legacy_engine) == (0, 0, 0, 0)
    with legacy_engine.connect() as connection:
        assert connection.exec_driver_sql(
            f"SELECT accounting_version,scheduled_limit_bytes,protection_limit_bytes FROM {LEDGER}"
        ).one() == (1, None, None)


def test_should_backfill_metadata_and_preserve_larger_highwater_and_progress(legacy_engine: Engine) -> None:
    scheduled, protection = seed_legacy(legacy_engine)
    initialize_design_quick_history(legacy_engine)
    assert totals(legacy_engine) == (scheduled, protection, 1, 1)
    assert projection(legacy_engine, 1) == totals(legacy_engine)
    with legacy_engine.connect() as connection:
        assert connection.exec_driver_sql(
            "SELECT last_capture_seq,capture_status FROM design_quick_status WHERE project_id=1"
        ).one() == (50, "checked")
        assert connection.exec_driver_sql(
            f"SELECT {','.join(COLUMNS)} FROM design_quick_status WHERE key='round'"
        ).one() == (0, 0, 0, 0)


def test_should_reaudit_without_resetting_existing_limits_or_counters(legacy_engine: Engine) -> None:
    seed_legacy(legacy_engine)
    initialize_design_quick_history(legacy_engine)
    with legacy_engine.begin() as connection:
        connection.exec_driver_sql(f"UPDATE {LEDGER} SET scheduled_limit_bytes=1,protection_limit_bytes=2")
    before = totals(legacy_engine)
    initialize_design_quick_history(legacy_engine)
    assert totals(legacy_engine) == before
    with legacy_engine.connect() as connection:
        assert connection.exec_driver_sql(
            f"SELECT scheduled_limit_bytes,protection_limit_bytes FROM {LEDGER}"
        ).one() == (1, 2)


def test_should_update_both_origins_and_roll_back_failed_caller_transaction(legacy_engine: Engine) -> None:
    s, p = seed_legacy(legacy_engine)
    initialize_design_quick_history(legacy_engine)
    extra = snapshot(legacy_engine)
    with legacy_engine.begin() as connection:
        connection.execute(insert(DesignQuickSnapshot), extra)
    assert totals(legacy_engine) == (s + extra["stored_bytes"], p, 2, 1)
    with pytest.raises(RuntimeError), legacy_engine.begin() as connection:
        connection.exec_driver_sql("DELETE FROM design_quick_snapshot WHERE id=?", ("b" * 32,))
        raise RuntimeError("synthetic rollback")
    assert totals(legacy_engine) == (s + extra["stored_bytes"], p, 2, 1)
    with legacy_engine.begin() as connection:
        connection.exec_driver_sql("DELETE FROM design_quick_snapshot WHERE id=?", ("b" * 32,))
    assert totals(legacy_engine) == (s + extra["stored_bytes"], 0, 2, 0)
    assert projection(legacy_engine, 1) == totals(legacy_engine)


def test_should_decrement_global_counters_during_project_cascade(legacy_engine: Engine) -> None:
    s, p = seed_legacy(legacy_engine)
    initialize_design_quick_history(legacy_engine)
    other = snapshot(legacy_engine, project_id=2, seq=1)
    with legacy_engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO design_quick_status(key,project_id,last_capture_seq) VALUES ('project:2',2,0)"
        )
        connection.execute(insert(DesignQuickSnapshot), other)
        connection.exec_driver_sql("DELETE FROM project WHERE id=1")
    assert totals(legacy_engine) == (other["stored_bytes"], 0, 1, 0)
    assert projection(legacy_engine, 2) == totals(legacy_engine)


def test_should_fail_closed_when_installed_metadata_totals_drift(legacy_engine: Engine) -> None:
    seed_legacy(legacy_engine)
    initialize_design_quick_history(legacy_engine)
    with legacy_engine.begin() as connection:
        connection.exec_driver_sql(f"UPDATE {LEDGER} SET scheduled_stored_bytes=scheduled_stored_bytes+1")
    with pytest.raises(RuntimeError, match="accounting"):
        initialize_design_quick_history(legacy_engine)


@pytest.mark.parametrize("damage", ["guard", "row", "table", "version"])
def test_should_refuse_damaged_installed_state_not_repeat_bootstrap(legacy_engine: Engine, damage: str) -> None:
    seed_legacy(legacy_engine)
    initialize_design_quick_history(legacy_engine)
    with legacy_engine.begin() as connection:
        guards = connection.exec_driver_sql(
            "SELECT name,sql FROM sqlite_master WHERE type='trigger' AND name LIKE ?", (PREFIX + "%",)
        ).all()
        assert guards
        if damage == "guard":
            connection.exec_driver_sql(f'DROP TRIGGER "{guards[0].name}"')
        elif damage == "table":
            connection.exec_driver_sql(f"DROP TABLE {LEDGER}")
        else:
            ledger_guards = [row for row in guards if f"ON {LEDGER}" in row.sql]
            for row in ledger_guards:
                connection.exec_driver_sql(f'DROP TRIGGER "{row.name}"')
            if damage == "row":
                connection.exec_driver_sql(f"DELETE FROM {LEDGER}")
            else:
                connection.exec_driver_sql("PRAGMA ignore_check_constraints=ON")
                connection.exec_driver_sql(f"UPDATE {LEDGER} SET accounting_version=2")
                connection.exec_driver_sql("PRAGMA ignore_check_constraints=OFF")
            for row in ledger_guards:
                connection.exec_driver_sql(row.sql)
    with pytest.raises(RuntimeError, match="accounting"):
        initialize_design_quick_history(legacy_engine)


def test_should_roll_back_migration_columns_and_backfill_on_guard_install_failure(legacy_engine: Engine) -> None:
    seed_legacy(legacy_engine)

    def fail_guard(
        connection: Connection, cursor: sqlite3.Cursor, statement: str, parameters: Any, context: Any, executemany: bool
    ) -> None:
        if statement.startswith("CREATE TRIGGER") and PREFIX in statement:
            assert connection.connection.driver_connection.in_transaction
            raise RuntimeError("synthetic accounting guard failure")

    event.listen(legacy_engine, "before_cursor_execute", fail_guard)
    try:
        with pytest.raises(RuntimeError, match="synthetic accounting guard"):
            initialize_design_quick_history(legacy_engine)
    finally:
        event.remove(legacy_engine, "before_cursor_execute", fail_guard)
    with legacy_engine.connect() as connection:
        columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(design_quick_status)")}
        assert not set(COLUMNS).intersection(columns)
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM design_quick_snapshot").scalar_one() == 2
    initialize_design_quick_history(legacy_engine)
    assert totals(legacy_engine)[2:] == (1, 1)


@pytest.mark.parametrize("operation", ["insert", "delete", "purge"])
def test_should_refuse_all_snapshot_mutations_when_ledger_is_missing(legacy_engine: Engine, operation: str) -> None:
    seed_legacy(legacy_engine)
    initialize_design_quick_history(legacy_engine)
    extra = snapshot(legacy_engine)
    with legacy_engine.begin() as connection:
        connection.exec_driver_sql(f"DROP TABLE {LEDGER}")
    with (
        pytest.raises((IntegrityError, OperationalError)),
        legacy_engine.begin() as connection,
    ):
        if operation == "insert":
            connection.execute(insert(DesignQuickSnapshot), extra)
        elif operation == "delete":
            connection.exec_driver_sql("DELETE FROM design_quick_snapshot WHERE project_id=1")
        else:
            connection.exec_driver_sql("DELETE FROM project WHERE id=1")
    with legacy_engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM design_quick_snapshot").scalar_one() == 2


def test_should_count_recycled_and_unowned_history_without_lifecycle_exemption(legacy_engine: Engine) -> None:
    scheduled, protection = seed_legacy(legacy_engine)
    with legacy_engine.begin() as connection:
        connection.execute(update(Project).where(Project.id == 1).values(deleted_at=datetime(2026, 1, 1)))
    initialize_design_quick_history(legacy_engine)
    assert totals(legacy_engine) == (scheduled, protection, 1, 1)


@pytest.mark.parametrize("column", COLUMNS)
@pytest.mark.parametrize("value", [-1, 0.5, None, 2**53])
def test_should_reject_invalid_stored_accounting_values(legacy_engine: Engine, column: str, value: Any) -> None:
    initialize_design_quick_history(legacy_engine)
    with pytest.raises(IntegrityError), legacy_engine.begin() as connection:
        connection.exec_driver_sql(f"UPDATE {LEDGER} SET {column}=?", (value,))
    assert totals(legacy_engine) == (0, 0, 0, 0)


@pytest.mark.parametrize("operation", ["delete", "replace", "version"])
def test_should_retain_singleton_identity_and_version(legacy_engine: Engine, operation: str) -> None:
    initialize_design_quick_history(legacy_engine)
    with pytest.raises(IntegrityError), legacy_engine.begin() as connection:
        if operation == "delete":
            connection.exec_driver_sql(f"DELETE FROM {LEDGER}")
        elif operation == "replace":
            connection.exec_driver_sql(f"INSERT OR REPLACE INTO {LEDGER}(id) VALUES(1)")
        else:
            connection.exec_driver_sql(f"UPDATE {LEDGER} SET accounting_version=2")
    assert totals(legacy_engine) == (0, 0, 0, 0)


@pytest.mark.parametrize("column", ["scheduled_stored_bytes", "scheduled_snapshot_count"])
def test_should_rollback_snapshot_and_highwater_when_delta_would_overflow(legacy_engine: Engine, column: str) -> None:
    seed_legacy(legacy_engine)
    initialize_design_quick_history(legacy_engine)
    before = totals(legacy_engine)
    extra = snapshot(legacy_engine)
    with pytest.raises(IntegrityError), legacy_engine.begin() as connection:
        connection.exec_driver_sql(f"UPDATE {LEDGER} SET {column}=?", (2**53 - 1,))
        connection.execute(insert(DesignQuickSnapshot), extra)
    assert totals(legacy_engine) == before
    with legacy_engine.connect() as connection:
        assert (
            connection.exec_driver_sql(
                "SELECT last_capture_seq FROM design_quick_status WHERE project_id=1"
            ).scalar_one()
            == 50
        )


@pytest.mark.parametrize("limits", [(None, 1), (0, 1), (-1, 1), (0.5, 1), (2**53, 1)])
def test_should_reject_partial_or_invalid_budget_storage(legacy_engine: Engine, limits: tuple[Any, Any]) -> None:
    initialize_design_quick_history(legacy_engine)
    with pytest.raises(IntegrityError), legacy_engine.begin() as connection:
        connection.exec_driver_sql(f"UPDATE {LEDGER} SET scheduled_limit_bytes=?,protection_limit_bytes=?", limits)


def test_should_refuse_installed_budget_corruption_at_startup(legacy_engine: Engine) -> None:
    initialize_design_quick_history(legacy_engine)
    with legacy_engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA ignore_check_constraints=ON")
        connection.exec_driver_sql(f"UPDATE {LEDGER} SET scheduled_limit_bytes=0,protection_limit_bytes=1")
        connection.exec_driver_sql("PRAGMA ignore_check_constraints=OFF")
    with pytest.raises(RuntimeError, match="accounting"):
        initialize_design_quick_history(legacy_engine)


def test_should_keep_revision_unchanged_and_never_read_payload_in_accounting(legacy_engine: Engine) -> None:
    seed_legacy(legacy_engine)
    with legacy_engine.connect() as connection:
        before = connection.exec_driver_sql("SELECT * FROM project_design_state ORDER BY project_id").all()
    selects = []

    def observe(
        connection: Connection, cursor: sqlite3.Cursor, statement: str, parameters: Any, context: Any, executemany: bool
    ) -> None:
        if statement.lstrip().upper().startswith("SELECT"):
            selects.append(statement)

    event.listen(legacy_engine, "before_cursor_execute", observe)
    try:
        initialize_design_quick_history(legacy_engine)
    finally:
        event.remove(legacy_engine, "before_cursor_execute", observe)
    with legacy_engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT * FROM project_design_state ORDER BY project_id").all() == before
    assert not any("payload" in query.lower() for query in selects)


@pytest.mark.parametrize("damage", ["origin", "negative_bytes"])
def test_should_refuse_invalid_legacy_metadata_without_decoding(legacy_engine: Engine, damage: str) -> None:
    seed_legacy(legacy_engine)
    with legacy_engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA ignore_check_constraints=ON")
        if damage == "origin":
            connection.exec_driver_sql("UPDATE design_quick_snapshot SET origin='unsupported'")
        else:
            connection.exec_driver_sql("UPDATE design_quick_snapshot SET stored_bytes=-1")
        connection.exec_driver_sql("PRAGMA ignore_check_constraints=OFF")
    with pytest.raises(RuntimeError, match="accounting"):
        initialize_design_quick_history(legacy_engine)


@pytest.mark.parametrize("partial", [True, False])
def test_should_refuse_unpublished_partial_or_nonzero_projections(legacy_engine: Engine, partial: bool) -> None:
    with legacy_engine.begin() as connection:
        for column in COLUMNS[:1] if partial else COLUMNS:
            connection.exec_driver_sql(
                f"ALTER TABLE design_quick_status ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0 "
                f"CHECK(typeof({column})='integer' AND {column} BETWEEN 0 AND 9007199254740991)"
            )
        if not partial:
            connection.exec_driver_sql(
                "INSERT INTO design_quick_status(key,project_id,last_capture_seq,scheduled_stored_bytes) VALUES('project:1',1,0,1)"
            )
    with pytest.raises(RuntimeError, match="accounting"):
        initialize_design_quick_history(legacy_engine)


@pytest.mark.parametrize("missing", [True, False])
def test_should_bootstrap_supported_legacy_status_without_lowering_sequence(
    legacy_engine: Engine, missing: bool
) -> None:
    seed_legacy(legacy_engine)
    with legacy_engine.begin() as connection:
        if missing:
            connection.exec_driver_sql("DELETE FROM design_quick_status WHERE project_id=1")
        else:
            connection.exec_driver_sql("UPDATE design_quick_status SET last_capture_seq=1 WHERE project_id=1")
    initialize_design_quick_history(legacy_engine)
    with legacy_engine.connect() as connection:
        assert (
            connection.exec_driver_sql(
                "SELECT last_capture_seq FROM design_quick_status WHERE project_id=1"
            ).scalar_one()
            == 2
        )
    assert projection(legacy_engine, 1) == totals(legacy_engine)


def test_should_refuse_unknown_installed_schema_instead_of_guessing_upgrade(legacy_engine: Engine) -> None:
    initialize_design_quick_history(legacy_engine)
    with legacy_engine.begin() as connection:
        connection.exec_driver_sql(f"ALTER TABLE {LEDGER} ADD COLUMN unknown INTEGER")
    with pytest.raises(RuntimeError, match="accounting"):
        initialize_design_quick_history(legacy_engine)


def test_should_refuse_installed_state_after_all_accounting_guards_are_removed(legacy_engine: Engine) -> None:
    initialize_design_quick_history(legacy_engine)
    with legacy_engine.begin() as connection:
        names = connection.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='trigger' AND name GLOB ?", (PREFIX + "*",)
        ).all()
        for (name,) in names:
            connection.exec_driver_sql(f'DROP TRIGGER "{name}"')
    with pytest.raises(RuntimeError, match="accounting"):
        initialize_design_quick_history(legacy_engine)


@pytest.mark.parametrize("damage", ["round", "project_missing"])
def test_should_refuse_installed_round_or_project_projection_corruption(legacy_engine: Engine, damage: str) -> None:
    seed_legacy(legacy_engine)
    initialize_design_quick_history(legacy_engine)
    guard = PREFIX + "round_update" if damage == "round" else "crf_baseline_v1_quick_status_delete"
    with legacy_engine.begin() as connection:
        definition = connection.exec_driver_sql("SELECT sql FROM sqlite_master WHERE name=?", (guard,)).scalar_one()
        connection.exec_driver_sql(f'DROP TRIGGER "{guard}"')
        if damage == "round":
            connection.exec_driver_sql("UPDATE design_quick_status SET scheduled_snapshot_count=1 WHERE key='round'")
        else:
            connection.exec_driver_sql("DELETE FROM design_quick_status WHERE project_id=1")
        connection.exec_driver_sql(definition)
    with pytest.raises(RuntimeError, match="accounting"):
        initialize_design_quick_history(legacy_engine)


def test_should_fail_closed_on_missing_legacy_status_table(legacy_engine: Engine) -> None:
    with legacy_engine.begin() as connection:
        connection.exec_driver_sql("DROP TABLE design_quick_status")
    with pytest.raises(RuntimeError, match="accounting"):
        initialize_design_quick_history(legacy_engine)


@pytest.mark.parametrize(
    "definition",
    [
        "REAL NOT NULL DEFAULT 0",
        "INTEGER NOT NULL DEFAULT 0",
        "INTEGER DEFAULT 0 CHECK(typeof({c})='integer' AND {c} BETWEEN 0 AND 9007199254740991)",
        "INTEGER NOT NULL DEFAULT 1 CHECK(typeof({c})='integer' AND {c} BETWEEN 0 AND 9007199254740991)",
    ],
)
def test_should_refuse_complete_but_unsupported_projection_definitions_without_rows(
    legacy_engine: Engine, definition: str
) -> None:
    with legacy_engine.begin() as connection:
        for column in COLUMNS:
            connection.exec_driver_sql(
                f"ALTER TABLE design_quick_status ADD COLUMN {column} " + definition.format(c=column)
            )
    with pytest.raises(RuntimeError, match="accounting"):
        initialize_design_quick_history(legacy_engine)
