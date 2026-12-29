"""C6 S3b-2b restore apply: the reviewed plan reused under a hash proof inside one exclusive writer.

Contract "C6 S3b-2b Restore Apply": under the exclusive project history lease and the C6 heavy
slot, one coherent read ``BEGIN`` authorizes, returns a committed request's receipt or rechecks
the review, rebuilds the plan and prepares every write. One ``BEGIN IMMEDIATE`` then
reauthorizes, replays or rechecks the binding, requires the in-lock capture to equal the reviewed
current hash, stores the protection, suspends the fixed revision triggers for P1-P7, retires the
reviewed proposals, proves the final graph, reinstalls the triggers, rotates the identity,
consumes the review and commits one receipt. Every failure before COMMIT rolls back completely;
nothing here deletes a file or a quick-history row.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, Response
from sqlalchemy import func, insert, select, update
from sqlalchemy.engine import Connection, Row
from sqlalchemy.orm import Session

from src.models import Base
from src.models.agent_access import AgentAuditEvent, AgentOperation
from src.models.design_quick import DesignQuickReview, DesignQuickSnapshot, DesignRestoreRequest
from src.services import design_baseline_state_service as baseline_state
from src.services.design_baseline_access_service import AdminArchiveScope, begin_snapshot
from src.services.design_quick_capture_service import database_free_bytes
from src.services.design_quick_codec import EncodedQuickDesign, encode_quick_design
from src.services.design_quick_reader import decode_stored_quick_design
from src.services.design_quick_safety_service import (
    PROTECTION_LIMIT,
    STORAGE_FLOOR,
    protection_refusal,
    require_configured,
)
from src.services.design_quick_storage_service import QuickSnapshotIdentity, insert_quick_snapshot
from src.services.design_restore_plan import (
    DESIGN_TABLES,
    LEAF_ORDER,
    NON_LEAF_ORDER,
    PARK_PREFIX,
    PROJECT_RESTORE_COLUMNS,
    RESTORE_CONTRACT_VERSION,
    ParkingNeed,
    RestorePlan,
    _check_id_space,
    _parking_value,
    _quote,
    _schema_unsupported,
    build_restore_plan,
    inverse_mapped_payload,
    logical_result_hash,
    read_schema_inventory,
    restore_contract_digest,
    validate_id_map,
)
from src.services.design_restore_preview_service import (
    begin_writer,
    proposal_set_digest,
    resolve_quick_target,
    retirable_proposal_ids,
    retirement_clauses,
)
from src.services.design_restore_receipt_service import receipt_view, request_statement
from src.services.design_revision_service import (
    read_design_revision,
    reinstall_design_triggers,
    rotate_project_design_identity,
    suspend_design_triggers,
)
from src.services.design_snapshot_service import (
    FrozenProjectDesign,
    SnapshotError,
    capture_project_design,
    check_design_links,
    read_project_design_payload,
)

logger = logging.getLogger(__name__)

RECEIPT_VERSION = 1
AUDIT_TOOL = "shared_change.restore_retire"
PROTECTION_LABEL = "恢复前保护"
OBSOLETE_NON_LEAF_ORDER = ("field_definition", "form", "visit", "codelist", "unit")
_CHUNK = 500
# (column, parent table) per design table; a project_id parent is never mapped.
_REFERENCES = MappingProxyType(
    {
        table: tuple((key.parent.name, key.column.table.name) for key in Base.metadata.tables[table].foreign_keys)
        for table in DESIGN_TABLES
    }
)


def _review_not_found() -> SnapshotError:
    return SnapshotError("恢复审阅不存在或不属于当前管理员，请重新预览", "RESTORE_REVIEW_NOT_FOUND", 404)


def _review_unusable() -> SnapshotError:
    return SnapshotError("恢复审阅已使用或已过期，请重新预览后再确认", "RESTORE_REVIEW_UNUSABLE", 409)


def _request_conflict() -> SnapshotError:
    return SnapshotError("该恢复请求编号已用于另一次恢复，未执行本次恢复", "RESTORE_REQUEST_CONFLICT", 409)


def _writer_busy() -> SnapshotError:
    return SnapshotError("项目正在写入，请稍后重新确认恢复", "BASELINE_BUSY", 409)


def _stale() -> SnapshotError:
    return SnapshotError("确认前项目设计、负责人、目标快照或 Agent 提案已变化，请重新预览", "RESTORE_REVIEW_STALE", 409)


def _proposal_limit() -> SnapshotError:
    return SnapshotError(
        "待失效的 Agent 共享定义变更提案超过 5000 条，不能执行恢复", "RESTORE_PROPOSAL_LIMIT_EXCEEDED", 413
    )


def _storage_full() -> SnapshotError:
    return SnapshotError("数据库所在磁盘空间不足，未执行恢复，也未删除任何历史记录", "RESTORE_STORAGE_FULL", 507)


def _protection_limit() -> SnapshotError:
    return SnapshotError("恢复保护快照将超过保护预算，未执行恢复，也未做任何修改", "QUICK_SAFETY_PROTECTION_LIMIT", 409)


def _unavailable() -> SnapshotError:
    return SnapshotError(
        "快速历史用量核算不可用，不能执行本次恢复，也未做任何修改", "QUICK_SAFETY_ACCOUNTING_UNAVAILABLE", 409
    )


def _apply_invalid() -> SnapshotError:
    return SnapshotError("当前数据无法安全执行这次恢复，未做任何修改", "RESTORE_APPLY_INVALID", 500)


def _apply_failed() -> SnapshotError:
    return SnapshotError(
        "恢复未完成，未做任何修改；请刷新恢复记录确认后再决定是否重新预览", "RESTORE_APPLY_FAILED", 500
    )


def _outcome_unknown() -> SnapshotError:
    return SnapshotError("恢复结果未确认；请刷新恢复记录查看是否已完成，不要自动重试", "RESTORE_OUTCOME_UNKNOWN", 500)


@dataclass(frozen=True)
class _Request:
    review_id: str
    token_hash: str
    request_id: str
    input_hash: str


@dataclass(frozen=True)
class _Bound:
    target_origin: str
    proposal_ids: tuple[int, ...]


@dataclass(frozen=True)
class _Parked:
    table: str
    column: str
    values: Mapping[int, Any]


@dataclass(frozen=True)
class _Writes:
    """Every write the writer applies, derived in the read phase; T rows and S targets keep logical IDs."""

    plan: RestorePlan
    planned: Mapping[str, Any]
    encoded: EncodedQuickDesign
    project: Mapping[str, Any]
    parked: tuple[_Parked, ...]
    survivors: Mapping[str, tuple[tuple[int, Mapping[str, Any]], ...]]
    targets: Mapping[str, tuple[Mapping[str, Any], ...]]


@dataclass(frozen=True)
class _Outcome:
    protection: QuickSnapshotIdentity
    detached: int
    retired: int


def _ids_json(ids: Sequence[int]) -> str:
    return json.dumps(list(ids))


def _input_hash(project_id: int, snapshot_id: str, review_id: str, token_hash: str) -> str:
    """The request's whole input; the token enters only as its digest."""
    document = {
        "project_id": project_id,
        "review_id": review_id,
        "snapshot_id": snapshot_id,
        "token_sha256": token_hash,
    }
    encoded = json.dumps(document, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _replay(session: Session, scope: AdminArchiveScope, request: _Request) -> dict[str, Any] | None:
    """A committed (project, actor, request) returns its immutable receipt; another input is a conflict."""
    statement = request_statement(scope.project_id, scope.user_id, request.request_id)
    row = session.execute(statement).mappings().one_or_none()
    if row is None:
        return None
    if row["input_hash"] != request.input_hash:
        raise _request_conflict()
    return receipt_view(row)


def _usable_review(session: Session, scope: AdminArchiveScope, snapshot_id: str, request: _Request) -> Row[Any]:
    """Only this actor's review of this target, by token; consumed or expired never applies."""
    review = DesignQuickReview.__table__
    usable = (review.c.consumed_at.is_(None) & (review.c.expires_at > func.current_timestamp())).label("usable")
    row = session.execute(
        select(review, usable).where(
            review.c.id == request.review_id,
            review.c.project_id == scope.project_id,
            review.c.actor_user_id == scope.user_id,
            review.c.token_hash == request.token_hash,
        )
    ).one_or_none()
    if row is None or row.target_id != snapshot_id:
        raise _review_not_found()
    if not row.usable:
        raise _review_unusable()
    return row


def _retirable(session: Session, project_id: int) -> tuple[int, ...]:
    try:
        return retirable_proposal_ids(session, project_id)
    except SnapshotError as exc:
        if exc.code != "RESTORE_PROPOSAL_LIMIT_EXCEEDED":
            raise
    raise _proposal_limit()


def _check_binding(session: Session, review: Row[Any], owner_id: int | None) -> _Bound:
    """Owner (NULL included), target, revision, proposal set and contract digest must all be unchanged."""
    quick = DesignQuickSnapshot.__table__
    target = session.execute(
        select(quick.c.origin, quick.c.content_hash).where(
            quick.c.project_id == review.project_id, quick.c.id == review.target_id
        )
    ).one_or_none()
    proposal_ids = _retirable(session, review.project_id)
    digest = restore_contract_digest(read_schema_inventory(session.connection()))
    if (
        owner_id != review.owner_id
        or target is None
        or target.content_hash != review.target_hash
        or read_design_revision(session, review.project_id) != review.source_revision
        or len(proposal_ids) != review.proposal_count
        or proposal_set_digest(proposal_ids) != review.proposal_digest
        or digest != review.contract_hash
    ):
        raise _stale()
    return _Bound(target.origin, proposal_ids)


def _mint(need: ParkingNeed, present: Mapping[str, Any], planned: Mapping[str, Any], nonce: str) -> _Parked:
    """Distinct values outside every current and target value, inside the bounds the plan checked."""
    values = [row[need.column] for row in (*present["tables"][need.table], *planned["tables"][need.table])]
    ids = sorted({*need.survivors, *need.obsolete})
    first = _parking_value(need, values, ids[0])
    if need.method == "sentinel":
        minted = {row_id: f"{PARK_PREFIX}{nonce}_{row_id}" for row_id in ids}
    elif need.method == "below_min":
        minted = {row_id: first + index for index, row_id in enumerate(ids)}
    elif need.method == "above_max":
        minted = {row_id: first - index for index, row_id in enumerate(ids)}
    else:
        minted = dict.fromkeys(ids)
    return _Parked(need.table, need.column, MappingProxyType(minted))


def _survivor_changes(
    present: Mapping[str, Any], planned: Mapping[str, Any], plan: RestorePlan, parked: Sequence[_Parked]
) -> dict[str, tuple[tuple[int, Mapping[str, Any]], ...]]:
    """Changed logical values per S row, plus every parked column, which must return to its target value."""
    parked_columns: dict[tuple[str, int], set[str]] = {}
    for item in parked:
        for row_id in item.values:
            parked_columns.setdefault((item.table, row_id), set()).add(item.column)
    changes: dict[str, tuple[tuple[int, Mapping[str, Any]], ...]] = {}
    for table in DESIGN_TABLES:
        current_rows = {row["id"]: row for row in present["tables"][table]}
        planned_rows = {row["id"]: row for row in planned["tables"][table]}
        rows = []
        for row_id in plan.tables[table].survivors:
            before, after = current_rows[row_id], planned_rows[row_id]
            columns = {column for column in after if after[column] != before[column]}
            columns |= parked_columns.get((table, row_id), set())
            if columns:
                rows.append((row_id, MappingProxyType({column: after[column] for column in sorted(columns)})))
        changes[table] = tuple(rows)
    return changes


def _prepare(current: FrozenProjectDesign, plan: RestorePlan) -> _Writes:
    present, planned = current.to_dict(), plan.planned.to_dict()
    nonce = uuid4().hex
    parked = tuple(_mint(need, present, planned, nonce) for need in plan.parking)
    targets = {}
    for table in DESIGN_TABLES:
        planned_rows = {row["id"]: row for row in planned["tables"][table]}
        targets[table] = tuple(planned_rows[key] for key in plan.tables[table].targets)
    project = {
        column: planned["project"][column]
        for column in PROJECT_RESTORE_COLUMNS
        if planned["project"][column] != present["project"][column]
    }
    return _Writes(
        plan=plan,
        planned=planned,
        encoded=encode_quick_design(current),
        project=MappingProxyType(project),
        parked=parked,
        survivors=MappingProxyType(_survivor_changes(present, planned, plan, parked)),
        targets=MappingProxyType(targets),
    )


def _read_phase(
    scope: AdminArchiveScope, snapshot_id: str, request: _Request, response: Response | None
) -> dict[str, Any] | _Writes:
    """One coherent read snapshot: a committed request's receipt, or the rechecked plan and its writes."""
    session, project_id = scope.session, scope.project_id
    begin_snapshot(session, write=False)
    try:
        project = scope.authorize(response=response)
        receipt = _replay(session, scope, request)
        if receipt is not None:
            logger.info("Restore replay project_id=%s request_id=%s", project_id, request.request_id)
            return receipt
        # H2: a NEW restore requires valid configured accounting before expensive preparation.
        require_configured(session)
        review = _usable_review(session, scope, snapshot_id, request)
        target = resolve_quick_target(session, project_id, snapshot_id)
        _check_binding(session, review, project.owner_id)
        current = capture_project_design(session, project_id)
        if current.content_hash != review.current_hash:
            raise _stale()
        plan = build_restore_plan(session, current=current, target=decode_stored_quick_design(target, project_id))
        if plan.logical_result_hash != review.result_hash or plan.contract_digest != review.contract_hash:
            raise _stale()
        return _prepare(current, plan)
    finally:
        session.rollback()


def _fresh_map(connection: Connection, writes: _Writes) -> dict[str, dict[int, int]]:
    """T IDs in logical-key order above max(live same-table IDs, planned keys), read under the lock."""
    mapping: dict[str, dict[int, int]] = {}
    for table in DESIGN_TABLES:
        targets = writes.plan.tables[table].targets
        if not targets:
            continue
        live = connection.exec_driver_sql(f"SELECT max(id) FROM {_quote(table)}").scalar() or 0
        keys = max(row["id"] for row in writes.planned["tables"][table])
        base = max(live, keys, 0)
        mapping[table] = {key: base + offset for offset, key in enumerate(targets, start=1)}
    return mapping


def _inbound_references(connection: Connection) -> dict[str, tuple[tuple[str, str], ...]]:
    """Live FKs from every table into the nine dependent tables; only single-column ``id`` parents fit."""
    found: dict[str, list[tuple[str, str]]] = {table: [] for table in DESIGN_TABLES}
    tables = connection.exec_driver_sql(
        "SELECT name FROM sqlite_master WHERE type='table' AND substr(lower(name), 1, 7) <> 'sqlite_' ORDER BY name"
    ).scalars()
    for child in list(tables):
        for row in connection.exec_driver_sql(f"PRAGMA foreign_key_list({_quote(child)})"):
            parent = row[2].lower()
            if parent not in found:
                continue
            if row[1] != 0 or (row[4] or "id").lower() != "id":
                raise _schema_unsupported()
            found[parent].append((child, row[3]))
    return {table: tuple(references) for table, references in found.items()}


def _refuse_foreign_pointers(connection: Connection, project_id: int, definitions: Sequence[int]) -> None:
    """P6: another project's Agent operation may not lose the definition it points at."""
    if not definitions:
        return
    foreign = connection.exec_driver_sql(
        "SELECT 1 FROM agent_operation WHERE project_id IS NOT ? "
        "AND definition_id IN (SELECT value FROM json_each(?)) LIMIT 1",
        (project_id, _ids_json(definitions)),
    ).first()
    if foreign is not None:
        raise _apply_invalid()


def _update_each(connection: Connection, statement: str, rows: Sequence[tuple[Any, ...]]) -> None:
    if rows and connection.exec_driver_sql(statement, list(rows)).rowcount != len(rows):
        raise _apply_invalid()


def _park(connection: Connection, writes: _Writes) -> None:
    """P1: move every changing S tuple and O non-leaf scalar unique out of the way."""
    for item in writes.parked:
        statement = f"UPDATE OR ABORT {_quote(item.table)} SET {_quote(item.column)}=? WHERE id=?"
        _update_each(connection, statement, [(value, row_id) for row_id, value in item.values.items()])


def _assert_unreferenced(
    connection: Connection, inbound: Mapping[str, Sequence[tuple[str, str]]], table: str, ids: Sequence[int]
) -> None:
    """No live row anywhere may still point at a row about to go, so CASCADE/SET NULL never fires."""
    encoded = _ids_json(ids)
    for child, column in inbound[table]:
        statement = f"SELECT 1 FROM {_quote(child)} WHERE {_quote(column)} IN (SELECT value FROM json_each(?)) LIMIT 1"
        if connection.exec_driver_sql(statement, (encoded,)).first() is not None:
            raise _apply_invalid()


def _delete_rows(
    connection: Connection, inbound: Mapping[str, Sequence[tuple[str, str]]], table: str, ids: Sequence[int]
) -> None:
    if not ids:
        return
    _assert_unreferenced(connection, inbound, table, ids)
    statement = f"DELETE FROM {_quote(table)} WHERE id IN (SELECT value FROM json_each(?))"
    if connection.exec_driver_sql(statement, (_ids_json(ids),)).rowcount != len(ids):
        raise _apply_invalid()


def _delete_obsolete_leaves(
    connection: Connection, plan: RestorePlan, inbound: Mapping[str, Sequence[tuple[str, str]]]
) -> None:
    """P2: obsolete leaves go before any insert, so no replacement meets an obsolete tuple."""
    for table in LEAF_ORDER:
        _delete_rows(connection, inbound, table, plan.tables[table].obsolete)


def _delete_obsolete_non_leaves(
    connection: Connection, plan: RestorePlan, inbound: Mapping[str, Sequence[tuple[str, str]]]
) -> None:
    """P7: obsolete non-leaves go last, each after a set-based inbound assert."""
    for table in OBSOLETE_NON_LEAF_ORDER:
        _delete_rows(connection, inbound, table, plan.tables[table].obsolete)


def _mapped(table: str, values: Mapping[str, Any], id_map: Mapping[str, Mapping[int, int]]) -> dict[str, Any]:
    """Logical FK values to physical IDs; S keys and project IDs are not in the map and stay."""
    item = dict(values)
    for column, parent in _REFERENCES[table]:
        if column in item and item[column] is not None:
            item[column] = id_map.get(parent, {}).get(item[column], item[column])
    return item


def _insert_rows(
    connection: Connection, table: str, rows: Sequence[Mapping[str, Any]], id_map: Mapping[str, Mapping[int, int]]
) -> None:
    """OR ABORT overrides any live ON CONFLICT clause, so every row lands or the statement raises.

    A skipped map entry is left for the proof to catch.
    """
    if not rows:
        return
    own = id_map.get(table, {})
    columns = tuple(rows[0])
    values = []
    for row in rows:
        item = _mapped(table, row, id_map)
        item["id"] = own.get(row["id"], row["id"])
        values.append(tuple(item[column] for column in columns))
    names = ",".join(_quote(column) for column in columns)
    marks = ",".join("?" for _ in columns)
    connection.exec_driver_sql(f"INSERT OR ABORT INTO {_quote(table)} ({names}) VALUES ({marks})", values)


def _insert_target_non_leaves(connection: Connection, writes: _Writes, id_map: Mapping[str, Mapping[int, int]]) -> None:
    """P3: parents first (unit, codelist, form, visit, then field_definition)."""
    for table in NON_LEAF_ORDER:
        _insert_rows(connection, table, writes.targets[table], id_map)


def _insert_target_leaves(connection: Connection, writes: _Writes, id_map: Mapping[str, Mapping[int, int]]) -> None:
    """P5: T leaves with mapped FKs."""
    for table in LEAF_ORDER:
        _insert_rows(connection, table, writes.targets[table], id_map)


def _finalize_survivors(connection: Connection, writes: _Writes, id_map: Mapping[str, Mapping[int, int]]) -> None:
    """P4: the Project allowlist, then non-leaf and leaf S rows, grouped by changed column set."""
    if writes.project:
        assignments = ",".join(f"{_quote(column)}=?" for column in writes.project)
        statement = f"UPDATE OR ABORT project SET {assignments} WHERE id=?"
        _update_each(connection, statement, [(*writes.project.values(), writes.planned["project"]["id"])])
    for table in (*NON_LEAF_ORDER, *LEAF_ORDER):
        groups: dict[tuple[str, ...], list[tuple[Any, ...]]] = {}
        for row_id, changes in writes.survivors[table]:
            item = _mapped(table, changes, id_map)
            groups.setdefault(tuple(item), []).append((*item.values(), row_id))
        for columns, rows in groups.items():
            assignments = ",".join(f"{_quote(column)}=?" for column in columns)
            _update_each(connection, f"UPDATE OR ABORT {_quote(table)} SET {assignments} WHERE id=?", rows)


def _detach_private_pointers(connection: Connection, project_id: int, definitions: Sequence[int]) -> int:
    """Step 5 (§16 restore-only exception): same-project Agent pointers to obsolete definitions become NULL."""
    if not definitions:
        return 0
    return connection.exec_driver_sql(
        "UPDATE agent_operation SET definition_id=NULL, updated_at=CURRENT_TIMESTAMP "
        "WHERE project_id=? AND definition_id IN (SELECT value FROM json_each(?))",
        (project_id, _ids_json(definitions)),
    ).rowcount


def _retire_proposals(session: Session, scope: AdminArchiveScope, proposal_ids: Sequence[int], request_id: str) -> int:
    """Step 6: a guarded set UPDATE over exactly the reviewed IDs, one audit row each."""
    if not proposal_ids:
        return 0
    table = AgentOperation.__table__
    rows: list[Row[Any]] = []
    changed = 0
    for start in range(0, len(proposal_ids), _CHUNK):
        chunk = list(proposal_ids[start : start + _CHUNK])
        rows.extend(session.execute(select(table.c.id, table.c.credential_id).where(table.c.id.in_(chunk))).all())
        changed += session.execute(
            update(table)
            .where(table.c.project_id == scope.project_id, table.c.id.in_(chunk), *retirement_clauses())
            .values(approval_state="rejected", updated_at=func.current_timestamp())
        ).rowcount
    if changed != len(proposal_ids) or len(rows) != len(proposal_ids):
        raise _apply_invalid()
    summary = json.dumps(
        {
            "admin_id": scope.user_id,
            "admin_username": scope.username,
            "reason": "restore_retire",
            "request_id": request_id,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    session.execute(
        insert(AgentAuditEvent.__table__),
        [
            {
                "credential_id": row.credential_id,
                "project_id": scope.project_id,
                "operation_id": row.id,
                "actor_user_id": None,
                "tool_name": AUDIT_TOOL,
                "result_code": "rejected",
                "summary_json": summary,
            }
            for row in sorted(rows, key=lambda item: item.id)
        ],
    )
    return len(rows)


def _prove(session: Session, review: Row[Any], plan: RestorePlan, id_map: Mapping[str, Mapping[int, int]]) -> None:
    """Step 7: a closed recapture whose inverse-mapped hash is the reviewed one; unmapped rows are exactly S."""
    try:
        final = read_project_design_payload(session, review.project_id)
        check_design_links(final)
    except SnapshotError:
        raise _apply_invalid() from None
    if logical_result_hash(inverse_mapped_payload(final, id_map)) != review.result_hash:
        raise _apply_invalid()
    for table in DESIGN_TABLES:
        ids = {row["id"] for row in final["tables"][table]}
        mapped = set(id_map.get(table, {}).values())
        if not mapped <= ids or ids - mapped != set(plan.tables[table].survivors):
            raise _apply_invalid()


def _replace_graph(
    session: Session, scope: AdminArchiveScope, writes: _Writes, review: Row[Any], bound: _Bound, request_id: str
) -> tuple[int, int]:
    """ID map and inbound checks, then P1-P7, retirement and the proof with the revision triggers suspended."""
    connection, plan, project_id = session.connection(), writes.plan, review.project_id
    _check_id_space(connection, writes.planned, plan.tables)
    id_map = _fresh_map(connection, writes)
    validate_id_map(connection, plan, id_map)
    inbound = _inbound_references(connection)
    definitions = plan.tables["field_definition"].obsolete
    _refuse_foreign_pointers(connection, project_id, definitions)
    suspend_design_triggers(connection)
    _park(connection, writes)
    _delete_obsolete_leaves(connection, plan, inbound)
    _insert_target_non_leaves(connection, writes, id_map)
    _finalize_survivors(connection, writes, id_map)
    _insert_target_leaves(connection, writes, id_map)
    detached = _detach_private_pointers(connection, project_id, definitions)
    _delete_obsolete_non_leaves(connection, plan, inbound)
    retired = _retire_proposals(session, scope, bound.proposal_ids, request_id)
    _prove(session, review, plan, id_map)
    reinstall_design_triggers(connection)
    if restore_contract_digest(read_schema_inventory(connection)) != review.contract_hash:
        raise _schema_unsupported()
    return detached, retired


def _table_counts(plan: RestorePlan) -> dict[str, dict[str, int]]:
    return {
        table: {
            "survivors": len(plan.tables[table].survivors),
            "targets": len(plan.tables[table].targets),
            "obsolete": len(plan.tables[table].obsolete),
            "rebound": len(plan.tables[table].rebound),
        }
        for table in DESIGN_TABLES
    }


def _receipt_json(
    *,
    review_id: str,
    source_revision: str,
    capture_seq: int,
    result_hash: str,
    detached: int,
    counts: Mapping[str, Mapping[str, int]],
) -> str:
    """Closed, bounded detail: identifiers, hashes and counts only, never design values."""
    document = {
        "receipt_version": RECEIPT_VERSION,
        "restore_contract_version": RESTORE_CONTRACT_VERSION,
        "review_id": review_id,
        "source_revision": source_revision,
        "protection_capture_seq": capture_seq,
        "logical_result_hash": result_hash,
        "detached_pointers": detached,
        "tables": {table: dict(counts[table]) for table in DESIGN_TABLES},
    }
    return json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _consume_review(session: Session, review_id: str) -> None:
    table = DesignQuickReview.__table__
    consumed = session.execute(
        update(table)
        .where(table.c.id == review_id, table.c.consumed_at.is_(None), table.c.expires_at > func.current_timestamp())
        .values(consumed_at=datetime.utcnow())
    ).rowcount
    if consumed != 1:
        raise _review_unusable()


def _insert_receipt(
    session: Session,
    scope: AdminArchiveScope,
    request: _Request,
    review: Row[Any],
    bound: _Bound,
    writes: _Writes,
    outcome: _Outcome,
) -> dict[str, Any]:
    table = DesignRestoreRequest.__table__
    detail = _receipt_json(
        review_id=review.id,
        source_revision=review.source_revision,
        capture_seq=outcome.protection.capture_seq,
        result_hash=review.result_hash,
        detached=outcome.detached,
        counts=_table_counts(writes.plan),
    )
    session.execute(
        insert(table).values(
            project_id=scope.project_id,
            actor_user_id=scope.user_id,
            actor_username=scope.username,
            request_id=request.request_id,
            input_hash=request.input_hash,
            committed_at=datetime.utcnow(),
            target_id=review.target_id,
            target_origin=bound.target_origin,
            target_hash=review.target_hash,
            protection_id=outcome.protection.id,
            protection_hash=writes.encoded.content_hash,
            resulting_revision=read_design_revision(session, scope.project_id),
            retired_proposals=outcome.retired,
            receipt_json=detail,
        )
    )
    row = session.execute(request_statement(scope.project_id, scope.user_id, request.request_id)).mappings().one()
    return receipt_view(row)


def _admit_protection(session: Session, stored_bytes: int) -> None:
    """H2: exact actual pre-state p and fresh protection budget/disk, inside the final writer."""
    state = require_configured(session)
    reason = protection_refusal(state, stored_bytes, database_free_bytes(session))
    if reason == PROTECTION_LIMIT:
        raise _protection_limit()
    if reason == STORAGE_FLOOR:
        raise _storage_full()
    if reason is not None:
        raise _unavailable()


def _write_phase(
    scope: AdminArchiveScope, snapshot_id: str, writes: _Writes, request: _Request, response: Response | None
) -> dict[str, Any]:
    """The only writer: every check again under the lock, then the replacement and one COMMIT."""
    session, project_id = scope.session, scope.project_id
    begin_writer(session, _writer_busy)
    with session.no_autoflush:
        project = scope.authorize(response=response)
        receipt = _replay(session, scope, request)
        if receipt is not None:
            logger.info("Restore replay project_id=%s request_id=%s", project_id, request.request_id)
            return receipt
        review = _usable_review(session, scope, snapshot_id, request)
        bound = _check_binding(session, review, project.owner_id)
        if capture_project_design(session, project_id).content_hash != review.current_hash:
            raise _stale()
        _admit_protection(session, writes.encoded.stored_bytes)
        protection = insert_quick_snapshot(
            session,
            project_id,
            writes.encoded,
            "restore_protection",
            source_revision=review.source_revision,
            creator_user_id=scope.user_id,
            creator_name=scope.username,
            label=PROTECTION_LABEL,
        )
        detached, retired = _replace_graph(session, scope, writes, review, bound, request.request_id)
        rotate_project_design_identity(session, project_id)
        _consume_review(session, review.id)
        receipt = _insert_receipt(
            session, scope, request, review, bound, writes, _Outcome(protection, detached, retired)
        )
    try:
        session.commit()
    except Exception as exc:
        logger.error("Restore commit unconfirmed project_id=%s exception=%s", project_id, type(exc).__name__)
        raise _outcome_unknown() from None
    logger.info(
        "Restore applied project_id=%s request_id=%s target_id=%s protection_id=%s actor_user_id=%s "
        "retired=%s detached=%s",
        project_id,
        request.request_id,
        review.target_id,
        protection.id,
        scope.user_id,
        retired,
        detached,
    )
    return receipt


def apply_restore(
    scope: AdminArchiveScope,
    snapshot_id: str,
    *,
    review_id: str,
    token: str,
    request_id: str,
    response: Response | None = None,
) -> dict[str, Any]:
    """Current-admin apply of one pinned review; lease and slot are released and every failure rolls back."""
    assert scope.project_id is not None
    project_id, session = scope.project_id, scope.session
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    request = _Request(review_id, token_hash, request_id, _input_hash(project_id, snapshot_id, review_id, token_hash))
    with (
        baseline_state.pending_restore(project_id),
        baseline_state.c6_heavy_slot(wait_seconds=baseline_state.MANUAL_SLOT_WAIT_SECONDS),
        baseline_state.project_history_removal(project_id),
    ):
        try:
            prepared = _read_phase(scope, snapshot_id, request, response)
            if isinstance(prepared, dict):
                return prepared
            return _write_phase(scope, snapshot_id, prepared, request, response)
        except SnapshotError as exc:
            if exc.status_code >= 500 and exc.code != "RESTORE_OUTCOME_UNKNOWN":
                logger.error(
                    "Restore refused project_id=%s actor_user_id=%s code=%s", project_id, scope.user_id, exc.code
                )
            raise
        except HTTPException:
            raise
        except Exception as exc:
            logger.error(
                "Restore apply failed project_id=%s actor_user_id=%s exception=%s",
                project_id,
                scope.user_id,
                type(exc).__name__,
            )
            raise _apply_failed() from None
        finally:
            if session.in_transaction():
                session.rollback()
