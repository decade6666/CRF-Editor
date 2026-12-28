"""Startup recovery completion and failure log lines through the real start-up path."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

import pytest

from tests.test_system_recovery_retention import _child
from src.services import system_recovery_bootstrap as bootstrap
from src.services.system_recovery_control import SystemRecoveryControl
from tests.test_system_recovery_startup import (
    _boot_recovered,
    _close_parent,
    _kill_after_fence,
    _ready_case,
)

pytestmark = pytest.mark.integration

STARTUP_LOGGER = "src.services.system_recovery_startup"


def _finished_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        record.getMessage() for record in caplog.records if record.getMessage().startswith("startup recovery finished:")
    ]


def _assert_no_private(message: str, case: Any, tmp_path: Path) -> None:
    for private in (str(tmp_path), case.actor.username, case.request_id):
        assert private not in message


def test_start_should_log_aborted_before_switch_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    case = _ready_case(tmp_path, monkeypatch)
    try:

        def child_kill() -> None:
            case.session.provider.fence = lambda **kwargs: os._exit(9)
            case.service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof)

        assert _child(child_kill) == 9
    finally:
        _close_parent(case)
    with caplog.at_level(logging.WARNING):
        recovered = _boot_recovered(case.config, monkeypatch, "b" * 32)
        try:
            assert recovered.mode == "recovery_audit", (recovered.mode, recovered.reason_code)
        finally:
            recovered.shutdown()
    lines = _finished_lines(caplog)
    assert len(lines) == 1, lines
    line = lines[0]
    assert "outcome=aborted_before_switch" in line
    assert "data unchanged" in line
    assert "restart" in line and "scheduled backups" in line and "automatic snapshots" in line
    _assert_no_private(line, case, tmp_path)


def test_start_should_log_rolled_back_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    case = _ready_case(tmp_path, monkeypatch)
    _kill_after_fence(case)
    with caplog.at_level(logging.WARNING):
        recovered = _boot_recovered(case.config, monkeypatch, "b" * 32)
        try:
            assert recovered.mode == "recovery_audit", (recovered.mode, recovered.reason_code)
        finally:
            recovered.shutdown()
    lines = _finished_lines(caplog)
    assert len(lines) == 1, lines
    line = lines[0]
    assert "outcome=rolled_back" in line
    assert "state before the restore" in line and "sign in again" in line
    assert "restart" in line and "scheduled backups" in line and "automatic snapshots" in line
    _assert_no_private(line, case, tmp_path)


def test_start_that_cannot_finish_should_still_log_a_reason_and_no_finished_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    case = _ready_case(tmp_path, monkeypatch)
    _close_parent(case)
    Path(case.config.db_path).unlink()
    with caplog.at_level(logging.WARNING):
        blocked = _boot_recovered(case.config, monkeypatch, "b" * 32)
        try:
            assert (blocked.mode, blocked.reason_code) == ("blocked", "callback_failed")
        finally:
            blocked.shutdown()
    assert _finished_lines(caplog) == []
    startup_messages = [record.getMessage() for record in caplog.records if record.name == STARTUP_LOGGER]
    assert any("active_missing_before_fence" in message for message in startup_messages), startup_messages
    for message in startup_messages:
        _assert_no_private(message, case, tmp_path)


def test_post_check_failure_after_successful_auth_should_block_without_finished_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    case = _ready_case(tmp_path, monkeypatch)
    try:

        def child_kill() -> None:
            case.session.provider.fence = lambda **kwargs: os._exit(9)
            case.service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof)

        assert _child(child_kill) == 9
    finally:
        _close_parent(case)
    real_inspect = bootstrap.generation.inspect_startup
    calls = {"count": 0}

    def inspect_then_fail(config: object) -> object:
        calls["count"] += 1
        if calls["count"] >= 2:
            raise RuntimeError("synthetic post-check failure")
        return real_inspect(config)

    monkeypatch.setattr(bootstrap.generation, "inspect_startup", inspect_then_fail)
    with caplog.at_level(logging.WARNING):
        blocked = _boot_recovered(case.config, monkeypatch, "b" * 32)
        try:
            assert (blocked.mode, blocked.reason_code) == ("blocked", "recovery_incomplete")
        finally:
            blocked.shutdown()
    assert _finished_lines(caplog) == []
    control = SystemRecoveryControl(case.config)
    try:
        assert control.get_request(case.request_id).phase == "aborted_before_switch"
    finally:
        control.close()
