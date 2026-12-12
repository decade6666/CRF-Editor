"""Online-only quick-history guards; no scheduling, rendering or restoration."""

from __future__ import annotations

from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.schema import CreateTable

from src.models.design_quick import (
    QUICK_ACCOUNTING_COLUMNS,
    QUICK_ACCOUNTING_MAX,
    DesignQuickReview,
    DesignQuickSafetyState,
)
from src.services.design_baseline_state_service import HISTORY_TRIGGER_PREFIX


def _changed(columns: tuple[str, ...]) -> str:
    return " OR ".join(f"OLD.{name} IS NOT NEW.{name}" for name in columns)


def _snapshot_guards() -> dict[str, str]:
    return {
        "snapshot_immutable": (
            "BEFORE UPDATE ON design_quick_snapshot BEGIN SELECT RAISE(ABORT,'immutable quick snapshot'); END"
        ),
        "snapshot_sequence": (
            "BEFORE INSERT ON design_quick_snapshot WHEN "
            "EXISTS(SELECT 1 FROM design_quick_snapshot WHERE id=NEW.id) OR NOT EXISTS("
            "SELECT 1 FROM design_quick_status WHERE project_id=NEW.project_id AND NEW.capture_seq=last_capture_seq+1) "
            "BEGIN SELECT RAISE(ABORT,'invalid quick sequence or existing identity'); END"
        ),
        "snapshot_advance": (
            "AFTER INSERT ON design_quick_snapshot BEGIN "
            "UPDATE design_quick_status SET last_capture_seq=NEW.capture_seq WHERE project_id=NEW.project_id; END"
        ),
        "snapshot_pin": (
            "BEFORE DELETE ON design_quick_snapshot WHEN EXISTS(SELECT 1 FROM project WHERE id=OLD.project_id) "
            "AND EXISTS(SELECT 1 FROM design_quick_review WHERE project_id=OLD.project_id AND target_id=OLD.id "
            "AND consumed_at IS NULL AND expires_at>CURRENT_TIMESTAMP) "
            "BEGIN SELECT RAISE(ABORT,'pinned quick snapshot'); END"
        ),
    }


def _status_guards() -> dict[str, str]:
    return {
        "status_insert": (
            "BEFORE INSERT ON design_quick_status WHEN "
            "EXISTS(SELECT 1 FROM design_quick_status WHERE key=NEW.key OR project_id=NEW.project_id) "
            "OR NEW.last_capture_seq<COALESCE((SELECT MAX(capture_seq) FROM design_quick_snapshot "
            "WHERE project_id=NEW.project_id),0) "
            "BEGIN SELECT RAISE(ABORT,'existing or stale quick sequence state'); END"
        ),
        "status_binding": (
            "BEFORE UPDATE ON design_quick_status WHEN "
            + _changed(("key", "project_id"))
            + " OR NEW.last_capture_seq<OLD.last_capture_seq "
            "BEGIN SELECT RAISE(ABORT,'immutable quick sequence binding'); END"
        ),
        "status_delete": (
            "BEFORE DELETE ON design_quick_status WHEN EXISTS(SELECT 1 FROM project WHERE id=OLD.project_id) "
            "BEGIN SELECT RAISE(ABORT,'retain quick sequence highwater'); END"
        ),
    }


def _review_guards() -> dict[str, str]:
    binding = tuple(name for name in DesignQuickReview.__table__.columns.keys() if name != "consumed_at")
    return {
        "review_binding": (
            "BEFORE UPDATE ON design_quick_review WHEN "
            + _changed(binding)
            + " OR (OLD.consumed_at IS NOT NULL AND OLD.consumed_at IS NOT NEW.consumed_at) "
            "BEGIN SELECT RAISE(ABORT,'immutable quick review binding'); END"
        ),
        "review_insert": (
            "BEFORE INSERT ON design_quick_review WHEN EXISTS(SELECT 1 FROM design_quick_review "
            "WHERE id=NEW.id OR token_hash=NEW.token_hash) "
            "BEGIN SELECT RAISE(ABORT,'existing quick review identity'); END"
        ),
    }


def _receipt_guards() -> dict[str, str]:
    return {
        "receipt_immutable": (
            "BEFORE UPDATE ON design_restore_request BEGIN SELECT RAISE(ABORT,'immutable restore receipt'); END"
        ),
        "receipt_insert": (
            "BEFORE INSERT ON design_restore_request WHEN EXISTS(SELECT 1 FROM design_restore_request "
            "WHERE id=NEW.id OR (project_id=NEW.project_id AND actor_user_id=NEW.actor_user_id "
            "AND request_id=NEW.request_id)) "
            "BEGIN SELECT RAISE(ABORT,'existing restore request identity'); END"
        ),
        "receipt_delete": (
            "BEFORE DELETE ON design_restore_request WHEN EXISTS(SELECT 1 FROM project WHERE id=OLD.project_id) "
            "BEGIN SELECT RAISE(ABORT,'retain committed restore identity'); END"
        ),
    }


_SAFETY_TABLE = "design_quick_safety_state"
_SAFETY_PREFIX = f"{HISTORY_TRIGGER_PREFIX}quick_safety_"
_ZERO = (0, 0, 0, 0)


def _accounting_error() -> RuntimeError:
    return RuntimeError("quick history accounting is invalid; startup refused")


def _checked(values: tuple[int, ...]) -> tuple[int, ...]:
    if any(type(value) is not int or not 0 <= value <= QUICK_ACCOUNTING_MAX for value in values):
        raise _accounting_error()
    return values


def _snapshot_accounting_guards() -> dict[str, str]:
    guards = {}
    for operation, ref, sign in (("INSERT", "NEW", "+"), ("DELETE", "OLD", "-")):
        require = (
            f"SELECT RAISE(ABORT,'invalid quick accounting') WHERE NOT EXISTS("
            f"SELECT 1 FROM {_SAFETY_TABLE} WHERE id=1 AND accounting_version=1); "
            f"SELECT RAISE(ABORT,'missing quick project accounting') WHERE "
            f"EXISTS(SELECT 1 FROM project WHERE id={ref}.project_id) AND NOT EXISTS("
            f"SELECT 1 FROM design_quick_status WHERE project_id={ref}.project_id); "
        )
        assignments = ",".join(
            f"{column}={column}{sign}CASE WHEN {ref}.origin='{origin}' THEN {amount} ELSE 0 END"
            for column, origin, amount in (
                ("scheduled_stored_bytes", "scheduled", f"{ref}.stored_bytes"),
                ("protection_stored_bytes", "restore_protection", f"{ref}.stored_bytes"),
                ("scheduled_snapshot_count", "scheduled", "1"),
                ("protection_snapshot_count", "restore_protection", "1"),
            )
        )
        guards[f"snapshot_{operation.lower()}_check"] = (
            f"BEFORE {operation} ON design_quick_snapshot BEGIN {require}END"
        )
        guards[f"snapshot_{operation.lower()}_delta"] = (
            f"AFTER {operation} ON design_quick_snapshot BEGIN "
            f"UPDATE {_SAFETY_TABLE} SET {assignments} WHERE id=1; "
            f"UPDATE design_quick_status SET {assignments} WHERE project_id={ref}.project_id; END"
        )
    return guards


def _safety_guards() -> dict[str, str]:
    nonzero = " OR ".join(f"NEW.{name}!=0" for name in QUICK_ACCOUNTING_COLUMNS)
    guards = {
        "ledger_binding": f"BEFORE UPDATE ON {_SAFETY_TABLE} WHEN OLD.id IS NOT NEW.id OR "
        "OLD.accounting_version IS NOT NEW.accounting_version "
        "BEGIN SELECT RAISE(ABORT,'immutable quick accounting version'); END",
        "ledger_delete": f"BEFORE DELETE ON {_SAFETY_TABLE} BEGIN SELECT RAISE(ABORT,'retain quick accounting'); END",
        "ledger_insert": f"BEFORE INSERT ON {_SAFETY_TABLE} WHEN EXISTS(SELECT 1 FROM {_SAFETY_TABLE}) "
        "BEGIN SELECT RAISE(ABORT,'existing quick accounting'); END",
    }
    for operation in ("INSERT", "UPDATE"):
        guards[f"round_{operation.lower()}"] = (
            f"BEFORE {operation} ON design_quick_status WHEN NEW.project_id IS NULL AND ({nonzero}) "
            "BEGIN SELECT RAISE(ABORT,'invalid quick round accounting'); END"
        )
    return {
        f"{_SAFETY_PREFIX}{name}": f'CREATE TRIGGER "{_SAFETY_PREFIX}{name}" {definition}'
        for name, definition in {**_snapshot_accounting_guards(), **guards}.items()
    }


def _metadata_accounting(connection: Connection) -> tuple[dict[int, tuple[int, ...]], dict[int, int]]:
    totals: dict[int, list[int]] = {}
    highwater: dict[int, int] = {}
    rows = connection.exec_driver_sql(
        "SELECT project_id,origin,SUM(stored_bytes),COUNT(*),MAX(capture_seq) "
        "FROM design_quick_snapshot GROUP BY project_id,origin"
    )
    for project_id, origin, stored, count, sequence in rows:
        if origin not in ("scheduled", "restore_protection"):
            raise _accounting_error()
        offset = 0 if origin == "scheduled" else 1
        values = totals.setdefault(project_id, [0, 0, 0, 0])
        values[offset], values[offset + 2] = stored, count
        highwater[project_id] = max(highwater.get(project_id, 0), sequence)
    return {project_id: _checked(tuple(values)) for project_id, values in totals.items()}, highwater


def _status_columns(connection: Connection) -> set[str]:
    return {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(design_quick_status)")}


def _validate_projection_schema(connection: Connection) -> None:
    columns = {row[1]: row for row in connection.exec_driver_sql("PRAGMA table_info(design_quick_status)")}
    ddl = connection.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='design_quick_status'"
    ).scalar_one_or_none()
    compact = "".join((ddl or "").lower().split())
    for name in QUICK_ACCOUNTING_COLUMNS:
        column = columns.get(name)
        check = f"check(typeof({name})='integer'and{name}between0and{QUICK_ACCOUNTING_MAX})"
        if (
            column is None
            or column[2].upper() != "INTEGER"
            or column[3] != 1
            or str(column[4]).strip("()'\" ") != "0"
            or check not in compact
        ):
            raise _accounting_error()


def _validate_safety_schema(connection: Connection) -> None:
    actual = connection.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (_SAFETY_TABLE,)
    ).scalar_one_or_none()
    expected = str(CreateTable(DesignQuickSafetyState.__table__).compile(connection))
    if actual is None or " ".join(actual.split()) != " ".join(expected.split()):
        raise _accounting_error()


def _audit_accounting(connection: Connection) -> None:
    _validate_safety_schema(connection)
    _validate_projection_schema(connection)
    rows = connection.exec_driver_sql(
        f"SELECT id,accounting_version,{','.join(QUICK_ACCOUNTING_COLUMNS)},"
        f"scheduled_limit_bytes,protection_limit_bytes FROM {_SAFETY_TABLE}"
    ).all()
    if len(rows) != 1 or rows[0][:2] != (1, 1):
        raise _accounting_error()
    limits = tuple(rows[0][6:])
    if limits != (None, None) and any(
        type(value) is not int or not 1 <= value <= QUICK_ACCOUNTING_MAX for value in limits
    ):
        raise _accounting_error()
    totals, highwater = _metadata_accounting(connection)
    expected = _checked(tuple(sum(values[i] for values in totals.values()) for i in range(4)))
    if _checked(tuple(rows[0][2:6])) != expected:
        raise _accounting_error()
    seen = set()
    for key, project_id, sequence, *values in connection.exec_driver_sql(
        f"SELECT key,project_id,last_capture_seq,{','.join(QUICK_ACCOUNTING_COLUMNS)} FROM design_quick_status"
    ):
        if project_id is None:
            valid = key == "round" and sequence == 0 and tuple(values) == _ZERO
        else:
            valid = key == f"project:{project_id}" and sequence >= highwater.get(project_id, 0)
            valid = valid and _checked(tuple(values)) == totals.get(project_id, _ZERO)
            seen.add(project_id)
        if not valid:
            raise _accounting_error()
    if set(totals) - seen:
        raise _accounting_error()


def _backfill_accounting(connection: Connection) -> None:
    totals, highwater = _metadata_accounting(connection)
    columns = _status_columns(connection)
    present = set(QUICK_ACCOUNTING_COLUMNS).intersection(columns)
    if present and present != set(QUICK_ACCOUNTING_COLUMNS):
        raise _accounting_error()
    if present:
        _validate_projection_schema(connection)
        nonzero = " OR ".join(f"{name}!=0" for name in QUICK_ACCOUNTING_COLUMNS)
        if connection.exec_driver_sql(f"SELECT 1 FROM design_quick_status WHERE {nonzero} LIMIT 1").first():
            raise _accounting_error()
    for name in QUICK_ACCOUNTING_COLUMNS:
        if name not in columns:
            connection.exec_driver_sql(
                f"ALTER TABLE design_quick_status ADD COLUMN {name} INTEGER NOT NULL DEFAULT 0 "
                f"CHECK(typeof({name})='integer' AND {name} BETWEEN 0 AND {QUICK_ACCOUNTING_MAX})"
            )
    for project_id, sequence in highwater.items():
        row = connection.exec_driver_sql(
            "SELECT last_capture_seq FROM design_quick_status WHERE project_id=?", (project_id,)
        ).first()
        if row is None:
            connection.exec_driver_sql(
                "INSERT INTO design_quick_status(key,project_id,last_capture_seq) VALUES(?,?,?)",
                (f"project:{project_id}", project_id, sequence),
            )
        elif row[0] < sequence:
            connection.exec_driver_sql(
                "UPDATE design_quick_status SET last_capture_seq=? WHERE project_id=?", (sequence, project_id)
            )
    assignments = ",".join(f"{name}=?" for name in QUICK_ACCOUNTING_COLUMNS)
    for project_id, values in totals.items():
        connection.exec_driver_sql(
            f"UPDATE design_quick_status SET {assignments} WHERE project_id=?", (*values, project_id)
        )
    total = _checked(tuple(sum(values[i] for values in totals.values()) for i in range(4)))
    connection.exec_driver_sql(
        f"INSERT INTO {_SAFETY_TABLE}(id,accounting_version,{','.join(QUICK_ACCOUNTING_COLUMNS)}) VALUES(1,1,?,?,?,?)",
        total,
    )


def _initialize_accounting(connection: Connection) -> None:
    expected = _safety_guards()
    installed = dict(
        connection.exec_driver_sql(
            "SELECT name,sql FROM sqlite_master WHERE type='trigger' AND name GLOB ?", (_SAFETY_PREFIX + "*",)
        ).all()
    )
    exists = connection.exec_driver_sql(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (_SAFETY_TABLE,)
    ).scalar_one_or_none()
    if installed:
        if installed != expected or not set(QUICK_ACCOUNTING_COLUMNS) <= _status_columns(connection):
            raise _accounting_error()
        _audit_accounting(connection)
        return
    if exists:
        _validate_safety_schema(connection)
        if connection.exec_driver_sql(f"SELECT 1 FROM {_SAFETY_TABLE} LIMIT 1").first():
            raise _accounting_error()
    else:
        DesignQuickSafetyState.__table__.create(connection)
    _backfill_accounting(connection)
    for definition in expected.values():
        connection.exec_driver_sql(definition)
    _audit_accounting(connection)


def initialize_design_quick_history(engine: Engine) -> None:
    """Install/audit online-only accounting and guards in one physical writer."""
    guards = {**_snapshot_guards(), **_status_guards(), **_review_guards(), **_receipt_guards()}
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            _initialize_accounting(connection)
            for name, definition in guards.items():
                connection.exec_driver_sql(
                    f'CREATE TRIGGER IF NOT EXISTS "{HISTORY_TRIGGER_PREFIX}quick_{name}" {definition}'
                )
            connection.commit()
    except SQLAlchemyError as exc:
        raise _accounting_error() from exc
