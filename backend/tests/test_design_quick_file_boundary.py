"""Automatic quick-history capture and retention never create, change or remove files outside the database."""

from __future__ import annotations

import builtins
import hashlib
import io
import os
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from tests.quick_capture_helpers import (
    NOW,
    QuickDb,
    blob_encoded,
    current_encoded,
    insert_row,
    quick_db,  # noqa: F401
    rename_form,
    run_unit,
    side_files,
)

pytestmark = pytest.mark.integration
OLD = NOW - timedelta(days=30)


def _synthetic_folders(root: Path) -> None:
    """Synthetic upload, Logo and formal-history folders with nested files beside the database."""
    files = (
        (root / "uploads" / "docx_temp" / "synthetic.docx", b"SYNTHETIC-DOCX-UPLOAD"),
        (root / "uploads" / "uploads.txt", b"synthetic-uploads"),
        (root / "logos" / "project-1" / "synthetic-logo.png", b"\x89PNG\r\n\x1a\nSYNTHETIC-LOGO"),
        (root / "logos" / "logos.txt", b"synthetic-logos"),
        (root / "formal_history" / "project-1" / "ecrf" / "original.docx", b"SYNTHETIC-ECRF-ORIGINAL"),
        (root / "formal_history" / "formal_history.txt", b"synthetic-formal-history"),
    )
    for target, payload in files:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)


def _listing(root: Path, *, excluded: frozenset[Path] = frozenset()) -> dict[str, tuple[int, str]]:
    """Every directory and file below ``root`` with file size and SHA-256."""
    listing: dict[str, tuple[int, str]] = {}
    for path in sorted(root.rglob("*")):
        if path.resolve(strict=False) in excluded:
            continue
        relative = path.relative_to(root).as_posix()
        if path.is_dir():
            listing[relative] = (0, "dir")
        elif path.is_file():
            data = path.read_bytes()
            listing[relative] = (len(data), hashlib.sha256(data).hexdigest())
        else:
            listing[relative] = (-1, "other")
    return listing


class _FileWatcher:
    """Records every mutating filesystem call on a path outside the allowed database files."""

    def __init__(self, allowed: set[Path]) -> None:
        self.allowed = frozenset(path.resolve(strict=False) for path in allowed)
        self.events: list[tuple[str, str]] = []

    def record(self, operation: str, target: Any) -> None:
        if not isinstance(target, (str, os.PathLike)):
            return
        resolved = Path(os.fspath(target)).resolve(strict=False)
        if resolved in self.allowed:
            return
        self.events.append((operation, os.fspath(target)))

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        watcher = self
        real_remove = os.remove
        real_unlink = os.unlink
        real_rename = os.rename
        real_replace = os.replace
        real_rmtree = shutil.rmtree
        real_path_unlink = Path.unlink
        real_os_open = os.open
        real_open = builtins.open

        def remove(path: Any, *args: Any, **kwargs: Any) -> None:
            watcher.record("remove", path)
            real_remove(path, *args, **kwargs)

        def unlink(path: Any, *args: Any, **kwargs: Any) -> None:
            watcher.record("unlink", path)
            real_unlink(path, *args, **kwargs)

        def rename(src: Any, dst: Any, *args: Any, **kwargs: Any) -> None:
            watcher.record("rename", src)
            watcher.record("rename", dst)
            real_rename(src, dst, *args, **kwargs)

        def replace(src: Any, dst: Any, *args: Any, **kwargs: Any) -> None:
            watcher.record("replace", src)
            watcher.record("replace", dst)
            real_replace(src, dst, *args, **kwargs)

        def rmtree(path: Any, *args: Any, **kwargs: Any) -> None:
            watcher.record("rmtree", path)
            real_rmtree(path, *args, **kwargs)

        def path_unlink(self: Path, *args: Any, **kwargs: Any) -> None:
            watcher.record("path-unlink", self)
            real_path_unlink(self, *args, **kwargs)

        def os_open(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
            if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
                watcher.record("os-open", path)
            return real_os_open(path, flags, *args, **kwargs)

        def watched_open(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
            if isinstance(mode, str) and any(char in mode for char in "wax+"):
                watcher.record("open", file)
            return real_open(file, mode, *args, **kwargs)

        monkeypatch.setattr(os, "remove", remove)
        monkeypatch.setattr(os, "unlink", unlink)
        monkeypatch.setattr(os, "rename", rename)
        monkeypatch.setattr(os, "replace", replace)
        monkeypatch.setattr(shutil, "rmtree", rmtree)
        monkeypatch.setattr(Path, "unlink", path_unlink)
        monkeypatch.setattr(os, "open", os_open)
        monkeypatch.setattr(builtins, "open", watched_open)
        monkeypatch.setattr(io, "open", watched_open)


def _allowed(db: QuickDb) -> set[Path]:
    return {db.path, Path(f"{db.path}-wal"), Path(f"{db.path}-shm")}


@contextmanager
def _observed(db: QuickDb, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[_FileWatcher, dict[str, Any]]]:
    """Watch mutating calls and snapshot everything under the database folder except db/-wal/-shm."""
    allowed = _allowed(db)
    excluded = frozenset(path.resolve(strict=False) for path in allowed)
    before = _listing(db.path.parent, excluded=excluded)
    watcher = _FileWatcher(allowed)
    watcher.install(monkeypatch)
    yield watcher, before


def _assert_untouched(db: QuickDb, watcher: _FileWatcher, before: dict[str, Any]) -> None:
    allowed = _allowed(db)
    excluded = frozenset(path.resolve(strict=False) for path in allowed)
    assert watcher.events == []
    assert _listing(db.path.parent, excluded=excluded) == before


def test_should_not_touch_files_outside_the_database_during_capture_with_real_cleanup(
    quick_db: QuickDb,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _synthetic_folders(tmp_path)
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    rename_form(quick_db, "表单B")
    before_side_files = side_files(quick_db)

    with _observed(quick_db, monkeypatch) as (watcher, before):
        result = run_unit(quick_db)

    assert (result.capture_status, result.deleted_rows) == ("captured", 1)
    assert side_files(quick_db) == before_side_files
    _assert_untouched(quick_db, watcher, before)


def test_should_not_touch_files_outside_the_database_during_retention_only_cleanup(
    quick_db: QuickDb,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _synthetic_folders(tmp_path)
    insert_row(quick_db, blob_encoded(10), created_at=OLD)
    insert_row(quick_db, current_encoded(quick_db), created_at=NOW - timedelta(days=10))
    before_side_files = side_files(quick_db)

    with _observed(quick_db, monkeypatch) as (watcher, before):
        result = run_unit(quick_db)

    assert (result.capture_status, result.deleted_rows, result.cleanup_status) == (
        "unchanged",
        1,
        "cleanup_complete",
    )
    assert side_files(quick_db) == before_side_files
    _assert_untouched(quick_db, watcher, before)
