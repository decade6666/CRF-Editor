"""C8 K2: prove an interrupted rollback before the live database is opened again.

The rollback changes the previous database in one SQLite transaction. When the
process dies there, SQLite's own journal or WAL stays beside the live database.
This module checks those files without SQLite, lets SQLite recover a private
copy, and compares the copy with the verified protection of the same request.
The live files are only read.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import stat
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import zip_longest
from pathlib import Path
from typing import Any, Iterator, Mapping

from src.config import AppConfig
from src.services import system_backup_storage as backup_storage
from src.services.design_revision_service import ActivationPlan
from src.services.system_backup_errors import SystemBackupError
from src.services.system_backup_types import MAX_DB_BYTES
from src.services.system_recovery_errors import (
    SYSTEM_RECOVERY_INTEGRITY_FAILED,
    SYSTEM_RECOVERY_STORAGE_INVALID,
    SystemRecoveryError,
)
from src.services.system_recovery_storage import (
    WorkGuard,
    _cancelled,
    copy_file_verified,
    ensure_private_dir,
    hash_file_stream,
    sidecar_directory,
)

logger = logging.getLogger("src.services.system_recovery_rollback_proof")

_COPY_NAME = "database.sqlite3"
_SUFFIXES = ("-wal", "-shm", "-journal")
_MODE_SUFFIXES = {b"\x01\x01": {"-journal"}, b"\x02\x02": {"-wal", "-shm"}}
_JOURNAL_MAGIC = bytes.fromhex("d9d505f920a163d7")
_WAL_MAGICS = (bytes.fromhex("377f0682"), bytes.fromhex("377f0683"))
_WAL_VERSION = 3007000
_ROW_CHECK_INTERVAL = 1000
_STATE_TABLE, _CREDENTIAL_TABLE = "project_design_state", "agent_credential"
_TRANSFORMED = {_STATE_TABLE: ("incarnation", "revision"), _CREDENTIAL_TABLE: ("revoked",)}


class _Text(bytes):
    """Raw text bytes: also compares invalid UTF-8 and stays distinct from a blob."""


@dataclass(frozen=True)
class RollbackMatch:
    """Every other row equals the protection; the transformed columns match one side as a whole."""

    previous: bool
    planned: bool


def _integrity(detail: str) -> SystemRecoveryError:
    return SystemRecoveryError(SYSTEM_RECOVERY_INTEGRITY_FAILED, detail, 409)


def _edges(path: Path, head: int) -> tuple[int, bytes, bytes]:
    """Size, first ``head`` bytes and last 8 bytes of one regular file, without following links."""
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(descriptor, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise _integrity("回滚数据库文件不合法")
            first = handle.read(head)
            handle.seek(max(0, info.st_size - 8))
            return info.st_size, first, handle.read(8)
    except OSError as exc:
        raise _integrity("回滚数据库文件不可读取") from exc


def _is_own_wal(size: int, head: bytes, page_size: int) -> bool:
    if size == 0:
        return True
    return (
        size >= 32
        and head[:4] in _WAL_MAGICS
        and int.from_bytes(head[4:8], "big") == _WAL_VERSION
        and int.from_bytes(head[8:12], "big") == page_size
    )


def _is_own_journal(size: int, head: bytes, tail: bytes, page_size: int) -> bool:
    if size == 0:
        return True
    # SQLite leaves the magic and the record count zero until the journal is synced.
    started = head[:8] == _JOURNAL_MAGIC or head[:12] == bytes(12)
    # A trailing magic names a super-journal, which would pull in another file.
    return size >= 28 and started and tail != _JOURNAL_MAGIC and int.from_bytes(head[24:28], "big") == page_size


def check_interrupted_files(live_db: Path, recorded: Mapping[str, str], guard: WorkGuard) -> int:
    """Refuse files an interrupted SQLite transaction cannot leave; return the scratch bytes needed."""
    guard.check()
    size, head, _tail = _edges(live_db, 100)
    allowed = _MODE_SUFFIXES.get(head[18:20])
    if head[:16] != b"SQLite format 3\x00" or allowed is None:
        raise _integrity("回滚数据库文件头不合法")
    page_size = int.from_bytes(head[16:18], "big")
    page_size = 65536 if page_size == 1 else page_size
    needed = size
    for suffix in _SUFFIXES:
        path = Path(f"{live_db}{suffix}")
        if not os.path.lexists(path):
            continue
        size, head, tail = _edges(path, 32)
        own = suffix in allowed and (
            suffix == "-shm"
            or (suffix == "-wal" and _is_own_wal(size, head, page_size))
            or (suffix == "-journal" and _is_own_journal(size, head, tail, page_size))
        )
        if not own and _digest(path, guard)[0] != recorded.get(suffix):
            logger.warning("interrupted rollback refused: foreign_companion %s", suffix)
            raise _integrity("回滚数据库伴随文件不是本次事务留下的")
        # Recovery can append every WAL page to the copy once more.
        needed += size * 2
    return needed


def _digest(path: Path, guard: WorkGuard) -> tuple[str, int]:
    return hash_file_stream(path, max_bytes=MAX_DB_BYTES, deadline=guard.deadline, stop=guard.stop, clock=guard.clock)


def _copy_names() -> list[str]:
    return [_COPY_NAME, *(f"{_COPY_NAME}{suffix}" for suffix in _SUFFIXES)]


def discard_private_copy(config: AppConfig, request_id: str) -> None:
    """Remove the database copy that a killed proof of this request left behind."""
    root = sidecar_directory(config, "scratch")
    if not os.path.lexists(root / request_id):
        return
    try:
        backup_storage.remove_known_tree(root, request_id, known=_copy_names())
    except SystemBackupError as exc:
        raise SystemRecoveryError(SYSTEM_RECOVERY_STORAGE_INVALID, "回滚核对目录不可安全使用", 409) from exc


@contextmanager
def _private_copy(config: AppConfig, request_id: str, live_db: Path, guard: WorkGuard) -> Iterator[Path]:
    root = sidecar_directory(config, "scratch")
    directory = root / request_id
    discard_private_copy(config, request_id)
    try:
        ensure_private_dir(directory)
        try:
            # The shared-memory index is rebuilt by SQLite; copying it could hide committed pages.
            for suffix in ("", "-wal", "-journal"):
                source = Path(f"{live_db}{suffix}")
                if not os.path.lexists(source):
                    continue
                digest, size = _digest(source, guard)
                copy_file_verified(
                    source,
                    directory / f"{_COPY_NAME}{suffix}",
                    expected_sha256=digest,
                    expected_bytes=size,
                    max_bytes=MAX_DB_BYTES,
                    deadline=guard.deadline,
                    stop=guard.stop,
                    clock=guard.clock,
                )
            yield directory / _COPY_NAME
        finally:
            backup_storage.remove_known_tree(root, request_id, known=_copy_names())
    except SystemBackupError as exc:
        raise SystemRecoveryError(SYSTEM_RECOVERY_STORAGE_INVALID, "回滚核对目录不可安全使用", 409) from exc


def _typed(row: tuple[Any, ...]) -> tuple[Any, ...]:
    return tuple((type(value), value) for value in row)


def _compare_tables(connection: sqlite3.Connection, plan: ActivationPlan, guard: WorkGuard) -> RollbackMatch:
    schemas = [
        connection.execute(
            f"SELECT type, name, tbl_name, sql FROM {side}.sqlite_master ORDER BY type, name"  # noqa: S608
        ).fetchall()
        for side in ("main", "protection")
    ]
    if schemas[0] != schemas[1]:
        raise _integrity("回滚数据库结构与保护集不一致")
    for pragma in ("user_version", "application_id"):
        if len({connection.execute(f"PRAGMA {side}.{pragma}").fetchone()[0] for side in ("main", "protection")}) != 1:
            raise _integrity("回滚数据库标识与保护集不一致")
    states = {item.project_id: (_Text(item.incarnation.encode("ascii")), item.revision) for item in plan.states}
    previous = planned = True
    for name in [row[1].decode("utf-8") for row in schemas[0] if row[0] == b"table"]:
        quoted = '"' + name.replace('"', '""') + '"'
        columns = [row[1].decode("utf-8") for row in connection.execute(f"PRAGMA main.table_info({quoted})")]
        changed = [columns.index(column) + 1 for column in _TRANSFORMED.get(name, ())]
        cursors = [
            connection.execute(f"SELECT rowid, * FROM {side}.{quoted} ORDER BY rowid")  # noqa: S608
            for side in ("main", "protection")
        ]
        for number, (row, expected) in enumerate(zip_longest(*cursors)):
            if number % _ROW_CHECK_INTERVAL == 0:
                guard.check()
            if row is None or expected is None:
                raise _integrity("回滚数据库记录与保护集不一致")
            values = tuple(row[index] for index in changed)
            if _typed(row) != _typed(expected):
                previous = previous and not changed
                kept = list(row)
                for index in changed:
                    kept[index] = expected[index]
                if _typed(tuple(kept)) != _typed(expected):
                    raise _integrity("回滚数据库记录与保护集不一致")
            if name == _STATE_TABLE:
                key = row[columns.index("project_id") + 1]
                planned = planned and _typed(values) == _typed(states.get(key, ()))
            elif name == _CREDENTIAL_TABLE:
                planned = planned and _typed(values) == _typed((1,))
    return RollbackMatch(previous=previous, planned=planned)


def compare_with_protection(
    database: Path, protection_db: Path, plan: ActivationPlan, guard: WorkGuard, *, mode: str = "ro"
) -> RollbackMatch:
    """Compare every table of ``database`` with the protection; refuse any other difference."""

    def expired() -> int:
        try:
            guard.check()
        except SystemRecoveryError:
            return 1
        return 0

    guard.check()
    try:
        connection = sqlite3.connect(f"{database.as_uri()}?mode={mode}", uri=True, timeout=30.0, isolation_level=None)
        try:
            connection.text_factory = _Text
            connection.set_progress_handler(expired, 10000)
            connection.execute("ATTACH DATABASE ? AS protection", (f"{protection_db.as_uri()}?mode=ro",))
            return _compare_tables(connection, plan, guard)
        finally:
            connection.set_progress_handler(None, 0)
            connection.close()
    except sqlite3.Error as exc:
        if "interrupted" in str(exc).lower():
            raise _cancelled("回滚数据库核对被取消或超时") from exc
        raise _integrity("回滚数据库不可核对") from exc


def prove_interrupted_rollback(
    config: AppConfig, *, live_db: Path, protection_db: Path, plan: ActivationPlan, guard: WorkGuard
) -> None:
    """Accept the live files only when their recovered copy is the previous or the rolled-back state."""
    with _private_copy(config, plan.request_id, live_db, guard) as copied:
        match = compare_with_protection(copied, protection_db, plan, guard, mode="rw")
    if not match.previous and not match.planned:
        raise _integrity("回滚数据库状态既不是前态也不是已转换状态")
