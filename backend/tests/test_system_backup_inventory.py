"""C7-C captured ownership inventory: explicit owners only, safe names, exact bytes, no scans."""

from __future__ import annotations

import hashlib
import sqlite3
import time
from pathlib import Path

import pytest

from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.services import system_backup_inventory as inventory
from src.services.system_backup_errors import SystemBackupError
from src.services.system_backup_types import BackupLimits


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _config(tmp_path: Path) -> AppConfig:
    return AppConfig(
        database=DatabaseConfig(path=str(tmp_path / "data" / "crf_editor.db")),
        storage=StorageConfig(
            upload_path=str(tmp_path / "uploads"),
            design_history_path=str(tmp_path / "design_history"),
        ),
    )


def _create_db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE project_design_state (project_id INTEGER PRIMARY KEY, incarnation TEXT NOT NULL, revision INTEGER NOT NULL);
        CREATE TABLE project (id INTEGER PRIMARY KEY, name TEXT NOT NULL, deleted_at TEXT, company_logo_path TEXT);
        CREATE TABLE organization_preset (id INTEGER PRIMARY KEY, logo_path TEXT);
        CREATE TABLE design_baseline (
            id TEXT PRIMARY KEY, storage_key TEXT NOT NULL, asset_hash TEXT, status TEXT NOT NULL, kind TEXT NOT NULL
        );
        CREATE TABLE design_baseline_artifact (
            baseline_id TEXT NOT NULL, kind TEXT NOT NULL, byte_count INTEGER NOT NULL, sha256 TEXT NOT NULL
        );
        """
    )
    return connection


def _open(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    return connection


def _add_project(connection: sqlite3.Connection, pid: int, *, logo: str | None = None, deleted: bool = False) -> None:
    connection.execute(
        "INSERT INTO project(id,name,deleted_at,company_logo_path) VALUES(?,?,?,?)",
        (pid, f"项目{pid}", "2026-01-01 00:00:00" if deleted else None, logo),
    )
    connection.execute(
        "INSERT INTO project_design_state(project_id,incarnation,revision) VALUES(?,?,0)",
        (pid, f"{pid:032x}"),
    )


def _write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _add_baseline(
    connection: sqlite3.Connection,
    tmp_path: Path,
    key: str,
    *,
    logo: bytes | None = None,
    tamper: bool = False,
) -> None:
    history = tmp_path / "design_history" / "objects" / key
    ecrf = b"ecrf-bytes"
    acrf = b"acrf-bytes"
    _write(history / "ecrf.docx", ecrf)
    _write(history / "acrf.docx", acrf)
    if logo is not None:
        _write(history / "logo.bitmap", logo)
    connection.execute(
        "INSERT INTO design_baseline(id,storage_key,asset_hash,status,kind) VALUES(?,?,?,?,?)",
        (
            f"{key}",
            key,
            _sha(logo) if logo is not None else None,
            "complete",
            "formal_pair",
        ),
    )
    connection.execute(
        "INSERT INTO design_baseline_artifact VALUES(?,?,?,?)",
        (key, "ecrf", len(ecrf), _sha(b"tampered" if tamper else ecrf)),
    )
    connection.execute(
        "INSERT INTO design_baseline_artifact VALUES(?,?,?,?)",
        (key, "acrf", len(acrf), _sha(acrf)),
    )


def _capture(tmp_path: Path, **kwargs) -> inventory.Inventory:
    db = tmp_path / "captured" / "main.sqlite3"
    return inventory.capture_inventory(db, _config(tmp_path), **kwargs)


@pytest.fixture
def populated(tmp_path: Path):
    uploads = tmp_path / "uploads"
    db = tmp_path / "captured" / "main.sqlite3"
    connection = _create_db(db)
    project_logo = b"\x89PNG\r\n\x1a\nproject"
    org_logo = b"\x89PNG\r\n\x1a\norg"
    _write(uploads / "logos" / "p1.png", project_logo)
    _write(uploads / "organization-logos" / "org.png", org_logo)
    _add_project(connection, 1, logo="p1.png")
    _add_project(connection, 2, deleted=True)
    _add_project(connection, 3, logo="p1.png")  # shared canonical reference
    connection.execute("INSERT INTO organization_preset(id,logo_path) VALUES(1,'org.png')")
    _add_baseline(connection, tmp_path, "a" * 32, logo=b"\x89PNG\r\n\x1a\nhistory")
    connection.commit()
    connection.close()
    return tmp_path


@pytest.mark.unit
def test_should_enumerate_only_explicit_owners_and_dedupe_shared_logo(populated: Path) -> None:
    result = _capture(populated)
    names = [item.logical_name for item in result.files]
    assert names == sorted(names)
    assert names == [
        "history/objects/" + "a" * 32 + "/acrf.docx",
        "history/objects/" + "a" * 32 + "/ecrf.docx",
        "history/objects/" + "a" * 32 + "/logo.bitmap",
        "logos/p1.png",
        "organization-logos/org.png",
    ]
    assert {project.project_id for project in result.projects} == {1, 2, 3}
    recycled = next(project for project in result.projects if project.project_id == 2)
    assert recycled.deleted is True
    assert recycled.incarnation == f"{2:032x}"


@pytest.mark.unit
def test_should_ignore_unreferenced_files_and_directories(populated: Path) -> None:
    _write(populated / "uploads" / "logos" / "orphan.png", b"orphan")
    _write(populated / "uploads" / "docx_temp" / "temp.docx", b"temp")
    result = _capture(populated)
    assert not any("orphan" in item.logical_name or "temp" in item.logical_name for item in result.files)


@pytest.mark.unit
def test_should_reject_missing_referenced_logo(populated: Path) -> None:
    (populated / "uploads" / "logos" / "p1.png").unlink()
    with pytest.raises(SystemBackupError):
        _capture(populated)


@pytest.mark.unit
@pytest.mark.parametrize("name", ["../escape.png", "sub/p.png", "logo.svg", "logo.xml", "logo.txt", ""])
def test_should_reject_unsafe_or_nonbitmap_logo_names(tmp_path: Path, name: str) -> None:
    connection = _create_db(tmp_path / "captured" / "main.sqlite3")
    _add_project(connection, 1, logo=name)
    connection.commit()
    connection.close()
    with pytest.raises(SystemBackupError):
        _capture(tmp_path)


@pytest.mark.unit
def test_should_reject_unknown_files_in_completed_object_directory(populated: Path) -> None:
    _write(populated / "design_history" / "objects" / ("a" * 32) / "extra.bin", b"unknown")
    with pytest.raises(SystemBackupError):
        _capture(populated)


@pytest.mark.unit
def test_should_reject_history_hash_mismatch(populated: Path) -> None:
    connection = _create_db(populated / "captured" / "main.sqlite3")
    connection.execute("DELETE FROM design_baseline")
    connection.execute("DELETE FROM design_baseline_artifact")
    _add_baseline(connection, populated, "b" * 32, tamper=True)
    connection.commit()
    connection.close()
    with pytest.raises(SystemBackupError):
        _capture(populated)


@pytest.mark.unit
def test_should_reject_logo_bitmap_without_declared_asset_hash(populated: Path) -> None:
    connection = _create_db(populated / "captured" / "main.sqlite3")
    connection.execute("DELETE FROM design_baseline")
    connection.execute("DELETE FROM design_baseline_artifact")
    _add_baseline(connection, populated, "c" * 32)
    _write(populated / "design_history" / "objects" / ("c" * 32) / "logo.bitmap", b"unexpected")
    connection.commit()
    connection.close()
    with pytest.raises(SystemBackupError):
        _capture(populated)


@pytest.mark.unit
def test_should_fail_at_exact_file_count_and_plus_one(populated: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    result = _capture(populated)
    exact = BackupLimits(max_files=len(result.files))
    assert len(_capture(populated, limits=exact).files) == len(result.files)
    tiny = BackupLimits(max_files=len(result.files) - 1)
    with pytest.raises(SystemBackupError):
        _capture(populated, limits=tiny)


@pytest.mark.unit
def test_should_stop_or_deadline_cooperatively(populated: Path) -> None:
    with pytest.raises(inventory.BackupStopped):
        _capture(populated, stop=lambda: True)
    with pytest.raises(inventory.CaptureDeadline):
        _capture(populated, deadline=time.monotonic() - 1)


@pytest.mark.unit
def test_should_reject_project_without_incarnation(tmp_path: Path) -> None:
    connection = _create_db(tmp_path / "captured" / "main.sqlite3")
    connection.execute("INSERT INTO project(id,name) VALUES(1,'无状态')")
    connection.commit()
    connection.close()
    with pytest.raises(SystemBackupError):
        _capture(tmp_path)


@pytest.mark.unit
def test_should_refuse_fifo_referenced_logo_without_blocking(populated: Path) -> None:
    """A static FIFO at a captured Logo path is refused, never a blocking open."""
    import os
    import threading

    fifo = populated / "uploads" / "logos" / "p1.png"
    fifo.unlink()
    os.mkfifo(fifo)
    outcome: dict[str, str] = {}

    def attempt() -> None:
        try:
            _capture(populated)
        except SystemBackupError as exc:
            outcome["error"] = exc.code
        except BaseException as exc:  # noqa: BLE001 - record the exact failure type
            outcome["unexpected"] = type(exc).__name__

    worker = threading.Thread(target=attempt, daemon=True)
    worker.start()
    worker.join(2.0)
    assert not worker.is_alive(), "FIFO open blocked indefinitely"
    assert outcome.get("error") == "SYSTEM_BACKUP_INTEGRITY_FAILED"


@pytest.mark.unit
def test_should_refuse_symlinked_logo_ancestor_outside_upload_root(populated: Path) -> None:
    import os

    uploads = populated / "uploads"
    outside = populated / "outside"
    outside.mkdir()
    (outside / "p1.png").write_bytes(b"\x89PNG\r\n\x1a\noutside")
    (uploads / "logos").rename(uploads / "logos-real")
    os.symlink(outside, uploads / "logos")
    with pytest.raises(SystemBackupError):
        _capture(populated)


@pytest.mark.unit
def test_should_refuse_symlinked_history_object_ancestor(populated: Path) -> None:
    import os

    objects = populated / "design_history" / "objects" / ("a" * 32)
    real = populated / "design_history" / "objects" / "real-a"
    objects.rename(real)
    os.symlink(real, objects)
    with pytest.raises(SystemBackupError):
        _capture(populated)


# --- fresh round1: ownership, integrity and fault boundaries ---------------


@pytest.mark.unit
def test_inventory_reports_total_file_bytes(populated: Path) -> None:
    result = _capture(populated)
    assert result.file_bytes == sum(item.byte_count for item in result.files)
    assert result.file_bytes > 0


@pytest.mark.unit
def test_inventory_refuses_bad_relative_path_and_non_directory_base(populated: Path) -> None:
    with pytest.raises(SystemBackupError):
        inventory._open_source(populated / "uploads", "../logo.png")
    with pytest.raises(SystemBackupError):
        inventory._open_source(populated / "uploads" / "logos" / "p1.png", "p1.png")


@pytest.mark.unit
def test_inventory_rejects_empty_and_non_bitmap_logo_bytes(populated: Path) -> None:
    target = populated / "uploads" / "logos" / "p1.png"
    target.write_bytes(b"")
    with pytest.raises(SystemBackupError):
        _capture(populated)
    target.write_bytes(b"not-a-bitmap")
    with pytest.raises(SystemBackupError):
        _capture(populated)
