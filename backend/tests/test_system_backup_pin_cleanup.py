"""Cleanup-latest-good pin retry/log, startup leftover cleanup and protection retention."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.services import system_backup_control as control
from src.services import system_backup_retention as retention
from src.services.system_backup_errors import SystemBackupError
from tests.recovery_lifecycle_helpers import initialize_installation, make_lifecycle_config
from tests.test_system_backup_retention import ACTOR, NOW, _config, _seeded, _store
from tests.test_system_recovery_lifecycle_auth_bridge import _install_main_stubs


@pytest.mark.unit
def test_failed_pin_release_should_retry_once_and_log_reason_code_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    set_id = "a" * 32
    pin = store.pin_set(set_id, purpose=retention.CLEANUP_PIN_PURPOSE)
    calls: list[int] = []

    def failing(pin_id: int) -> None:
        calls.append(pin_id)
        raise SystemBackupError("SYSTEM_BACKUP_STORAGE_INVALID", "synthetic detail /private/path", 500)

    monkeypatch.setattr(store, "release_pin", failing)
    with caplog.at_level(logging.WARNING):
        retention._release_pin(store, pin)
    assert calls == [pin, pin]
    messages = [
        record.getMessage() for record in caplog.records if record.name == "src.services.system_backup_retention"
    ]
    assert len(messages) == 1
    assert "reason=SYSTEM_BACKUP_STORAGE_INVALID" in messages[0]
    assert "synthetic detail" not in messages[0] and "/private/path" not in messages[0]


@pytest.mark.unit
def test_pin_release_should_not_log_when_retry_succeeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    set_id = "a" * 32
    pin = store.pin_set(set_id, purpose=retention.CLEANUP_PIN_PURPOSE)
    real = store.release_pin
    calls: list[int] = []

    def once(pin_id: int) -> None:
        calls.append(pin_id)
        if len(calls) == 1:
            raise SystemBackupError("SYSTEM_BACKUP_STORAGE_INVALID", "synthetic failure", 500)
        real(pin_id)

    monkeypatch.setattr(store, "release_pin", once)
    with caplog.at_level(logging.WARNING):
        retention._release_pin(store, pin)
    assert calls == [pin, pin]
    assert not store.is_pinned(set_id)
    assert not [record for record in caplog.records if record.name == "src.services.system_backup_retention"]


@pytest.mark.unit
def test_stale_cleanup_pin_removal_should_make_the_set_removable(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seeded(config, store)
    store.pin_set(ids[0], purpose=retention.CLEANUP_PIN_PURPOSE)
    store.close()
    retention.remove_stale_cleanup_pins(config)
    store = _store(config)
    assert not store.is_pinned(ids[0])
    preview = retention.build_preview(store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW)
    assert ids[0] in {item["id"] for item in preview.eligible}
    result = retention.cleanup(
        config, store, actor=ACTOR, preview_id=preview.preview_id, preview_hash_value=preview.preview_hash
    )
    assert ids[0] in result["removed_ids"]


@pytest.mark.unit
def test_stale_cleanup_pin_removal_should_leave_other_purposes_and_protection(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seeded(config, store)
    store.pin_set(ids[0], purpose="c8-restore")
    store.pin_set(ids[1], purpose=retention.CLEANUP_PIN_PURPOSE)
    store.close()
    retention.remove_stale_cleanup_pins(config)
    store = _store(config)
    assert store.is_pinned(ids[0])
    assert not store.is_pinned(ids[1])
    preview = retention.build_preview(store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW)
    assert ids[0] not in {item["id"] for item in preview.eligible}
    assert ids[0] in {item["id"] for item in preview.protected}
    descriptor = next(item for item in store.list_sets(page=1, limit=100).items if item.set_id == ids[0])
    with pytest.raises(SystemBackupError) as refused:
        retention._remove_set(config, store, descriptor)
    assert refused.value.code == "SYSTEM_BACKUP_PROTECTED"


@pytest.mark.integration
def test_normal_start_should_remove_only_leftover_cleanup_pins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import main

    config = make_lifecycle_config(tmp_path / "install")
    initialize_installation(config)
    store = control.ControlStore(config)
    try:
        store.pin_set("1" * 32, purpose=retention.CLEANUP_PIN_PURPOSE)
        store.pin_set("2" * 32, purpose="c8-restore")
    finally:
        store.close()
    events: list[str] = []
    _install_main_stubs(monkeypatch, config, events)
    with TestClient(main.app, raise_server_exceptions=False) as client:
        assert main.app.state.recovery_session.mode == "normal"
        assert client.get("/api/projects").status_code in {401, 403}
    store = control.ControlStore(config)
    try:
        assert not store.is_pinned("1" * 32)
        assert store.is_pinned("2" * 32)
        store.tombstone_set("1" * 32)
    finally:
        store.close()


@pytest.mark.integration
@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (SystemBackupError("SYSTEM_BACKUP_STORAGE_INVALID", "synthetic failure", 500), "SYSTEM_BACKUP_STORAGE_INVALID"),
        (RuntimeError("synthetic failure"), "RuntimeError"),
    ],
)
def test_stale_pin_cleanup_error_should_be_logged_and_never_stop_start(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
    reason: str,
) -> None:
    import main

    config = make_lifecycle_config(tmp_path / "install")
    initialize_installation(config)

    class BrokenStore:
        def __init__(self, _config: object) -> None:
            raise error

    monkeypatch.setattr(retention, "ControlStore", BrokenStore)
    events: list[str] = []
    _install_main_stubs(monkeypatch, config, events)
    with caplog.at_level(logging.WARNING):
        with TestClient(main.app, raise_server_exceptions=False) as client:
            assert main.app.state.recovery_session.mode == "normal"
            assert client.get("/api/projects").status_code in {401, 403}
    assert any(
        record.name == "src.services.system_backup_retention" and f"reason={reason}" in record.getMessage()
        for record in caplog.records
    )


@pytest.mark.integration
def test_normal_unavailable_start_should_keep_leftover_cleanup_pins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import main
    from src.services import system_recovery_bootstrap as bootstrap

    config = make_lifecycle_config(tmp_path / "install")
    store = control.ControlStore(config)
    try:
        store.initialize()
        store.pin_set("1" * 32, purpose=retention.CLEANUP_PIN_PURPOSE)
        store.pin_set("2" * 32, purpose="c8-restore")
    finally:
        store.close()
    events: list[str] = []
    _install_main_stubs(monkeypatch, config, events)
    monkeypatch.setattr(bootstrap.sys, "platform", "win32")
    monkeypatch.setattr(bootstrap, "fcntl", None)
    for name in ("recovery_session", "recovery_loop", "recovery_coordinator"):
        monkeypatch.setattr(main.app.state, name, None, raising=False)
    with TestClient(main.app, raise_server_exceptions=False) as client:
        session = main.app.state.recovery_session
        assert (session.mode, session.reason_code) == ("normal_unavailable", "unsupported_platform")
        assert session.lock is None
        assert client.get("/api/projects").status_code in {401, 403}
    store = control.ControlStore(config)
    try:
        assert store.is_pinned("1" * 32)
        assert store.is_pinned("2" * 32)
    finally:
        store.close()
