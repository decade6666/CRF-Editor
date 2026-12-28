"""C7 durable external control catalog.

Owns the private control SQLite DB (policy singleton, due-date identity, run
requests/idempotency, phase transitions, single active full/C8 ownership, sets,
pins and tombstones). It lives outside the restored business tree and never
reads/copies captured data. Authorization values stored here are safe principal
ids/names/auth generations, never bearer tokens.

Concurrency is enforced in the control DB itself via ``BEGIN IMMEDIATE`` and unique
constraints, not a process-only mutex, so a supported single-instance deployment
gets durable exclusion that survives a restart.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterator

from src.config import AppConfig
from src.services import system_backup_guard as backup_guard
from src.services import system_backup_storage as storage
from src.services.system_backup_errors import (
    SYSTEM_BACKUP_BUSY,
    SYSTEM_BACKUP_INVALID_INPUT,
    SYSTEM_BACKUP_NOT_FOUND,
    SYSTEM_BACKUP_REQUEST_CONFLICT,
    SYSTEM_BACKUP_STALE_STATE,
    SYSTEM_BACKUP_STORAGE_INVALID,
    SystemBackupError,
)
from src.services.system_backup_types import SetDescriptor

_SCHEMA = """
CREATE TABLE IF NOT EXISTS policy (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    generation INTEGER NOT NULL,
    schedule_enabled INTEGER NOT NULL,
    schedule_time TEXT NOT NULL,
    age_enabled INTEGER NOT NULL,
    age_days INTEGER NOT NULL,
    size_enabled INTEGER NOT NULL,
    size_bytes INTEGER
);
CREATE TABLE IF NOT EXISTS run (
    run_id TEXT PRIMARY KEY,
    origin TEXT NOT NULL,
    status TEXT NOT NULL,
    actor_user_id INTEGER,
    actor_username TEXT,
    auth_version INTEGER,
    request_id TEXT,
    input_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    capture_started_at TEXT,
    capture_completed_at TEXT,
    completed_at TEXT,
    set_id TEXT,
    error_code TEXT,
    error_detail TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS run_request_identity
    ON run(origin, actor_username, request_id) WHERE request_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS owner (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    kind TEXT NOT NULL,
    run_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS due (
    local_date TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    zone TEXT NOT NULL,
    offset_minutes INTEGER NOT NULL,
    time TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS set_catalog (
    set_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    origin TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    completed_at TEXT NOT NULL,
    byte_count INTEGER NOT NULL,
    project_count INTEGER NOT NULL,
    active_project_count INTEGER NOT NULL,
    manifest_sha256 TEXT NOT NULL,
    usable INTEGER NOT NULL,
    protected_reasons TEXT NOT NULL DEFAULT '[]',
    cleanup_complete INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS pin (
    pin_id INTEGER PRIMARY KEY AUTOINCREMENT,
    set_id TEXT NOT NULL,
    purpose TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tombstone (
    set_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    residual_bytes INTEGER
);
"""

_STATUS_ORDER = {
    "accepted": 0,
    "capturing": 1,
    "rendering": 2,
    "verifying": 3,
    "publishing": 4,
    "complete": 5,
    "failed": 5,
    "interrupted": 5,
    "cancelled": 5,
}
_TERMINAL = frozenset({"complete", "failed", "interrupted", "cancelled"})
# The single durable owner slot spans full-run and the future C8 restore handoff.
_OWNER_KINDS = frozenset({"full", "restore"})
_ALLOWED_FORWARD = {
    "accepted": {"capturing", "failed", "interrupted", "cancelled"},
    "capturing": {"rendering", "failed", "interrupted", "cancelled"},
    "rendering": {"verifying", "failed", "interrupted", "cancelled"},
    "verifying": {"publishing", "failed", "interrupted", "cancelled"},
    "publishing": {"complete", "failed", "interrupted", "cancelled"},
}


def _now() -> str:
    return _utc_now()


def _utc_now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _invalid(detail: str = "备份控制参数不合法") -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, detail, 400)


def _busy() -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_BUSY, "已有备份任务在处理中，请稍后重试", 409)


def _store_invalid() -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_STORAGE_INVALID, "备份控制存储不可用，请联系管理员", 500)


def _valid_generation(value: object) -> bool:
    return type(value) is str and len(value) == 64 and all(character in "0123456789abcdef" for character in value)


def _epoch_material(recovery_epoch: str, input_hash: str) -> str:
    """Fixed-label binding of the recovery generation to one manual input digest."""
    return hashlib.sha256(f"system-backup-manual-v1\n{recovery_epoch}\n{input_hash}".encode()).hexdigest()


def claim_owner_row(connection: sqlite3.Connection, *, kind: str, run_id: str) -> None:
    """Shared transactional owner claim used by C7 runs and C8 restore requests."""
    row = connection.execute("SELECT kind, run_id FROM owner WHERE id = 1").fetchone()
    existing = None if row is None else (row["kind"], row["run_id"])
    if existing is not None and existing != (kind, run_id):
        raise _busy()
    # A restore would wait for a running preview too, and its drain may not outlast a long one.
    if existing is None and backup_guard.recovery_preview_active():
        raise _busy()
    connection.execute(
        "INSERT INTO owner(id, kind, run_id) VALUES(1, ?, ?)"
        " ON CONFLICT(id) DO UPDATE SET kind = excluded.kind, run_id = excluded.run_id",
        (kind, run_id),
    )


def insert_pin_row(connection: sqlite3.Connection, *, set_id: str, purpose: str, created_at: str) -> int:
    """Insert one source/backup pin inside the caller's transaction; return its id."""
    cursor = connection.execute(
        "INSERT INTO pin(set_id, purpose, created_at) VALUES(?,?,?)",
        (set_id, purpose, created_at),
    )
    return int(cursor.lastrowid)


@dataclass(frozen=True)
class Principal:
    """Admitted current-admin identity and auth generation — never a bearer token."""

    user_id: int
    username: str
    auth_version: int


@dataclass(frozen=True)
class Policy:
    schedule_enabled: bool = True
    schedule_time: str = "02:00"
    age_enabled: bool = True
    age_days: int = 30
    size_enabled: bool = False
    size_bytes: int | None = None

    def with_changes(self, **changes: object) -> "Policy":
        return replace(self, **changes)

    def validate(self) -> None:
        _validate_policy(self)


@dataclass(frozen=True)
class PolicyState:
    generation: int
    policy: Policy


@dataclass(frozen=True)
class DueProvenance:
    zone: str
    offset_minutes: int
    time: str


@dataclass(frozen=True)
class DueRecord:
    local_date: str
    run_id: str
    zone: str
    offset_minutes: int
    time: str
    attempts: int


@dataclass(frozen=True)
class ManualClaim:
    run_id: str
    replayed: bool


@dataclass(frozen=True)
class RunView:
    run_id: str
    origin: str
    status: str
    actor_user_id: int | None
    actor_username: str | None
    auth_version: int | None
    created_at: str
    capture_started_at: str | None
    capture_completed_at: str | None
    completed_at: str | None
    set_id: str | None
    error_code: str | None
    error_detail: str | None


@dataclass(frozen=True)
class OperationOwner:
    kind: str
    run_id: str


@dataclass(frozen=True)
class SetPage:
    items: tuple[SetDescriptor, ...]
    total: int
    page: int
    limit: int


@dataclass(frozen=True)
class RunPage:
    items: tuple[RunView, ...]
    total: int
    page: int
    limit: int


def _validate_policy(policy: Policy) -> None:
    if not isinstance(policy, Policy):
        raise _invalid()
    if policy.schedule_time is None or not isinstance(policy.schedule_time, str):
        raise _invalid("备份计划时间不合法")
    parts = policy.schedule_time.split(":")
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        raise _invalid("备份计划时间必须为 HH:MM")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise _invalid("备份计划时间超出范围")
    if type(policy.age_days) is not int or policy.age_days <= 0:
        raise _invalid("按年龄保留必须为正整数天数")
    if policy.size_bytes is not None and (type(policy.size_bytes) is not int or policy.size_bytes <= 0):
        raise _invalid("容量上限必须为正整数字节")
    if policy.size_enabled and policy.size_bytes is None:
        raise _invalid("启用容量规则时必须指定字节数")


class ControlStore:
    """Durable external control catalog bound to one validated private root."""

    def __init__(self, config: AppConfig) -> None:
        self._config = config
        root = Path(os.path.abspath(config.system_backup_root))
        self.path = root / "control.sqlite3"
        self._root = root
        # Identities recorded at initialization; every later access re-checks them.
        self._root_identity: tuple[int, int] | None = None
        self._file_identity: tuple[int, int] | None = None
        # Held for the store lifetime so the validated control-file inode number cannot
        # be reused by an unlink-then-recreate swap.
        self._guard_fd: int | None = None
        self._init_lock = threading.Lock()
        self._initialized = False
        self._closed = False

    def close(self) -> None:
        """Release the held control-file descriptor and permanently close this store.

        Terminal: once closed, every later access fails closed instead of silently
        reopening the store and dropping the identity guard. Idempotent.
        """
        guard = self._guard_fd
        self._guard_fd = None
        self._closed = True
        if guard is not None:
            try:
                os.close(guard)
            except OSError:
                pass

    def _assert_open(self) -> None:
        if self._closed:
            raise _store_invalid()

    # --- connection -------------------------------------------------------

    @contextmanager
    def _connect(self, *, write: bool) -> Iterator[sqlite3.Connection]:
        self._assert_open()
        try:
            with storage.pinned_control_database(
                self._root,
                expected_root_identity=self._root_identity,
                expected_file_identity=self._file_identity,
            ) as pinned:
                connection = sqlite3.connect(pinned.path, timeout=10.0, isolation_level=None)
                try:
                    connection.row_factory = sqlite3.Row
                    connection.execute("PRAGMA journal_mode = WAL")
                    connection.execute("PRAGMA synchronous = FULL")
                    connection.execute("PRAGMA foreign_keys = ON")
                    connection.execute("PRAGMA busy_timeout = 10000")
                    if connection.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
                        raise sqlite3.OperationalError("journal_mode")
                    if int(connection.execute("PRAGMA synchronous").fetchone()[0]) != 2:
                        raise sqlite3.OperationalError("synchronous")
                    connection.executescript("BEGIN IMMEDIATE;" if write else "BEGIN;")
                    try:
                        yield connection
                    except BaseException:
                        connection.execute("ROLLBACK")
                        raise
                    connection.execute("COMMIT")
                finally:
                    connection.close()
        except sqlite3.Error as exc:
            raise _store_invalid() from exc

    def initialize(self) -> None:
        """Create the external control schema and the default policy singleton (idempotent).

        The validated private root and control-file identity are established BEFORE any
        write; every later access re-validates the trusted ancestor chain, root and
        control-file identity through a pinned directory handle, so a static substitution
        present at access time is refused before SQLite opens anything. This is not an
        inode binding against a concurrent same-UID/root swap after the check.
        """
        with self._init_lock:
            self._assert_open()
            try:
                if self._root_identity is None:
                    root = storage.backup_root(self._config)
                    if root != self._root:
                        raise _store_invalid()
                with storage.pinned_control_database(
                    self._root,
                    expected_root_identity=self._root_identity,
                    expected_file_identity=self._file_identity,
                    create=True,
                ) as pinned:
                    connection = sqlite3.connect(pinned.path, timeout=10.0, isolation_level=None)
                    try:
                        connection.execute("PRAGMA journal_mode = WAL")
                        connection.execute("PRAGMA synchronous = FULL")
                        if connection.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
                            raise sqlite3.OperationalError("journal_mode")
                        if int(connection.execute("PRAGMA synchronous").fetchone()[0]) != 2:
                            raise sqlite3.OperationalError("synchronous")
                        connection.executescript(_SCHEMA)
                        connection.execute(
                            "INSERT OR IGNORE INTO policy"
                            "(id,generation,schedule_enabled,schedule_time,age_enabled,age_days,size_enabled,size_bytes)"
                            " VALUES(1,0,1,'02:00',1,30,0,NULL)"
                        )
                    finally:
                        connection.close()
                    self._root_identity = pinned.root_identity
                    self._file_identity = pinned.file_identity
                    if self._guard_fd is None:
                        self._guard_fd = os.dup(pinned.fd)
            except SystemBackupError:
                raise
            except (OSError, ValueError, sqlite3.Error) as exc:
                raise _store_invalid() from exc
            self._initialized = True

    def _ensure(self) -> None:
        if not self._initialized:
            self.initialize()

    # --- recovery generation binding --------------------------------------

    def _recovery_epoch_in(self, connection: sqlite3.Connection) -> str | None:
        """Active recovery generation, or None without the table or while its counter is 0.

        Reads only ``sqlite_master`` and the generation row; never creates or repairs.
        A table without its row, a malformed generation or a bad counter is invalid storage.
        """
        present = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='recovery_generation'"
        ).fetchone()
        if present is None:
            return None
        row = connection.execute(
            "SELECT active_generation, active_counter FROM recovery_generation WHERE id = 1"
        ).fetchone()
        if row is None:
            raise _store_invalid()
        generation = row["active_generation"]
        counter = row["active_counter"]
        if not _valid_generation(generation):
            raise _store_invalid()
        if type(counter) is not int or counter < 0:
            raise _store_invalid()
        if counter == 0:
            return None
        return generation

    def recovery_epoch(self) -> str | None:
        self._ensure()
        with self._connect(write=False) as connection:
            return self._recovery_epoch_in(connection)

    # --- policy -----------------------------------------------------------

    def _read_policy(self, connection: sqlite3.Connection) -> PolicyState:
        row = connection.execute("SELECT * FROM policy WHERE id = 1").fetchone()
        if row is None:
            raise _store_invalid()
        policy = Policy(
            schedule_enabled=bool(row["schedule_enabled"]),
            schedule_time=row["schedule_time"],
            age_enabled=bool(row["age_enabled"]),
            age_days=row["age_days"],
            size_enabled=bool(row["size_enabled"]),
            size_bytes=row["size_bytes"],
        )
        return PolicyState(generation=row["generation"], policy=policy)

    def get_policy(self) -> PolicyState:
        self._ensure()
        with self._connect(write=False) as connection:
            return self._read_policy(connection)

    def save_policy(self, *, expected_generation: int, policy: Policy) -> PolicyState:
        """Compare-and-set the policy on ``expected_generation``; never rewind."""
        self._ensure()
        _validate_policy(policy)
        with self._connect(write=True) as connection:
            current = self._read_policy(connection)
            if current.generation != expected_generation or expected_generation < current.generation:
                raise SystemBackupError(SYSTEM_BACKUP_STALE_STATE, "备份策略已变化，请重新获取后再保存", 409)
            connection.execute(
                "UPDATE policy SET generation=?, schedule_enabled=?, schedule_time=?, age_enabled=?,"
                " age_days=?, size_enabled=?, size_bytes=? WHERE id=1",
                (
                    current.generation + 1,
                    int(policy.schedule_enabled),
                    policy.schedule_time,
                    int(policy.age_enabled),
                    policy.age_days,
                    int(policy.size_enabled),
                    policy.size_bytes,
                ),
            )
            return PolicyState(generation=current.generation + 1, policy=policy)

    # --- runs / ownership -------------------------------------------------

    def _row_to_run(self, row: sqlite3.Row) -> RunView:
        return RunView(
            run_id=row["run_id"],
            origin=row["origin"],
            status=row["status"],
            actor_user_id=row["actor_user_id"],
            actor_username=row["actor_username"],
            auth_version=row["auth_version"],
            created_at=row["created_at"],
            capture_started_at=row["capture_started_at"],
            capture_completed_at=row["capture_completed_at"],
            completed_at=row["completed_at"],
            set_id=row["set_id"],
            error_code=row["error_code"],
            error_detail=row["error_detail"],
        )

    def get_run(self, run_id: str) -> RunView:
        self._ensure()
        with self._connect(write=False) as connection:
            row = connection.execute("SELECT * FROM run WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            raise SystemBackupError(SYSTEM_BACKUP_NOT_FOUND, "备份任务不存在", 404)
        return self._row_to_run(row)

    def list_runs(self, *, page: int, limit: int) -> RunPage:
        self._ensure()
        if page < 1 or not 1 <= limit <= 100:
            raise _invalid("分页参数不合法")
        offset = (page - 1) * limit
        with self._connect(write=False) as connection:
            total = connection.execute("SELECT COUNT(*) AS n FROM run").fetchone()["n"]
            rows = connection.execute(
                "SELECT * FROM run ORDER BY created_at DESC, run_id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        return RunPage(
            items=tuple(self._row_to_run(row) for row in rows),
            total=total,
            page=page,
            limit=limit,
        )

    def _active_owner(self, connection: sqlite3.Connection) -> tuple[str, str] | None:
        row = connection.execute("SELECT kind, run_id FROM owner WHERE id = 1").fetchone()
        return None if row is None else (row["kind"], row["run_id"])

    def _claim_owner(self, connection: sqlite3.Connection, *, kind: str, run_id: str) -> None:
        """Set the ONE total owner; refuse a different live owner transactionally."""
        claim_owner_row(connection, kind=kind, run_id=run_id)

    def acquire_active_owner(self, owner: OperationOwner) -> None:
        """Claim the single active full/C8 operation owner; refuse any different live owner.

        Full runs and the future C8 restore share one durable slot, so a restore owner
        blocks a new full run and vice versa. Re-acquiring the exact same owner is an
        idempotent replay.
        """
        self._ensure()
        if not isinstance(owner, OperationOwner) or owner.kind not in _OWNER_KINDS or not owner.run_id:
            raise _invalid()
        with self._connect(write=True) as connection:
            self._claim_owner(connection, kind=owner.kind, run_id=owner.run_id)

    def release_active_owner(self, run_id: str) -> bool:
        """Release the owner only if ``run_id`` owns it; return whether it was released."""
        self._ensure()
        with self._connect(write=True) as connection:
            existing = self._active_owner(connection)
            if existing is None or existing[1] != run_id:
                return False
            connection.execute("DELETE FROM owner WHERE id = 1 AND run_id = ?", (run_id,))
            return True

    # --- manual claims ----------------------------------------------------

    def claim_manual(self, actor: Principal, *, request_id: str, input_hash: str) -> ManualClaim:
        """Durably bind (actor, request_id, input_hash) to one run; replay or conflict."""
        self._ensure()
        if not isinstance(actor, Principal) or not request_id or not input_hash:
            raise _invalid()
        with self._connect(write=True) as connection:
            epoch = self._recovery_epoch_in(connection)
            stored_hash = input_hash if epoch is None else _epoch_material(epoch, input_hash)
            existing = connection.execute(
                "SELECT * FROM run WHERE origin='manual' AND actor_username=? AND request_id=?",
                (actor.username, request_id),
            ).fetchone()
            if existing is not None:
                if existing["input_hash"] != stored_hash:
                    raise SystemBackupError(
                        SYSTEM_BACKUP_REQUEST_CONFLICT, "相同请求号的输入已变化，请使用新的请求号", 409
                    )
                return ManualClaim(run_id=existing["run_id"], replayed=True)
            if self._active_owner(connection) is not None:
                raise _busy()
            run_id = os.urandom(16).hex()
            connection.execute(
                "INSERT INTO run(run_id,origin,status,actor_user_id,actor_username,auth_version,"
                "request_id,input_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    run_id,
                    "manual",
                    "accepted",
                    actor.user_id,
                    actor.username,
                    actor.auth_version,
                    request_id,
                    stored_hash,
                    _now(),
                ),
            )
            self._claim_owner(connection, kind="full", run_id=run_id)
            return ManualClaim(run_id=run_id, replayed=False)

    def find_by_request(self, actor: Principal, request_id: str) -> RunView | None:
        self._ensure()
        with self._connect(write=False) as connection:
            row = connection.execute(
                "SELECT * FROM run WHERE origin='manual' AND actor_username=? AND request_id=?",
                (actor.username, request_id),
            ).fetchone()
        return None if row is None else self._row_to_run(row)

    # --- phase transitions ------------------------------------------------

    def transition(
        self,
        run_id: str,
        *,
        to: str,
        set_id: str | None = None,
        error_code: str | None = None,
        error_detail: str | None = None,
    ) -> RunView:
        self._ensure()
        if to not in _STATUS_ORDER:
            raise _invalid("未知的备份状态")
        with self._connect(write=True) as connection:
            row = connection.execute("SELECT * FROM run WHERE run_id = ?", (run_id,)).fetchone()
            if row is None:
                raise SystemBackupError(SYSTEM_BACKUP_NOT_FOUND, "备份任务不存在", 404)
            current = row["status"]
            if current in _TERMINAL:
                raise SystemBackupError(SYSTEM_BACKUP_STALE_STATE, "备份任务已结束，状态不可再变更", 409)
            if to not in _ALLOWED_FORWARD.get(current, set()):
                raise SystemBackupError(SYSTEM_BACKUP_STALE_STATE, "备份状态转换不合法", 409)
            assignments = ["status = ?"]
            values: list[object] = [to]
            if to == "capturing":
                assignments.append("capture_started_at = ?")
                values.append(_now())
            elif to == "rendering":
                assignments.append("capture_completed_at = ?")
                values.append(_now())
            if set_id is not None:
                assignments.append("set_id = ?")
                values.append(set_id)
            if error_code is not None:
                assignments.append("error_code = ?")
                values.append(error_code)
            if error_detail is not None:
                assignments.append("error_detail = ?")
                values.append(error_detail)
            if to in _TERMINAL:
                assignments.append("completed_at = ?")
                values.append(_now())
            values.append(run_id)
            connection.execute(f"UPDATE run SET {', '.join(assignments)} WHERE run_id = ?", values)
            if to in _TERMINAL:
                connection.execute("DELETE FROM owner WHERE run_id = ?", (run_id,))
            updated = connection.execute("SELECT * FROM run WHERE run_id = ?", (run_id,)).fetchone()
            return self._row_to_run(updated)

    # --- due-date identity ------------------------------------------------

    def claim_due(self, *, local_date: str, provenance: DueProvenance) -> RunView | None:
        """Claim the durable per-date scheduled identity exactly once; None if already claimed."""
        self._ensure()
        if not isinstance(provenance, DueProvenance) or not local_date:
            raise _invalid()
        with self._connect(write=True) as connection:
            if connection.execute("SELECT 1 FROM due WHERE local_date = ?", (local_date,)).fetchone():
                return None
            if self._active_owner(connection) is not None:
                raise _busy()
            run_id = os.urandom(16).hex()
            connection.execute(
                "INSERT INTO run(run_id,origin,status,request_id,input_hash,created_at)"
                " VALUES(?, 'scheduled', 'accepted', NULL, ?, ?)",
                (run_id, provenance.zone, _now()),
            )
            connection.execute(
                "INSERT INTO due(local_date,run_id,zone,offset_minutes,time,attempts,created_at) VALUES(?,?,?,?,?,1,?)",
                (local_date, run_id, provenance.zone, provenance.offset_minutes, provenance.time, _now()),
            )
            self._claim_owner(connection, kind="full", run_id=run_id)
            row = connection.execute("SELECT * FROM run WHERE run_id = ?", (run_id,)).fetchone()
            return self._row_to_run(row)

    def claim_due_retry(self, *, local_date: str) -> RunView | None:
        """Record one bounded retry attempt for a due date whose previous run failed."""
        self._ensure()
        with self._connect(write=True) as connection:
            due = connection.execute("SELECT * FROM due WHERE local_date = ?", (local_date,)).fetchone()
            if due is None or due["attempts"] >= 3:
                return None
            if self._active_owner(connection) is not None:
                raise _busy()
            run_id = os.urandom(16).hex()
            connection.execute(
                "INSERT INTO run(run_id,origin,status,request_id,input_hash,created_at)"
                " VALUES(?, 'scheduled', 'accepted', NULL, ?, ?)",
                (run_id, due["zone"], _now()),
            )
            connection.execute(
                "UPDATE due SET run_id = ?, attempts = attempts + 1 WHERE local_date = ?",
                (run_id, local_date),
            )
            self._claim_owner(connection, kind="full", run_id=run_id)
            row = connection.execute("SELECT * FROM run WHERE run_id = ?", (run_id,)).fetchone()
            return self._row_to_run(row)

    def attempts_for(self, local_date: str) -> int:
        self._ensure()
        with self._connect(write=False) as connection:
            row = connection.execute("SELECT attempts FROM due WHERE local_date = ?", (local_date,)).fetchone()
        return 0 if row is None else row["attempts"]

    def get_last_due(self) -> DueRecord | None:
        self._ensure()
        with self._connect(write=False) as connection:
            row = connection.execute("SELECT * FROM due ORDER BY local_date DESC LIMIT 1").fetchone()
        if row is None:
            return None
        return DueRecord(
            local_date=row["local_date"],
            run_id=row["run_id"],
            zone=row["zone"],
            offset_minutes=row["offset_minutes"],
            time=row["time"],
            attempts=row["attempts"],
        )

    # --- sets / pins / tombstones ----------------------------------------

    def _descriptor(self, row: sqlite3.Row) -> SetDescriptor:
        return SetDescriptor(
            set_id=row["set_id"],
            run_id=row["run_id"],
            origin=row["origin"],
            captured_at=row["captured_at"],
            completed_at=row["completed_at"],
            byte_count=row["byte_count"],
            project_count=row["project_count"],
            active_project_count=row["active_project_count"],
            manifest_sha256=row["manifest_sha256"],
            usable=bool(row["usable"]),
        )

    def register_set(self, descriptor: SetDescriptor) -> None:
        self._ensure()
        if not isinstance(descriptor, SetDescriptor):
            raise _invalid()
        with self._connect(write=True) as connection:
            connection.execute(
                "INSERT INTO set_catalog(set_id,run_id,origin,captured_at,completed_at,byte_count,"
                "project_count,active_project_count,manifest_sha256,usable)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    descriptor.set_id,
                    descriptor.run_id,
                    descriptor.origin,
                    descriptor.captured_at,
                    descriptor.completed_at,
                    descriptor.byte_count,
                    descriptor.project_count,
                    descriptor.active_project_count,
                    descriptor.manifest_sha256,
                    int(descriptor.usable),
                ),
            )

    def list_sets(self, *, page: int, limit: int) -> SetPage:
        self._ensure()
        if page < 1 or not 1 <= limit <= 100:
            raise _invalid("分页参数不合法")
        offset = (page - 1) * limit
        with self._connect(write=False) as connection:
            total = connection.execute("SELECT COUNT(*) AS n FROM set_catalog").fetchone()["n"]
            rows = connection.execute(
                "SELECT * FROM set_catalog ORDER BY captured_at DESC, set_id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        return SetPage(
            items=tuple(self._descriptor(row) for row in rows),
            total=total,
            page=page,
            limit=limit,
        )

    def latest_usable_set(self) -> SetDescriptor | None:
        self._ensure()
        with self._connect(write=False) as connection:
            row = connection.execute(
                "SELECT * FROM set_catalog WHERE usable = 1 ORDER BY completed_at DESC, set_id DESC LIMIT 1"
            ).fetchone()
        return None if row is None else self._descriptor(row)

    def is_pinned(self, set_id: str) -> bool:
        self._ensure()
        with self._connect(write=False) as connection:
            return connection.execute("SELECT 1 FROM pin WHERE set_id = ? LIMIT 1", (set_id,)).fetchone() is not None

    def has_expired_recovery_review(self) -> bool:
        self._ensure()
        with self._connect(write=False) as connection:
            known = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'recovery_review'"
            ).fetchone()
            return (
                known is not None
                and connection.execute(
                    "SELECT 1 FROM recovery_review WHERE expires_at <= ? LIMIT 1", (_now(),)
                ).fetchone()
                is not None
            )

    def pin_set(self, set_id: str, *, purpose: str) -> int:
        self._ensure()
        with self._connect(write=True) as connection:
            return insert_pin_row(connection, set_id=set_id, purpose=purpose, created_at=_now())

    def release_pin(self, pin_id: int) -> None:
        self._ensure()
        with self._connect(write=True) as connection:
            connection.execute("DELETE FROM pin WHERE pin_id = ?", (pin_id,))

    def release_pins_with_purpose(self, purpose: str) -> int:
        """Delete every pin with one exact purpose; return how many rows were removed."""
        self._ensure()
        with self._connect(write=True) as connection:
            cursor = connection.execute("DELETE FROM pin WHERE purpose = ?", (purpose,))
            return int(cursor.rowcount)

    def tombstone_set(self, set_id: str) -> None:
        """Tombstone the catalog row before an exact safe unlink; the set is no longer listed."""
        self._ensure()
        with self._connect(write=True) as connection:
            if connection.execute("SELECT 1 FROM pin WHERE set_id = ?", (set_id,)).fetchone() is not None:
                raise SystemBackupError("SYSTEM_BACKUP_PROTECTED", "备份集仍被引用，不能删除", 409)
            connection.execute("DELETE FROM set_catalog WHERE set_id = ?", (set_id,))
            connection.execute(
                "INSERT OR IGNORE INTO tombstone(set_id, created_at, residual_bytes) VALUES(?,?,NULL)",
                (set_id, _now()),
            )

    def pending_tombstones(self) -> tuple[str, ...]:
        self._ensure()
        with self._connect(write=False) as connection:
            rows = connection.execute("SELECT set_id FROM tombstone WHERE residual_bytes IS NULL").fetchall()
        return tuple(row["set_id"] for row in rows)

    def positive_tombstone_residuals(self) -> tuple[tuple[str, int], ...]:
        self._ensure()
        with self._connect(write=False) as connection:
            rows = connection.execute(
                "SELECT set_id, residual_bytes FROM tombstone WHERE residual_bytes > 0 ORDER BY set_id"
            ).fetchall()
        return tuple((row["set_id"], int(row["residual_bytes"])) for row in rows)

    def reconcile_tombstone(self, set_id: str, *, residual_bytes: int) -> None:
        self._ensure()
        if type(residual_bytes) is not int or residual_bytes < 0:
            raise _invalid()
        with self._connect(write=True) as connection:
            connection.execute("UPDATE tombstone SET residual_bytes = ? WHERE set_id = ?", (residual_bytes, set_id))
