"""C7A config: one external root property/env override, hermetic default, no new host limits."""

from __future__ import annotations

from pathlib import Path

import src.config as config_module
from src.config import AppConfig, DatabaseConfig, StorageConfig, load_config


def test_should_derive_default_root_from_db_path(tmp_path: Path) -> None:
    db = tmp_path / "data" / "crf_editor.db"
    cfg = AppConfig(database=DatabaseConfig(path=str(db)))
    assert Path(cfg.system_backup_root) == (db.parent / "system_backups").resolve()


def test_should_resolve_relative_backup_path_under_config_dir() -> None:
    cfg = AppConfig(
        database=DatabaseConfig(path="/tmp/x/crf.db"),
        storage=StorageConfig(system_backup_path="private/backups"),
    )
    assert Path(cfg.system_backup_root) == (config_module._CONFIG_DIR / "private/backups").resolve()


def test_should_resolve_absolute_backup_path_unchanged(tmp_path: Path) -> None:
    target = tmp_path / "abs" / "backups"
    cfg = AppConfig(
        database=DatabaseConfig(path="/tmp/x/crf.db"),
        storage=StorageConfig(system_backup_path=str(target)),
    )
    assert Path(cfg.system_backup_root) == target.resolve()


def test_should_expose_exactly_one_new_storage_env_override() -> None:
    assert config_module._ENV_OVERRIDE_MAP["CRF_STORAGE_SYSTEM_BACKUP_PATH"] == (
        "storage",
        "system_backup_path",
    )
    storage_keys = {name for name, path in config_module._ENV_OVERRIDE_MAP.items() if path[0] == "storage"}
    assert storage_keys == {
        "CRF_STORAGE_UPLOAD_PATH",
        "CRF_STORAGE_DESIGN_HISTORY_PATH",
        "CRF_STORAGE_SYSTEM_BACKUP_PATH",
    }


def test_env_override_applies(monkeypatch, tmp_path: Path) -> None:
    override = tmp_path / "env-backups"
    monkeypatch.setenv("CRF_STORAGE_SYSTEM_BACKUP_PATH", str(override))
    cfg = load_config()
    assert Path(cfg.system_backup_root) == override.resolve()


def test_empty_value_falls_back_to_db_default(tmp_path: Path) -> None:
    db = tmp_path / "crf_editor.db"
    cfg = AppConfig(database=DatabaseConfig(path=str(db)), storage=StorageConfig(system_backup_path=""))
    assert Path(cfg.system_backup_root) == (db.parent / "system_backups").resolve()
