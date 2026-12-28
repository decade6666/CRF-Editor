"""Synthetic helpers for C8 recovery control/generation tests (no real paths or credentials)."""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.config import AppConfig, DatabaseConfig, StorageConfig


class FakeClock:
    def __init__(self, start: datetime | None = None) -> None:
        self.now = start or datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now = self.now + timedelta(seconds=seconds)


def make_config(
    tmp_path: Path,
    *,
    db_dir: str = "data",
    backup_path: str | None = None,
    upload_path: Path | None = None,
    design_history_path: Path | None = None,
) -> AppConfig:
    """Build a synthetic AppConfig whose runtime roots stay inside ``tmp_path``."""
    upload = upload_path or (tmp_path / "uploads")
    storage_kwargs: dict[str, str] = {"upload_path": str(upload)}
    if backup_path is not None:
        storage_kwargs["system_backup_path"] = backup_path
    if design_history_path is not None:
        storage_kwargs["design_history_path"] = str(design_history_path)
    return AppConfig(
        database=DatabaseConfig(path=str(tmp_path / db_dir / "crf_editor.db")),
        storage=StorageConfig(**storage_kwargs),
    )


def prepare_private_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def write_sentinel_db(config: AppConfig, content: bytes = b"synthetic-business-db") -> Path:
    db_path = Path(config.db_path)
    prepare_private_dir(db_path.parent)
    db_path.write_bytes(content)
    os.chmod(db_path, 0o600)
    return db_path


def snapshot_tree(directory: Path) -> dict[str, tuple[bytes, int, int]]:
    result: dict[str, tuple[bytes, int, int]] = {}
    if not directory.exists():
        return result
    for entry in sorted(directory.iterdir()):
        info = entry.lstat()
        if entry.is_file() and not entry.is_symlink():
            result[entry.name] = (entry.read_bytes(), info.st_ino, info.st_nlink)
        else:
            result[entry.name] = (b"", info.st_ino, info.st_nlink)
    return result


def direct_control_connect(config: AppConfig) -> sqlite3.Connection:
    control_root = Path(os.path.abspath(config.system_backup_root))
    connection = sqlite3.connect(control_root / "control.sqlite3", timeout=10.0, isolation_level=None)
    connection.row_factory = sqlite3.Row
    return connection
