"""Opt-in policy publication preserves raw configuration and fails before replace."""

from __future__ import annotations

import errno
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from typing import Any, Iterator
from unittest.mock import patch

import pytest
import yaml

from src import config as cfg

pytestmark = pytest.mark.unit
PROBE = "policy-diagnostic-probe"
POLICY = {"age": {"enabled": False, "days": 9}, "size": {"enabled": True, "bytes": 123456}}


@pytest.fixture
def config_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    path = tmp_path / "policy-config.yaml"
    path.write_text(
        "app:\n  title: 合成配置\nai:\n  inert: preserved\ntemplate:\n  template_path: old.db\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(cfg, "CONFIG_FILE", path)
    cfg.get_config.cache_clear()
    yield path
    cfg.get_config.cache_clear()


def _save(policy: dict[str, Any] = POLICY) -> cfg.AppConfig:
    return cfg.update_config({"design_history": {"quick": policy}}, validate_before_publish=True)


def _assert_safe_error(error: Exception, kind: str, caplog: pytest.LogCaptureFixture) -> None:
    assert type(error).__name__ == "ConfigUpdateError"
    assert error.kind == kind
    assert error.__cause__ is None and error.__suppress_context__
    assert PROBE not in str(error) and PROBE not in caplog.text
    records = [record for record in caplog.records if record.name == "src.config"]
    assert records and all(record.exc_info is None for record in records)


def test_should_persist_only_raw_policy_and_return_its_validated_candidate(
    config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CRF_AUTH_SECRET_KEY", PROBE)
    cached = cfg.get_config()

    saved = _save()

    raw = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    assert raw == {
        "app": {"title": "合成配置"},
        "ai": {"inert": "preserved"},
        "template": {"template_path": "old.db"},
        "design_history": {"quick": POLICY},
    }
    assert PROBE not in config_file.read_text(encoding="utf-8")
    assert saved == cfg.load_config(config_file) == cfg.get_config()
    assert saved is not cached
    assert saved.design_history.quick.model_dump() == POLICY


@pytest.mark.parametrize("initial", [None, b"", b"null\n"])
def test_should_create_missing_or_empty_config_without_runtime_field_dump(
    config_file: Path, tmp_path: Path, initial: bytes | None
) -> None:
    path = tmp_path / "new-config.yaml"
    if initial is not None:
        path.write_bytes(initial)

    saved = cfg.update_config({"design_history": {"quick": POLICY}}, path, validate_before_publish=True)

    assert saved.design_history.quick.model_dump() == POLICY
    assert yaml.safe_load(path.read_text()) == {"design_history": {"quick": POLICY}}


@pytest.mark.parametrize(
    "invalid",
    [
        ("app: [" + PROBE).encode(),
        b"\xff\xfe",
        b"[]\n",
        b"false\n",
        b"0\n",
        b"42\n",
        b"1: value\n",
        ("design_history:\n  " + PROBE + ": value\n").encode(),
        ("server:\n  port: " + PROBE + "\n").encode(),
        b"recycle_bin:\n  min_retain_hours: -1\n",
    ],
)
def test_should_reject_invalid_existing_config_before_creating_any_temp(
    config_file: Path, caplog: pytest.LogCaptureFixture, invalid: bytes
) -> None:
    cached = cfg.get_config()
    config_file.write_bytes(invalid)
    inode = config_file.stat().st_ino
    caplog.clear()
    caplog.set_level(logging.ERROR, logger="src.config")

    with patch.object(cfg.tempfile, "mkstemp", side_effect=AssertionError("no temp")) as create:
        with pytest.raises(Exception) as failure:
            _save()

    _assert_safe_error(failure.value, "config_invalid", caplog)
    create.assert_not_called()
    assert config_file.read_bytes() == invalid and config_file.stat().st_ino == inode
    assert cfg.get_config() is cached


def test_should_validate_environment_candidate_without_exposing_env_input(
    config_file: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    cached = cfg.get_config()
    before = (config_file.read_bytes(), config_file.stat().st_ino)
    monkeypatch.setenv("CRF_SERVER_PORT", PROBE)
    caplog.clear()

    with patch.object(cfg.tempfile, "mkstemp") as create, pytest.raises(Exception) as failure:
        _save()

    _assert_safe_error(failure.value, "config_invalid", caplog)
    create.assert_not_called()
    assert (config_file.read_bytes(), config_file.stat().st_ino) == before
    assert cfg.get_config() is cached


@pytest.mark.parametrize("stage", ["read", "dump", "mkstemp", "fdopen", "write", "flush", "fsync", "replace"])
def test_should_preserve_file_inode_and_cache_on_prepublication_io_failure(
    config_file: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, stage: str
) -> None:
    cached = cfg.get_config()
    before = (config_file.read_bytes(), config_file.stat().st_ino)
    caplog.clear()
    failure = OSError(errno.EIO, PROBE)
    original_fdopen = cfg.os.fdopen

    class FailingFile:
        def __init__(self, fd: int, *args: Any, **kwargs: Any) -> None:
            self.file = original_fdopen(fd, *args, **kwargs)

        def __enter__(self) -> "FailingFile":
            return self

        def __exit__(self, *args: Any) -> None:
            self.file.close()

        def write(self, content: str) -> int:
            if stage == "write":
                raise failure
            return self.file.write(content)

        def flush(self) -> None:
            raise failure

        def fileno(self) -> int:
            return self.file.fileno()

    if stage == "read":
        monkeypatch.setattr(cfg, "open", lambda *a, **k: (_ for _ in ()).throw(failure), raising=False)
    elif stage in {"write", "flush"}:
        monkeypatch.setattr(cfg.os, "fdopen", FailingFile)
    else:
        target, name = {
            "dump": (cfg.yaml, "safe_dump"),
            "mkstemp": (cfg.tempfile, "mkstemp"),
            "fdopen": (cfg.os, "fdopen"),
            "fsync": (cfg.os, "fsync"),
            "replace": (cfg.os, "replace"),
        }[stage]
        monkeypatch.setattr(target, name, lambda *a, **k: (_ for _ in ()).throw(failure))

    with pytest.raises(Exception) as caught:
        _save()

    _assert_safe_error(caught.value, "config_invalid" if stage == "read" else "write_failed", caplog)
    assert (config_file.read_bytes(), config_file.stat().st_ino) == before
    assert cfg.get_config() is cached
    assert not list(config_file.parent.glob(".config_*.tmp"))


def test_should_log_safe_failures_and_retain_only_its_owned_temp_when_cleanup_fails(
    config_file: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    cached = cfg.get_config()
    before = (config_file.read_bytes(), config_file.stat().st_ino)
    assert not list(config_file.parent.glob(".config_*.tmp"))
    caplog.clear()
    caplog.set_level(logging.ERROR, logger="src.config")

    with monkeypatch.context() as faults:
        faults.setattr(cfg.os, "replace", lambda *a: (_ for _ in ()).throw(OSError(errno.EIO, PROBE)))
        faults.setattr(cfg.os, "unlink", lambda *a: (_ for _ in ()).throw(OSError(errno.EACCES, PROBE)))
        with pytest.raises(Exception) as failure:
            _save()

    residuals = list(config_file.parent.glob(".config_*.tmp"))
    try:
        _assert_safe_error(failure.value, "write_failed", caplog)
        records = [record for record in caplog.records if record.name == "src.config"]
        assert len(records) == 2
        assert [record.args[0] for record in records] == ["temp_cleanup", "publish"]
        assert str(config_file) not in caplog.text
        assert (config_file.read_bytes(), config_file.stat().st_ino) == before
        assert cfg.get_config() is cached and not cfg._config_lock.locked()
        assert len(residuals) == 1
        if os.name == "posix":
            assert residuals[0].stat().st_mode & 0o777 == 0o600
        assert str(residuals[0]) not in caplog.text
    finally:
        # Faults are restored; remove only the temp produced by this test call.
        for residual in residuals:
            residual.unlink()


def test_should_validate_the_serialized_candidate_not_only_pre_dump_objects(config_file: Path) -> None:
    cached = cfg.get_config()
    before = config_file.read_bytes()
    changed = "server:\n  port: invalid\n"

    with patch.object(cfg.yaml, "safe_dump", return_value=changed):
        with pytest.raises(Exception) as failure:
            _save()

    assert type(failure.value).__name__ == "ConfigUpdateError"
    assert failure.value.kind == "config_invalid"
    assert config_file.read_bytes() == before and cfg.get_config() is cached


@pytest.mark.skipif(os.name != "posix", reason="POSIX synthetic replacement semantics")
@pytest.mark.parametrize("link_kind", ["symlink", "hardlink"])
def test_should_replace_only_the_named_link_and_publish_a_private_file(
    config_file: Path, tmp_path: Path, link_kind: str
) -> None:
    alias = tmp_path / "synthetic-alias.yaml"
    if link_kind == "symlink":
        alias.symlink_to(config_file.name)
    else:
        os.link(config_file, alias)
    before = (config_file.read_bytes(), config_file.stat().st_ino)

    saved = cfg.update_config({"design_history": {"quick": POLICY}}, alias, validate_before_publish=True)

    assert saved.design_history.quick.model_dump() == POLICY
    assert (config_file.read_bytes(), config_file.stat().st_ino) == before
    assert not alias.is_symlink() and alias.stat().st_ino != config_file.stat().st_ino
    assert alias.stat().st_mode & 0o777 == 0o600
    assert alias.stat().st_uid == os.getuid()


def test_should_keep_existing_callers_on_their_default_path(config_file: Path) -> None:
    with patch.object(cfg.os, "fsync", side_effect=AssertionError("no opt-in fsync")):
        updated = cfg.update_config({"template": {"template_path": "new.db"}})
    assert updated.template_path == "new.db"
    config_file.write_text("app: [bad", encoding="utf-8")
    with pytest.raises(ValueError, match="配置文件格式错误"):
        cfg.update_config({"template": {"template_path": "later.db"}})


def test_should_serialize_policy_and_disjoint_legacy_writers_without_lost_updates(
    config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered, release = Event(), Event()
    started = [Event(), Event()]
    original = cfg.os.replace
    calls = 0

    def paused_replace(source: str, destination: Path) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            entered.set()
            assert release.wait(10), "test must release its own synthetic publication"
        original(source, destination)

    def legacy(index: int, update: dict[str, Any]) -> cfg.AppConfig:
        started[index].set()
        return cfg.update_config(update)

    monkeypatch.setattr(cfg.os, "replace", paused_replace)
    with ThreadPoolExecutor(max_workers=3) as pool:
        first = pool.submit(_save)
        try:
            assert entered.wait(10)
            others = [
                pool.submit(legacy, 0, {"template": {"template_path": "later.db"}}),
                pool.submit(legacy, 1, {"recycle_bin": {"interval_minutes": 23}}),
            ]
            assert all(marker.wait(10) for marker in started)
            assert cfg._config_lock.locked() and all(not future.done() for future in others)
        finally:
            release.set()
        saved = first.result(timeout=10)
        for future in others:
            future.result(timeout=10)

    assert saved.template_path == "old.db" and saved.recycle_bin.interval_minutes == 60
    final = cfg.load_config(config_file)
    assert final.design_history.quick.model_dump() == POLICY
    assert final.template_path == "later.db" and final.recycle_bin.interval_minutes == 23


def test_should_release_mutex_after_a_failed_replace_for_the_next_save(config_file: Path) -> None:
    with patch.object(cfg.os, "replace", side_effect=OSError(errno.EIO, PROBE)):
        with pytest.raises(Exception) as failure:
            _save()
    assert type(failure.value).__name__ == "ConfigUpdateError"
    with ThreadPoolExecutor(max_workers=1) as pool:
        saved = pool.submit(_save).result(timeout=10)
    assert saved.design_history.quick.model_dump() == POLICY


def test_should_fully_replace_both_policy_rules_with_last_writer_winning(config_file: Path) -> None:
    _save()
    second = {"age": {"enabled": True, "days": 2}, "size": {"enabled": False, "bytes": None}}

    saved = _save(second)

    assert saved.design_history.quick.model_dump() == second
    assert cfg.get_config().design_history.quick.model_dump() == second
