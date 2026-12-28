"""C8 pair-removal refusal paths: real corrupt rows, real files, real schemas."""

from __future__ import annotations

import logging
import os
import shutil
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_errors import (
    SYSTEM_RECOVERY_INVALID_INPUT,
    SYSTEM_RECOVERY_NOT_FOUND,
    SYSTEM_RECOVERY_STORAGE_INVALID,
    SystemRecoveryError,
)
from src.services.system_recovery_service import SystemRecoveryService
from src.services.system_recovery_storage import build_layout
from src.services.system_recovery_types import recovery_contract_digest
from tests.recovery_control_helpers import direct_control_connect
from tests.recovery_pair_removal_file_helpers import (
    _case_paths,
    _file_hashes,
    _four_historical,
    _historical_case,
    _retention,
    non_decreasing_control_clock,
)
from tests.test_system_recovery_pair_removal_repair import (
    _insert_fake_retained_pair,
    _insert_fake_terminal_request,
)
import tests.test_system_recovery_control as control_tests
import tests.test_system_recovery_switch_control_adoption as adoption
from tests.test_system_recovery_switch import _close_case as _close_adoption_case

NOW = "2026-12-17T12:00:00Z"
LOGGER = "src.services.system_recovery_retention"
pytestmark = pytest.mark.usefixtures(non_decreasing_control_clock.__name__)


def _execute(config, sql: str, params: tuple = ()) -> None:
    connection = direct_control_connect(config)
    try:
        connection.execute(sql, params)
    finally:
        connection.close()


def _corrupt_update(config, sql: str, params: tuple = ()) -> None:
    connection = direct_control_connect(config)
    try:
        connection.execute("PRAGMA ignore_check_constraints = ON")
        connection.execute(sql, params)
        connection.execute("PRAGMA ignore_check_constraints = OFF")
    finally:
        connection.close()


def _control_snapshot(config) -> tuple[list[tuple], dict[str, list[tuple] | None]]:
    connection = direct_control_connect(config)
    try:
        schema = [
            tuple(row)
            for row in connection.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name")
        ]
        tables: dict[str, list[tuple] | None] = {}
        for table in (
            "recovery_request",
            "recovery_retained_pair",
            "recovery_protection_artifact",
            "recovery_pair_removal",
        ):
            present = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
            ).fetchone()
            tables[table] = (
                None
                if present is None
                else [tuple(row) for row in connection.execute(f"SELECT * FROM {table} ORDER BY rowid")]
            )
        return schema, tables
    finally:
        connection.close()


def _files(config, victim) -> dict[str, dict[str, str]]:
    return {str(path): _file_hashes(path) for path in _case_paths(config, victim)}


def _messages(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == LOGGER]


def _removal_removed_at(config, pair_id: str) -> str | None:
    connection = direct_control_connect(config)
    try:
        row = connection.execute(
            "SELECT removed_at FROM recovery_pair_removal WHERE pair_id = ?", (pair_id,)
        ).fetchone()
        return None if row is None else row["removed_at"]
    finally:
        connection.close()


# --- retention: path and reference refusals ---------------------------------


def test_invalid_protection_path_count_should_refuse_without_deleting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed")
    try:
        before_files = _files(case.config, case.victim)
        before_db = _control_snapshot(case.config)
        paths = _case_paths(case.config, case.victim)[:7]
        retention = _retention()
        with monkeypatch.context() as patch:
            patch.setattr(retention, "protection_artifact_paths", lambda config, layout, pid: tuple(paths))
            caplog.clear()
            with caplog.at_level(logging.WARNING, logger=LOGGER):
                assert retention.finish_pair_removals(case.config) is False
        assert _files(case.config, case.victim) == before_files
        assert _control_snapshot(case.config) == before_db
        assert _removal_removed_at(case.config, case.victim.pair_id) is None
        assert any("location=protection/row reason=protection_paths_invalid" in m for m in _messages(caplog))
    finally:
        case.control.close()


def test_foreign_owned_protection_directory_should_refuse_without_deleting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed")
    try:
        target = build_layout(case.config).spec("logos").artifact_path("protection", case.victim.protection_id)
        assert target.is_dir()
        before_files = _files(case.config, case.victim)
        before_db = _control_snapshot(case.config)
        real_lstat = os.lstat

        def fake_lstat(path, *args, **kwargs):
            info = real_lstat(path, *args, **kwargs)
            if Path(path) == target:
                return SimpleNamespace(
                    st_mode=info.st_mode,
                    st_nlink=info.st_nlink,
                    st_uid=os.geteuid() + 1,
                    st_dev=info.st_dev,
                )
            return info

        retention = _retention()
        with monkeypatch.context() as patch:
            patch.setattr(retention.os, "lstat", fake_lstat)
            caplog.clear()
            with caplog.at_level(logging.WARNING, logger=LOGGER):
                assert retention.finish_pair_removals(case.config) is False
        assert _files(case.config, case.victim) == before_files
        assert _control_snapshot(case.config) == before_db
        assert _removal_removed_at(case.config, case.victim.pair_id) is None
        assert any("location=protection/logos reason=path_foreign_owner" in m for m in _messages(caplog))
    finally:
        case.control.close()


def test_missing_rmtree_symlink_safety_should_refuse_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed")
    try:
        before_files = _files(case.config, case.victim)
        before_db = _control_snapshot(case.config)
        retention = _retention()
        with monkeypatch.context() as patch:
            patch.setattr(shutil.rmtree, "avoids_symlink_attacks", False)
            caplog.clear()
            with caplog.at_level(logging.WARNING, logger=LOGGER):
                assert retention.finish_pair_removals(case.config) is False
        assert _files(case.config, case.victim) == before_files
        assert _control_snapshot(case.config) == before_db
        assert _removal_removed_at(case.config, case.victim.pair_id) is None
        assert any("location=protection/logos reason=path_rmtree_unsafe" in m for m in _messages(caplog))
    finally:
        case.control.close()


@pytest.mark.parametrize("variant", ["missing", "not_directory"])
def test_directory_with_missing_or_non_directory_parent_should_refuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, variant: str
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed")
    try:
        target = build_layout(case.config).spec("logos").artifact_path("protection", case.victim.protection_id)
        parent = target.parent
        assert target.is_dir() and parent.is_dir()
        before_files = _files(case.config, case.victim)
        before_db = _control_snapshot(case.config)
        real_lstat = os.lstat
        armed = False
        retention = _retention()
        real_build = retention.build_layout

        def build_and_arm(config):
            nonlocal armed
            result = real_build(config)
            armed = True
            return result

        def fake_lstat(path, *args, **kwargs):
            if armed and Path(path) == parent:
                if variant == "missing":
                    raise FileNotFoundError(path)
                info = real_lstat(path, *args, **kwargs)
                return SimpleNamespace(st_mode=stat.S_IFREG, st_nlink=1, st_uid=info.st_uid, st_dev=info.st_dev)
            return real_lstat(path, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(retention.os, "lstat", fake_lstat)
            patch.setattr(retention, "build_layout", build_and_arm)
            caplog.clear()
            with caplog.at_level(logging.WARNING, logger=LOGGER):
                assert retention.finish_pair_removals(case.config) is False
        assert _files(case.config, case.victim) == before_files
        assert _control_snapshot(case.config) == before_db
        assert _removal_removed_at(case.config, case.victim.pair_id) is None
        reason = "path_parent_missing" if variant == "missing" else "path_parent_not_directory"
        assert any(f"location=protection/logos reason={reason}" in m for m in _messages(caplog))
    finally:
        case.control.close()


def test_pair_reference_page_truncation_should_refuse_without_deleting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed")
    try:
        connection = direct_control_connect(case.config)
        try:
            connection.execute("DELETE FROM recovery_retained_pair")
            for index in range(101):
                _insert_fake_retained_pair(connection, f"{0xB00 + index:032x}", f"{0xC00 + index:032x}")
        finally:
            connection.close()
        before_files = _files(case.config, case.victim)
        before_db = _control_snapshot(case.config)
        retention = _retention()
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger=LOGGER):
            assert retention.finish_pair_removals(case.config) is False
        assert _files(case.config, case.victim) == before_files
        assert _control_snapshot(case.config) == before_db
        assert _removal_removed_at(case.config, case.victim.pair_id) is None
        assert any("location=row/row reason=pair_reference_unchecked" in m for m in _messages(caplog))
    finally:
        case.control.close()


@pytest.mark.parametrize("variant", ["truncated", "pair_id", "request_id", "protection_id"])
def test_conflicting_artifact_reference_should_refuse_as_second_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, variant: str
) -> None:
    """Valid control rows never reach this check (the pair check refuses first); it guards a permanent deletion."""
    case = _historical_case(tmp_path, monkeypatch, outcome="completed")
    try:
        before_files = _files(case.config, case.victim)
        before_db = _control_snapshot(case.config)
        artifact = SimpleNamespace(pair_id="a" * 32, request_id="b" * 32, protection_id="c" * 32)
        if variant == "truncated":
            page = SimpleNamespace(total=2, items=(artifact,))
        else:
            setattr(artifact, variant, getattr(case.victim, variant))
            page = SimpleNamespace(total=1, items=(artifact,))
        retention = _retention()
        with monkeypatch.context() as patch:
            patch.setattr(SystemRecoveryControl, "list_protection_artifacts", lambda _self, *, limit: page)
            caplog.clear()
            with caplog.at_level(logging.WARNING, logger=LOGGER):
                assert retention.finish_pair_removals(case.config) is False
        assert _files(case.config, case.victim) == before_files
        assert _control_snapshot(case.config) == before_db
        reason = "artifact_reference_unchecked" if variant == "truncated" else "artifact_still_referenced"
        assert any(f"location=row/row reason={reason}" in m for m in _messages(caplog))
    finally:
        case.control.close()


# --- retention: stop, vanish, lstat and close failures ----------------------


def test_stop_during_preinspection_should_leave_row_and_files_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed")
    try:
        before_files = _files(case.config, case.victim)
        before_db = _control_snapshot(case.config)
        calls = 0

        def should_stop() -> bool:
            nonlocal calls
            calls += 1
            return calls >= 4

        retention = _retention()
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger=LOGGER):
            assert retention.finish_pair_removals(case.config, should_stop=should_stop) is False
        assert calls == 4
        assert _files(case.config, case.victim) == before_files
        assert _control_snapshot(case.config) == before_db
        assert _removal_removed_at(case.config, case.victim.pair_id) is None
        assert any(
            "system recovery pair removal stopped: removed=0 unfinished=1 reappeared=0" in m for m in _messages(caplog)
        )
    finally:
        case.control.close()


@pytest.mark.parametrize("kind", ["file", "dir"])
def test_vanishing_path_during_deletion_should_still_finish_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, kind: str
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed")
    try:
        if kind == "file":
            target = _case_paths(case.config, case.victim)[0]
            assert target.is_file()
            real_unlink = os.unlink

            def fake_unlink(path, *args, **kwargs):
                if Path(path) == target:
                    real_unlink(path, *args, **kwargs)
                    raise FileNotFoundError(path)
                return real_unlink(path, *args, **kwargs)

            patch = (os, "unlink", fake_unlink)
        else:
            target = build_layout(case.config).spec("logos").artifact_path("protection", case.victim.protection_id)
            assert target.is_dir()
            real_rmtree = shutil.rmtree

            def fake_rmtree(path, *args, **kwargs):
                if Path(path) == target:
                    real_rmtree(path, *args, **kwargs)
                    raise FileNotFoundError(path)
                return real_rmtree(path, *args, **kwargs)

            fake_rmtree.avoids_symlink_attacks = real_rmtree.avoids_symlink_attacks
            patch = (shutil, "rmtree", fake_rmtree)
        retention = _retention()
        with monkeypatch.context() as context:
            context.setattr(patch[0], patch[1], patch[2])
            caplog.clear()
            with caplog.at_level(logging.INFO, logger=LOGGER):
                assert retention.finish_pair_removals(case.config) is True
        assert all(not os.path.lexists(path) for path in _case_paths(case.config, case.victim))
        assert _removal_removed_at(case.config, case.victim.pair_id) is not None
        assert any(
            "system recovery pair removal complete: removed=1 unfinished=0 reappeared=0" in m for m in _messages(caplog)
        )
    finally:
        case.control.close()


def test_stop_after_deletion_should_leave_row_unfinished(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed")
    try:
        paths = _case_paths(case.config, case.victim)
        before_db = _control_snapshot(case.config)

        def should_stop() -> bool:
            return not any(os.path.lexists(path) for path in paths)

        retention = _retention()
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger=LOGGER):
            assert retention.finish_pair_removals(case.config, should_stop=should_stop) is False
        assert all(not os.path.lexists(path) for path in paths)
        assert _control_snapshot(case.config) == before_db
        assert _removal_removed_at(case.config, case.victim.pair_id) is None
        assert any(
            "system recovery pair removal stopped: removed=0 unfinished=1 reappeared=0" in m for m in _messages(caplog)
        )
    finally:
        case.control.close()


def test_finished_row_lstat_error_should_log_and_keep_reappeared_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed")
    try:
        retention = _retention()
        assert retention.finish_pair_removals(case.config) is True
        target = _case_paths(case.config, case.victim)[0]
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        target.write_bytes(b"reappeared")
        target.chmod(0o600)
        before_db = _control_snapshot(case.config)
        real_lstat = os.lstat

        def fake_lstat(path, *args, **kwargs):
            if Path(path) == target:
                raise PermissionError("synthetic lstat failure")
            return real_lstat(path, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(retention.os, "lstat", fake_lstat)
            caplog.clear()
            with caplog.at_level(logging.WARNING, logger=LOGGER):
                assert retention.finish_pair_removals(case.config) is False
        assert target.read_bytes() == b"reappeared"
        assert _control_snapshot(case.config) == before_db
        assert _removal_removed_at(case.config, case.victim.pair_id) is not None
        assert any("leftover incomplete: location=protection/manifest reason=io_error" in m for m in _messages(caplog))
    finally:
        case.control.close()


def test_control_close_failure_should_be_logged_without_changing_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed")
    try:
        retention = _retention()

        def failing_close(self) -> None:
            raise RuntimeError("synthetic close failure")

        with monkeypatch.context() as patch:
            patch.setattr(SystemRecoveryControl, "close", failing_close)
            caplog.clear()
            with caplog.at_level(logging.WARNING, logger=LOGGER):
                assert retention.finish_pair_removals(case.config) is True
        assert any(
            "close failed: reason=close_failed removed=1 unfinished=0 reappeared=0" in m for m in _messages(caplog)
        )
        assert _removal_removed_at(case.config, case.victim.pair_id) is not None
    finally:
        case.control.close()


# --- types and service ------------------------------------------------------


@pytest.mark.parametrize("contract", ["", 1, None])
def test_recovery_contract_digest_should_reject_invalid_contract(contract: object) -> None:
    with pytest.raises(ValueError, match="contract must be a non-empty string"):
        recovery_contract_digest(None, contract=contract)
    assert recovery_contract_digest(None, contract="custom") != recovery_contract_digest(None)


def test_receipt_phase_check_should_propagate_non_not_found_control_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = adoption._two_request_case(tmp_path, monkeypatch)
    try:
        config = case["config"]
        control = case["control"]
        session = case["session"]
        service = case["service"]
        request_id = case["request_id"]
        with adoption._raw_control(config) as raw:
            for index in range(3):
                fake_request = f"{0x40 + index:032x}"
                _insert_fake_terminal_request(raw, fake_request, "completed")
                _insert_fake_retained_pair(raw, f"{0x60 + index:032x}", fake_request)
        fresh = SystemRecoveryService(config, session=session, control=control, callbacks=service._callbacks)
        failing_request = f"{0x40:032x}"
        real_get = control.get_request

        def failing_get(request_id_value: str):
            if request_id_value == failing_request:
                raise SystemRecoveryError(SYSTEM_RECOVERY_STORAGE_INVALID, "synthetic storage unavailable", 500)
            return real_get(request_id_value)

        monkeypatch.setattr(control, "get_request", failing_get)
        with pytest.raises(SystemRecoveryError) as refused:
            fresh.read_authoritative_receipt(request_id)
        assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        assert refused.value.detail == "synthetic storage unavailable"
    finally:
        _close_adoption_case(case["session"], case["control"])


# --- control: corrupt pair-removal rows and schema --------------------------


def test_pair_removal_row_without_request_should_be_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed")
    try:
        _execute(
            case.config,
            "INSERT INTO recovery_pair_removal(pair_id,request_id,protection_id,created_at,requested_at,removed_at)"
            " VALUES(?,?,NULL,?,?,NULL)",
            ("f" * 32, "e" * 32, NOW, NOW),
        )
        before_files = _files(case.config, case.victim)
        before_db = _control_snapshot(case.config)
        with pytest.raises(SystemRecoveryError) as refused:
            case.control.list_pair_removals()
        assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        retention = _retention()
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger=LOGGER):
            assert retention.finish_pair_removals(case.config) is False
        assert _files(case.config, case.victim) == before_files
        assert _control_snapshot(case.config) == before_db
        assert _removal_removed_at(case.config, case.victim.pair_id) is None
        assert any("failed: location=row/row reason=SYSTEM_RECOVERY_STORAGE_INVALID" in m for m in _messages(caplog))
    finally:
        case.control.close()


def test_replaced_pair_selection_should_skip_excluded_request_and_return_none_when_all_targeted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = _four_historical(tmp_path, monkeypatch)
    try:
        connection = direct_control_connect(base.config)
        try:
            row = base.control._replaced_pair_row_in(
                connection,
                target_kind="full_set",
                target_id="f" * 32,
                exclude_request_id=base.pairs[0].request_id,
            )
            assert row is not None and row["pair_id"] == base.pairs[1].pair_id
            connection.execute("UPDATE recovery_retained_pair SET protection_id = ?", ("c" * 32,))
        finally:
            connection.close()
        assert base.control.replaced_pair_record("protection", "c" * 32) is None
    finally:
        base.control.close()


def test_invalid_replaced_pair_kind_should_be_refused(tmp_path: Path) -> None:
    config, _clock, _snapshot, control = control_tests._initialized(tmp_path)
    try:
        before_db = _control_snapshot(config)
        for kind in ("unknown", 1):
            with pytest.raises(SystemRecoveryError) as refused:
                control.replaced_pair_record(kind, "a" * 32)
            assert refused.value.code == SYSTEM_RECOVERY_INVALID_INPUT
            assert refused.value.status_code == 400
        assert _control_snapshot(config) == before_db
    finally:
        control.close()


@pytest.mark.parametrize(
    "variant",
    ["binding", "artifact_request", "artifact_protection_hex", "artifact_protection_mismatch"],
)
def test_move_pair_row_should_refuse_corrupt_binding_or_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, variant: str
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed")
    try:
        other = next(pair for pair in case.remaining if pair.request_id != case.current)
        if variant == "binding":
            _execute(
                case.config,
                "UPDATE recovery_retained_pair SET state = 'active', protection_id = NULL,"
                " old_generation_id = NULL, activated_at = NULL WHERE pair_id = ?",
                (other.pair_id,),
            )
        elif variant == "artifact_request":
            _execute(
                case.config,
                "UPDATE recovery_protection_artifact SET request_id = ? WHERE pair_id = ?",
                (case.victim.request_id, other.pair_id),
            )
        elif variant == "artifact_protection_hex":
            _corrupt_update(
                case.config,
                "UPDATE recovery_protection_artifact SET protection_id = 'bad' WHERE pair_id = ?",
                (other.pair_id,),
            )
        else:
            _execute(
                case.config,
                "UPDATE recovery_protection_artifact SET protection_id = ? WHERE pair_id = ?",
                ("d" * 32, other.pair_id),
            )
        _execute(
            case.config,
            "UPDATE recovery_request SET phase = 'aborted_before_switch' WHERE request_id = ?",
            (other.request_id,),
        )
        before_files = _files(case.config, case.victim)
        before_db = _control_snapshot(case.config)
        retention = _retention()
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger=LOGGER):
            assert retention.finish_pair_removals(case.config) is False
        assert _files(case.config, case.victim) == before_files
        assert _control_snapshot(case.config) == before_db
        assert _removal_removed_at(case.config, case.victim.pair_id) is None
        assert any("failed: location=row/row reason=SYSTEM_RECOVERY_STORAGE_INVALID" in m for m in _messages(caplog))
    finally:
        case.control.close()


def test_retained_pair_delete_race_should_refuse_without_moving_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed")
    try:
        other = next(pair for pair in case.remaining if pair.request_id != case.current)
        _execute(
            case.config,
            "CREATE TRIGGER ignore_retained_pair_delete BEFORE DELETE ON recovery_retained_pair"
            " BEGIN SELECT RAISE(IGNORE); END",
        )
        _execute(
            case.config,
            "UPDATE recovery_request SET phase = 'aborted_before_switch' WHERE request_id = ?",
            (other.request_id,),
        )
        before_files = _files(case.config, case.victim)
        before_db = _control_snapshot(case.config)
        retention = _retention()
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger=LOGGER):
            assert retention.finish_pair_removals(case.config) is False
        assert _files(case.config, case.victim) == before_files
        assert _control_snapshot(case.config) == before_db
        assert _removal_removed_at(case.config, case.victim.pair_id) is None
        assert len(case.control.list_pair_removals()) == 1
        assert any("failed: location=row/row reason=SYSTEM_RECOVERY_STORAGE_INVALID" in m for m in _messages(caplog))
    finally:
        case.control.close()


def test_finish_pair_removal_without_schema_should_return_not_found(tmp_path: Path) -> None:
    config, _clock, _snapshot, control = control_tests._initialized(tmp_path)
    try:
        before_db = _control_snapshot(config)
        with pytest.raises(SystemRecoveryError) as refused:
            control.finish_pair_removal("a" * 32)
        assert refused.value.code == SYSTEM_RECOVERY_NOT_FOUND
        assert refused.value.status_code == 404
        assert _control_snapshot(config) == before_db
    finally:
        control.close()


def test_pair_removal_schema_with_extra_index_should_be_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed")
    try:
        _execute(
            case.config,
            "CREATE INDEX extra_pair_removal_idx ON recovery_pair_removal(created_at)",
        )
        before_files = _files(case.config, case.victim)
        before_db = _control_snapshot(case.config)
        with pytest.raises(SystemRecoveryError) as refused:
            case.control.list_pair_removals()
        assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        retention = _retention()
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger=LOGGER):
            assert retention.finish_pair_removals(case.config) is False
        assert _files(case.config, case.victim) == before_files
        assert _control_snapshot(case.config) == before_db
        assert _removal_removed_at(case.config, case.victim.pair_id) is None
        assert any("failed: location=row/row reason=SYSTEM_RECOVERY_STORAGE_INVALID" in m for m in _messages(caplog))
    finally:
        case.control.close()


@pytest.mark.parametrize(
    "ddl",
    [
        'CREATE TABLE "RECOVERY_PAIR_REMOVAL" (pair_id TEXT PRIMARY KEY NOT NULL,'
        " request_id TEXT NOT NULL UNIQUE, protection_id TEXT UNIQUE, created_at TEXT NOT NULL,"
        " requested_at TEXT NOT NULL, removed_at TEXT)",
        "CREATE TABLE recovery_pair_removal (pair_id TEXT PRIMARY KEY NOT NULL,"
        " request_id TEXT NOT NULL UNIQUE, protection_id TEXT UNIQUE, created_at TEXT NOT NULL,"
        " requested_at TEXT NOT NULL, removed_at TEXT)",
    ],
    ids=["wrong_table_name", "noncanonical_sql"],
)
def test_pair_removal_schema_with_wrong_name_or_sql_should_be_refused(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, ddl: str
) -> None:
    config, _clock, _snapshot, control = control_tests._initialized(tmp_path)
    try:
        _execute(config, ddl)
        before_db = _control_snapshot(config)
        with pytest.raises(SystemRecoveryError) as refused:
            control.list_pair_removals()
        assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        retention = _retention()
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger=LOGGER):
            assert retention.finish_pair_removals(config) is False
        assert _control_snapshot(config) == before_db
        assert any("failed: location=row/row reason=SYSTEM_RECOVERY_STORAGE_INVALID" in m for m in _messages(caplog))
    finally:
        control.close()


@pytest.mark.parametrize(
    ("column", "value"),
    [("pair_id", "bad"), ("protection_id", "bad")],
    ids=["pair_id", "protection_id"],
)
def test_pair_removal_row_with_invalid_hex_field_should_be_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    column: str,
    value: str,
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed")
    try:
        _corrupt_update(
            case.config,
            f"UPDATE recovery_pair_removal SET {column} = ? WHERE pair_id = ?",
            (value, case.victim.pair_id),
        )
        before_files = _files(case.config, case.victim)
        before_db = _control_snapshot(case.config)
        with pytest.raises(SystemRecoveryError) as refused:
            case.control.list_pair_removals()
        assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        retention = _retention()
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger=LOGGER):
            assert retention.finish_pair_removals(case.config) is False
        assert _files(case.config, case.victim) == before_files
        assert _control_snapshot(case.config) == before_db
        key = value if column == "pair_id" else case.victim.pair_id
        assert _removal_removed_at(case.config, key) is None
        assert any("failed: location=row/row reason=SYSTEM_RECOVERY_STORAGE_INVALID" in m for m in _messages(caplog))
    finally:
        case.control.close()


def test_finished_pair_removal_row_with_invalid_removed_at_should_be_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed")
    try:
        retention = _retention()
        assert retention.finish_pair_removals(case.config) is True
        _corrupt_update(
            case.config,
            "UPDATE recovery_pair_removal SET removed_at = 'bad' WHERE pair_id = ?",
            (case.victim.pair_id,),
        )
        before_files = _files(case.config, case.victim)
        before_db = _control_snapshot(case.config)
        with pytest.raises(SystemRecoveryError) as refused:
            case.control.list_pair_removals()
        assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger=LOGGER):
            assert retention.finish_pair_removals(case.config) is False
        assert _files(case.config, case.victim) == before_files
        assert _control_snapshot(case.config) == before_db
        assert _removal_removed_at(case.config, case.victim.pair_id) == "bad"
        assert any("failed: location=row/row reason=SYSTEM_RECOVERY_STORAGE_INVALID" in m for m in _messages(caplog))
    finally:
        case.control.close()
