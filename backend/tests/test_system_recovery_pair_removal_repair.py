"""C8 step 3: repair of skipped removals, contract guard, aborted-first victim rule and reappearing files."""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
from pathlib import Path

import pytest

from src.services import system_recovery_generation as generation
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_errors import SYSTEM_RECOVERY_INTEGRITY_FAILED, SystemRecoveryError
from src.services.system_recovery_protection import load_protection, protection_artifact_paths
from src.services.system_recovery_service import SystemRecoveryService
from src.services.system_recovery_storage import build_layout
from src.services.system_recovery_types import (
    MAX_RETENTION_PAIRS,
    MAX_STORED_PAIRS,
    recovery_contract_digest,
)
from tests.recovery_control_helpers import FakeClock, direct_control_connect, make_config
from tests.recovery_lifecycle_helpers import enable_synthetic_production, initialize_installation
from tests.recovery_pair_removal_file_helpers import (
    _case_paths,
    _file_hashes,
    _finish_pair,
    _four_historical,
    _historical_case,
    _make_pair,
    _normal_start,
    _retention,
    non_decreasing_control_clock,
)
from tests.recovery_storage_helpers import seed_business_database
from tests.test_system_recovery_pair_removal import _abort_pair, _actor
from tests.test_system_recovery_switch import _close_case as _close_adoption_case
import tests.test_system_recovery_control as control_tests
import tests.test_system_recovery_switch_control_adoption as adoption

NOW = "2026-12-17T12:00:00Z"
RETAINED_LIMIT_TEXT = "较早的回档前保护还没有删除完，暂时不能回档。请重启应用后再试；如仍出现，请联系系统管理员。"
pytestmark = pytest.mark.usefixtures(non_decreasing_control_clock.__name__)


def _write_file(path: Path) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_bytes(b"artifact")
    path.chmod(0o600)


def _write_dir(path: Path) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.mkdir(mode=0o700, exist_ok=True)


def _recreate_paths(config, pair) -> None:
    layout = build_layout(config)
    paths = protection_artifact_paths(config, layout, pair.protection_id)
    for index, path in enumerate(paths):
        if index < 5:
            _write_file(path)
        else:
            _write_dir(path)
    for kind in ("stage", "old"):
        _write_file(layout.db.artifact_path(kind, pair.request_id))
        for companion in ("-wal", "-shm", "-journal"):
            _write_file(layout.db.artifact_path(kind, pair.request_id, companion=companion))
        for role in ("logos", "organization_logos", "history_objects"):
            _write_dir(layout.spec(role).artifact_path(kind, pair.request_id))


def test_skipped_move_should_be_repaired_at_normal_start_and_allow_a_new_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = _four_historical(tmp_path, monkeypatch)
    try:
        victim = base.pairs[0]
        victim_paths = _case_paths(base.config, victim)
        others_before = {
            str(path): _file_hashes(path) for pair in base.pairs[1:] for path in _case_paths(base.config, pair)
        }
        current = "2" * 32
        real_move = SystemRecoveryControl._move_pair_row_in

        def failing_move(self, connection, pair_row, requested_at):
            raise sqlite3.OperationalError("injected move failure")

        with monkeypatch.context() as patch:
            patch.setattr(SystemRecoveryControl, "_move_pair_row_in", failing_move)
            _pair, snapshot = _make_pair(
                base.control,
                base.config,
                base.clock,
                base.snapshot,
                current,
                contract=recovery_contract_digest(victim.pair_id),
            )
            _finish_pair(base.control, current, kind="completed")
        assert SystemRecoveryControl._move_pair_row_in is real_move
        assert base.control.count_retained_pairs() == MAX_RETENTION_PAIRS + 1
        assert base.control.list_pair_removals() == ()
        assert any(os.path.lexists(path) for path in victim_paths)

        _normal_start(base.config, monkeypatch)
        assert base.control.count_retained_pairs() == MAX_RETENTION_PAIRS
        removals = base.control.list_pair_removals()
        assert len(removals) == 1
        assert (removals[0].pair_id, removals[0].request_id) == (victim.pair_id, victim.request_id)
        assert removals[0].removed_at is not None
        assert all(not os.path.lexists(path) for path in victim_paths)
        assert {
            str(path): _file_hashes(path) for pair in base.pairs[1:] for path in _case_paths(base.config, pair)
        } == others_before
        assert base.control.replaced_pair("full_set", "a" * 32) == base.pairs[1].pair_id

        sixth = "7" * 32
        _pair, snapshot = _make_pair(
            base.control,
            base.config,
            base.clock,
            snapshot,
            sixth,
            contract=recovery_contract_digest(base.pairs[1].pair_id),
        )
        _finish_pair(base.control, sixth, kind="completed")
        assert _retention().finish_pair_removals(base.config) is True
        assert base.control.count_retained_pairs() == MAX_RETENTION_PAIRS
        assert base.control.replaced_pair("full_set", "a" * 32) == base.pairs[2].pair_id
    finally:
        base.control.close()


def test_changed_victim_should_skip_final_move_and_repair_without_deleting_unannounced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    base = _four_historical(tmp_path, monkeypatch)
    try:
        announced = base.pairs[0]
        changed = base.pairs[1]
        current = "2" * 32
        _pair, _snapshot = _make_pair(
            base.control,
            base.config,
            base.clock,
            base.snapshot,
            current,
            contract=recovery_contract_digest(announced.pair_id),
        )
        connection = direct_control_connect(base.config)
        try:
            connection.execute(
                "UPDATE recovery_retained_pair SET created_at = ? WHERE pair_id = ?",
                ("2099-01-01T00:00:00Z", announced.pair_id),
            )
        finally:
            connection.close()
        paths_before = {str(path): _file_hashes(path) for pair in base.pairs for path in _case_paths(base.config, pair)}
        with caplog.at_level(logging.WARNING, logger="src.services.system_recovery_control"):
            _finish_pair(base.control, current, kind="completed")
        warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
        assert len(warnings) == 1 and "contract_mismatch" in warnings[0]
        assert announced.pair_id not in warnings[0] and announced.request_id not in warnings[0]
        assert announced.protection_id not in warnings[0] and str(tmp_path) not in warnings[0]
        assert base.control.count_retained_pairs() == MAX_RETENTION_PAIRS + 1
        assert base.control.list_pair_removals() == ()
        assert {
            str(path): _file_hashes(path) for pair in base.pairs for path in _case_paths(base.config, pair)
        } == paths_before

        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="src.services.system_recovery_control"):
            _normal_start(base.config, monkeypatch)
        warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
        assert warnings and all("contract_mismatch" in message for message in warnings)
        assert base.control.count_retained_pairs() == MAX_RETENTION_PAIRS + 1
        assert base.control.list_pair_removals() == ()
        assert {
            str(path): _file_hashes(path) for pair in base.pairs for path in _case_paths(base.config, pair)
        } == paths_before
        with pytest.raises(SystemRecoveryError) as blocked:
            base.control.replaced_pair("full_set", "a" * 32)
        assert (blocked.value.code, blocked.value.status_code) == ("SYSTEM_RECOVERY_RETAINED_LIMIT", 507)
        assert changed.pair_id != announced.pair_id
    finally:
        base.control.close()


def test_aborted_younger_pair_should_be_named_before_older_usable_protection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_config(tmp_path / "case")
    seed_business_database(config, project_revisions={1: 5})
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    clock = FakeClock()
    control = SystemRecoveryControl(config, clock=clock)
    try:
        usable = []
        for rid in ("3" * 32, "4" * 32, "5" * 32):
            pair, snapshot = _make_pair(control, config, clock, snapshot, rid)
            _finish_pair(control, rid, kind="rolled_back")
            usable.append(pair)
        aborted = _abort_pair(control, _actor(snapshot.generation), "6" * 32)
        assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
        assert control.replaced_pair("full_set", "a" * 32) == aborted.pair_id
        current = "2" * 32
        _pair, snapshot = _make_pair(
            control,
            config,
            clock,
            snapshot,
            current,
            contract=recovery_contract_digest(aborted.pair_id),
        )
        _finish_pair(control, current, kind="completed")
        removals = control.list_pair_removals()
        assert [row.pair_id for row in removals] == [aborted.pair_id]
        assert _retention().finish_pair_removals(config) is True
        assert control.list_pair_removals()[0].removed_at is not None
        assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
        remaining = {item.pair_id for item in control.list_retained_pairs(limit=10).items}
        assert usable[0].pair_id in remaining and aborted.pair_id not in remaining
        loaded = load_protection(config, usable[0].protection_id, usable[0].manifest_sha256, snapshot=snapshot)
        assert loaded.source_id == usable[0].protection_id
        assert control.replaced_pair("full_set", "a" * 32) == usable[0].pair_id
    finally:
        control.close()


def test_repair_should_choose_newest_request_by_rowid_when_clock_moves_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = _four_historical(tmp_path, monkeypatch)
    try:
        victim = base.pairs[0]
        victim_paths = _case_paths(base.config, victim)
        current = "2" * 32

        def failing_move(self, connection, pair_row, requested_at):
            raise sqlite3.OperationalError("injected move failure")

        with monkeypatch.context() as patch:
            patch.setattr(SystemRecoveryControl, "_move_pair_row_in", failing_move)
            _pair, snapshot = _make_pair(
                base.control,
                base.config,
                base.clock,
                base.snapshot,
                current,
                contract=recovery_contract_digest(victim.pair_id),
            )
            _finish_pair(base.control, current, kind="completed")
        assert base.control.count_retained_pairs() == MAX_RETENTION_PAIRS + 1
        connection = direct_control_connect(base.config)
        try:
            connection.execute(
                "UPDATE recovery_request SET created_at = ? WHERE request_id = ?",
                ("2026-01-01T00:00:00Z", current),
            )
            for pair in base.pairs:
                connection.execute(
                    "UPDATE recovery_request SET created_at = ? WHERE request_id = ?",
                    ("2026-12-17T12:00:00Z", pair.request_id),
                )
        finally:
            connection.close()
        assert (
            base.control.get_request(current).created_at < base.control.get_request(base.pairs[1].request_id).created_at
        )

        _normal_start(base.config, monkeypatch)
        assert base.control.count_retained_pairs() == MAX_RETENTION_PAIRS
        removals = base.control.list_pair_removals()
        assert len(removals) == 1
        assert (removals[0].pair_id, removals[0].request_id) == (victim.pair_id, victim.request_id)
        assert removals[0].removed_at is not None
        assert all(not os.path.lexists(path) for path in victim_paths)
    finally:
        base.control.close()


def test_over_four_pairs_should_use_unfinished_removal_text(tmp_path: Path) -> None:
    _config, _clock, snapshot, control = control_tests._initialized(tmp_path)
    try:
        actor = control_tests._actor(snapshot.generation)
        raw = direct_control_connect(control._config)
        try:
            for index in range(MAX_STORED_PAIRS):
                raw.execute(
                    "INSERT INTO recovery_retained_pair(pair_id,request_id,state,protection_id,"
                    "old_generation_id,created_at,activated_at) VALUES(?,?,'incomplete',NULL,NULL,?,NULL)",
                    (f"{index + 1:032x}", f"{index + 11:032x}", NOW),
                )
        finally:
            raw.close()
        with pytest.raises(SystemRecoveryError) as replaced:
            control.replaced_pair_record("full_set", "a" * 32)
        assert (replaced.value.code, replaced.value.status_code) == ("SYSTEM_RECOVERY_RETAINED_LIMIT", 507)
        assert replaced.value.detail == RETAINED_LIMIT_TEXT
        publication = control_tests._publish(control, actor, target_id="e" * 32)
        with pytest.raises(SystemRecoveryError) as accepted:
            control.accept_request(
                actor,
                **control_tests._accept_kwargs(publication, target_id="e" * 32, request_id="4" * 32),
            )
        assert (accepted.value.code, accepted.value.status_code) == ("SYSTEM_RECOVERY_RETAINED_LIMIT", 507)
        assert accepted.value.detail == RETAINED_LIMIT_TEXT
    finally:
        control.close()


def test_reappeared_files_of_finished_removal_should_be_removed_at_normal_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed", victim_kind="old")
    try:
        assert _retention().finish_pair_removals(case.config) is True
        removal = case.control.list_pair_removals()[0]
        removed_at = removal.removed_at
        assert removed_at is not None
        victim_paths = _case_paths(case.config, case.victim)
        assert all(not os.path.lexists(path) for path in victim_paths)
        _recreate_paths(case.config, case.victim)
        assert all(os.path.lexists(path) for path in victim_paths)
        assert _retention().leftovers_recognised(case.config, case.snapshot) is True
        assert generation.inspect_startup(case.config).state == "initialized"
        with caplog.at_level(logging.INFO, logger="src.services.system_recovery_retention"):
            _normal_start(case.config, monkeypatch)
        assert any("reappeared=1" in record.getMessage() for record in caplog.records)
        assert all(not os.path.lexists(path) for path in victim_paths)
        assert case.control.list_pair_removals()[0].removed_at == removed_at
        assert _retention().leftovers_recognised(case.config, case.snapshot) is True
        _normal_start(case.config, monkeypatch)
        assert case.control.list_pair_removals()[0].removed_at == removed_at
    finally:
        case.control.close()


@pytest.mark.parametrize("kind", ["symlink", "wrong_type"])
def test_reappeared_link_or_wrong_type_of_finished_removal_should_be_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed", victim_kind="old")
    try:
        assert _retention().finish_pair_removals(case.config) is True
        removed_at = case.control.list_pair_removals()[0].removed_at
        assert removed_at is not None
        _recreate_paths(case.config, case.victim)
        layout = build_layout(case.config)
        target_path = protection_artifact_paths(case.config, layout, case.victim.protection_id)[1]
        logos_dir = layout.spec("logos").artifact_path("protection", case.victim.protection_id)
        outside = tmp_path / "outside-target"
        outside.write_bytes(b"outside-bytes")
        if kind == "symlink":
            target_path.unlink()
            os.symlink(outside, target_path)
            mutated = target_path
        else:
            shutil.rmtree(logos_dir)
            logos_dir.write_bytes(b"not-a-directory")
            mutated = logos_dir
        assert _retention().leftovers_recognised(case.config, case.snapshot) is False
        assert generation.inspect_startup(case.config).state == "blocked_artifacts"
        assert _retention().finish_pair_removals(case.config) is False
        assert os.path.lexists(mutated)
        assert outside.read_bytes() == b"outside-bytes"
        assert case.control.list_pair_removals()[0].removed_at == removed_at
    finally:
        case.control.close()


def test_upload_volume_missing_at_deletion_time_and_back_later(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed", victim_kind="old")
    try:
        upload = Path(case.config.upload_path)
        keep = upload / "keep-me.txt"
        keep.write_bytes(b"keep-me")
        keep.chmod(0o600)
        upload_paths = [path for path in _case_paths(case.config, case.victim) if path.is_relative_to(upload)]
        reappear = [path for path in upload_paths if os.path.lexists(path)]
        assert reappear
        stash = tmp_path / "upload-stash"
        os.rename(upload, stash)
        assert _retention().finish_pair_removals(case.config) is True
        removal = case.control.list_pair_removals()[0]
        assert removal.removed_at is not None
        removed_at = removal.removed_at
        victim_paths = _case_paths(case.config, case.victim)
        assert all(not os.path.lexists(path) for path in upload_paths)
        assert all(not os.path.lexists(path) for path in victim_paths if path not in upload_paths)
        os.rename(stash, upload)
        assert all(os.path.lexists(path) for path in reappear)
        assert _retention().leftovers_recognised(case.config, case.snapshot) is True
        _normal_start(case.config, monkeypatch)
        assert all(not os.path.lexists(path) for path in reappear)
        assert case.control.list_pair_removals()[0].removed_at == removed_at
        assert keep.read_bytes() == b"keep-me"
    finally:
        case.control.close()


@pytest.mark.parametrize(
    ("kind", "location"),
    [("symlink", "protection/logos"), ("wrong_type", "old/database")],
)
def test_refused_row_log_should_name_kind_and_role_without_ids_or_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    kind: str,
    location: str,
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed", victim_kind="old")
    try:
        layout = build_layout(case.config)
        if kind == "symlink":
            logos_dir = layout.spec("logos").artifact_path("protection", case.victim.protection_id)
            shutil.rmtree(logos_dir)
            outside = tmp_path / "outside-log"
            outside.write_bytes(b"outside")
            os.symlink(outside, logos_dir)
        else:
            old_db = layout.db.artifact_path("old", case.victim.request_id)
            old_db.unlink()
            old_db.mkdir(mode=0o700)
        with caplog.at_level(logging.WARNING, logger="src.services.system_recovery_retention"):
            assert _retention().finish_pair_removals(case.config) is False
        messages = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
        assert messages and any(location in message for message in messages)
        for message in messages:
            assert case.victim.pair_id not in message
            assert case.victim.request_id not in message
            assert case.victim.protection_id not in message
            assert str(tmp_path) not in message
    finally:
        case.control.close()


def _insert_fake_finished_removal(config, count: int) -> None:
    connection = direct_control_connect(config)
    try:
        for index in range(count):
            request_id = f"{0x900 + index:032x}"
            pair_id = f"{0xA00 + index:032x}"
            connection.execute(
                "INSERT INTO recovery_request(request_id,review_id,actor_user_id,actor_username,actor_auth_version,"
                "generation,target_kind,target_id,expected_manifest_sha256,compatibility_digest,contract_digest,"
                "target_admin_user_id,target_admin_username,proof_verified_at,input_hash,source_pin_id,phase,outcome,"
                "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    request_id,
                    "a" * 32,
                    1,
                    "admin",
                    1,
                    "b" * 64,
                    "full_set",
                    "c" * 32,
                    "d" * 64,
                    "e" * 64,
                    "f" * 64,
                    1,
                    "admin",
                    NOW,
                    "9" * 64,
                    1,
                    "completed",
                    "completed",
                    NOW,
                    NOW,
                ),
            )
            connection.execute(
                "INSERT INTO recovery_pair_removal(pair_id,request_id,protection_id,created_at,requested_at,"
                "removed_at) VALUES(?,?,?,?,?,?)",
                (pair_id, request_id, None, NOW, NOW, NOW),
            )
    finally:
        connection.close()


def test_many_finished_rows_without_files_should_skip_without_fsync_or_counting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed", victim_kind="old")
    try:
        retention = _retention()
        assert retention.finish_pair_removals(case.config) is True
        _insert_fake_finished_removal(case.config, 16)
        assert len(case.control.list_pair_removals()) == 17
        flushed: list[str] = []
        row_allowed: list[str] = []
        real_fsync = retention.fsync_directory
        real_row_allowed = retention._row_allowed

        def spy_fsync(path: Path) -> None:
            flushed.append(str(path))
            real_fsync(path)

        def spy_row_allowed(control, row):
            row_allowed.append(row.pair_id)
            return real_row_allowed(control, row)

        monkeypatch.setattr(retention, "fsync_directory", spy_fsync)
        monkeypatch.setattr(retention, "_row_allowed", spy_row_allowed)
        with caplog.at_level(logging.INFO, logger="src.services.system_recovery_retention"):
            assert retention.finish_pair_removals(case.config) is True
        assert flushed == []
        assert row_allowed == []
        assert any(
            "removed=0" in record.getMessage() and "reappeared=0" in record.getMessage() for record in caplog.records
        )
    finally:
        case.control.close()


def _insert_fake_terminal_request(connection, request_id: str, phase: str) -> None:
    connection.execute(
        "INSERT INTO recovery_request(request_id,review_id,actor_user_id,actor_username,actor_auth_version,"
        "generation,target_kind,target_id,expected_manifest_sha256,compatibility_digest,contract_digest,"
        "target_admin_user_id,target_admin_username,proof_verified_at,input_hash,source_pin_id,phase,outcome,"
        "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            request_id,
            "a" * 32,
            1,
            "admin",
            1,
            "b" * 64,
            "full_set",
            "c" * 32,
            "d" * 64,
            "e" * 64,
            "f" * 64,
            1,
            "admin",
            NOW,
            "9" * 64,
            1,
            phase,
            "completed" if phase == "completed" else None,
            NOW,
            NOW,
        ),
    )


def _insert_fake_retained_pair(connection, pair_id: str, request_id: str) -> None:
    connection.execute(
        "INSERT INTO recovery_retained_pair(pair_id,request_id,state,protection_id,old_generation_id,created_at,"
        "activated_at) VALUES(?,?,'incomplete',NULL,NULL,?,NULL)",
        (pair_id, request_id, NOW),
    )


@pytest.mark.parametrize("variant", ["unfinished", "missing", "over_cap"])
def test_stored_pairs_over_limit_or_with_unfinished_or_missing_request_should_stay_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variant: str
) -> None:
    case = adoption._two_request_case(tmp_path, monkeypatch)
    try:
        config = case["config"]
        control = case["control"]
        session = case["session"]
        service = case["service"]
        fresh = SystemRecoveryService(config, session=session, control=control, callbacks=service._callbacks)
        request_id = case["request_id"]
        request2 = case["request2"]
        with adoption._raw_control(config) as raw:
            if variant == "unfinished":
                raw.execute("UPDATE recovery_request SET phase = 'accepted' WHERE request_id = ?", (request2,))
                for index in range(3):
                    fake_request = f"{0x40 + index:032x}"
                    _insert_fake_terminal_request(raw, fake_request, "completed")
                    _insert_fake_retained_pair(raw, f"{0x60 + index:032x}", fake_request)
            elif variant == "missing":
                for index in range(3):
                    _insert_fake_retained_pair(raw, f"{0x60 + index:032x}", f"{0x40 + index:032x}")
            else:
                for index in range(4):
                    fake_request = f"{0x40 + index:032x}"
                    _insert_fake_terminal_request(raw, fake_request, "completed")
                    _insert_fake_retained_pair(raw, f"{0x60 + index:032x}", fake_request)
        expected_count = MAX_STORED_PAIRS + 1 if variant == "over_cap" else MAX_STORED_PAIRS
        assert control.count_retained_pairs() == expected_count
        with pytest.raises(SystemRecoveryError) as refused:
            fresh.read_authoritative_receipt(request_id)
        assert refused.value.code == SYSTEM_RECOVERY_INTEGRITY_FAILED
    finally:
        _close_adoption_case(case["session"], case["control"])
