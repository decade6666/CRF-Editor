"""C6 S3b-2a: plain child-column indexes for restore apply (human decision 2026-12-03).

D8 measured restore deletes paying unindexed FK child scans (`research/s3b-plan.md`, "D8 Results").
The five indexes must be plain single-column indexes (a single-column unique, or any partial unique,
on a design table would make every restore plan refuse), survive a rerun of the migrations, and enter
the restore inventory only for the design tables; `agent_operation` stays outside it.
"""

from __future__ import annotations

import pytest
from sqlalchemy.engine import Connection, Engine

from src import database
from src.services import design_restore_plan as plan

RESTORE_CHILD_INDEXES = {
    "ix_agent_operation_definition_id": ("agent_operation", "definition_id"),
    "ix_visit_form_form_id": ("visit_form", "form_id"),
    "ix_field_form_id": ("field", "form_id"),
    "ix_field_codelist_id": ("field", "codelist_id"),
    "ix_field_unit_id": ("field", "unit_id"),
}
DESIGN_TABLE_INDEXES = {name for name, (table, _) in RESTORE_CHILD_INDEXES.items() if table in plan.TABLES}


@pytest.fixture
def migrated_engine(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Engine:
    monkeypatch.setattr(database, "get_engine", lambda: engine)
    database.init_db()
    return engine


def _tables(connection: Connection) -> list[str]:
    statement = "SELECT name FROM sqlite_master WHERE type='table' AND substr(lower(name), 1, 7) <> 'sqlite_'"
    return [row[0] for row in connection.exec_driver_sql(statement)]


def _index_entry(connection: Connection, table: str, name: str) -> tuple[int, int] | None:
    """(unique, partial) from PRAGMA index_list, or None when the index is absent."""
    for _seq, index_name, unique, _origin, partial in connection.exec_driver_sql(f'PRAGMA index_list("{table}")'):
        if index_name == name:
            return unique, partial
    return None


def _indexed_columns(connection: Connection, name: str) -> list[str]:
    return [row[2] for row in connection.exec_driver_sql(f'PRAGMA index_info("{name}")')]


def _leading_columns(connection: Connection, table: str) -> list[str]:
    """The seqno-0 column of every index on ``table``, constraint autoindexes included: one entry per index."""
    leading: list[str] = []
    for entry in connection.exec_driver_sql(f'PRAGMA index_list("{table}")').all():
        info = connection.exec_driver_sql(f'PRAGMA index_info("{entry[1]}")').all()
        leading.extend(row[2] for row in info if row[0] == 0)
    return leading


def _restore_child_shapes(connection: Connection) -> dict[str, tuple[tuple[int, int] | None, list[str]]]:
    return {
        name: (_index_entry(connection, table, name), _indexed_columns(connection, name))
        for name, (table, _column) in RESTORE_CHILD_INDEXES.items()
    }


def _restore_contract_digest(engine: Engine) -> str:
    with engine.connect() as connection:
        return plan.restore_contract_digest(plan.read_schema_inventory(connection))


def test_should_create_each_restore_child_index_as_plain_single_column_index(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as connection:
        shapes = _restore_child_shapes(connection)

    assert shapes == {name: ((0, 0), [column]) for name, (_table, column) in RESTORE_CHILD_INDEXES.items()}


def test_should_keep_restore_child_indexes_unchanged_when_migrations_rerun(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as connection:
        before = _restore_child_shapes(connection)

    database.init_db()

    with migrated_engine.connect() as connection:
        after = _restore_child_shapes(connection)
        leading = {
            (table, column): _leading_columns(connection, table).count(column)
            for table, column in RESTORE_CHILD_INDEXES.values()
        }
    assert after == before
    assert all(entry is not None for entry, _columns in after.values())
    assert leading == dict.fromkeys(RESTORE_CHILD_INDEXES.values(), 1)


def test_should_drift_the_restore_contract_digest_so_reviews_pinned_before_the_migration_read_stale(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The schema just before this migration, then after it; S3b-2b answers the old pin with 409 STALE."""
    migrate = database._migrate_add_restore_child_fk_indexes
    monkeypatch.setattr(database, "get_engine", lambda: engine)
    monkeypatch.setattr(database, "_migrate_add_restore_child_fk_indexes", lambda _engine: None)
    database.init_db()
    pinned = _restore_contract_digest(engine)

    migrate(engine)

    assert _restore_contract_digest(engine) != pinned


def test_should_bind_only_design_table_child_indexes_into_restore_inventory(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as connection:
        inventory = plan.read_schema_inventory(connection)
        ddl = {
            row[0]: row[1]
            for row in connection.exec_driver_sql(
                "SELECT name, sql FROM sqlite_master WHERE type='index' AND name LIKE 'ix_%'"
            )
        }

    bound = {name for name in RESTORE_CHILD_INDEXES if ddl.get(name) in inventory.index_ddl}
    assert bound == DESIGN_TABLE_INDEXES
    assert "ix_agent_operation_definition_id" in ddl


def test_should_lead_an_index_with_every_fk_column_into_the_design_tables(migrated_engine: Engine) -> None:
    """D8's invariant: deleting a design row finds each child row by index.

    A future FK into the nine dependent tables, or a table rebuild placed after the migration, fails here.
    """
    with migrated_engine.connect() as connection:
        unindexed = [
            (table, row[3], row[2])
            for table in _tables(connection)
            for row in connection.exec_driver_sql(f'PRAGMA foreign_key_list("{table}")').all()
            if row[2].lower() in plan.DESIGN_TABLES and row[3] not in _leading_columns(connection, table)
        ]

    assert unindexed == []


def test_should_keep_only_the_handled_private_inbound_design_fk_after_migrations(migrated_engine: Engine) -> None:
    """D9 on the migrated schema: P6 handles exactly this private FK into the nine dependent tables."""
    with migrated_engine.connect() as connection:
        inbound = {
            (table, row[3], row[2].lower(), row[4] or "id")
            for table in _tables(connection)
            if table.lower() not in plan.TABLES
            for row in connection.exec_driver_sql(f'PRAGMA foreign_key_list("{table}")')
            if row[2].lower() in plan.DESIGN_TABLES
        }

    assert inbound == {("agent_operation", "definition_id", "field_definition", "id")}
