"""C6 private schema stays separate from formal pairs and online design invalidation."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import insert, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.models import Base
from src.services.design_revision_service import read_design_revision
from tests.quick_history_helpers import quick_snapshot_values as _snapshot_values
from tests.quick_history_helpers import quick_status_values as _status_values
from tests.quick_history_helpers import seed_quick_projects

pytestmark = pytest.mark.integration
PROJECT_PRIVATE_TABLES = {
    "design_quick_snapshot",
    "design_quick_review",
    "design_restore_request",
    "design_quick_status",
}
PRIVATE_TABLES = PROJECT_PRIVATE_TABLES | {"design_quick_safety_state"}
DESIGN_CHILD_TABLES = {
    "unit",
    "codelist",
    "codelist_option",
    "field_definition",
    "form",
    "form_field",
    "field",
    "visit",
    "visit_form",
}


@pytest.fixture
def quick_engine(engine: Engine) -> Engine:
    seed_quick_projects(engine)
    return engine


def _table(name: str) -> Any:
    return Base.metadata.tables[name]


def test_should_register_five_private_tables_without_widening_formal_storage(quick_engine: Engine) -> None:
    names = set(inspect(quick_engine).get_table_names())

    assert PRIVATE_TABLES <= names
    assert {"design_baseline", "design_baseline_artifact", "design_baseline_capture"} <= names


def test_should_not_add_design_revision_triggers_to_private_history(quick_engine: Engine) -> None:
    with quick_engine.connect() as connection:
        rows = connection.execute(
            text("SELECT name,tbl_name FROM sqlite_master WHERE type='trigger' AND name LIKE 'crf_design_v1_%'")
        ).all()

    assert PRIVATE_TABLES <= set(inspect(quick_engine).get_table_names())
    assert rows
    assert not any(table in PRIVATE_TABLES for _, table in rows)


def test_should_preserve_capture_and_cleanup_outcomes_in_independent_columns(quick_engine: Engine) -> None:
    status = _table("design_quick_status")
    with quick_engine.begin() as connection:
        connection.execute(insert(status).values(**_status_values()))
        connection.execute(status.update().where(status.c.project_id == 1).values(cleanup_status="limits_unmet"))
        result = connection.execute(select(status.c.capture_status, status.c.cleanup_status)).one()

    assert tuple(result) == ("captured", "limits_unmet")


@pytest.mark.parametrize(
    "field,value",
    [("capture_status", "cleanup_complete"), ("cleanup_status", "captured"), ("round_status", "completed")],
)
def test_should_reject_mixed_or_wrong_scope_status_codes(quick_engine: Engine, field: str, value: str) -> None:
    status = _table("design_quick_status")

    with pytest.raises(IntegrityError), quick_engine.begin() as connection:
        connection.execute(insert(status).values(**_status_values(**{field: value})))


def test_should_store_one_global_round_separately_from_project_results(quick_engine: Engine) -> None:
    status = _table("design_quick_status")
    with quick_engine.begin() as connection:
        connection.execute(insert(status).values(**_status_values()))
        connection.execute(
            insert(status).values(
                key="round",
                project_id=None,
                last_capture_seq=0,
                capture_status=None,
                cleanup_status=None,
                round_status="completed",
            )
        )
        rows = connection.execute(select(status.c.key).order_by(status.c.key)).scalars().all()

    assert rows == ["project:1", "round"]


@pytest.mark.parametrize(
    "changes",
    [
        {"id": "BAD"},
        {"origin": "manual"},
        {"kind": "formal_pair"},
        {"storage_source": "full_set"},
        {"codec": "unversioned"},
        {"snapshot_schema": 2},
        {"restorable_version": 2},
        {"capture_seq": 0},
        {"capture_seq": 1.5},
        {"stored_bytes": 1},
        {"expanded_bytes": 32 * 1024 * 1024 + 1},
        {"stored_hash": "invalid"},
        {"restorable_hash": "A" * 64},
        {"project_id": 999},
    ],
)
def test_should_refuse_invalid_private_snapshot_metadata(quick_engine: Engine, changes: dict[str, Any]) -> None:
    snapshot = _table("design_quick_snapshot")
    values = _snapshot_values(quick_engine, **changes)

    with pytest.raises(IntegrityError), quick_engine.begin() as connection:
        connection.execute(insert(snapshot).values(**values))


def test_should_not_change_online_revision_when_storing_quick_payload(quick_engine: Engine) -> None:
    snapshot = _table("design_quick_snapshot")
    values = _snapshot_values(quick_engine)
    with Session(quick_engine) as session:
        before = read_design_revision(session, 1)
    with quick_engine.begin() as connection:
        connection.execute(insert(snapshot).values(**values))
    with Session(quick_engine) as session:
        after = read_design_revision(session, 1)

    assert after == before


def test_should_keep_all_private_projects_as_cascades_without_administrator_user_fks(quick_engine: Engine) -> None:
    schema = inspect(quick_engine)
    assert PRIVATE_TABLES <= set(schema.get_table_names())
    assert schema.get_foreign_keys("design_quick_safety_state") == []
    for name in sorted(PROJECT_PRIVATE_TABLES):
        foreign_keys = schema.get_foreign_keys(name)
        assert any(
            key["referred_table"] == "project" and key["options"].get("ondelete") == "CASCADE" for key in foreign_keys
        )
        assert all(key["referred_table"] != "user" for key in foreign_keys)


def test_should_defer_quick_payload_when_loading_orm_metadata(quick_engine: Engine) -> None:
    from src.models.design_quick import DesignQuickSnapshot

    values = _snapshot_values(quick_engine)
    with quick_engine.begin() as connection:
        connection.execute(insert(DesignQuickSnapshot).values(**values))
    with Session(quick_engine) as session:
        row = session.scalars(select(DesignQuickSnapshot)).one()

        assert "payload" in inspect(row).unloaded
        assert row.content_hash == values["content_hash"]
        assert row.payload == values["payload"]


def test_should_not_map_private_history_into_project_orm_cascades() -> None:
    from src.models.project import Project

    relationships = inspect(Project).relationships

    assert not any(relationship.mapper.local_table.name in PRIVATE_TABLES for relationship in relationships)


def test_should_fail_on_any_unhandled_private_inbound_design_foreign_key(quick_engine: Engine) -> None:
    schema = inspect(quick_engine)
    inbound = set()
    for name in schema.get_table_names():
        if name == "project" or name in DESIGN_CHILD_TABLES:
            continue
        for key in schema.get_foreign_keys(name):
            if key["referred_table"] in DESIGN_CHILD_TABLES:
                inbound.add(
                    (name, tuple(key["constrained_columns"]), key["referred_table"], tuple(key["referred_columns"]))
                )

    assert PRIVATE_TABLES <= set(schema.get_table_names())
    assert inbound == {("agent_operation", ("definition_id",), "field_definition", ("id",))}
