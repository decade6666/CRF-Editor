"""C8: the backup scheduler releases expired restore previews and survives a failed release."""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.services import system_backup_guard as backup_guard
from src.services.system_backup_control import ControlStore, OperationOwner
from src.services.system_backup_errors import SYSTEM_BACKUP_BUSY, SystemBackupError
from src.services.system_backup_worker import BackupHost
from src.services.system_recovery_control import SystemRecoveryControl
from tests import test_system_recovery_review_creation as reviews
from tests.recovery_lifecycle_helpers import make_lifecycle_config

pytestmark = pytest.mark.integration


def _owner_row(store: ControlStore) -> tuple[str, str] | None:
    with store._connect(write=False) as connection:
        row = connection.execute("SELECT kind, run_id FROM owner WHERE id = 1").fetchone()
    return None if row is None else (row["kind"], row["run_id"])


def test_new_owner_claim_is_refused_while_a_recovery_preview_runs(tmp_path: Path) -> None:
    store = ControlStore(make_lifecycle_config(tmp_path / "host", backup_root=tmp_path / "backups"))
    store.initialize()
    try:
        with backup_guard.recovery_preview_slot():
            for kind in ("full", "restore"):
                with pytest.raises(SystemBackupError) as busy:
                    store.acquire_active_owner(OperationOwner(kind=kind, run_id="8" * 32))
                assert (busy.value.code, busy.value.status_code) == (SYSTEM_BACKUP_BUSY, 409)
            assert _owner_row(store) is None
        owner = OperationOwner(kind="restore", run_id="9" * 32)
        store.acquire_active_owner(owner)
        assert _owner_row(store) == ("restore", owner.run_id)
    finally:
        store.close()


def test_exact_repeat_owner_claim_is_accepted_during_a_recovery_preview(tmp_path: Path) -> None:
    store = ControlStore(make_lifecycle_config(tmp_path / "host", backup_root=tmp_path / "backups"))
    store.initialize()
    try:
        owner = OperationOwner(kind="restore", run_id="9" * 32)
        store.acquire_active_owner(owner)
        with backup_guard.recovery_preview_slot():
            store.acquire_active_owner(owner)
            with pytest.raises(SystemBackupError) as busy:
                store.acquire_active_owner(OperationOwner(kind="restore", run_id="8" * 32))
            assert busy.value.code == SYSTEM_BACKUP_BUSY
        assert _owner_row(store) == ("restore", owner.run_id)
    finally:
        store.close()


@pytest.fixture
def expired(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """One expired review with its pin, and a host that records whether its tick went on."""
    with reviews._full_set_case(tmp_path, monkeypatch) as case, reviews._binding(case):
        case.service.create_review(case.actor, **reviews._selector(case))
        reviews._exec(case.config, "UPDATE recovery_review SET expires_at='2020-01-01T00:00:00Z'")
        host = BackupHost(control_factory=ControlStore)
        host._config, host._control = case.config, ControlStore(case.config)
        went_on: list[int] = []

        def busy() -> bool:
            went_on.append(1)
            return True

        monkeypatch.setattr(host, "busy", busy)
        try:
            yield SimpleNamespace(config=case.config, host=host, went_on=went_on)
        finally:
            host._control.close()


def test_tick_should_release_an_expired_review_with_its_pin(expired: SimpleNamespace) -> None:
    expired.host.tick()
    assert (reviews._review_rows(expired.config), reviews._pin_rows(expired.config)) == ([], [])
    assert expired.went_on == [1]


def test_failed_release_should_not_stop_the_schedule_and_be_retried(
    expired: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def failing(_self: SystemRecoveryControl) -> None:
        raise RuntimeError("synthetic control failure")

    with monkeypatch.context() as patch, caplog.at_level(logging.WARNING):
        patch.setattr(SystemRecoveryControl, "sweep_expired_reviews", failing)
        expired.host.tick()
    assert expired.went_on == [1]
    assert "过期的恢复预览未能清理" in caplog.text
    assert len(reviews._pin_rows(expired.config)) == 1
    expired.host.tick()
    assert reviews._pin_rows(expired.config) == []
