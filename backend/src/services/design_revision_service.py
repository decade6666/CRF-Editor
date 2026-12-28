"""Online project invalidation, separate from business versions and Agent hashes.

Only init_db installs this schema/triggers, never an external template/import engine;
the C6 restore apply alone may suspend and reinstall the fixed triggers inside its own
write transaction, before it rotates. C6 callers must authorize inside their physical
transaction, assert the reviewed revision, reconcile the graph, and rotate+advance even
an empty/no-op replacement.
The transaction owns commit/rollback; history bookkeeping must not rotate identity.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import uuid
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from src.models import Base

REVISION_HEADER = "X-CRF-Design-Revision"
BEFORE_REVISION_HEADER = "X-CRF-Design-Before-Revision"
STATE_TABLE = "project_design_state"
TRIGGER_PREFIX = "crf_design_v1_"
DESIGN_TABLES = (
    "project",
    "form",
    "field_definition",
    "form_field",
    "field",
    "codelist",
    "codelist_option",
    "unit",
    "visit",
    "visit_form",
)
_IGNORED_COLUMNS = frozenset({"created_at", "updated_at"})
_PROJECT_IGNORED_COLUMNS = _IGNORED_COLUMNS | {"owner_id", "deleted_at"}
_DESIGN_TAG = re.compile(r'"crf-design-v1:p([1-9][0-9]*):([0-9a-f]{32}):r[0-9]+"')


class DesignStateError(Exception):
    """Safe coded failure; never includes raw rows, headers or foreign state."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


def read_design_revision(session: Session, project_id: int) -> str:
    """Read within the SAME physical snapshot/transaction as the editable body."""
    row = session.execute(
        text("SELECT incarnation,revision FROM project_design_state WHERE project_id=:id"),
        {"id": project_id},
    ).one_or_none()
    if row is None:
        raise RuntimeError("项目在线设计状态未初始化")
    return f'"crf-design-v1:p{project_id}:{row.incarnation}:r{row.revision}"'


def assert_design_revision(session: Session, project_id: int, expected: str | None) -> None:
    """Caller must already own BEGIN IMMEDIATE and reauthorize current access."""
    if not expected:
        raise DesignStateError(428, "PRECONDITION_REQUIRED", "页面缺少设计状态，请更新页面后重试；请先保留未保存内容")
    if len(expected) > 160 or expected != read_design_revision(session, project_id):
        raise DesignStateError(409, "STALE_STATE", "项目设计已发生变化，未保存本次修改；请查看最新内容后确认")


def assert_design_identity(session: Session, project_id: int, expected: str | None) -> None:
    """Management writers accept revision drift, never a replaced project graph.

    The full supplied tag is bounded and syntax checked. Caller owns current
    authorization, actual resource scope and the SAME physical writer transaction.
    """
    if not expected:
        raise DesignStateError(428, "PRECONDITION_REQUIRED", "页面缺少设计状态，请更新页面后重试；请先保留未保存内容")
    parsed = _DESIGN_TAG.fullmatch(expected) if len(expected) <= 160 else None
    current = read_design_revision(session, project_id)
    if parsed is None or parsed.groups() != _DESIGN_TAG.fullmatch(current).groups():
        raise DesignStateError(
            409, "STALE_STATE", "项目可能已恢复或替换，未保存本次修改；请先保留输入，再重新载入最新内容"
        )


def rotate_project_design_identity(session: Session, project_id: int) -> None:
    """Rotate+advance atomically; the C6 caller owns review, graph, lease and commit.

    C6 must hold exclusive project_history_removal admission and reauthorize in
    a fresh BEGIN IMMEDIATE, then validate its reviewed full revision and graph.
    This helper alone neither authorizes a replacement nor validates that review.
    """
    result = session.execute(
        text("UPDATE project_design_state SET incarnation=:incarnation,revision=revision+1 WHERE project_id=:id"),
        {"incarnation": uuid.uuid4().hex, "id": project_id},
    )
    if result.rowcount != 1:
        raise RuntimeError("项目在线设计状态未初始化")


def invalidate_project_design(session: Session, project_id: int) -> None:
    """Advance ordinary invalidation only; graph replacement must rotate identity."""
    result = session.execute(
        text("UPDATE project_design_state SET revision=revision+1 WHERE project_id=:id"),
        {"id": project_id},
    )
    if result.rowcount != 1:
        raise RuntimeError("项目在线设计状态未初始化")


def _definition_consumers(predicate: str) -> str:
    return (
        f"SELECT project_id FROM field_definition WHERE {predicate} UNION "
        "SELECT f.project_id FROM form f JOIN form_field ff ON ff.form_id=f.id "
        f"JOIN field_definition d ON d.id=ff.field_definition_id WHERE d.{predicate}"
    )


def _reference_projects(table: str, row: str) -> str:
    """Fixed schema identifiers only; include reverse consumers of corrupt links.

    BEFORE DELETE retains parent lookup during FK cascades; UPDATE invalidates
    both old/new membership. No untrusted identifier enters the generated SQL.
    """
    if table == "project":
        return f"SELECT {row}.id"
    if table in {"codelist", "unit"}:
        key = "codelist_id" if table == "codelist" else "unit_id"
        return (
            f"SELECT {row}.project_id UNION "
            + _definition_consumers(f"{key}={row}.id")
            + f" UNION SELECT f.project_id FROM form f JOIN field legacy ON legacy.form_id=f.id WHERE legacy.{key}={row}.id"
        )
    if table == "codelist_option":
        return (
            f"SELECT project_id FROM codelist WHERE id={row}.codelist_id UNION "
            + _definition_consumers(f"codelist_id={row}.codelist_id")
            + " UNION SELECT f.project_id FROM form f JOIN field legacy ON legacy.form_id=f.id "
            f"WHERE legacy.codelist_id={row}.codelist_id"
        )
    if table == "field_definition":
        return (
            f"SELECT {row}.project_id UNION SELECT f.project_id FROM form f "
            f"JOIN form_field ff ON ff.form_id=f.id WHERE ff.field_definition_id={row}.id"
        )
    if table in {"form_field", "field"}:
        projects = f"SELECT project_id FROM form WHERE id={row}.form_id"
        if table == "form_field":
            projects += f" UNION SELECT project_id FROM field_definition WHERE id={row}.field_definition_id"
        return projects
    if table == "visit_form":
        return (
            f"SELECT project_id FROM visit WHERE id={row}.visit_id UNION "
            f"SELECT project_id FROM form WHERE id={row}.form_id"
        )
    if table == "form":
        return (
            f"SELECT {row}.project_id UNION SELECT v.project_id FROM visit v "
            f"JOIN visit_form vf ON vf.visit_id=v.id WHERE vf.form_id={row}.id UNION "
            "SELECT d.project_id FROM field_definition d JOIN form_field ff ON ff.field_definition_id=d.id "
            f"WHERE ff.form_id={row}.id"
        )
    return (
        f"SELECT {row}.project_id UNION SELECT f.project_id FROM form f "
        f"JOIN visit_form vf ON vf.form_id=f.id WHERE vf.visit_id={row}.id"
    )


def _trigger_sql(table: str, action: str) -> str:
    name = f"{TRIGGER_PREFIX}{table}_{action.lower()}"
    row = "NEW" if action == "INSERT" else "OLD"
    projects = _reference_projects(table, row)
    when = ""
    if action == "UPDATE":
        ignored = _PROJECT_IGNORED_COLUMNS if table == "project" else _IGNORED_COLUMNS
        columns = [column.name for column in Base.metadata.tables[table].columns if column.name not in ignored]
        when = "WHEN " + " OR ".join(f'OLD."{column}" IS NOT NEW."{column}"' for column in columns)
        projects += " UNION " + _reference_projects(table, "NEW")
    body = f"UPDATE {STATE_TABLE} SET revision=revision+1 WHERE project_id IN ({projects});"
    if table == "project" and action == "INSERT":
        body = (
            f"INSERT INTO {STATE_TABLE}(project_id,incarnation,revision) VALUES(NEW.id,lower(hex(randomblob(16))),0);"
        )
    timing = "BEFORE" if action == "DELETE" else "AFTER"
    return f'CREATE TRIGGER "{name}" {timing} {action} ON "{table}" {when} BEGIN {body} END'


def drop_design_triggers(conn: Connection) -> None:
    """Temporarily remove ONLY our fixed-name triggers before online schema rebuild."""
    for table in DESIGN_TABLES:
        for action in ("insert", "update", "delete"):
            conn.exec_driver_sql(f'DROP TRIGGER IF EXISTS "{TRIGGER_PREFIX}{table}_{action}"')


def suspend_design_triggers(conn: Connection) -> None:
    """C6 restore only: drop all 30 fixed triggers inside the caller's write transaction.

    No ``IF EXISTS``: a missing trigger fails the restore, which must roll back and never
    reinstall over an unknown schema; the caller reinstalls before COMMIT.
    """
    for table in DESIGN_TABLES:
        for action in ("insert", "update", "delete"):
            conn.exec_driver_sql(f'DROP TRIGGER "{TRIGGER_PREFIX}{table}_{action}"')


def design_trigger_statements() -> tuple[str, ...]:
    """The exact fixed trigger definitions in install order; restore planning compares live SQL to these."""
    return tuple(_trigger_sql(table, action) for table in DESIGN_TABLES for action in ("INSERT", "UPDATE", "DELETE"))


def reinstall_design_triggers(conn: Connection) -> None:
    """Recreate fixed definitions after canonical rebuild, without resetting state."""
    exists = conn.exec_driver_sql(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='project_design_state'"
    ).scalar_one_or_none()
    if exists:
        for statement in design_trigger_statements():
            conn.exec_driver_sql(statement)


def initialize_design_state(engine: Engine) -> None:
    """Final online migration: rebuild-safe, idempotent, never reset a revision."""
    with engine.begin() as conn:
        conn.exec_driver_sql(
            f"CREATE TABLE IF NOT EXISTS {STATE_TABLE}("
            "project_id INTEGER PRIMARY KEY REFERENCES project(id) ON DELETE CASCADE,"
            "incarnation TEXT NOT NULL CHECK(length(incarnation)=32),"
            "revision INTEGER NOT NULL DEFAULT 0 CHECK(typeof(revision)='integer' AND revision>=0))"
        )
        conn.exec_driver_sql(
            f"INSERT OR IGNORE INTO {STATE_TABLE}(project_id,incarnation,revision) "
            "SELECT id,lower(hex(randomblob(16))),0 FROM project"
        )
        drop_design_triggers(conn)
        reinstall_design_triggers(conn)


# --- C8 fixed activation plan primitive (explicit extension; C6 callers unchanged) ---

ACTIVATION_PLAN_FORMAT = "crf-activation-plan-v1"
ACTIVATION_MAX_STATES = 100000
ACTIVATION_MAX_BYTES = 16 * 1024 * 1024
_INT64_MAX = (1 << 63) - 1
_HEX32 = re.compile(r"[0-9a-f]{32}\Z")
_HEX64 = re.compile(r"[0-9a-f]{64}\Z")


class ActivationPlanError(Exception):
    """A fixed C8 activation plan could not be validated or constructed."""


@dataclass(frozen=True)
class ActivationState:
    project_id: int
    incarnation: str
    revision: int


@dataclass(frozen=True)
class ActivationPlan:
    plan_kind: str
    request_id: str
    binding_digest: str
    seed: str
    states: tuple[ActivationState, ...]
    state_digest: str

    @property
    def plan_id(self) -> str:
        return hashlib.sha256(self.to_bytes()).hexdigest()[:32]

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.to_bytes()).hexdigest()

    def to_bytes(self) -> bytes:
        payload = {
            "format": ACTIVATION_PLAN_FORMAT,
            "plan_kind": self.plan_kind,
            "request_id": self.request_id,
            "binding_digest": self.binding_digest,
            "seed": self.seed,
            "state_digest": self.state_digest,
            "states": [
                {
                    "project_id": item.project_id,
                    "incarnation": item.incarnation,
                    "revision": item.revision,
                }
                for item in self.states
            ],
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


@dataclass(frozen=True)
class ActivationApplyResult:
    state_digest: str
    all_credentials_revoked: bool
    idempotent_replay: bool


def _activation_state_digest(states: tuple[ActivationState, ...]) -> str:
    payload = [
        {"project_id": item.project_id, "incarnation": item.incarnation, "revision": item.revision} for item in states
    ]
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    ).hexdigest()


def _normalize_activation_input(value: object, *, label: str) -> dict[int, tuple[str, int]]:
    if not isinstance(value, dict):
        raise ActivationPlanError(f"{label}状态必须为映射")
    normalized: dict[int, tuple[str, int]] = {}
    for project_id, state in value.items():
        if type(project_id) is not int or project_id <= 0:
            raise ActivationPlanError("项目标识不合法")
        if isinstance(state, ActivationState):
            incarnation, revision = state.incarnation, state.revision
        elif isinstance(state, (tuple, list)) and len(state) == 2:
            incarnation, revision = state
        else:
            raise ActivationPlanError("项目激活状态不合法")
        if not isinstance(incarnation, str) or not _HEX32.fullmatch(incarnation):
            raise ActivationPlanError("项目设计身份不合法")
        if type(revision) is not int or revision < 0 or revision > _INT64_MAX:
            raise ActivationPlanError("项目设计修订号不合法")
        normalized[project_id] = (incarnation, revision)
    return normalized


def build_activation_plans(
    request_id: str,
    pre_states: dict[int, tuple[str, int] | ActivationState],
    selected_states: dict[int, tuple[str, int] | ActivationState],
    *,
    binding_digest: str,
) -> tuple[ActivationPlan, ActivationPlan]:
    """Compute fixed target and rollback plans before fence/DML.

    ``r_target(i)=max(current(i), selected(i))+1`` and
    ``r_rollback(i)=max(current(i), r_target(i) when present)+1``; missing baselines
    count as zero. New incarnations are fixed by each plan's recorded random seed.
    """
    if not isinstance(request_id, str) or not _HEX32.fullmatch(request_id):
        raise ActivationPlanError("恢复请求标识不合法")
    if not isinstance(binding_digest, str) or not _HEX64.fullmatch(binding_digest):
        raise ActivationPlanError("激活绑定摘要不合法")
    pre = _normalize_activation_input(pre_states, label="当前")
    selected = _normalize_activation_input(selected_states, label="目标")
    project_ids = sorted(set(pre) | set(selected))
    if len(project_ids) > ACTIVATION_MAX_STATES:
        raise ActivationPlanError("激活计划项目数量超出上限")
    for plan_kind in ("target", "rollback"):
        seed = secrets.token_hex(32)
        states: list[ActivationState] = []
        for project_id in project_ids:
            pre_revision = pre.get(project_id, ("", 0))[1]
            if plan_kind == "target":
                selected_revision = selected.get(project_id, ("", 0))[1]
                base = max(pre_revision, selected_revision)
                revision = base + 1
            else:
                # Computed after target exists; placeholder validated below.
                selected_revision = selected.get(project_id, ("", 0))[1]
                target_revision = max(pre_revision, selected_revision) + 1
                revision = max(pre_revision, target_revision) + 1
            if revision > _INT64_MAX:
                raise ActivationPlanError("激活修订号超出 int64 范围")
            incarnation = hashlib.sha256(
                f"crf-activation-incarnation-v1:{seed}:{project_id}".encode("ascii")
            ).hexdigest()[:32]
            states.append(ActivationState(project_id=project_id, incarnation=incarnation, revision=revision))
        plan = ActivationPlan(
            plan_kind=plan_kind,
            request_id=request_id,
            binding_digest=binding_digest,
            seed=seed,
            states=tuple(states),
            state_digest=_activation_state_digest(tuple(states)),
        )
        if len(plan.to_bytes()) > ACTIVATION_MAX_BYTES:
            raise ActivationPlanError("激活计划超出大小上限")
        if plan_kind == "target":
            target_plan = plan
        else:
            rollback_plan = plan
    return target_plan, rollback_plan


def parse_activation_plan(blob: bytes) -> ActivationPlan:
    if not isinstance(blob, (bytes, bytearray)) or len(blob) > ACTIVATION_MAX_BYTES:
        raise ActivationPlanError("激活计划格式不合法")
    raw = bytes(blob)
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ActivationPlanError("激活计划不是合法 JSON") from exc
    if not isinstance(value, dict):
        raise ActivationPlanError("激活计划结构不合法")
    expected_keys = {
        "format",
        "plan_kind",
        "request_id",
        "binding_digest",
        "seed",
        "state_digest",
        "states",
    }
    if set(value) != expected_keys:
        raise ActivationPlanError("激活计划字段不合法")
    if raw != json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8"):
        raise ActivationPlanError("激活计划不是规范编码")
    if value["format"] != ACTIVATION_PLAN_FORMAT:
        raise ActivationPlanError("激活计划格式不受支持")
    plan_kind = value["plan_kind"]
    if plan_kind not in ("target", "rollback"):
        raise ActivationPlanError("激活计划方向不合法")
    request_id = value["request_id"]
    binding_digest = value["binding_digest"]
    seed = value["seed"]
    state_digest = value["state_digest"]
    if not isinstance(request_id, str) or not _HEX32.fullmatch(request_id):
        raise ActivationPlanError("激活请求标识不合法")
    if not isinstance(binding_digest, str) or not _HEX64.fullmatch(binding_digest):
        raise ActivationPlanError("激活绑定摘要不合法")
    if not isinstance(seed, str) or not _HEX64.fullmatch(seed):
        raise ActivationPlanError("激活种子不合法")
    if not isinstance(state_digest, str) or not _HEX64.fullmatch(state_digest):
        raise ActivationPlanError("激活状态摘要不合法")
    raw_states = value["states"]
    if not isinstance(raw_states, list) or len(raw_states) > ACTIVATION_MAX_STATES:
        raise ActivationPlanError("激活状态数量不合法")
    states: list[ActivationState] = []
    previous_id = 0
    for item in raw_states:
        if not isinstance(item, dict) or set(item) != {"project_id", "incarnation", "revision"}:
            raise ActivationPlanError("激活状态项不合法")
        project_id = item["project_id"]
        incarnation = item["incarnation"]
        revision = item["revision"]
        if type(project_id) is not int or project_id <= previous_id or project_id > _INT64_MAX:
            raise ActivationPlanError("激活项目标识不合法或未排序")
        if not isinstance(incarnation, str) or not _HEX32.fullmatch(incarnation):
            raise ActivationPlanError("激活设计身份不合法")
        if type(revision) is not int or revision < 0 or revision > _INT64_MAX:
            raise ActivationPlanError("激活修订号不合法")
        previous_id = project_id
        states.append(ActivationState(project_id=project_id, incarnation=incarnation, revision=revision))
    ordered = tuple(states)
    if _activation_state_digest(ordered) != state_digest:
        raise ActivationPlanError("激活状态摘要不一致")
    plan = ActivationPlan(
        plan_kind=plan_kind,
        request_id=request_id,
        binding_digest=binding_digest,
        seed=seed,
        states=ordered,
        state_digest=state_digest,
    )
    if plan.to_bytes() != raw:
        raise ActivationPlanError("激活计划编码不一致")
    return plan


def _activation_error(detail: str):
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_INTEGRITY_FAILED, SystemRecoveryError

    return SystemRecoveryError(SYSTEM_RECOVERY_INTEGRITY_FAILED, detail, 409)


def _activation_rows(connection) -> dict[int, tuple[str, int]]:
    rows = connection.execute(
        "SELECT p.id AS project_id, s.project_id AS state_project_id, s.incarnation AS incarnation,"
        " s.revision AS revision FROM project p LEFT JOIN project_design_state s ON s.project_id=p.id"
        " ORDER BY p.id"
    ).fetchall()
    result: dict[int, tuple[str, int]] = {}
    for row in rows:
        if row["state_project_id"] is None:
            raise _activation_error("项目在线设计状态未初始化")
        incarnation = row["incarnation"]
        revision = row["revision"]
        if not isinstance(incarnation, str) or not _HEX32.fullmatch(incarnation):
            raise _activation_error("项目在线设计身份损坏")
        if type(revision) is not int or revision < 0 or revision > _INT64_MAX:
            raise _activation_error("项目在线设计修订号损坏")
        result[int(row["project_id"])] = (incarnation, revision)
    states = connection.execute("SELECT project_id FROM project_design_state ORDER BY project_id").fetchall()
    if {int(row["project_id"]) for row in states} != set(result):
        raise _activation_error("项目在线设计状态存在孤立记录")
    return result


def _invariant_snapshot(connection) -> dict[str, object]:
    table_counts = {}
    for table in (
        "project",
        "form",
        "field_definition",
        "design_baseline",
        "design_baseline_artifact",
        "agent_credential",
        "agent_operation",
    ):
        exists = connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        if exists is None:
            raise _activation_error("恢复数据库缺少必要业务表")
        table_counts[table] = int(connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
    operations = connection.execute(
        "SELECT COUNT(*) AS n, COALESCE(SUM(LENGTH(COALESCE(result_json,''))),0) AS bytes,"
        " COALESCE(SUM(LENGTH(COALESCE(status,''))),0) AS status_bytes FROM agent_operation"
    ).fetchone()
    triggers = int(connection.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='trigger'").fetchone()[0])
    credential_ids = tuple(
        int(row[0]) for row in connection.execute("SELECT id FROM agent_credential ORDER BY id").fetchall()
    )
    return {
        "counts": table_counts,
        "operations": (int(operations[0]), int(operations[1]), int(operations[2])),
        "triggers": triggers,
        "credential_ids": credential_ids,
    }


def apply_fixed_activation_plan_in_transaction(
    connection,
    plan: ActivationPlan,
    hook,
    *,
    expected_plan_sha256: str,
) -> ActivationApplyResult:
    """Apply one recorded plan + D revocation callback inside the caller's SAME transaction."""
    if not isinstance(plan, ActivationPlan):
        raise ActivationPlanError("激活计划不合法")
    if expected_plan_sha256 != plan.sha256:
        raise _activation_error("激活计划摘要不一致")
    if not callable(hook):
        raise _activation_error("缺少必需的 Agent 凭据撤销回调")
    if not connection.in_transaction:
        raise _activation_error("激活回调必须在同一显式事务内执行")
    plan_map = {item.project_id: (item.incarnation, item.revision) for item in plan.states}
    existing = _activation_rows(connection)
    for project_id in existing:
        if project_id not in plan_map:
            raise _activation_error("激活计划缺少当前项目状态")
    before = _invariant_snapshot(connection)
    before_unrevoked = int(
        connection.execute("SELECT COUNT(*) FROM agent_credential WHERE COALESCE(revoked,0)=0").fetchone()[0]
    )
    states_matched = all(existing[pid] == plan_map[pid] for pid in existing)
    idempotent = states_matched and before_unrevoked == 0
    for project_id in sorted(existing):
        incarnation, revision = plan_map[project_id]
        updated = connection.execute(
            "UPDATE project_design_state SET incarnation=?, revision=? WHERE project_id=?",
            (incarnation, revision, project_id),
        )
        if updated.rowcount != 1:
            raise _activation_error("项目在线设计状态更新失败")
    hook(connection)
    if connection.in_transaction is False:
        raise _activation_error("安全回调不得提交或结束激活事务")
    after = _invariant_snapshot(connection)
    if after["triggers"] != before["triggers"]:
        raise _activation_error("激活事务不得移除设计或历史触发器")
    if (
        after["credential_ids"] != before["credential_ids"]
        or after["counts"]["agent_credential"] != before["counts"]["agent_credential"]
    ):
        raise _activation_error("Agent 凭据不得删除或重建")
    if after["operations"] != before["operations"]:
        raise _activation_error("已完成 Agent 操作结果被改变")
    for table in ("project", "form", "field_definition", "design_baseline", "design_baseline_artifact"):
        if after["counts"][table] != before["counts"][table]:
            raise _activation_error("激活事务改变了业务或历史记录数量")
    unrevoked = int(
        connection.execute("SELECT COUNT(*) FROM agent_credential WHERE COALESCE(revoked,0)=0").fetchone()[0]
    )
    if unrevoked != 0:
        raise _activation_error("Agent 凭据未全部软撤销")
    final_states = _activation_rows(connection)
    if any(final_states[pid] != plan_map[pid] for pid in final_states):
        raise _activation_error("激活后的设计状态映射不一致")
    if connection.execute("PRAGMA foreign_key_check").fetchall():
        raise _activation_error("激活后数据库外键校验失败")
    return ActivationApplyResult(
        state_digest=plan.state_digest,
        all_credentials_revoked=True,
        idempotent_replay=idempotent,
    )


def apply_fixed_activation_plan(
    database_path,
    plan: ActivationPlan,
    hook,
    *,
    expected_plan_sha256: str,
) -> ActivationApplyResult:
    """Apply a fixed activation plan and revocation callback in ONE SQLite transaction.

    Target plans only ever run on the disposable staged database. Before the
    transaction they refuse WAL mode and switch to an in-memory journal, so
    process death leaves no journal file behind. Rollback plans keep the
    on-disk journal.
    """
    import sqlite3
    from pathlib import Path

    if not isinstance(plan, ActivationPlan):
        raise ActivationPlanError("激活计划不合法")
    if expected_plan_sha256 != plan.sha256:
        raise _activation_error("激活计划摘要不一致")
    if not callable(hook):
        raise _activation_error("缺少必需的 Agent 凭据撤销回调")
    connection = sqlite3.connect(str(Path(database_path)), timeout=30.0, isolation_level=None)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA busy_timeout=30000")
        connection.execute("PRAGMA foreign_keys=ON")
        if plan.plan_kind == "target":
            if str(connection.execute("PRAGMA journal_mode").fetchone()[0]).lower() == "wal":
                raise _activation_error("暂存数据库日志模式不合法")
            if str(connection.execute("PRAGMA journal_mode=MEMORY").fetchone()[0]).lower() != "memory":
                raise _activation_error("暂存数据库日志模式不可设置")
        connection.execute("BEGIN IMMEDIATE")
        try:
            result = apply_fixed_activation_plan_in_transaction(
                connection,
                plan,
                hook,
                expected_plan_sha256=expected_plan_sha256,
            )
            connection.execute("COMMIT")
            return result
        except BaseException:
            try:
                connection.execute("ROLLBACK")
            except Exception:
                pass
            raise
    finally:
        connection.close()
