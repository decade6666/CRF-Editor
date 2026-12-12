"""C6 S3a restore plan: effective graph, S/T/O, final-state shadow check and parking feasibility.

Nothing here mutates the database. It reads only the live schema inventory and per-table
maximum IDs, so preview and S3b apply can derive the same plan (apply under its lock).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from sqlalchemy import String
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from src.models import Base
from src.schemas.form import parse_annotation_positions
from src.services.design_quick_codec import QUICK_CODEC
from src.services.design_revision_service import STATE_TABLE, design_trigger_statements
from src.services.design_snapshot_service import (
    SNAPSHOT_SCHEMA_VERSION,
    FrozenProjectDesign,
    SnapshotError,
    decode_project_design,
    snapshot_column_roles,
)

RESTORE_CONTRACT_VERSION = 1
TABLES = (
    "project",
    "unit",
    "codelist",
    "codelist_option",
    "field_definition",
    "form",
    "form_field",
    "field",
    "visit",
    "visit_form",
)
DESIGN_TABLES = TABLES[1:]
CHILD_PARENTS = MappingProxyType(
    {"codelist_option": "codelist_id", "form_field": "form_id", "field": "form_id", "visit_form": "visit_id"}
)
NON_LEAF_ORDER = ("unit", "codelist", "form", "visit", "field_definition")
LEAF_ORDER = ("codelist_option", "form_field", "field", "visit_form")
PROJECT_RETAINED_COLUMNS = ("id", "order_index")
PROJECT_RESTORE_COLUMNS = (
    "name",
    "version",
    "db_type",
    "trial_name",
    "crf_version",
    "crf_version_date",
    "protocol_number",
    "screening_number_format",
    "sponsor",
    "data_management_unit",
)
APPLY_PHASES = (
    "park",
    "delete_obsolete_leaves",
    "insert_target_non_leaves",
    "finalize_survivors",
    "insert_target_leaves",
    "detach_private_pointers",
    "delete_obsolete_non_leaves",
)
PROPOSAL_RETIREMENT = MappingProxyType(
    {"change_kind": "shared_definition", "approval_state": ("pending", "approved"), "after_fingerprint": None}
)
PARK_PREFIX = "__crf_c6_park_"
INT64_MIN = -(2**63)
INT64_MAX = 2**63 - 1
_ID_CHUNK = 500


def _plan_invalid() -> SnapshotError:
    return SnapshotError("恢复后的设计不满足当前约束或无法安全执行，不能恢复", "RESTORE_PLAN_INVALID", 422)


def _schema_unsupported() -> SnapshotError:
    return SnapshotError("当前数据库结构超出恢复计划可验证的范围，不能恢复", "RESTORE_SCHEMA_UNSUPPORTED", 500)


def _map_invalid() -> SnapshotError:
    return SnapshotError("恢复编号映射不完整或与现有记录冲突，不能恢复", "RESTORE_MAP_INVALID", 500)


@dataclass(frozen=True)
class UniqueScope:
    table: str
    scope_column: str
    columns: tuple[str, ...]


@dataclass(frozen=True)
class SchemaInventory:
    table_ddl: tuple[str, ...]
    index_ddl: tuple[str, ...]
    unique_scopes: tuple[UniqueScope, ...]
    foreign_keys: frozenset[tuple[str, str, str, str]]
    triggers: tuple[str, ...]

    def canonical(self) -> dict[str, Any]:
        return {
            "table_ddl": self.table_ddl,
            "index_ddl": self.index_ddl,
            "unique_scopes": [(scope.table, scope.scope_column, scope.columns) for scope in self.unique_scopes],
            "foreign_keys": sorted(self.foreign_keys),
            "triggers": self.triggers,
        }


@dataclass(frozen=True)
class TablePlan:
    survivors: tuple[int, ...]
    targets: tuple[int, ...]
    obsolete: tuple[int, ...]
    rebound: tuple[int, ...]


@dataclass(frozen=True)
class ParkingNeed:
    table: str
    column: str
    method: str
    survivors: tuple[int, ...]
    obsolete: tuple[int, ...]


@dataclass(frozen=True)
class RestorePlan:
    planned: FrozenProjectDesign
    tables: Mapping[str, TablePlan]
    parking: tuple[ParkingNeed, ...]
    logical_result_hash: str
    contract_digest: str


def _sha(document: Any) -> str:
    encoded = json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def expected_foreign_keys() -> frozenset[tuple[str, str, str, str]]:
    """The model FKs of the snapshot registry; the live tables may carry no other FK."""
    return frozenset(
        (name, key.parent.name, key.column.table.name, key.column.name)
        for name in TABLES
        for key in Base.metadata.tables[name].foreign_keys
    )


def _unique_scope(table: str, columns: Sequence[str | None], design: frozenset[str]) -> UniqueScope:
    """Only project- or parent-scoped uniques over plain design columns fit a one-project shadow.

    The project table has no scope column, so any unique index there is refused too.
    """
    scope_column = CHILD_PARENTS.get(table, "project_id")
    if scope_column not in columns or not design.issuperset(columns):
        raise _schema_unsupported()
    rest = tuple(column for column in columns if column != scope_column)
    if not rest:
        raise _schema_unsupported()
    return UniqueScope(table, scope_column, rest)


def _table_scopes(connection: Connection, table: str, design: frozenset[str]) -> set[UniqueScope]:
    """A pk-origin index means the key is no rowid alias: WITHOUT ROWID, non-INTEGER, DESC or composite."""
    scopes: set[UniqueScope] = set()
    for _seq, name, unique, origin, partial in connection.exec_driver_sql(f"PRAGMA index_list({_quote(table)})"):
        if origin == "pk" or (unique and partial):
            raise _schema_unsupported()
        if unique:
            info = connection.exec_driver_sql(f"PRAGMA index_xinfo({_quote(name)})").all()
            scopes.add(_unique_scope(table, [row[2] for row in info if row[5]], design))
    return scopes


def _table_foreign_keys(connection: Connection, table: str) -> set[tuple[str, str, str, str]]:
    keys: set[tuple[str, str, str, str]] = set()
    for row in connection.exec_driver_sql(f"PRAGMA foreign_key_list({_quote(table)})"):
        if row[1] != 0:
            raise _schema_unsupported()
        keys.add((table, row[3], row[2], row[4] or "id"))
    return keys


def _check_columns(connection: Connection, table: str, roles: Mapping[str, tuple[str, ...]]) -> None:
    """Exactly the registry columns, none generated or hidden, with `id` alone as the primary key.

    Every other key shape carries a pk-origin index, which _table_scopes refuses, so together
    they leave only `id` as the rowid alias.
    """
    rows = connection.exec_driver_sql(f"PRAGMA table_xinfo({_quote(table)})").all()
    expected = {column for group in roles.values() for column in group}
    if any(row[6] for row in rows) or {row[1] for row in rows} != expected:
        raise _schema_unsupported()
    if [row[1] for row in rows if row[5]] != ["id"]:
        raise _schema_unsupported()


def _check_triggers(connection: Connection) -> tuple[str, ...]:
    """Exactly the fixed revision statements on the ten tables, none on the revision state, no TEMP objects.

    SQLite keeps a trigger's table name as written, so the match ignores case.
    """
    names = (*TABLES, STATE_TABLE)
    marks = ",".join("?" for _ in names)
    rows = connection.exec_driver_sql(
        f"SELECT sql FROM sqlite_master WHERE type='trigger' AND lower(tbl_name) IN ({marks})", names
    ).all()
    triggers = tuple(sorted(row[0] for row in rows))
    temporary = connection.exec_driver_sql("SELECT 1 FROM sqlite_temp_master LIMIT 1").first()
    if temporary is not None or triggers != tuple(sorted(design_trigger_statements())):
        raise _schema_unsupported()
    return triggers


def read_schema_inventory(connection: Connection) -> SchemaInventory:
    """Fail closed on anything the shadow check or the parking rules cannot reason about.

    Live columns must equal the registry roles exactly, which also refuses a missing table,
    every unique scope must have a parking rule, and the triggers must be exactly the fixed
    revision statements, whose text the digest then binds.
    """
    triggers = _check_triggers(connection)
    marks = ",".join("?" for _ in TABLES)
    entries = connection.exec_driver_sql(
        f"SELECT type, sql FROM sqlite_master WHERE type IN ('table','index') AND lower(tbl_name) IN ({marks})",
        TABLES,
    ).all()
    roles = snapshot_column_roles()
    scopes: set[UniqueScope] = set()
    keys: set[tuple[str, str, str, str]] = set()
    for table in TABLES:
        _check_columns(connection, table, roles[table])
        scopes |= _table_scopes(connection, table, frozenset(roles[table]["design"]))
        keys |= _table_foreign_keys(connection, table)
    if keys != expected_foreign_keys():
        raise _schema_unsupported()
    for scope in scopes:
        _parking_column(scope)
    return SchemaInventory(
        tuple(sorted(entry[1] for entry in entries if entry[0] == "table")),
        tuple(sorted(entry[1] for entry in entries if entry[0] == "index" and entry[1])),
        tuple(sorted(scopes, key=lambda scope: (scope.table, scope.columns))),
        frozenset(keys),
        triggers,
    )


def _verify_contract() -> None:
    roles = snapshot_column_roles()
    project_columns = set(roles.get("project", {}).get("design", ()))
    if set(roles) != set(TABLES) or project_columns != {*PROJECT_RETAINED_COLUMNS, *PROJECT_RESTORE_COLUMNS}:
        raise _schema_unsupported()


def effective_planned_design(current: FrozenProjectDesign, target: FrozenProjectDesign) -> FrozenProjectDesign:
    """Target design values with the current Project identity, list position and file provenance."""
    present, planned = current.to_dict(), target.to_dict()
    if planned["project"]["id"] != present["project"]["id"]:
        raise _plan_invalid()
    for column in PROJECT_RETAINED_COLUMNS:
        planned["project"][column] = present["project"][column]
    planned["asset_references"] = present["asset_references"]
    encoded = json.dumps(planned, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    try:
        return decode_project_design(encoded)
    except SnapshotError as exc:
        if exc.code != "SNAPSHOT_LIMIT_EXCEEDED":
            raise
    # The retained current provenance can push a near-limit target over the cap: refuse the plan,
    # never report it as a current-capture limit.
    raise _plan_invalid()


def _same_identity(table: str, current: Mapping[str, Any], target: Mapping[str, Any]) -> bool:
    parent = CHILD_PARENTS.get(table)
    if parent is not None and current[parent] != target[parent]:
        return False
    return table != "visit_form" or current["form_id"] == target["form_id"]


def classify(present: Mapping[str, Any], planned: Mapping[str, Any]) -> dict[str, TablePlan]:
    """S: same id (and parent) in the current project; T: every other target row; O: the rest."""
    plans: dict[str, TablePlan] = {}
    for table in DESIGN_TABLES:
        current_rows = {row["id"]: row for row in present["tables"][table]}
        target_rows = {row["id"]: row for row in planned["tables"][table]}
        kept = {
            row_id
            for row_id, row in target_rows.items()
            if row_id in current_rows and _same_identity(table, current_rows[row_id], row)
        }
        targets, obsolete = set(target_rows) - kept, set(current_rows) - kept
        plans[table] = TablePlan(
            tuple(sorted(kept)), tuple(sorted(targets)), tuple(sorted(obsolete)), tuple(sorted(targets & obsolete))
        )
    return plans


def _parking_column(scope: UniqueScope) -> tuple[str, str] | None:
    """Pick the column apply parks for a scope; None where S rows cannot change the tuple."""
    columns = scope.columns
    if "order_index" in columns:
        return "order_index", "below_min"
    if "sequence" in columns:
        return "sequence", "above_max"
    table = Base.metadata.tables[scope.table]
    for column in columns:
        if isinstance(table.c[column].type, String):
            return column, "sentinel"
    if scope.table == "visit_form" and "form_id" in columns:
        return None
    if scope.table == "form_field" and columns == ("field_definition_id",) and table.c.field_definition_id.nullable:
        return "field_definition_id", "null"
    raise _schema_unsupported()


def _can_collide(row: Mapping[str, Any], scope: UniqueScope) -> bool:
    return all(row[column] is not None for column in (scope.scope_column, *scope.columns))


def _scope_rows(
    present: Mapping[str, Any], planned: Mapping[str, Any], plan: TablePlan, scope: UniqueScope
) -> tuple[set[int], set[int]]:
    current_rows = {row["id"]: row for row in present["tables"][scope.table]}
    target_rows = {row["id"]: row for row in planned["tables"][scope.table]}
    survivors = {
        row_id
        for row_id in plan.survivors
        if _can_collide(current_rows[row_id], scope)
        and tuple(current_rows[row_id][column] for column in scope.columns)
        != tuple(target_rows[row_id][column] for column in scope.columns)
    }
    if scope.table in CHILD_PARENTS:
        return survivors, set()
    return survivors, {row_id for row_id in plan.obsolete if _can_collide(current_rows[row_id], scope)}


def plan_parking(
    present: Mapping[str, Any], planned: Mapping[str, Any], plans: Mapping[str, TablePlan], inventory: SchemaInventory
) -> tuple[ParkingNeed, ...]:
    """P1: changed S tuples and O non-leaf scalar uniques; O leaves are deleted before any insert."""
    needs: dict[tuple[str, str], tuple[str, set[int], set[int]]] = {}
    for scope in inventory.unique_scopes:
        choice = _parking_column(scope)
        if choice is None:
            continue
        survivors, obsolete = _scope_rows(present, planned, plans[scope.table], scope)
        if survivors or obsolete:
            column, method = choice
            entry = needs.setdefault((scope.table, column), (method, set(), set()))
            entry[1].update(survivors)
            entry[2].update(obsolete)
    return tuple(
        ParkingNeed(table, column, method, tuple(sorted(survivors)), tuple(sorted(obsolete)))
        for (table, column), (method, survivors, obsolete) in sorted(needs.items())
    )


def _replayed(shadow: sqlite3.Connection, inventory: SchemaInventory) -> bool:
    try:
        for statement in (*inventory.table_ddl, *inventory.index_ddl):
            shadow.execute(statement)
    except sqlite3.Error:
        return False
    return True


@contextmanager
def _shadow(inventory: SchemaInventory) -> Iterator[sqlite3.Connection]:
    """A private in-memory copy of the ten tables' live DDL, without triggers.

    DDL a bare connection cannot replay, such as an app-registered function or collation, is refused.
    """
    with closing(sqlite3.connect(":memory:")) as shadow:
        shadow.execute("PRAGMA foreign_keys=OFF")
        if not _replayed(shadow, inventory):
            raise _schema_unsupported()
        yield shadow


def _insert(shadow: sqlite3.Connection, table: str, rows: Sequence[Mapping[str, Any]]) -> None:
    """OR ABORT overrides a live ON CONFLICT REPLACE/IGNORE clause that would otherwise hide a conflict."""
    if not rows:
        return
    columns = tuple(rows[0])
    names = ",".join(_quote(column) for column in columns)
    marks = ",".join("?" for _ in columns)
    shadow.executemany(
        f"INSERT OR ABORT INTO {_quote(table)} ({names}) VALUES ({marks})",
        [tuple(row[c] for c in columns) for row in rows],
    )


def _load_planned(shadow: sqlite3.Connection, planned: Mapping[str, Any]) -> None:
    """Final-state UNIQUE/CHECK/NOT NULL/FK under SQLite's own rules; refusals carry no values."""
    rows = {"project": [planned["project"]], **planned["tables"]}
    violations: list[Any] = []
    failed = False
    try:
        for table in TABLES:
            _insert(shadow, table, rows[table])
        violations = shadow.execute("PRAGMA foreign_key_check").fetchall()
    except sqlite3.Error:
        failed = True
    if failed or violations:
        raise _plan_invalid()


def _parking_value(need: ParkingNeed, values: Sequence[Any], row_id: int) -> Any:
    count = len(need.survivors) + len(need.obsolete)
    numbers = [value for value in values if isinstance(value, int)]
    if need.method == "sentinel":
        if any(isinstance(value, str) and value.startswith(PARK_PREFIX) for value in values):
            raise _plan_invalid()
        return f"{PARK_PREFIX}{'0' * 32}_{row_id}"
    if need.method == "below_min":
        value = min([*numbers, 0]) - count
        if value < INT64_MIN:
            raise _plan_invalid()
        return value
    if need.method == "above_max":
        value = max([*numbers, 0]) + count
        if value > INT64_MAX:
            raise _plan_invalid()
        return value
    return None


def _accepts(probe: sqlite3.Connection, table: str, row: Mapping[str, Any]) -> bool:
    probe.execute("SAVEPOINT parking_probe")
    accepted = True
    try:
        _insert(probe, table, [row])
    except sqlite3.Error:
        accepted = False
    probe.execute("ROLLBACK TO parking_probe")
    probe.execute("RELEASE parking_probe")
    return accepted


def check_parking(
    present: Mapping[str, Any], planned: Mapping[str, Any], parking: Sequence[ParkingNeed], inventory: SchemaInventory
) -> None:
    """Reserved prefix absent, int64 room, and the parked shape accepted by the column's CHECK/NOT NULL."""
    with _shadow(inventory) as probe:
        for need in parking:
            current_rows = {row["id"]: row for row in present["tables"][need.table]}
            values = [row[need.column] for row in (*present["tables"][need.table], *planned["tables"][need.table])]
            row_id = max(current_rows)
            row = {**current_rows[(need.survivors or need.obsolete)[0]]}
            row[need.column] = _parking_value(need, values, row_id)
            if not _accepts(probe, need.table, row):
                raise _plan_invalid()


def _check_id_space(connection: Connection, planned: Mapping[str, Any], plans: Mapping[str, TablePlan]) -> None:
    """T IDs go above max(live same-table IDs, target keys); refuse when int64 has no room."""
    for table in DESIGN_TABLES:
        count = len(plans[table].targets)
        if not count:
            continue
        live = connection.exec_driver_sql(f"SELECT max(id) FROM {_quote(table)}").scalar() or 0
        keys = max(row["id"] for row in planned["tables"][table])
        if max(live, keys) + count > INT64_MAX:
            raise _plan_invalid()


def _validate_annotations(planned: Mapping[str, Any]) -> None:
    """Shared parsing only validates; stored strings stay byte-exact in the plan."""
    failed = False
    for row in planned["tables"]["form"]:
        try:
            parse_annotation_positions(row["annotation_positions"])
        except (ValueError, TypeError, RecursionError):
            failed = True
            break
    if failed:
        raise _plan_invalid()


def logical_result_hash(payload: Mapping[str, Any]) -> str:
    """Hash the planned graph under logical IDs, each table sorted by id, bound to the contract version."""
    tables = {name: sorted(rows, key=lambda row: row["id"]) for name, rows in payload["tables"].items()}
    return _sha({"restore_contract_version": RESTORE_CONTRACT_VERSION, "design": {**payload, "tables": tables}})


def _is_row_id(value: Any) -> bool:
    return type(value) is int and 0 < value <= INT64_MAX


def _any_live(connection: Connection, table: str, ids: Sequence[int]) -> bool:
    """Chunked so a 50k-row map stays under SQLite's bound-parameter limit."""
    for start in range(0, len(ids), _ID_CHUNK):
        chunk = tuple(ids[start : start + _ID_CHUNK])
        marks = ",".join("?" for _ in chunk)
        statement = f"SELECT 1 FROM {_quote(table)} WHERE id IN ({marks}) LIMIT 1"
        if connection.exec_driver_sql(statement, chunk).first() is not None:
            return True
    return False


def validate_id_map(connection: Connection, result: RestorePlan, id_map: Mapping[str, Mapping[int, int]]) -> None:
    """Independent pre-insert check of an apply map; every reference set comes from the plan or the DB.

    Per design table, the domain is exactly the reviewed target-only keys (plain ints; a stored
    snapshot may carry a non-positive ID) and the values are injective positive int64 IDs absent
    from every live same-table row and every target source key. S3b extends this after its
    inserts: every unmapped final row must be a reviewed survivor, the map range must equal the
    inserted rows, and the inverse-mapped recapture must reproduce the bound logical hash. Only
    all of these together keep a forged map from proving itself.
    """
    if not set(id_map) <= set(DESIGN_TABLES):
        raise _map_invalid()
    planned = result.planned.to_dict()["tables"]
    for table in DESIGN_TABLES:
        mapping = id_map.get(table, {})
        values = list(mapping.values())
        keys_ok = all(type(key) is int for key in mapping)
        domain_ok = keys_ok and set(mapping) == set(result.tables[table].targets)
        range_ok = all(map(_is_row_id, values)) and len(set(values)) == len(values)
        if not (domain_ok and range_ok) or set(values) & {row["id"] for row in planned[table]}:
            raise _map_invalid()
        if _any_live(connection, table, values):
            raise _map_invalid()


def _logical_rows(
    table: str, rows: Sequence[Mapping[str, Any]], inverse: Mapping[str, Mapping[int, int]]
) -> list[dict[str, Any]]:
    own = inverse.get(table, {})
    references = [
        (key.parent.name, inverse.get(key.column.table.name, {})) for key in Base.metadata.tables[table].foreign_keys
    ]
    logical = []
    for row in rows:
        item = {**row, "id": own.get(row["id"], row["id"])}
        for column, mapping in references:
            if item[column] is not None:
                item[column] = mapping.get(item[column], item[column])
        logical.append(item)
    return sorted(logical, key=lambda item: item["id"])


def inverse_mapped_payload(payload: Mapping[str, Any], id_map: Mapping[str, Mapping[int, int]]) -> dict[str, Any]:
    """Rewrite a recaptured graph's fresh IDs and numeric FKs to logical keys, then sort by logical ID.

    Use only a map that passed validate_id_map; unmapped values are reviewed keys and stay as they are.
    """
    inverse = {table: {fresh: key for key, fresh in mapping.items()} for table, mapping in id_map.items()}
    tables = {table: _logical_rows(table, rows, inverse) for table, rows in payload["tables"].items()}
    return {**payload, "tables": tables}


def restore_contract_digest(inventory: SchemaInventory) -> str:
    """Drift in contract, codec, column roles, parking rules or live schema between preview and apply reads as stale.

    Each live unique scope is bound with the column and method its parking rule chooses.
    """
    return _sha(
        {
            "restore_contract_version": RESTORE_CONTRACT_VERSION,
            "snapshot_schema_version": SNAPSHOT_SCHEMA_VERSION,
            "codec": QUICK_CODEC,
            "column_roles": snapshot_column_roles(),
            "project_retained_columns": PROJECT_RETAINED_COLUMNS,
            "project_restore_columns": PROJECT_RESTORE_COLUMNS,
            "child_parents": dict(CHILD_PARENTS),
            "non_leaf_order": NON_LEAF_ORDER,
            "leaf_order": LEAF_ORDER,
            "apply_phases": APPLY_PHASES,
            "park_prefix": PARK_PREFIX,
            "parking_choices": [
                [scope.table, scope.columns, _parking_column(scope)] for scope in inventory.unique_scopes
            ],
            "proposal_retirement": dict(PROPOSAL_RETIREMENT),
            "schema": inventory.canonical(),
        }
    )


def build_restore_plan(session: Session, *, current: FrozenProjectDesign, target: FrozenProjectDesign) -> RestorePlan:
    """Derive and validate the complete plan inside the caller's coherent read transaction.

    The schema and ID-space reads must share the snapshot that captured ``current``.
    """
    _verify_contract()
    connection = session.connection()
    if not connection.connection.driver_connection.in_transaction:
        raise RuntimeError("恢复计划必须与当前设计读取处于同一事务快照")
    inventory = read_schema_inventory(connection)
    planned = effective_planned_design(current, target)
    present_payload, planned_payload = current.to_dict(), planned.to_dict()
    _validate_annotations(planned_payload)
    plans = classify(present_payload, planned_payload)
    parking = plan_parking(present_payload, planned_payload, plans, inventory)
    with _shadow(inventory) as shadow:
        _load_planned(shadow, planned_payload)
    check_parking(present_payload, planned_payload, parking, inventory)
    _check_id_space(connection, planned_payload, plans)
    return RestorePlan(
        planned,
        MappingProxyType(plans),
        parking,
        logical_result_hash(planned_payload),
        restore_contract_digest(inventory),
    )
