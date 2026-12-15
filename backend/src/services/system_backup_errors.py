"""C7 private-control failure type: safe fixed code/detail/status, never raw paths or payloads."""

from __future__ import annotations

# Fixed safe error codes. D translates these into closed HTTP responses; A never
# attaches physical paths, environment contents, credentials or captured payloads.
SYSTEM_BACKUP_INVALID_INPUT = "SYSTEM_BACKUP_INVALID_INPUT"
SYSTEM_BACKUP_BUSY = "SYSTEM_BACKUP_BUSY"
SYSTEM_BACKUP_UNAVAILABLE = "SYSTEM_BACKUP_UNAVAILABLE"
SYSTEM_BACKUP_REQUEST_CONFLICT = "SYSTEM_BACKUP_REQUEST_CONFLICT"
SYSTEM_BACKUP_STALE_STATE = "SYSTEM_BACKUP_STALE_STATE"
SYSTEM_BACKUP_PREVIEW_EXPIRED = "SYSTEM_BACKUP_PREVIEW_EXPIRED"
SYSTEM_BACKUP_PREVIEW_MISMATCH = "SYSTEM_BACKUP_PREVIEW_MISMATCH"
SYSTEM_BACKUP_PROTECTED = "SYSTEM_BACKUP_PROTECTED"
SYSTEM_BACKUP_RESULT_CHANGED = "SYSTEM_BACKUP_RESULT_CHANGED"
SYSTEM_BACKUP_PREVIEW_LIMIT = "SYSTEM_BACKUP_PREVIEW_LIMIT"
SYSTEM_BACKUP_REQUEST_LIMIT = "SYSTEM_BACKUP_REQUEST_LIMIT"
SYSTEM_BACKUP_INTEGRITY_FAILED = "SYSTEM_BACKUP_INTEGRITY_FAILED"
SYSTEM_BACKUP_UNSUPPORTED = "SYSTEM_BACKUP_UNSUPPORTED"
SYSTEM_BACKUP_STORAGE_FULL = "SYSTEM_BACKUP_STORAGE_FULL"
SYSTEM_BACKUP_STORAGE_INVALID = "SYSTEM_BACKUP_STORAGE_INVALID"
SYSTEM_BACKUP_NOT_FOUND = "SYSTEM_BACKUP_NOT_FOUND"
SYSTEM_BACKUP_INTERNAL = "SYSTEM_BACKUP_INTERNAL"


class SystemBackupError(Exception):
    """A safe, closed domain failure.

    ``code`` and ``detail`` are fixed allow-listed strings: callers may show them
    verbatim. Physical paths, environment values and captured bytes must never be
    placed in ``detail``; underlying exceptions are chained with ``from`` only at
    the boundary that has already sanitized this object.
    """

    def __init__(self, code: str, detail: str, status: int) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.status = status

    # SnapshotError / existing guards expose ``status_code``; mirror it so generic
    # router translation can read one attribute name without special-casing A.
    @property
    def status_code(self) -> int:
        return self.status
