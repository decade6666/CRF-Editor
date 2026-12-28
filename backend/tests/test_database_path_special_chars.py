"""Database paths with URI-reserved characters must open exact files and never truncated ones."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import stat
from pathlib import Path, PurePosixPath, PureWindowsPath
from types import SimpleNamespace
from typing import Any
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

import src.database as database
import src.services.system_backup_control as control
import src.services.system_backup_pairs as pairs
import src.services.system_backup_service as service
import src.services.system_recovery_control as recovery_control
import src.services.system_recovery_service as recovery_service
import src.services.system_recovery_verify as verify
from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.models import (
    Base,
    DesignQuickSafetyState,
    FieldDefinition,
    Form,
    FormField,
    Project,
    User,
    Visit,
    VisitForm,
)
from src.services import design_baseline_state_service, design_revision_service
from src.services.design_quick_state_service import initialize_design_quick_history
from src.services.system_backup_reader import open_package
from src.services.system_backup_storage import set_directory
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_protection import capture_protection
from src.services.system_recovery_service import RecoveryReadinessProof
from src.services.system_recovery_storage import build_layout
from src.utils import _sqlite_readonly_uri, readonly_uri
from tests.recovery_lifecycle_helpers import (
    enable_synthetic_production,
    initialize_installation,
    isolated_engine,
    make_lifecycle_config,
)
from tests.recovery_storage_helpers import read_sqlite
import tests.recovery_storage_helpers as storage_helpers
import tests.test_system_recovery_startup as startup_tests
import tests.test_system_recovery_switch as switch_tests


def _config(db_path: Path, tmp_path: Path) -> AppConfig:
    return AppConfig(
        database=DatabaseConfig(path=str(db_path)),
        storage=StorageConfig(
            upload_path=str(tmp_path / "uploads"),
            design_history_path=str(tmp_path / "design_history"),
            system_backup_path=str(tmp_path / "backups"),
        ),
    )


def _special_config(tmp_path: Path, character: str) -> AppConfig:
    root = tmp_path / f"app{character}"
    root.mkdir(mode=0o700)
    return AppConfig(
        database=DatabaseConfig(path=str(root / "data" / f"crf{character}editor.db")),
        storage=StorageConfig(
            upload_path=str(root / "uploads"),
            design_history_path=str(root / "design_history"),
            system_backup_path=str(root / f"backups{character}"),
        ),
    )


def _tables(path: Path) -> set[str]:
    connection = sqlite3.connect(str(path))
    try:
        return {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        connection.close()


def _seed_business_database(config: AppConfig, marker: str) -> None:
    db_path = Path(config.db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(db_path.parent, 0o700)
    engine = create_engine(
        URL.create("sqlite+pysqlite", database=str(db_path)), connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine, "connect")
    def _configure(connection: object, _record: object) -> None:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    design_revision_service.initialize_design_state(engine)
    design_baseline_state_service.initialize_design_baselines(engine)
    with Session(engine) as session:
        session.add(User(id=1, username="synthetic-special-admin", is_admin=True))
        session.flush()
        session.add(Project(id=1, name=marker, version="1", owner_id=1))
        session.flush()
        session.add_all(
            [
                Form(id=1, project_id=1, name="表单一", code="F1", domain="临床", order_index=1),
                Visit(id=1, project_id=1, name="访视", sequence=1),
                FieldDefinition(id=1, project_id=1, variable_name="FIELD", label="字段", field_type="文本"),
            ]
        )
        session.flush()
        session.add_all(
            [
                FormField(id=1, form_id=1, field_definition_id=1, order_index=1),
                VisitForm(id=1, visit_id=1, form_id=1, sequence=1),
                DesignQuickSafetyState(id=1, scheduled_limit_bytes=1_000_000, protection_limit_bytes=1_000_000),
            ]
        )
        session.commit()
    engine.dispose()
    for directory in (
        Path(config.upload_path),
        Path(config.upload_path) / "logos",
        Path(config.upload_path) / "organization-logos",
        Path(config.design_history_path),
        Path(config.design_history_path) / "objects",
    ):
        directory.mkdir(parents=True, exist_ok=True)
        os.chmod(directory, 0o700)


def _truncated_candidates(path: Path) -> set[Path]:
    raw = str(path)
    seen = {raw}
    frontier = [raw]
    while frontier:
        value = frontier.pop()
        variants = [unquote(value)]
        for separator in ("?", "#"):
            variants.append(value.split(separator, 1)[0])
        for variant in variants:
            if variant not in seen:
                seen.add(variant)
                frontier.append(variant)
    return {Path(value) for value in seen if value != raw}


def _assert_no_truncated(*paths: Path) -> None:
    for path in paths:
        for candidate in _truncated_candidates(path):
            assert not candidate.exists(), f"truncated path was created: {candidate}"


def _tree_snapshot(root: Path) -> dict[str, tuple[Any, ...]]:
    result: dict[str, tuple[Any, ...]] = {}

    def visit(directory: Path) -> None:
        for entry in sorted(directory.iterdir(), key=lambda item: item.name):
            relative = entry.relative_to(root).as_posix()
            info = entry.lstat()
            if stat.S_ISLNK(info.st_mode):
                result[relative] = ("link", os.readlink(entry))
            elif stat.S_ISDIR(info.st_mode):
                result[relative] = ("dir",)
                visit(entry)
            else:
                try:
                    data = entry.read_bytes()
                except PermissionError:
                    data = None
                result[relative] = ("file", data, info.st_size, stat.S_IMODE(info.st_mode))

    if root.exists():
        visit(root)
    return result


def _prepare_refusal_case(case: str, tmp_path: Path) -> Path:
    exact = tmp_path / "data" / "crf?editor.db"
    data = exact.parent
    data.mkdir(parents=True)
    truncated = data / "crf"
    if case == "truncated_data_exact_missing":
        truncated.write_bytes(b"existing-data")
    elif case == "truncated_data_exact_zero":
        truncated.write_bytes(b"existing-data")
        exact.touch()
    elif case == "truncated_data_exact_holding":
        truncated.write_bytes(b"existing-data")
        connection = sqlite3.connect(str(exact))
        try:
            connection.execute("CREATE TABLE exact_only(value TEXT)")
            connection.commit()
        finally:
            connection.close()
    elif case == "non_sqlite_bytes":
        truncated.write_bytes(b"plain text that is not sqlite")
    elif case == "mode_000_file":
        truncated.write_bytes(b"existing-data")
        truncated.chmod(0o000)
    elif case == "stat_failure_not_not_found":
        truncated.symlink_to(truncated)
    elif case == "dangling_link":
        truncated.symlink_to(data / "missing.db")
    elif case == "link_to_data":
        target = tmp_path / "target.db"
        target.write_bytes(b"linked-data")
        truncated.symlink_to(target)
    elif case == "only_wal":
        (data / "crf-wal").write_bytes(b"wal-data")
    elif case == "only_journal":
        (data / "crf-journal").write_bytes(b"journal-data")
    elif case == "question_mark_in_parent":
        exact = tmp_path / "parent?dir" / "crf_editor.db"
        exact.parent.mkdir(parents=True)
        (tmp_path / "parent").write_bytes(b"parent-data")
    else:
        raise AssertionError(case)
    return exact


def _url_safe_create_schema_database(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    engine = create_engine(URL.create("sqlite", database=str(path)))
    try:
        Base.metadata.create_all(engine)
        design_revision_service.initialize_design_state(engine)
        design_baseline_state_service.initialize_design_baselines(engine)
        initialize_design_quick_history(engine)
    finally:
        engine.dispose()
    os.chmod(path, 0o600)


def _readonly_config_schema_fingerprint(path: Path) -> str:
    connection = sqlite3.connect(readonly_uri(path), uri=True)
    try:
        rows = connection.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name").fetchall()
    finally:
        connection.close()
    payload = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _safe_readiness_hook(context: Any) -> RecoveryReadinessProof:
    connection = sqlite3.connect(readonly_uri(context.database_path), uri=True)
    try:
        if context.direction == "target":
            assert context.proof_metadata is not None
            assert context.previous_admin is None
            row = connection.execute(
                "SELECT id,is_admin,hashed_password FROM user WHERE id=? AND username=?",
                (context.proof_metadata.target_user_id, context.proof_metadata.target_username),
            ).fetchone()
        else:
            assert context.proof_metadata is None, "target proof must never authorize rollback"
            assert context.previous_admin is not None
            row = connection.execute(
                "SELECT id,is_admin,hashed_password FROM user WHERE id=? AND username=?",
                (context.previous_admin.user_id, context.previous_admin.username),
            ).fetchone()
    finally:
        connection.close()
    assert row is not None and row[1] == 1 and row[2]
    return RecoveryReadinessProof(
        direction=context.direction,
        verified=True,
        binding_digest=context.binding_digest,
        state_digest=context.state_digest,
        principal_user_id=row[0],
    )


def _install_special_path_restore_helpers(monkeypatch: pytest.MonkeyPatch, character: str) -> None:
    def make_config(root: Path, *, db_name: str = "crf_editor.db") -> AppConfig:
        root.mkdir(parents=True, exist_ok=True)
        os.chmod(root, 0o700)
        return AppConfig(
            database=DatabaseConfig(path=str(root / "data" / f"crf{character}editor.db")),
            storage=StorageConfig(
                upload_path=str(root / "uploads"),
                design_history_path=str(root / "design_history"),
                system_backup_path=str(root / f"backups{character}"),
            ),
        )

    monkeypatch.setattr(switch_tests, "make_config", make_config)
    monkeypatch.setattr(storage_helpers, "create_schema_database", _url_safe_create_schema_database)
    monkeypatch.setattr(storage_helpers, "config_schema_fingerprint", _readonly_config_schema_fingerprint)
    monkeypatch.setattr(switch_tests, "_readiness_hook", _safe_readiness_hook)


def test_business_engine_should_open_exact_path_with_question_mark(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exact = tmp_path / "data" / "crf?editor.db"
    exact.parent.mkdir(parents=True)
    truncated = tmp_path / "data" / "crf"
    config = _config(exact, tmp_path)
    with isolated_engine(monkeypatch, config) as module:
        engine = module.get_engine()
        try:
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE marker(value TEXT)"))
                connection.execute(text("INSERT INTO marker VALUES ('exact')"))
        finally:
            engine.dispose()
    assert "marker" in _tables(exact)
    assert not truncated.exists()


def test_backup_pair_engine_should_open_exact_path_with_question_mark(tmp_path: Path) -> None:
    exact = tmp_path / "staged?pair.sqlite3"
    connection = sqlite3.connect(str(exact))
    try:
        connection.execute("CREATE TABLE marker(value TEXT)")
        connection.commit()
    finally:
        connection.close()
    engine = pairs._connect(exact)
    try:
        with engine.begin() as active:
            active.execute(text("INSERT INTO marker VALUES ('pair')"))
    finally:
        engine.dispose()
    assert _tables(exact) == {"marker"}
    assert not (tmp_path / "staged").exists()


def test_backup_service_engine_should_open_exact_path_with_question_mark(tmp_path: Path) -> None:
    exact = tmp_path / "stage?service.sqlite3"
    connection = sqlite3.connect(str(exact))
    try:
        connection.execute("CREATE TABLE marker(value TEXT)")
        connection.commit()
    finally:
        connection.close()
    engine = service._open_engine(exact)
    try:
        with engine.begin() as active:
            active.execute(text("INSERT INTO marker VALUES ('service')"))
    finally:
        engine.dispose()
    assert _tables(exact) == {"marker"}
    assert not (tmp_path / "stage").exists()


def test_safe_path_check_should_allow_other_special_characters_and_new_paths(tmp_path: Path) -> None:
    for name in ("a%b.db", "a#b.db", "a@b.db", "a:b.db", "plain.db", "new?file.db"):
        config = _config(tmp_path / name, tmp_path)
        database.ensure_safe_database_path(config)


@pytest.mark.parametrize(
    "case",
    [
        "truncated_data_exact_missing",
        "truncated_data_exact_zero",
        "truncated_data_exact_holding",
        "non_sqlite_bytes",
        "mode_000_file",
        "stat_failure_not_not_found",
        "dangling_link",
        "link_to_data",
        "only_wal",
        "only_journal",
        "question_mark_in_parent",
    ],
)
def test_safe_path_check_should_refuse_and_leave_directory_unchanged(tmp_path: Path, case: str) -> None:
    exact = _prepare_refusal_case(case, tmp_path)
    before = _tree_snapshot(tmp_path)
    config = _config(exact, tmp_path)
    with pytest.raises(RuntimeError) as caught:
        database.ensure_safe_database_path(config)
    message = str(caught.value)
    assert "本次启动已停止，未创建或移动任何文件" in message
    assert "旧版本" in message
    assert "仅凭修改时间不能判断哪一组是当前数据" in message
    assert "systemd" in message and "备份" in message
    assert "检测到系统恢复文件" not in message
    assert "A. 截断文件是当前数据" in message
    assert "B. 配置路径的文件是当前数据" in message
    if case == "link_to_data":
        assert "符号链接" in message and str(tmp_path / "target.db") in message
        assert "移动时请移动实际路径的文件，然后把这个符号链接移到其他目录；不要把链接本身放到配置路径。" in message
        assert "请先确认目标所在的磁盘是否已挂载" not in message
    if case == "dangling_link":
        assert "符号链接" in message
        assert "请先确认目标所在的磁盘是否已挂载；确认不再需要后，把这个符号链接移到其他目录。" in message
        assert "移动时请移动实际路径的文件" not in message
    if case == "only_wal":
        assert str(exact.parent / "crf-wal") in message
    if case == "only_journal":
        assert str(exact.parent / "crf-journal") in message
    assert _tree_snapshot(tmp_path) == before


@pytest.mark.parametrize(
    ("case", "with_question_mark"),
    [
        ("nothing", True),
        ("zero_byte_truncated", True),
        ("zero_byte_truncated_empty_exact", True),
        ("directory", True),
        ("only_shm", True),
        ("plain_path", False),
        ("hash_path", False),
    ],
)
def test_safe_path_check_should_allow_unambiguous_paths(tmp_path: Path, case: str, with_question_mark: bool) -> None:
    if with_question_mark:
        exact = tmp_path / "data" / "crf?editor.db"
    else:
        exact = tmp_path / "data" / ("crf_editor.db" if case == "plain_path" else "crf#editor.db")
    data = exact.parent
    data.mkdir(parents=True)
    if case == "zero_byte_truncated":
        (data / "crf").touch()
    elif case == "zero_byte_truncated_empty_exact":
        (data / "crf").touch()
        exact.touch()
    elif case == "directory":
        (data / "crf").mkdir()
    elif case == "only_shm":
        (data / "crf-shm").write_bytes(b"shm-data")
    elif case in {"plain_path", "hash_path"}:
        (data / "crf").write_bytes(b"data")
    before = _tree_snapshot(tmp_path)
    database.ensure_safe_database_path(_config(exact, tmp_path))
    assert _tree_snapshot(tmp_path) == before


def test_safe_path_refusal_message_should_list_both_sets_and_order_branch_n(tmp_path: Path) -> None:
    exact = tmp_path / "data" / "crf?editor.db"
    config = _config(exact, tmp_path)
    resolved_exact = Path(config.db_path)
    truncated = Path(str(resolved_exact).split("?", 1)[0])
    truncated.parent.mkdir(parents=True)
    sizes: dict[Path, int] = {}
    for base in (resolved_exact, truncated):
        for suffix, size in (("", 101), ("-wal", 102), ("-shm", 103), ("-journal", 104)):
            path = Path(str(base) + suffix)
            path.write_bytes(b"x" * size)
            sizes[path] = size
    with pytest.raises(RuntimeError) as caught:
        database.ensure_safe_database_path(config)
    message = str(caught.value)
    for path, size in sizes.items():
        line = next(item for item in message.splitlines() if str(path) + "（" in item)
        assert f"{size} 字节" in line
        assert re.search(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", line)
    assert message.index("A. 截断文件是当前数据") < message.index("B. 配置路径的文件是当前数据")
    branch_a = message[message.index("A. 截断文件是当前数据") : message.index("B. 配置路径的文件是当前数据")]
    assert branch_a.index("先把配置路径的整组文件") < branch_a.index("再把截断文件整组移到配置路径")
    assert "如果 ? 在上级目录的名称里，不要自行移动，请联系支持。" in message
    assert "不要移动、替换或新建配置路径的文件" not in message


def test_safe_path_check_should_use_branch_r_when_exact_directory_cannot_be_listed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exact = tmp_path / "data" / "crf?editor.db"
    truncated = exact.parent / "crf"
    truncated.parent.mkdir(parents=True)
    truncated.write_bytes(b"existing-data")
    config = _config(exact, tmp_path)

    def deny_listdir(path: str) -> list[str]:
        raise PermissionError("synthetic listdir denial")

    monkeypatch.setattr(database.os, "listdir", deny_listdir)
    with pytest.raises(RuntimeError) as caught:
        database.ensure_safe_database_path(config)
    message = str(caught.value)
    assert "检测到系统恢复文件" in message
    assert "A. 截断文件是当前数据" not in message


def test_branch_r_message_should_guide_empty_data_case_with_zero_byte_exact_file(tmp_path: Path) -> None:
    exact = tmp_path / "data" / "crf?editor.db"
    truncated = exact.parent / "crf"
    truncated.parent.mkdir(parents=True)
    truncated.write_bytes(b"existing-data")
    exact.touch()
    recovery = exact.parent / f"{exact.name}.crf-recovery-old-{'1' * 32}"
    recovery.write_bytes(b"parked")
    before = _tree_snapshot(tmp_path)
    with pytest.raises(RuntimeError) as caught:
        database.ensure_safe_database_path(_config(exact, tmp_path))
    message = str(caught.value)
    assert "检测到系统恢复文件" in message
    assert "如果启动后应用里没有数据，移走的那组很可能才是当前数据：不要录入，立即停止服务并按上一句处理。" in message
    assert _tree_snapshot(tmp_path) == before


def test_safe_path_refusal_message_should_note_file_that_cannot_be_inspected(tmp_path: Path) -> None:
    exact = tmp_path / "data" / "crf?editor.db"
    truncated = exact.parent / "crf"
    truncated.parent.mkdir(parents=True)
    truncated.write_bytes(b"existing-data")
    loop = exact.parent / "crf?editor.db-wal"
    loop.symlink_to(loop)
    with pytest.raises(RuntimeError) as caught:
        database.ensure_safe_database_path(_config(exact, tmp_path))
    message = str(caught.value)
    assert str(loop) in message and "无法检查" in message


def test_get_engine_should_open_exact_file_when_truncated_file_appears_after_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exact = tmp_path / "data" / "crf?editor.db"
    exact.parent.mkdir(parents=True)
    connection = sqlite3.connect(str(exact))
    try:
        connection.execute("CREATE TABLE marker(value TEXT)")
        connection.commit()
    finally:
        connection.close()
    truncated = exact.parent / "crf"
    config = _config(exact, tmp_path)
    database.ensure_safe_database_path(config)
    truncated.write_bytes(b"appeared-after-start")
    with isolated_engine(monkeypatch, config) as module:
        engine = module.get_engine()
        try:
            with engine.begin() as active:
                active.execute(text("INSERT INTO marker VALUES ('exact')"))
        finally:
            engine.dispose()
    assert truncated.read_bytes() == b"appeared-after-start"
    connection = sqlite3.connect(str(exact))
    try:
        assert connection.execute("SELECT value FROM marker").fetchall() == [("exact",)]
    finally:
        connection.close()


def test_readonly_uri_should_escape_windows_unc_host() -> None:
    unc = PureWindowsPath(r"\\server\share\dir\crf.db")
    assert _sqlite_readonly_uri(unc) == "file:////server/share/dir/crf.db?mode=ro"
    special = PureWindowsPath(r"\\server\share\crf?x#y.db")
    assert _sqlite_readonly_uri(special) == "file:////server/share/crf%3Fx%23y.db?mode=ro"
    drive = PureWindowsPath(r"C:\data\crf.db")
    assert _sqlite_readonly_uri(drive) == "file:///C:/data/crf.db?mode=ro"


def test_readonly_uri_should_keep_posix_output_identical(tmp_path: Path) -> None:
    path = tmp_path / "a b.db"
    assert readonly_uri(path) == Path(os.path.abspath(path)).as_uri() + "?mode=ro"
    assert _sqlite_readonly_uri(PurePosixPath("/tmp/a b.db")) == "file:///tmp/a%20b.db?mode=ro"


@pytest.mark.parametrize("exact_exists", [False, True], ids=["missing", "empty"])
def test_safe_path_check_should_allow_zero_byte_truncated_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, exact_exists: bool
) -> None:
    exact = tmp_path / "data" / "crf?editor.db"
    truncated = tmp_path / "data" / "crf"
    truncated.parent.mkdir(parents=True)
    truncated.touch()
    if exact_exists:
        exact.touch()
    config = _config(exact, tmp_path)
    database.ensure_safe_database_path(config)
    with isolated_engine(monkeypatch, config) as module:
        engine = module.get_engine()
        try:
            with engine.begin() as active:
                active.execute(text("CREATE TABLE marker(value TEXT)"))
        finally:
            engine.dispose()
    assert "marker" in _tables(exact)
    assert truncated.stat().st_size == 0


def test_main_lifespan_should_surface_refusal_without_creating_markers_or_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import main

    root = tmp_path / "install"
    config = make_lifecycle_config(root)
    exact = root / "data" / "crf?editor.db"
    config.database.path = str(exact)
    data = exact.parent
    data.mkdir(mode=0o700)
    truncated = data / "crf"
    truncated.write_bytes(b"existing-data")
    before = sorted(item.name for item in data.iterdir())
    monkeypatch.setattr(main, "config_module", SimpleNamespace(get_config=lambda: config))
    monkeypatch.setattr(main, "get_config", lambda: config)
    monkeypatch.setattr(main, "_setup_app_logging", lambda: None)

    async def enter() -> None:
        async with main.lifespan(main.app):
            pytest.fail("startup must be refused")

    with caplog.at_level(logging.ERROR):
        with pytest.raises(RuntimeError) as caught:
            asyncio.run(enter())
    message = str(caught.value)
    assert "数据库路径包含 '?'" in caplog.text
    assert str(truncated) in caplog.text
    assert "本次启动已停止，未创建或移动任何文件" in message
    assert "A. 截断文件是当前数据" in message and "检测到系统恢复文件" not in message
    assert not exact.exists()
    assert truncated.read_bytes() == b"existing-data"
    assert sorted(item.name for item in data.iterdir()) == before
    assert not (data / ".crf-recovery-installation.json").exists()
    assert not (data / "system_backups").exists()
    assert not (data / "crf-recovery-lifecycle.lock").exists()


@pytest.mark.integration
@pytest.mark.parametrize("character", ["?", "#", "%41"])
def test_full_backup_should_work_when_database_and_backup_root_contain_special_character(
    tmp_path: Path, character: str
) -> None:
    config = _special_config(tmp_path, character)
    marker = f"MARKER-{character}-BACKUP"
    _seed_business_database(config, marker)
    store = control.ControlStore(config)
    store.initialize()
    due = store.claim_due(
        local_date="2026-12-13",
        provenance=control.DueProvenance(zone="CST", offset_minutes=480, time="02:00"),
    )
    assert due is not None
    descriptor = service.run_full_backup(config, due.run_id, stop=lambda: False, control=store)
    assert store.get_run(due.run_id).status == "complete"
    set_dir = set_directory(config, descriptor.set_id)
    with open_package(set_dir, expected_manifest_sha256=descriptor.manifest_sha256) as package:
        assert package.manifest.set_id == descriptor.set_id
    for path in (Path(config.db_path), set_dir / "database" / "main.sqlite3"):
        connection = sqlite3.connect(str(path))
        try:
            assert connection.execute("SELECT name FROM project WHERE id=1").fetchone()[0] == marker
        finally:
            connection.close()
    _assert_no_truncated(
        Path(config.db_path),
        Path(config.system_backup_root),
        set_dir / "database" / "main.sqlite3",
    )


@pytest.mark.integration
@pytest.mark.parametrize("character", ["?", "#", "%41"])
def test_protection_capture_should_work_when_paths_contain_special_character(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, character: str
) -> None:
    config = _special_config(tmp_path, character)
    marker = f"MARKER-{character}-PROTECTION"
    _seed_business_database(config, marker)
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    capture_protection(config, request_id="1" * 32, protection_id="2" * 32, snapshot=snapshot)
    protection_db = build_layout(config).db.artifact_path("protection", "2" * 32)
    connection = sqlite3.connect(str(protection_db))
    try:
        assert connection.execute("SELECT name FROM project WHERE id=1").fetchone()[0] == marker
    finally:
        connection.close()
    report = verify.verify_candidate_database(protection_db)
    assert 1 in report.projects
    _assert_no_truncated(Path(config.db_path), Path(config.system_backup_root), protection_db)


@pytest.mark.parametrize("character", ["?", "#", "%41"])
def test_recovery_verify_and_service_readers_should_work_with_special_character(tmp_path: Path, character: str) -> None:
    path = tmp_path / f"reader{character}dir" / f"crf{character}editor.db"
    path.parent.mkdir(parents=True)
    connection = sqlite3.connect(str(path))
    try:
        connection.executescript(
            "CREATE TABLE project(id INTEGER PRIMARY KEY);"
            "CREATE TABLE project_design_state(project_id INTEGER, incarnation TEXT, revision INTEGER);"
            "CREATE TABLE agent_credential(id INTEGER PRIMARY KEY, revoked INTEGER);"
            "CREATE TABLE marker(value TEXT);"
            "INSERT INTO project(id) VALUES(1);"
            f"INSERT INTO project_design_state VALUES(1, '{'a' * 32}', 5);"
            "INSERT INTO agent_credential VALUES(1, 0), (2, 1), (3, NULL);"
            "INSERT INTO marker VALUES('exact');"
        )
        connection.commit()
    finally:
        connection.close()
    rows = verify._schema_rows(path)
    assert any(row[1] == "project" for row in rows)
    assert verify.database_schema_fingerprint(path) == verify.schema_fingerprint_from_rows(rows)
    seen: list[object] = []
    verify._inspect_candidate_copy(
        path, lambda active: seen.append(active.execute("SELECT value FROM marker").fetchone()[0])
    )
    assert seen == ["exact"]
    assert recovery_service._read_design_states(path) == {1: ("a" * 32, 5)}
    assert recovery_service._unrevoked_credentials(path) == 2
    _assert_no_truncated(path)


def _prepare_interrupted_restore_case(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, crash_label: str
) -> tuple[Any, Path, Path]:
    _install_special_path_restore_helpers(monkeypatch, "?")
    case = startup_tests._ready_case(tmp_path, monkeypatch)
    live = Path(case.config.db_path)
    assert "?" in live.name
    stale = live.with_name("crf")
    shutil.copy(live, stale)
    connection = sqlite3.connect(str(stale))
    try:
        connection.execute("UPDATE project SET name='STALE'")
        connection.commit()
    finally:
        connection.close()
    os.chmod(stale, 0o600)

    def child_kill() -> None:
        real_rename = case.service._journal_rename

        def rename_then_die(*args: Any, **kwargs: Any) -> None:
            real_rename(*args, **kwargs)
            if kwargs.get("label") == crash_label:
                os._exit(9)

        case.service._journal_rename = rename_then_die  # type: ignore[method-assign]
        case.service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof)

    try:
        assert startup_tests._child(child_kill) == 9
    finally:
        startup_tests._close_parent(case)
    return case, live, stale


@pytest.mark.integration
@pytest.mark.parametrize("crash_label", ["db-main-park", "db-main-activate"])
def test_interrupted_restore_with_stale_truncated_file_should_refuse_branch_r_then_recover(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, crash_label: str
) -> None:
    import main

    case, live, stale = _prepare_interrupted_restore_case(tmp_path, monkeypatch, crash_label)
    control = SystemRecoveryControl(case.config)
    try:
        attempts_before = len(control.list_attempts(case.request_id))
    finally:
        control.close()
    data_dir = live.parent
    before = _tree_snapshot(data_dir)
    recovery_files_before = sorted(name for name in os.listdir(data_dir) if ".crf-recovery-" in name)
    assert recovery_files_before
    monkeypatch.setattr(recovery_control, "current_process_instance_id", lambda: "b" * 32)
    startup_tests._install_main_stubs(monkeypatch, case.config, [])
    for name in ("recovery_session", "recovery_loop", "recovery_coordinator"):
        monkeypatch.setattr(main.app.state, name, None, raising=False)
    with pytest.raises(RuntimeError) as caught:
        with TestClient(main.app):
            pytest.fail("startup must be refused")
    message = str(caught.value)
    assert "检测到系统恢复文件" in message
    assert "整组文件指主文件、-wal、-shm、-journal，存在的都算。" in message
    assert "不要移动、替换或新建配置路径的文件" in message
    assert "先移走配置路径的整组文件，再把那组数据整组放到配置路径并对应改名。" in message
    assert "A. 截断文件是当前数据" not in message
    assert "B. 配置路径的文件是当前数据" not in message
    assert "先把配置路径的整组文件" not in message
    assert _tree_snapshot(data_dir) == before
    assert sorted(name for name in os.listdir(data_dir) if ".crf-recovery-" in name) == recovery_files_before
    control = SystemRecoveryControl(case.config)
    try:
        assert len(control.list_attempts(case.request_id)) == attempts_before
    finally:
        control.close()
    aside = tmp_path / "stale-crf-aside"
    stale.rename(aside)
    monkeypatch.setattr(recovery_control, "current_process_instance_id", lambda: "c" * 32)
    with TestClient(main.app, raise_server_exceptions=False):
        session = main.app.state.recovery_session
        assert session.mode == "recovery_audit", (session.mode, session.reason_code)
        assert startup_tests._project_state(case.config) == case.rolled_back
        rows = read_sqlite(live, "SELECT id, name FROM project ORDER BY id")
        assert [(row[0], row[1]) for row in rows] == [(1, "Project 1")]
    monkeypatch.setattr(recovery_control, "current_process_instance_id", lambda: "d" * 32)
    with TestClient(main.app, raise_server_exceptions=False):
        assert main.app.state.recovery_session.mode == "normal"


@pytest.mark.integration
@pytest.mark.parametrize("character", ["?", "#"])
def test_full_restore_should_complete_with_special_character_in_database_and_backup_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, character: str
) -> None:
    _install_special_path_restore_helpers(monkeypatch, character)
    case = startup_tests._ready_case(tmp_path, monkeypatch)
    try:
        assert character in Path(case.config.db_path).name
        assert character in case.config.system_backup_root
        outcome = case.service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof)
        assert outcome.phase == "completed"
        assert case.control.get_request(case.request_id).phase == "completed"
        rows = read_sqlite(Path(case.config.db_path), "SELECT id, name FROM project ORDER BY id")
        assert [(row[0], row[1]) for row in rows] == [(1, "Project 1"), (2, "Project 2")]
        states = {
            row[0]: (row[1], row[2])
            for row in read_sqlite(
                Path(case.config.db_path),
                "SELECT project_id, incarnation, revision FROM project_design_state ORDER BY project_id",
            )
        }
        assert set(states) == {1, 2}
    finally:
        startup_tests._close_parent(case)
