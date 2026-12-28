"""C8 B-final slice 1b: a real drain accepts recognised leftovers of finished requests.

The first test is the B-final exit condition: complete a restore, restart normally,
create a review for its protection, run a real drain, restore it, restart again.
"""

from __future__ import annotations

import asyncio
import shutil
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.services import system_maintenance as maintenance
from src.services import system_recovery_generation as generation
from src.services import system_recovery_retention as retention
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_service import SystemRecoveryService
from src.services.system_recovery_types import MAX_PROJECTION_PAGE
from tests import test_system_recovery_protection_source_restore as source_restore
from tests.recovery_control_helpers import direct_control_connect
from tests.recovery_lifecycle_helpers import (
    create_accepted_request,
    enable_synthetic_production,
    initialize_installation,
    isolated_engine,
    run_application,
)
from tests.recovery_storage_helpers import make_config, seed_business_database
from tests.test_system_recovery_retention import _artifact_path, _marker_temp_path, _sqlite_wal, _write_regular

REQUEST1 = source_restore.REQUEST1
REQUEST2 = source_restore.REQUEST2


@contextmanager
def _restarted_with_accepted_request(root: Path, monkeypatch: Any, *, wal: bool) -> Iterator[SimpleNamespace]:
    """Finish one restore, restart normally and accept a request for its protection."""
    with source_restore._first_restore_case(root, monkeypatch) as first:
        pass
    config = first.config
    with isolated_engine(monkeypatch, config):
        session = run_application(config)
        control = SystemRecoveryControl(config)
        try:
            assert session.mode == "normal", session.reason_code
            if wal:
                _sqlite_wal(config)
            case = SimpleNamespace(
                config=config,
                session=session,
                control=control,
                service=SystemRecoveryService(config, session=session, control=control, callbacks=first.callbacks),
                protection1=first.protection1,
                pre_files=first.pre_files,
                current=first.current,
                actor2=first.actor2,
            )
            with source_restore._binding(session):
                case.review = source_restore._create_protection_review(case).publication
            control.accept_request(
                case.actor2,
                request_id=REQUEST2,
                review_id=case.review.review.review_id,
                token=case.review.token,
                target_kind="protection",
                target_id=first.protection1.protection_id,
                expected_manifest_sha256=first.protection1.manifest_sha256,
                compatibility_digest=source_restore.COMPAT,
                contract_digest=source_restore.CONTRACT,
            )
            control.transition_request(REQUEST2, to_phase="admission_closed")
            yield case
        finally:
            control.close()
            session.shutdown()


def _drain(case: SimpleNamespace) -> maintenance.DrainResult:
    return asyncio.run(case.session.controller.drain_for_maintenance(timeout=20.0))


def _add_finished_requests(config: Any, count: int, *, created_at: str | None = None, template: str = REQUEST1) -> None:
    connection = direct_control_connect(config)
    try:
        columns = [row[1] for row in connection.execute("PRAGMA table_info(recovery_request)")]
        row = connection.execute("SELECT * FROM recovery_request WHERE request_id = ?", (template,)).fetchone()
        for index in range(count):
            values = dict(
                zip(columns, row, strict=True),
                request_id=f"{index:032x}",
                phase="aborted_before_switch",
                outcome="aborted_before_switch",
            )
            if created_at is not None:
                values["created_at"] = created_at
            connection.execute(
                f"INSERT INTO recovery_request({','.join(columns)}) VALUES({','.join('?' for _ in columns)})",
                [values[column] for column in columns],
            )
            connection.executemany(
                "INSERT INTO recovery_journal(request_id, seq, event_code, occurred_at) VALUES(?,?,?,?)",
                [
                    (values["request_id"], 1, "accepted", values["created_at"]),
                    (values["request_id"], 2, "aborted_before_switch", values["updated_at"]),
                ],
            )
    finally:
        connection.close()


def _assert_reopen_refused_after_abort(case: SimpleNamespace, request_id: str = REQUEST2) -> None:
    case.control.transition_request(request_id, to_phase="aborted_before_switch")
    with pytest.raises(maintenance.MaintenanceStateError, match="does not allow reopening"):
        case.session.controller.reopen_pre_fence()
    snapshot = case.session.controller.snapshot()
    assert snapshot.admission_open is False
    assert snapshot.engine_allowed is False


@pytest.mark.integration
@pytest.mark.parametrize("wal", [False, True], ids=["delete", "wal"])
def test_protection_of_finished_restore_should_be_restorable_after_restart_and_real_drain(
    tmp_path: Path, monkeypatch: Any, wal: bool
) -> None:
    with _restarted_with_accepted_request(tmp_path, monkeypatch, wal=wal) as case:
        config = case.config
        result = _drain(case)
        assert result.drained, result.reason_code
        case.control.transition_request(REQUEST2, to_phase="quiescent")
        case.service.create_pre_protection(REQUEST2)
        case.service.stage_target(REQUEST2)
        case.service.prepare_activation_plans(REQUEST2)
        outcome = case.service.apply_recovery(
            REQUEST2, previous_admin=case.actor2, target_admin_proof=case.review.review.proof
        )
        assert outcome.phase == "completed"
    connection = sqlite3.connect(config.db_path)
    try:
        assert connection.execute("SELECT DISTINCT name FROM project").fetchall() == [("before-first-restore",)]
    finally:
        connection.close()
    assert source_restore._active_files(config) == source_restore._expected_files(case.current)
    session = run_application(config)
    try:
        assert session.mode == "normal", session.reason_code
        assert session.snapshot.counter == 2
    finally:
        session.shutdown()


@pytest.mark.integration
@pytest.mark.parametrize("leftover", ["unproven_old", "active_stage", "active_protection"])
def test_drain_should_refuse_leftovers_that_are_not_recognised(tmp_path: Path, monkeypatch: Any, leftover: str) -> None:
    with _restarted_with_accepted_request(tmp_path, monkeypatch, wal=False) as case:
        if leftover == "unproven_old":
            connection = direct_control_connect(case.config)
            try:
                deleted = connection.execute(
                    "DELETE FROM recovery_switch_intent WHERE request_id = ? AND action = 'park_old'"
                    " AND resource_kind = 'logos'",
                    (REQUEST1,),
                )
                assert deleted.rowcount == 1
            finally:
                connection.close()
        elif leftover == "active_stage":
            _write_regular(_artifact_path(case.config, "database", "stage", REQUEST2))
        else:
            case.control.transition_request(REQUEST2, to_phase="quiescent")
            case.service.create_pre_protection(REQUEST2)
        result = _drain(case)
        assert result.drained is False
        assert result.reason_code == "state_refused"
        assert case.session.controller.snapshot().public_code == "recovery_blocked"


@pytest.mark.integration
def test_drain_with_leftovers_should_not_allow_reopening_in_process(tmp_path: Path, monkeypatch: Any) -> None:
    with _restarted_with_accepted_request(tmp_path, monkeypatch, wal=False) as case:
        assert _drain(case).drained
        _assert_reopen_refused_after_abort(case)
    session = run_application(case.config)
    try:
        assert session.mode == "normal", session.reason_code
    finally:
        session.shutdown()


def _remove_leftovers(config: Any) -> None:
    for root in {Path(config.db_path).parent, Path(config.upload_path), Path(config.design_history_path)}:
        for path in root.glob("?*.crf-recovery-*"):
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()


@pytest.mark.integration
def test_drain_with_leftovers_should_not_allow_reopening_after_they_are_removed(
    tmp_path: Path, monkeypatch: Any
) -> None:
    with _restarted_with_accepted_request(tmp_path, monkeypatch, wal=False) as case:
        assert _drain(case).drained
        _remove_leftovers(case.config)
        assert generation.inspect_installation(case.config).artifact_count == 0
        _assert_reopen_refused_after_abort(case)


@pytest.mark.integration
@pytest.mark.parametrize("change", ["leftover_file", "request_phase"])
def test_drain_should_refuse_when_state_changes_while_live_files_are_read(
    tmp_path: Path, monkeypatch: Any, change: str
) -> None:
    real_capture = maintenance._capture_live_baseline
    with _restarted_with_accepted_request(tmp_path, monkeypatch, wal=False) as case:

        def changing_capture(*args: Any, **kwargs: Any) -> Any:
            result = real_capture(*args, **kwargs)
            if change == "leftover_file":
                # Same number of files, so counting them would not notice.
                _artifact_path(case.config, "database", "old", REQUEST1).unlink()
                _write_regular(_artifact_path(case.config, "database", "old", "f" * 32))
            else:
                case.control.transition_request(REQUEST2, to_phase="quiescent")
            return result

        monkeypatch.setattr(maintenance, "_capture_live_baseline", changing_capture)
        result = _drain(case)
        assert result.drained is False
        assert result.reason_code == "state_refused"


@pytest.mark.integration
def test_drain_should_accept_more_requests_than_one_page_without_reopening(tmp_path: Path, monkeypatch: Any) -> None:
    with _restarted_with_accepted_request(tmp_path, monkeypatch, wal=False) as case:
        _add_finished_requests(case.config, MAX_PROJECTION_PAGE)
        result = _drain(case)
        assert result.drained, result.reason_code
        _assert_reopen_refused_after_abort(case)


@pytest.mark.integration
def test_drain_should_refuse_when_active_request_is_beyond_the_newest_page(tmp_path: Path, monkeypatch: Any) -> None:
    with _restarted_with_accepted_request(tmp_path, monkeypatch, wal=False) as case:
        _add_finished_requests(case.config, MAX_PROJECTION_PAGE, created_at="2999-01-01T00:00:00Z")
        result = _drain(case)
        assert result.drained is False
        assert result.reason_code == "state_refused"


@pytest.mark.integration
def test_drain_should_refuse_when_files_change_during_the_leftovers_check(tmp_path: Path, monkeypatch: Any) -> None:
    real_check = retention.leftovers_recognised

    def changing_check(config: Any, snapshot: Any) -> bool:
        result = real_check(config, snapshot)
        _write_regular(_marker_temp_path(config), b"")
        return result

    with _restarted_with_accepted_request(tmp_path, monkeypatch, wal=False) as case:
        monkeypatch.setattr(retention, "leftovers_recognised", changing_check)
        result = _drain(case)
        assert result.drained is False
        assert result.reason_code == "state_refused"


@pytest.mark.integration
@pytest.mark.parametrize("problem", ["unsafe_live_file", "two_unfinished", "other_generation"])
def test_drain_with_leftovers_should_still_check_live_files_and_requests(
    tmp_path: Path, monkeypatch: Any, problem: str
) -> None:
    with _restarted_with_accepted_request(tmp_path, monkeypatch, wal=False) as case:
        if problem == "unsafe_live_file":
            logo = next(path for path in (Path(case.config.upload_path) / "logos").iterdir() if path.is_file())
            logo.chmod(0o666)
        elif problem == "other_generation":
            connection = direct_control_connect(case.config)
            try:
                connection.execute(
                    "UPDATE recovery_request SET generation = ? WHERE request_id = ?", ("9" * 64, REQUEST2)
                )
            finally:
                connection.close()
        else:
            _add_finished_requests(case.config, 1)
            connection = direct_control_connect(case.config)
            try:
                connection.execute(
                    "UPDATE recovery_request SET phase = 'accepted', outcome = NULL WHERE request_id = ?", ("0" * 32,)
                )
            finally:
                connection.close()
        result = _drain(case)
        assert result.drained is False
        assert result.reason_code == "state_refused"


@pytest.mark.integration
def test_drain_should_refuse_an_incomplete_request_page(tmp_path: Path, monkeypatch: Any) -> None:
    real_list = SystemRecoveryControl.list_requests

    def incomplete(self: Any, **kwargs: Any) -> Any:
        page = real_list(self, **kwargs)
        return replace(page, total=page.total + 1)

    with _restarted_with_accepted_request(tmp_path, monkeypatch, wal=False) as case:
        monkeypatch.setattr(SystemRecoveryControl, "list_requests", incomplete)
        result = _drain(case)
        assert result.drained is False
        assert result.reason_code == "state_refused"


@pytest.mark.integration
def test_drain_without_leftovers_should_accept_more_requests_than_one_page(tmp_path: Path, monkeypatch: Any) -> None:
    config = make_config(tmp_path / "app")
    seed_business_database(config)
    enable_synthetic_production(monkeypatch)
    initialize_installation(config)
    with isolated_engine(monkeypatch, config):
        session = run_application(config)
        try:
            assert session.mode == "normal", session.reason_code
            request_id = create_accepted_request(config)
            _add_finished_requests(config, MAX_PROJECTION_PAGE, template=request_id, created_at="2000-01-01T00:00:00Z")
            control = SystemRecoveryControl(config)
            try:
                control.transition_request(request_id, to_phase="admission_closed")
                case = SimpleNamespace(session=session, control=control)
                result = _drain(case)
                assert result.drained, result.reason_code
                _assert_reopen_refused_after_abort(case, request_id)
            finally:
                control.close()
        finally:
            session.shutdown()


@pytest.mark.integration
def test_drain_with_leftovers_should_refuse_without_a_live_file_baseline(tmp_path: Path, monkeypatch: Any) -> None:
    with _restarted_with_accepted_request(tmp_path, monkeypatch, wal=False) as case:
        monkeypatch.setattr(maintenance, "_audit_capture_drain_candidate", lambda *_args, **_kwargs: (None, None, None))
        result = _drain(case)
        assert result.drained is False
        assert result.reason_code == "state_refused"


@pytest.mark.integration
def test_drain_without_leftovers_should_refuse_an_active_request_beyond_the_newest_page(
    tmp_path: Path, monkeypatch: Any
) -> None:
    config = make_config(tmp_path / "app")
    seed_business_database(config)
    enable_synthetic_production(monkeypatch)
    initialize_installation(config)
    with isolated_engine(monkeypatch, config):
        session = run_application(config)
        try:
            assert session.mode == "normal", session.reason_code
            request_id = create_accepted_request(config)
            _add_finished_requests(config, MAX_PROJECTION_PAGE, template=request_id, created_at="2999-01-01T00:00:00Z")
            result = _drain(SimpleNamespace(session=session))
            assert result.drained is False
            assert result.reason_code == "state_refused"
        finally:
            session.shutdown()
