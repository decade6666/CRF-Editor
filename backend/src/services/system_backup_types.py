"""C7 immutable numeric/identity contracts shared by storage, manifest and control.

Values here are data, never authorization. ``BackupLimits`` carries the approved
safety envelope; tests inject small thresholds by constructing a tighter instance,
never by mutating a module global.
"""

from __future__ import annotations

from dataclasses import dataclass

MiB = 1024 * 1024
GiB = 1024 * 1024 * 1024

# Fixed, approved safety ceilings. These are reviewable bounds, not measured
# capacity. Exceeding any bound fails the whole run; nothing is silently dropped.
MAX_DB_BYTES = 8 * GiB
MAX_SET_BYTES = 16 * GiB
CAPTURE_DEADLINE_SECONDS = 600.0
RUN_DEADLINE_SECONDS = 21600.0
REMOVAL_WAIT_SECONDS = 2.0
MAX_FILES = 100000
MAX_ACTIVE_PROJECTS = 10000
MAX_MANIFEST_BYTES = 16 * MiB
# Transport adds a bounded header overhead over the payload envelope.
TRANSPORT_OVERHEAD_BYTES = 128 * MiB


@dataclass(frozen=True)
class BackupLimits:
    """Immutable envelope. Defaults match the approved design; injection is internal only."""

    max_db_bytes: int = MAX_DB_BYTES
    max_set_bytes: int = MAX_SET_BYTES
    capture_deadline_seconds: float = CAPTURE_DEADLINE_SECONDS
    run_deadline_seconds: float = RUN_DEADLINE_SECONDS
    removal_wait_seconds: float = REMOVAL_WAIT_SECONDS
    max_files: int = MAX_FILES
    max_active_projects: int = MAX_ACTIVE_PROJECTS
    max_manifest_bytes: int = MAX_MANIFEST_BYTES
    transport_overhead_bytes: int = TRANSPORT_OVERHEAD_BYTES

    def __post_init__(self) -> None:
        for name in (
            "max_db_bytes",
            "max_set_bytes",
            "max_files",
            "max_active_projects",
            "max_manifest_bytes",
            "transport_overhead_bytes",
        ):
            value = getattr(self, name)
            if type(value) is not int or value <= 0:
                raise ValueError(f"{name} 必须为正整数")
        for name in ("capture_deadline_seconds", "run_deadline_seconds", "removal_wait_seconds"):
            if not getattr(self, name) > 0:
                raise ValueError(f"{name} 必须为正数")


@dataclass(frozen=True)
class RunIdentity:
    """Stable request/input binding: the durable key a replay and lookup share."""

    run_id: str
    origin: str
    input_hash: str


@dataclass(frozen=True)
class SetDescriptor:
    """Normalized persisted set metadata. Timestamps are ISO8601 UTC ``Z`` strings."""

    set_id: str
    run_id: str
    origin: str
    captured_at: str
    completed_at: str
    byte_count: int
    project_count: int
    active_project_count: int
    manifest_sha256: str
    usable: bool
