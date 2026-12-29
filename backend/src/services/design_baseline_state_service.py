"""Local immutable-history schema guards, separate from design invalidation."""

from __future__ import annotations

from contextlib import contextmanager
import threading
import time
from typing import Iterator

from sqlalchemy.engine import Engine

from src.services.design_snapshot_service import SnapshotError

HISTORY_PRIVATE_TABLES = (
    "design_quick_review",
    "design_restore_request",
    "design_quick_snapshot",
    "design_quick_status",
    "design_quick_safety_state",
    "design_baseline_artifact",
    "design_baseline_capture",
    "design_baseline",
)
HISTORY_TRIGGER_PREFIX = "crf_baseline_v1_"
RENDER_CONTRACT_VERSION = "frozen-word-v1"
_PROJECT_LOCK = threading.Lock()
_PROJECT_READERS: dict[int, int] = {}
_PROJECT_REMOVING: set[int] = set()
_PENDING_RESTORES: dict[int, int] = {}
MANUAL_SLOT_WAIT_SECONDS = 10.0
MAX_MANUAL_WAITERS = 4
YIELD_TO_MANUAL_STOP_POLL_SECONDS = 0.25
_HEAVY_CONDITION = threading.Condition()
_HEAVY_BUSY = False
_HEAVY_WAITERS = 0


def _busy() -> SnapshotError:
    return SnapshotError("项目留档正在读取、生成或清理，请稍后重试", "BASELINE_BUSY", 409)


@contextmanager
def project_history_access(project_id: int) -> Iterator[None]:
    with _PROJECT_LOCK:
        if project_id in _PROJECT_REMOVING:
            raise _busy()
        _PROJECT_READERS[project_id] = _PROJECT_READERS.get(project_id, 0) + 1
    try:
        yield
    finally:
        with _PROJECT_LOCK:
            remaining = _PROJECT_READERS[project_id] - 1
            if remaining:
                _PROJECT_READERS[project_id] = remaining
            else:
                del _PROJECT_READERS[project_id]


@contextmanager
def project_history_removal(project_id: int) -> Iterator[None]:
    with _PROJECT_LOCK:
        if project_id in _PROJECT_REMOVING or _PROJECT_READERS.get(project_id):
            raise _busy()
        _PROJECT_REMOVING.add(project_id)
    try:
        yield
    finally:
        with _PROJECT_LOCK:
            _PROJECT_REMOVING.remove(project_id)


@contextmanager
def pending_restore(project_id: int) -> Iterator[None]:
    """Mark an admitted restore from before its slot wait until its slot and lease are released."""
    with _PROJECT_LOCK:
        _PENDING_RESTORES[project_id] = _PENDING_RESTORES.get(project_id, 0) + 1
    try:
        yield
    finally:
        with _PROJECT_LOCK:
            remaining = _PENDING_RESTORES[project_id] - 1
            if remaining:
                _PENDING_RESTORES[project_id] = remaining
            else:
                del _PENDING_RESTORES[project_id]


def restore_is_pending(project_id: int) -> bool:
    with _PROJECT_LOCK:
        return project_id in _PENDING_RESTORES


def refuse_pending_restore() -> SnapshotError:
    """The lookup answer while an admitted restore could still commit: unconfirmed, never "not committed"."""
    return SnapshotError("恢复仍在等待或执行，结果尚未确认；请稍后再次查询", "BASELINE_BUSY", 409)


def _acquire_heavy_slot(wait_seconds: float) -> None:
    """Acquire the one process heavy slot; a bounded waiter cannot be overtaken by a nonblocking attempt."""
    global _HEAVY_BUSY, _HEAVY_WAITERS
    wait_seconds = max(wait_seconds, 0.0)
    deadline = time.monotonic() + wait_seconds
    with _HEAVY_CONDITION:
        if not _HEAVY_BUSY and _HEAVY_WAITERS == 0:
            _HEAVY_BUSY = True
            return
        if wait_seconds <= 0.0 or _HEAVY_WAITERS >= MAX_MANUAL_WAITERS:
            raise _busy()
        _HEAVY_WAITERS += 1
        _HEAVY_CONDITION.notify_all()
        try:
            while True:
                if not _HEAVY_BUSY:
                    _HEAVY_BUSY = True
                    return
                remaining = deadline - time.monotonic()
                if remaining <= 0.0:
                    raise _busy()
                _HEAVY_CONDITION.wait(remaining)
        finally:
            _HEAVY_WAITERS -= 1
            _HEAVY_CONDITION.notify_all()


def _release_heavy_slot() -> None:
    global _HEAVY_BUSY
    with _HEAVY_CONDITION:
        _HEAVY_BUSY = False
        _HEAVY_CONDITION.notify_all()


@contextmanager
def c6_heavy_slot(*, wait_seconds: float = 0.0) -> Iterator[None]:
    """One heavy C6 operation per process; wait_seconds=0 keeps the nonblocking refusal."""
    _acquire_heavy_slot(wait_seconds)
    try:
        yield
    finally:
        _release_heavy_slot()


def yield_to_manual(stop: threading.Event | None, *, timeout: float) -> bool:
    """Wait without holding anything until the slot is free and no restore is waiting.

    Returns whether the path is clear; False on stop or after the monotonic timeout.
    """
    deadline = time.monotonic() + max(timeout, 0.0)
    while True:
        if stop is not None and stop.is_set():
            return False
        with _HEAVY_CONDITION:
            if not _HEAVY_BUSY and _HEAVY_WAITERS == 0:
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0.0:
                return False
            _HEAVY_CONDITION.wait(min(remaining, YIELD_TO_MANUAL_STOP_POLL_SECONDS))


def initialize_design_baselines(engine: Engine) -> None:
    """Only online startup calls this; never initialize an external product DB."""
    guards = {
        "baseline_immutable": "BEFORE UPDATE ON design_baseline BEGIN SELECT RAISE(ABORT,'immutable baseline'); END",
        "artifact_immutable": "BEFORE UPDATE ON design_baseline_artifact BEGIN SELECT RAISE(ABORT,'immutable original'); END",
        "pair_required": (
            "BEFORE INSERT ON design_baseline WHEN "
            "EXISTS(SELECT 1 FROM design_baseline WHERE id=NEW.id) OR "
            "(SELECT COUNT(*) FROM design_baseline_artifact WHERE baseline_id=NEW.id)!=2 "
            "BEGIN SELECT RAISE(ABORT,'incomplete or existing baseline'); END"
        ),
        "artifact_closed": (
            "BEFORE INSERT ON design_baseline_artifact WHEN EXISTS(SELECT 1 FROM design_baseline WHERE id=NEW.baseline_id) "
            "BEGIN SELECT RAISE(ABORT,'completed original set'); END"
        ),
        "artifact_pair_delete": (
            "BEFORE DELETE ON design_baseline_artifact WHEN EXISTS(SELECT 1 FROM design_baseline WHERE id=OLD.baseline_id) "
            "BEGIN SELECT RAISE(ABORT,'delete whole baseline only'); END"
        ),
        "capture_binding": (
            "BEFORE UPDATE ON design_baseline_capture WHEN "
            + " OR ".join(
                f"OLD.{column} IS NOT NEW.{column}"
                for column in (
                    "id",
                    "project_id",
                    "actor_user_id",
                    "actor_username",
                    "request_id",
                    "input_hash",
                    "created_at",
                )
            )
            + " BEGIN SELECT RAISE(ABORT,'immutable capture binding'); END"
        ),
    }
    with engine.begin() as connection:
        for name, definition in guards.items():
            connection.exec_driver_sql(f'CREATE TRIGGER IF NOT EXISTS "{HISTORY_TRIGGER_PREFIX}{name}" {definition}')
