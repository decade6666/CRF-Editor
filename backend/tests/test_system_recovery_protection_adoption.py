"""C8 A2b-C1 protection producer ownership-adoption tests."""

from __future__ import annotations

import hashlib
import json
import os
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import pytest

from tests.recovery_control_helpers import direct_control_connect
from tests.recovery_lifecycle_helpers import enable_synthetic_production, initialize_installation
from tests.recovery_storage_helpers import make_config, seed_business_database
from tests.test_system_recovery_switch import _close_case, _prepare_service_case

import src.services.system_recovery_control as control_module
import src.services.system_recovery_protection as protection_module
import src.services.system_recovery_service as service_module
from src.services.system_recovery_errors import (
    SYSTEM_RECOVERY_GENERATION_MISMATCH,
    SYSTEM_RECOVERY_INTEGRITY_FAILED,
    SYSTEM_RECOVERY_OUTCOME_UNKNOWN,
    SYSTEM_RECOVERY_RETAINED_LIMIT,
    SYSTEM_RECOVERY_STALE_STATE,
    SYSTEM_RECOVERY_STORAGE_INVALID,
    SystemRecoveryError,
)
from src.services.system_recovery_protection import (
    PROTECTION_FORMAT,
    capture_protection,
)
from src.services.system_recovery_service import SystemRecoveryService
from src.services.system_recovery_storage import WorkGuard, build_layout
from src.services.system_recovery_types import (
    MAX_RETENTION_PAIRS,
    MAX_STORED_PAIRS,
    canonical_bytes,
    derive_protection_id,
)


def _direct_setup(root: Path, monkeypatch):
    config = make_config(root)
    fixture = seed_business_database(config, project_revisions={1: 5})
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    return config, fixture, snapshot


@contextmanager
def _prepared_case(tmp_path: Path, monkeypatch):
    case = _prepare_service_case(tmp_path, monkeypatch)
    try:
        yield case
    finally:
        _close_case(case[4], case[5])


def _expected_protection_id(snapshot, request_id: str) -> str:
    derived = derive_protection_id(
        request_id=request_id,
        installation_id=snapshot.installation_id,
        control_id=snapshot.control_id,
        generation=snapshot.generation,
        counter=snapshot.counter,
    )
    legacy = hashlib.sha256(
        canonical_bytes(
            {
                "v": 1,
                "kind": "protection",
                "request_id": request_id,
                "installation_id": snapshot.installation_id,
                "control_id": snapshot.control_id,
                "generation": snapshot.generation,
                "counter": snapshot.counter,
            }
        )
    ).hexdigest()[:32]
    assert derived == legacy
    return derived


def _journal_codes(control, request_id: str) -> list[str]:
    return [item.event_code for item in control.list_journal(request_id, limit=100).items]


def _pair_rows(control):
    return control.list_retained_pairs(limit=10)


def _insert_synthetic_pairs(config, count: int, *, start: int = 0) -> None:
    connection = direct_control_connect(config)
    try:
        for offset in range(count):
            value = start + offset
            pair_id = f"{value + 0x40:02x}" * 16
            request_id = f"{value + 0x60:02x}" * 16
            connection.execute(
                "INSERT INTO recovery_retained_pair(pair_id,request_id,state,protection_id,"
                "old_generation_id,created_at,activated_at) VALUES(?,?,'incomplete',NULL,NULL,"
                "'2026-12-17T12:00:00Z',NULL)",
                (pair_id, request_id),
            )
    finally:
        connection.close()


def _assert_all_eight_absent(paths: tuple[Path, ...]) -> None:
    assert len(paths) == 8
    for path in paths:
        with pytest.raises(FileNotFoundError):
            os.lstat(path)


def test_should_enumerate_exactly_eight_distinct_protection_paths_without_filesystem_creation(
    tmp_path: Path, monkeypatch
) -> None:
    config, _fixture, _snapshot = _direct_setup(tmp_path / "paths", monkeypatch)
    layout = build_layout(config)
    protection_id = "2" * 32
    recovery = Path(config.system_backup_root) / "recovery"
    before = {path: path.exists() for path in (recovery, recovery / "protection", recovery / "scratch")}
    paths = protection_module.protection_artifact_paths(config, layout, protection_id)
    assert len(paths) == 8 and len(set(paths)) == 8
    expected = (
        Path(os.path.abspath(config.system_backup_root)) / "recovery" / "protection" / f"{protection_id}.json",
        layout.db.artifact_path("protection", protection_id),
        layout.db.artifact_path("protection", protection_id, companion="-wal"),
        layout.db.artifact_path("protection", protection_id, companion="-shm"),
        layout.db.artifact_path("protection", protection_id, companion="-journal"),
        layout.spec("logos").artifact_path("protection", protection_id),
        layout.spec("organization_logos").artifact_path("protection", protection_id),
        layout.spec("history_objects").artifact_path("protection", protection_id),
    )
    assert paths == expected
    assert all(not path.exists() and not path.is_symlink() for path in paths)
    assert {path: path.exists() for path in before} == before
    with pytest.raises(SystemRecoveryError):
        protection_module.protection_artifact_paths(config, layout, "bad")


def test_should_accept_missing_absence_paths_and_refuse_every_object_or_lstat_error(
    tmp_path: Path, monkeypatch
) -> None:
    from src.services.system_recovery_protection import require_protection_artifacts_absent

    config, _fixture, _snapshot = _direct_setup(tmp_path / "absence", monkeypatch)
    layout = build_layout(config)
    protection_id = "3" * 32
    recovery = Path(config.system_backup_root) / "recovery"
    require_protection_artifacts_absent(config, layout, protection_id)
    assert not (recovery / "protection").exists()
    assert not (recovery / "scratch").exists()
    paths = protection_module.protection_artifact_paths(config, layout, protection_id)
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
        path.write_bytes(b"existing")
        with pytest.raises(SystemRecoveryError) as existing:
            require_protection_artifacts_absent(config, layout, protection_id)
        assert existing.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        assert path.read_bytes() == b"existing"
        path.unlink()
        path.mkdir()
        try:
            with pytest.raises(SystemRecoveryError) as directory:
                require_protection_artifacts_absent(config, layout, protection_id)
            assert directory.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        finally:
            path.rmdir()
        dangling_target = path.with_name(path.name + "-missing")
        path.symlink_to(dangling_target)
        try:
            assert path.is_symlink() and not path.exists()
            with pytest.raises(SystemRecoveryError) as dangling:
                require_protection_artifacts_absent(config, layout, protection_id)
            assert dangling.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
            assert path.is_symlink() and path.readlink() == dangling_target
        finally:
            path.unlink()
        real_lstat = os.lstat
        for exc in (PermissionError(13, "denied"), NotADirectoryError(20, "not a directory")):

            def failing_lstat(target, *args, _exc=exc, _path=path, _real=real_lstat, **kwargs):
                if Path(os.fspath(target)) == _path:
                    raise _exc
                return _real(target, *args, **kwargs)

            with monkeypatch.context() as patch:
                patch.setattr(protection_module.os, "lstat", failing_lstat)
                with pytest.raises(SystemRecoveryError) as failed:
                    require_protection_artifacts_absent(config, layout, protection_id)
                assert failed.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
    with pytest.raises(SystemRecoveryError):
        require_protection_artifacts_absent(config, layout, protection_id, guard=WorkGuard(stop=lambda: True))


def test_should_refuse_direct_capture_preexisting_dangling_or_file_paths_before_creating_sidecars(
    tmp_path: Path, monkeypatch
) -> None:
    config, _fixture, snapshot = _direct_setup(tmp_path / "capture_precheck", monkeypatch)
    layout = build_layout(config)
    recovery = Path(config.system_backup_root) / "recovery"
    protection_id = "4" * 32
    manifest_path = protection_module.protection_artifact_paths(config, layout, protection_id)[0]
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(manifest_path.parent, 0o700)
    dangling_target = manifest_path.with_name("missing-target.json")
    manifest_path.symlink_to(dangling_target)
    try:
        with pytest.raises(SystemRecoveryError) as dangling:
            capture_protection(
                config,
                request_id="5" * 32,
                protection_id=protection_id,
                snapshot=snapshot,
            )
        assert dangling.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        assert manifest_path.is_symlink() and manifest_path.readlink() == dangling_target
        assert not (recovery / "scratch").exists()
    finally:
        manifest_path.unlink()
        manifest_path.parent.rmdir()

    existing_id = "6" * 32
    paths = protection_module.protection_artifact_paths(config, layout, existing_id)
    existing_file = paths[5]
    existing_file.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(existing_file.parent, 0o700)
    existing_file.write_bytes(b"preexisting-artifact")
    try:
        before_manifest = paths[0].parent.exists()
        with pytest.raises(SystemRecoveryError) as preexisting:
            capture_protection(
                config,
                request_id="7" * 32,
                protection_id=existing_id,
                snapshot=snapshot,
            )
        assert preexisting.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        assert existing_file.read_bytes() == b"preexisting-artifact"
        assert paths[0].parent.exists() == before_manifest
        assert not (recovery / "scratch").exists()
    finally:
        existing_file.unlink()

    fresh_id = "8" * 32
    descriptor = capture_protection(
        config,
        request_id="9" * 32,
        protection_id=fresh_id,
        snapshot=snapshot,
    )
    assert descriptor.protection_id == fresh_id and descriptor.file_count > 0
    assert PROTECTION_FORMAT == "system-recovery-protection-v1"


def test_should_register_durable_intent_before_capture_and_complete_once(tmp_path: Path, monkeypatch) -> None:
    with _prepared_case(tmp_path / "ordered", monkeypatch) as case:
        config, _current, _source, snapshot, _session, control, service, request_id, _actor, _proof = case
        record = control.get_request_record(request_id)
        expected_pid = derive_protection_id(
            request_id=request_id,
            installation_id=snapshot.installation_id,
            control_id=snapshot.control_id,
            generation=record.view.generation,
            counter=snapshot.counter,
        )
        assert expected_pid == _expected_protection_id(snapshot, request_id)
        layout = build_layout(config)
        paths = protection_module.protection_artifact_paths(config, layout, expected_pid)
        recovery = Path(config.system_backup_root) / "recovery"
        initial_dirs = {path: path.exists() for path in (recovery / "protection", recovery / "scratch")}
        real_capture = service_module.capture_protection
        seen = {"calls": 0}

        def observing_capture(*args, **kwargs):
            seen["calls"] += 1
            artifact = control.get_protection_artifact(request_id)
            assert artifact is not None
            assert artifact.state == "intent"
            assert artifact.protection_id == expected_pid
            assert artifact.request_id == request_id
            assert artifact.installation_id == snapshot.installation_id
            assert artifact.control_id == snapshot.control_id
            assert artifact.pre_counter == snapshot.counter
            assert artifact.pre_generation == snapshot.generation
            assert artifact.manifest_sha256 is None and artifact.verified_at is None
            pairs = _pair_rows(control)
            assert pairs.total == 1 and pairs.items[0].request_id == request_id
            assert pairs.items[0].pair_id == artifact.pair_id
            assert pairs.items[0].state == "incomplete"
            codes = _journal_codes(control, request_id)
            assert codes.count("protection_started") == 1
            assert codes.count("protection_verified") == 0
            _assert_all_eight_absent(paths)
            assert {path: path.exists() for path in initial_dirs} == initial_dirs
            assert service._protections == {}
            return real_capture(*args, **kwargs)

        monkeypatch.setattr(service_module, "capture_protection", observing_capture)
        descriptor = service.create_pre_protection(request_id)
        assert seen["calls"] == 1
        assert descriptor.protection_id == expected_pid
        assert descriptor.request_id == request_id
        artifact = control.get_protection_artifact(request_id)
        assert artifact is not None and artifact.state == "verified"
        assert artifact.protection_id == descriptor.protection_id
        assert artifact.manifest_sha256 == descriptor.manifest_sha256
        assert artifact.database_bytes == descriptor.database_bytes
        assert artifact.file_count == descriptor.file_count
        assert artifact.total_bytes == descriptor.total_bytes
        assert artifact.stored_bytes == descriptor.stored_bytes
        assert artifact.verified_at is not None
        assert control.get_request(request_id).phase == "protection_verified"
        pairs = _pair_rows(control)
        assert pairs.total == 1 and pairs.items[0].state == "incomplete"
        codes = _journal_codes(control, request_id)
        assert codes.count("protection_started") == 1
        assert codes.count("protection_verified") == 1
        assert service._protections[request_id] == (descriptor, snapshot)
        manifest_path = paths[0]
        raw = manifest_path.read_bytes()
        document = json.loads(raw.decode("utf-8"))
        assert hashlib.sha256(raw).hexdigest() == descriptor.manifest_sha256
        assert descriptor.file_count == len(document["files"])
        assert set(document) == {
            "format",
            "protection_id",
            "request_id",
            "created_at",
            "provenance",
            "database",
            "files",
            "projects",
        }
        assert "database/main.sqlite3" not in {item["logical_name"] for item in document["files"]}
        assert descriptor.total_bytes == document["database"]["bytes"] + sum(
            item["byte_count"] for item in document["files"]
        )
        assert descriptor.stored_bytes == descriptor.total_bytes + len(raw)
        assert paths[1].is_file()
        for path in paths[2:5]:
            assert not path.exists() and not path.is_symlink()
        for path in paths[5:]:
            assert path.is_dir()
        scratch_entries = list((recovery / "scratch").iterdir()) if (recovery / "scratch").exists() else []
        assert scratch_entries == []


@pytest.mark.parametrize("path_index", range(8))
def test_should_refuse_each_preexisting_path_object_before_any_registration_or_parent_creation(
    tmp_path: Path, monkeypatch, path_index: int
) -> None:
    with _prepared_case(tmp_path / f"path-{path_index}", monkeypatch) as case:
        config, _current, _source, snapshot, _session, control, service, request_id, _actor, _proof = case
        expected_pid = _expected_protection_id(snapshot, request_id)
        layout = build_layout(config)
        path = protection_module.protection_artifact_paths(config, layout, expected_pid)[path_index]
        initial_events = _journal_codes(control, request_id)
        capture_calls = []

        def unexpected_capture(*args, **kwargs):
            capture_calls.append(1)
            raise AssertionError("capture must not run when an artifact path exists")

        monkeypatch.setattr(service_module, "capture_protection", unexpected_capture)
        path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
        recovery = Path(config.system_backup_root) / "recovery"
        for kind in ("file", "dir", "dangling"):
            if kind == "file":
                path.write_bytes(b"preexisting-object")
            elif kind == "dir":
                path.mkdir()
            else:
                path.symlink_to(path.with_name(path.name + "-missing-target"))
            before_dirs = {
                directory: directory.exists() for directory in (recovery / "protection", recovery / "scratch")
            }
            try:
                with pytest.raises(SystemRecoveryError) as refused:
                    service.create_pre_protection(request_id)
                assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
                assert os.path.lexists(path)
                if kind == "file":
                    assert path.read_bytes() == b"preexisting-object"
                elif kind == "dir":
                    assert path.is_dir() and not path.is_symlink()
                else:
                    assert path.is_symlink() and not path.exists()
                assert {directory: directory.exists() for directory in before_dirs} == before_dirs
                assert control.get_protection_artifact(request_id) is None
                assert _pair_rows(control).total == 0
                assert _journal_codes(control, request_id) == initial_events
                assert control.get_request(request_id).phase == "quiescent"
                assert service._protections == {}
                assert capture_calls == []
            finally:
                if kind == "dir":
                    path.rmdir()
                else:
                    path.unlink()


@pytest.mark.parametrize(
    "error",
    [PermissionError(13, "permission denied"), NotADirectoryError(20, "not a directory")],
)
def test_should_refuse_lstat_errors_during_service_absence_proof_before_registration(
    tmp_path: Path, monkeypatch, error: OSError
) -> None:
    with _prepared_case(tmp_path / error.__class__.__name__, monkeypatch) as case:
        config, _current, _source, snapshot, _session, control, service, request_id, _actor, _proof = case
        expected_pid = _expected_protection_id(snapshot, request_id)
        layout = build_layout(config)
        target = protection_module.protection_artifact_paths(config, layout, expected_pid)[4]
        initial_events = _journal_codes(control, request_id)
        recovery = Path(config.system_backup_root) / "recovery"
        before_dirs = {directory: directory.exists() for directory in (recovery / "protection", recovery / "scratch")}
        real_lstat = os.lstat

        def failing_lstat(path, *args, **kwargs):
            if Path(os.fspath(path)) == target:
                raise error
            return real_lstat(path, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(protection_module.os, "lstat", failing_lstat)
            with pytest.raises(SystemRecoveryError) as refused:
                service.create_pre_protection(request_id)
        assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        assert control.get_protection_artifact(request_id) is None
        assert _pair_rows(control).total == 0
        assert _journal_codes(control, request_id) == initial_events
        assert {directory: directory.exists() for directory in before_dirs} == before_dirs
        assert service._protections == {}


def test_should_retry_existing_intent_without_duplicate_events_and_keep_partials_clean(
    tmp_path: Path, monkeypatch
) -> None:
    with _prepared_case(tmp_path / "retry", monkeypatch) as case:
        config, _current, _source, snapshot, _session, control, service, request_id, _actor, _proof = case
        expected_pid = _expected_protection_id(snapshot, request_id)
        recovery = Path(config.system_backup_root) / "recovery"
        layout = build_layout(config)
        paths = protection_module.protection_artifact_paths(config, layout, expected_pid)
        real_copy = protection_module.copy_file_verified
        copy_calls = {"n": 0}

        def failing_second_copy(*args, **kwargs):
            copy_calls["n"] += 1
            if copy_calls["n"] == 2:
                raise SystemRecoveryError(SYSTEM_RECOVERY_STORAGE_INVALID, "synthetic copy fault", 500)
            return real_copy(*args, **kwargs)

        monkeypatch.setattr(protection_module, "copy_file_verified", failing_second_copy)
        with pytest.raises(SystemRecoveryError) as failed:
            service.create_pre_protection(request_id)
        assert failed.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        artifact = control.get_protection_artifact(request_id)
        assert artifact is not None and artifact.state == "intent"
        assert artifact.protection_id == expected_pid
        assert _pair_rows(control).total == 1
        assert control.get_request(request_id).phase == "quiescent"
        codes = _journal_codes(control, request_id)
        assert codes.count("protection_started") == 1 and codes.count("protection_verified") == 0
        assert service._protections == {}
        _assert_all_eight_absent(paths)
        scratch_entries = list((recovery / "scratch").iterdir()) if (recovery / "scratch").exists() else []
        assert scratch_entries == []

        descriptor = service.create_pre_protection(request_id)
        assert copy_calls["n"] > 2
        assert descriptor.protection_id == expected_pid
        artifact = control.get_protection_artifact(request_id)
        assert artifact is not None and artifact.state == "verified"
        assert artifact.protection_id == descriptor.protection_id
        assert _pair_rows(control).total == 1
        codes = _journal_codes(control, request_id)
        assert codes.count("protection_started") == 1 and codes.count("protection_verified") == 1
        assert control.get_request(request_id).phase == "protection_verified"
        assert service._protections[request_id] == (descriptor, snapshot)


def test_should_propagate_lost_register_ack_and_retry_only_on_explicit_later_call(tmp_path: Path, monkeypatch) -> None:
    with _prepared_case(tmp_path / "lost_register", monkeypatch) as case:
        config, _current, _source, snapshot, session, control, service, request_id, _actor, _proof = case
        expected_pid = _expected_protection_id(snapshot, request_id)
        paths = protection_module.protection_artifact_paths(config, build_layout(config), expected_pid)
        real_register = control.register_protection_intent
        register_calls = {"n": 0}

        def lost_ack(rid):
            register_calls["n"] += 1
            result = real_register(rid)
            if register_calls["n"] == 1:
                raise SystemRecoveryError(SYSTEM_RECOVERY_OUTCOME_UNKNOWN, "synthetic register response loss", 500)
            return result

        monkeypatch.setattr(control, "register_protection_intent", lost_ack)
        real_capture = service_module.capture_protection
        capture_calls = {"n": 0}

        def counting_capture(*args, **kwargs):
            capture_calls["n"] += 1
            return real_capture(*args, **kwargs)

        monkeypatch.setattr(service_module, "capture_protection", counting_capture)
        with pytest.raises(SystemRecoveryError) as unknown:
            service.create_pre_protection(request_id)
        assert unknown.value.code == SYSTEM_RECOVERY_OUTCOME_UNKNOWN
        assert capture_calls["n"] == 0
        assert service._protections == {}
        artifact = control.get_protection_artifact(request_id)
        assert artifact is not None and artifact.state == "intent"
        assert artifact.protection_id == expected_pid
        assert _pair_rows(control).total == 1
        assert control.get_request(request_id).phase == "quiescent"
        codes = _journal_codes(control, request_id)
        assert codes.count("protection_started") == 1 and codes.count("protection_verified") == 0
        _assert_all_eight_absent(paths)

        fresh = SystemRecoveryService(config, session=session, control=control, callbacks=service._callbacks)
        descriptor = fresh.create_pre_protection(request_id)
        assert register_calls["n"] == 2
        assert capture_calls["n"] == 1
        assert descriptor.protection_id == expected_pid
        artifact = control.get_protection_artifact(request_id)
        assert artifact is not None and artifact.state == "verified"
        assert _pair_rows(control).total == 1
        codes = _journal_codes(control, request_id)
        assert codes.count("protection_started") == 1 and codes.count("protection_verified") == 1
        assert fresh._protections[request_id] == (descriptor, snapshot)


def test_should_refuse_existing_intent_with_leftover_or_full_manifest_and_preserve_bytes(
    tmp_path: Path, monkeypatch
) -> None:
    with _prepared_case(tmp_path / "leftover", monkeypatch) as case:
        config, _current, _source, snapshot, _session, control, service, request_id, _actor, _proof = case
        expected_pid = _expected_protection_id(snapshot, request_id)
        layout = build_layout(config)
        paths = protection_module.protection_artifact_paths(config, layout, expected_pid)
        real_capture_db = protection_module._capture_db

        def fail_before_artifacts(active_db, scratch_db, guard=None):
            raise SystemRecoveryError(SYSTEM_RECOVERY_STORAGE_INVALID, "synthetic capture fault", 500)

        monkeypatch.setattr(protection_module, "_capture_db", fail_before_artifacts)
        with pytest.raises(SystemRecoveryError):
            service.create_pre_protection(request_id)
        artifact = control.get_protection_artifact(request_id)
        assert artifact is not None and artifact.state == "intent"
        initial_codes = _journal_codes(control, request_id)
        assert initial_codes.count("protection_started") == 1

        leftover = paths[5] / "leftover.bin"
        leftover.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(leftover.parent, 0o700)
        leftover.write_bytes(b"leftover-owner-visible")
        try:
            monkeypatch.setattr(
                service_module,
                "capture_protection",
                lambda *a, **k: (_ for _ in ()).throw(AssertionError("capture must not run")),
            )
            with pytest.raises(SystemRecoveryError) as refused:
                service.create_pre_protection(request_id)
            assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
            assert leftover.read_bytes() == b"leftover-owner-visible"
            assert control.get_protection_artifact(request_id).state == "intent"
            assert _pair_rows(control).total == 1
            assert _journal_codes(control, request_id) == initial_codes
            assert service._protections == {}
        finally:
            leftover.unlink()
            leftover.parent.rmdir()
        monkeypatch.setattr(service_module, "capture_protection", protection_module.capture_protection)
        monkeypatch.setattr(protection_module, "_capture_db", real_capture_db)
        direct = capture_protection(
            config,
            request_id=request_id,
            protection_id=expected_pid,
            snapshot=snapshot,
        )
        manifest_raw = paths[0].read_bytes()
        db_raw = paths[1].read_bytes()
        assert hashlib.sha256(manifest_raw).hexdigest() == direct.manifest_sha256
        with pytest.raises(SystemRecoveryError) as full:
            service.create_pre_protection(request_id)
        assert full.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        assert paths[0].read_bytes() == manifest_raw
        assert paths[1].read_bytes() == db_raw
        assert control.get_protection_artifact(request_id).state == "intent"
        assert control.get_request(request_id).phase == "quiescent"
        assert _pair_rows(control).total == 1
        assert _journal_codes(control, request_id) == initial_codes
        assert service._protections == {}
        del direct


def test_should_verify_captured_descriptor_independently_and_reject_every_mismatch(tmp_path: Path, monkeypatch) -> None:
    config, _fixture, snapshot = _direct_setup(tmp_path / "verify_descriptor", monkeypatch)
    request_id = "1" * 32
    protection_id = "2" * 32
    descriptor = capture_protection(
        config,
        request_id=request_id,
        protection_id=protection_id,
        snapshot=snapshot,
    )
    layout = build_layout(config)
    verifier = getattr(service_module, "_verify_captured_protection")
    metrics = verifier(
        config,
        request_id=request_id,
        protection_id=protection_id,
        snapshot=snapshot,
        descriptor=descriptor,
        layout=layout,
        guard=WorkGuard(),
    )
    assert metrics == (
        descriptor.manifest_sha256,
        descriptor.database_bytes,
        descriptor.file_count,
        descriptor.total_bytes,
        descriptor.stored_bytes,
    )
    db_key = "database/main.sqlite3"
    raw_manifest = json.loads(
        protection_module.protection_artifact_paths(config, layout, protection_id)[0].read_text("utf-8")
    )
    assert descriptor.file_count == len(raw_manifest["files"])
    mutations = [
        None,
        replace(descriptor, protection_id="3" * 32),
        replace(descriptor, request_id="4" * 32),
        replace(descriptor, manifest_sha256="0" * 64),
        replace(descriptor, database_bytes=descriptor.database_bytes + 1),
        replace(descriptor, database_bytes=True),
        replace(descriptor, file_count=descriptor.file_count + 1),
        replace(descriptor, file_count=len(raw_manifest["files"]) + 1),
        replace(descriptor, file_count=descriptor.file_count - 1),
        replace(descriptor, total_bytes=descriptor.total_bytes + 1),
        replace(descriptor, stored_bytes=descriptor.total_bytes),
        replace(descriptor, stored_bytes=descriptor.stored_bytes + 1),
    ]
    for mutation in mutations:
        with pytest.raises(SystemRecoveryError) as refused:
            verifier(
                config,
                request_id=request_id,
                protection_id=protection_id,
                snapshot=snapshot,
                descriptor=mutation,
                layout=layout,
                guard=WorkGuard(),
            )
        assert refused.value.code == SYSTEM_RECOVERY_INTEGRITY_FAILED

    real_load = service_module.load_protection
    for mutation in [
        replace(descriptor, protection_id="5" * 32),
        replace(descriptor, request_id="6" * 32),
        replace(descriptor, database_bytes=descriptor.database_bytes + 1),
        replace(descriptor, file_count=descriptor.file_count + 1),
        replace(descriptor, total_bytes=descriptor.total_bytes + 1),
        replace(descriptor, stored_bytes=descriptor.stored_bytes + 1),
    ]:
        with pytest.raises(SystemRecoveryError):
            verifier(
                config,
                request_id=request_id,
                protection_id=protection_id,
                snapshot=snapshot,
                descriptor=mutation,
                layout=layout,
                guard=WorkGuard(),
            )
    assert real_load is service_module.load_protection
    assert db_key == "database/main.sqlite3"


def test_should_verify_independent_source_context_and_db_count_formulas(tmp_path: Path, monkeypatch) -> None:
    config, _fixture, snapshot = _direct_setup(tmp_path / "verify_source", monkeypatch)
    request_id = "1" * 32
    protection_id = "2" * 32
    descriptor = capture_protection(
        config,
        request_id=request_id,
        protection_id=protection_id,
        snapshot=snapshot,
    )
    layout = build_layout(config)
    verifier = getattr(service_module, "_verify_captured_protection")
    real_load = service_module.load_protection
    real_source = real_load(
        config,
        protection_id,
        descriptor.manifest_sha256,
        snapshot=snapshot,
    )
    real_source.close()
    db_key = "database/main.sqlite3"
    real_db_entry = real_source.files[db_key]
    fake_files = dict(real_source.files)
    provenance = dict(real_source.provenance)
    source_mutations = [
        replace(real_source, kind="other"),
        replace(real_source, source_id="0" * 32),
        replace(real_source, manifest_sha256="0" * 64),
        replace(real_source, database_logical_name="other"),
        replace(real_source, configured_installation_id="0" * 32),
        replace(real_source, installation_id="0" * 32),
        replace(real_source, control_id="0" * 32),
        replace(real_source, generation="0" * 64),
        replace(real_source, provenance={**provenance, "configured_installation_id": "0" * 32}),
        replace(real_source, provenance={**provenance, "installation_id": "0" * 32}),
        replace(real_source, provenance={**provenance, "control_id": "0" * 32}),
        replace(real_source, provenance={**provenance, "generation": "0" * 64}),
        replace(real_source, provenance={**provenance, "counter": provenance["counter"] + 1}),
        replace(real_source, files=[]),
        replace(real_source, files={k: v for k, v in fake_files.items() if k != db_key}),
        replace(real_source, files={**fake_files, "database/extra": real_db_entry}),
        replace(real_source, files={**fake_files, db_key: replace(real_db_entry, logical_name="logos/x")}),
        replace(real_source, files={**fake_files, db_key: replace(real_db_entry, namespace="logos")}),
        replace(
            real_source, files={**fake_files, db_key: replace(real_db_entry, byte_count=real_db_entry.byte_count + 1)}
        ),
        replace(
            real_source,
            files={
                **fake_files,
                next(key for key in fake_files if key != db_key): replace(
                    real_source.files[next(key for key in fake_files if key != db_key)], byte_count=True
                ),
            },
        ),
        replace(real_source, database_bytes=real_source.database_bytes + 1),
    ]
    for mutated in source_mutations:

        def fake_load(*args, _mutated=mutated, **kwargs):
            return _mutated

        with monkeypatch.context() as patch:
            patch.setattr(service_module, "load_protection", fake_load)
            with pytest.raises(SystemRecoveryError) as refused:
                verifier(
                    config,
                    request_id=request_id,
                    protection_id=protection_id,
                    snapshot=snapshot,
                    descriptor=descriptor,
                    layout=layout,
                    guard=WorkGuard(),
                )
            assert refused.value.code == SYSTEM_RECOVERY_INTEGRITY_FAILED


def test_should_leave_intent_and_bytes_preserved_when_complete_journal_rolls_back(tmp_path: Path, monkeypatch) -> None:
    with _prepared_case(tmp_path / "complete_rollback", monkeypatch) as case:
        config, _current, _source, snapshot, _session, control, service, request_id, _actor, _proof = case
        expected_pid = _expected_protection_id(snapshot, request_id)
        paths = protection_module.protection_artifact_paths(config, build_layout(config), expected_pid)
        real_append = control._append_journal_in

        def failing_append(connection, rid, event_code, now):
            if event_code == "protection_verified":
                raise RuntimeError("synthetic journal fault")
            return real_append(connection, rid, event_code, now)

        monkeypatch.setattr(control, "_append_journal_in", failing_append)
        with pytest.raises(RuntimeError):
            service.create_pre_protection(request_id)
        artifact = control.get_protection_artifact(request_id)
        assert artifact is not None and artifact.state == "intent"
        assert artifact.manifest_sha256 is None and artifact.verified_at is None
        assert control.get_request(request_id).phase == "quiescent"
        codes = _journal_codes(control, request_id)
        assert codes.count("protection_started") == 1 and codes.count("protection_verified") == 0
        assert service._protections == {}
        assert paths[0].is_file() and paths[1].is_file()
        for path in paths[5:]:
            assert path.is_dir()
        assert all(not path.exists() and not path.is_symlink() for path in paths[2:5])
        manifest_raw = paths[0].read_bytes()
        db_raw = paths[1].read_bytes()
        with pytest.raises(SystemRecoveryError) as refused:
            service.create_pre_protection(request_id)
        assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        assert paths[0].read_bytes() == manifest_raw and paths[1].read_bytes() == db_raw
        assert control.get_protection_artifact(request_id).state == "intent"
        assert _journal_codes(control, request_id) == codes
        assert service._protections == {}
        assert _pair_rows(control).total == 1


def test_should_propagate_unknown_complete_ack_without_cache_and_observe_verified_readonly(
    tmp_path: Path, monkeypatch
) -> None:
    with _prepared_case(tmp_path / "complete_unknown", monkeypatch) as case:
        config, _current, _source, snapshot, session, control, service, request_id, _actor, _proof = case
        real_complete = control.complete_protection

        def lost_ack(*args, **kwargs):
            real_complete(*args, **kwargs)
            raise SystemRecoveryError(SYSTEM_RECOVERY_OUTCOME_UNKNOWN, "synthetic complete response loss", 500)

        monkeypatch.setattr(control, "complete_protection", lost_ack)
        with pytest.raises(SystemRecoveryError) as unknown:
            service.create_pre_protection(request_id)
        assert unknown.value.code == SYSTEM_RECOVERY_OUTCOME_UNKNOWN
        assert service._protections == {}
        artifact = control.get_protection_artifact(request_id)
        assert artifact is not None and artifact.state == "verified"
        assert control.get_request(request_id).phase == "protection_verified"
        codes = _journal_codes(control, request_id)
        assert codes.count("protection_started") == 1 and codes.count("protection_verified") == 1
        fresh = SystemRecoveryService(config, session=session, control=control, callbacks=service._callbacks)
        loaded, loaded_snapshot = fresh._protection_for_request(request_id)
        assert loaded.protection_id == artifact.protection_id
        assert loaded.manifest_sha256 == artifact.manifest_sha256
        assert loaded_snapshot == snapshot
        assert fresh._protections[request_id] == (loaded, snapshot)
        capture_calls = []

        def unexpected_capture(*args, **kwargs):
            capture_calls.append(1)
            raise AssertionError("advanced request must not retry capture")

        monkeypatch.setattr(service_module, "capture_protection", unexpected_capture)
        with pytest.raises(SystemRecoveryError) as stale:
            fresh.create_pre_protection(request_id)
        assert stale.value.code == SYSTEM_RECOVERY_STALE_STATE
        assert capture_calls == []
        assert _journal_codes(control, request_id) == codes


def test_should_not_self_refuse_fourth_slot_capture_stage_and_apply_admission(tmp_path: Path, monkeypatch) -> None:
    with _prepared_case(tmp_path / "fourth_slot", monkeypatch) as case:
        config, _current, _source, snapshot, _session, control, service, request_id, actor, proof = case
        _insert_synthetic_pairs(config, 3)
        assert control.count_retained_pairs() == 3
        descriptor = service.create_pre_protection(request_id)
        assert descriptor.protection_id == _expected_protection_id(snapshot, request_id)
        assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
        assert control.count_retained_pairs_for_admission(request_id) == MAX_RETENTION_PAIRS - 1
        staged = service.stage_target(request_id)
        assert staged.request_id == request_id
        service.prepare_activation_plans(request_id)
        outcome = service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        assert outcome.phase == "completed"
        assert control.get_request(request_id).phase == "completed"


def test_should_refuse_sixth_slot_before_registration_or_copy(tmp_path: Path, monkeypatch) -> None:
    with _prepared_case(tmp_path / "fifth_slot", monkeypatch) as case:
        config, _current, _source, snapshot, _session, control, service, request_id, _actor, _proof = case
        _insert_synthetic_pairs(config, MAX_STORED_PAIRS)
        assert control.count_retained_pairs() == MAX_STORED_PAIRS
        initial_events = _journal_codes(control, request_id)
        recovery = Path(config.system_backup_root) / "recovery"
        before_dirs = {directory: directory.exists() for directory in (recovery / "protection", recovery / "scratch")}
        capture_calls = []

        def unexpected_capture(*args, **kwargs):
            capture_calls.append(1)
            raise AssertionError("sixth slot must refuse before copy")

        monkeypatch.setattr(service_module, "capture_protection", unexpected_capture)
        with pytest.raises(SystemRecoveryError) as refused:
            service.create_pre_protection(request_id)
        assert refused.value.code == SYSTEM_RECOVERY_RETAINED_LIMIT
        assert capture_calls == []
        assert control.get_protection_artifact(request_id) is None
        assert control.count_retained_pairs() == MAX_STORED_PAIRS
        assert _journal_codes(control, request_id) == initial_events
        assert {directory: directory.exists() for directory in before_dirs} == before_dirs
        assert service._protections == {}


def test_should_refuse_legacy_own_unregistered_pair_without_new_intent(tmp_path: Path, monkeypatch) -> None:
    with _prepared_case(tmp_path / "legacy_pair", monkeypatch) as case:
        config, _current, _source, _snapshot, _session, control, service, request_id, _actor, _proof = case
        pair = control.record_retained_pair(request_id)
        initial_events = _journal_codes(control, request_id)
        recovery = Path(config.system_backup_root) / "recovery"
        before_dirs = {directory: directory.exists() for directory in (recovery / "protection", recovery / "scratch")}
        monkeypatch.setattr(
            service_module,
            "capture_protection",
            lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("legacy pair must refuse")),
        )
        with pytest.raises(SystemRecoveryError):
            service.create_pre_protection(request_id)
        assert control.get_protection_artifact(request_id) is None
        rows = _pair_rows(control)
        assert rows.total == 1 and rows.items[0].pair_id == pair.pair_id
        assert _journal_codes(control, request_id) == initial_events
        assert {directory: directory.exists() for directory in before_dirs} == before_dirs
        assert service._protections == {}


def test_should_keep_incomplete_slot_after_terminal_pre_switch_abort(tmp_path: Path, monkeypatch) -> None:
    with _prepared_case(tmp_path / "terminal_abort", monkeypatch) as case:
        config, _current, _source, snapshot, _session, control, service, request_id, _actor, _proof = case
        expected_pid = _expected_protection_id(snapshot, request_id)
        monkeypatch.setattr(
            protection_module,
            "_capture_db",
            lambda *args, **kwargs: (_ for _ in ()).throw(
                SystemRecoveryError(SYSTEM_RECOVERY_STORAGE_INVALID, "synthetic capture fault", 500)
            ),
        )
        with pytest.raises(SystemRecoveryError):
            service.create_pre_protection(request_id)
        artifact = control.get_protection_artifact(request_id)
        assert artifact is not None and artifact.state == "intent"
        assert artifact.protection_id == expected_pid
        assert _pair_rows(control).total == 1
        initial_codes = _journal_codes(control, request_id)
        aborted = control.transition_request(request_id, to_phase="aborted_before_switch")
        assert aborted.phase == "aborted_before_switch"
        rows = _pair_rows(control)
        assert rows.total == 1 and rows.items[0].request_id == request_id
        assert rows.items[0].state == "incomplete"
        assert control.get_protection_artifact(request_id).state == "intent"
        final_codes = _journal_codes(control, request_id)
        assert final_codes == initial_codes + ["aborted_before_switch"]
        assert final_codes.count("protection_started") == 1


def test_should_not_adopt_tampered_descriptor_and_preserve_existing_artifacts(tmp_path: Path, monkeypatch) -> None:
    with _prepared_case(tmp_path / "tampered_service", monkeypatch) as case:
        config, _current, _source, snapshot, _session, control, service, request_id, _actor, _proof = case
        expected_pid = _expected_protection_id(snapshot, request_id)
        paths = protection_module.protection_artifact_paths(config, build_layout(config), expected_pid)
        real_capture = service_module.capture_protection
        tamper = {"active": True}
        capture_calls = {"n": 0}

        def tampered_capture(*args, **kwargs):
            capture_calls["n"] += 1
            descriptor = real_capture(*args, **kwargs)
            if tamper["active"]:
                return replace(descriptor, file_count=descriptor.file_count + 1)
            return descriptor

        complete_calls = []
        real_complete = control.complete_protection

        def spy_complete(*args, **kwargs):
            complete_calls.append(1)
            return real_complete(*args, **kwargs)

        monkeypatch.setattr(service_module, "capture_protection", tampered_capture)
        monkeypatch.setattr(control, "complete_protection", spy_complete)
        with pytest.raises(SystemRecoveryError) as refused:
            service.create_pre_protection(request_id)
        assert refused.value.code == SYSTEM_RECOVERY_INTEGRITY_FAILED
        assert complete_calls == []
        assert service._protections == {}
        artifact = control.get_protection_artifact(request_id)
        assert artifact is not None and artifact.state == "intent"
        assert control.get_request(request_id).phase == "quiescent"
        manifest_raw = paths[0].read_bytes()
        assert hashlib.sha256(manifest_raw).hexdigest()
        tamper["active"] = False
        with pytest.raises(SystemRecoveryError) as leftover:
            service.create_pre_protection(request_id)
        assert leftover.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        assert capture_calls["n"] == 1
        assert complete_calls == []
        assert paths[0].read_bytes() == manifest_raw
        assert control.get_protection_artifact(request_id).state == "intent"
        assert service._protections == {}


def test_should_refuse_fence_preparation_when_request_not_staged(tmp_path: Path, monkeypatch) -> None:
    with _prepared_case(tmp_path / "fence_not_staged", monkeypatch) as case:
        config, _current, _source, _snapshot, _session, control, service, request_id, _actor, _proof = case
        service.create_pre_protection(request_id)
        assert control.get_request(request_id).phase == "protection_verified"
        codes = _journal_codes(control, request_id)
        with pytest.raises(SystemRecoveryError) as refused:
            control.prepare_generation_fence(request_id=request_id)
        assert refused.value.code == SYSTEM_RECOVERY_STALE_STATE
        assert control.get_request(request_id).phase == "protection_verified"
        assert _journal_codes(control, request_id) == codes
        probe = control_module.probe_control(config)
        assert probe.generation is not None and probe.generation.prepared_generation is None


def test_should_refuse_fence_preparation_when_active_generation_changed(tmp_path: Path, monkeypatch) -> None:
    with _prepared_case(tmp_path / "fence_generation_mismatch", monkeypatch) as case:
        config, _current, _source, _snapshot, _session, control, service, request_id, _actor, _proof = case
        service.create_pre_protection(request_id)
        service.stage_target(request_id)
        assert control.get_request(request_id).phase == "staged_verified"
        codes = _journal_codes(control, request_id)
        connection = direct_control_connect(config)
        try:
            connection.execute("UPDATE recovery_generation SET active_generation = ?", ("f" * 64,))
        finally:
            connection.close()
        with pytest.raises(SystemRecoveryError) as refused:
            control.prepare_generation_fence(request_id=request_id)
        assert refused.value.code == SYSTEM_RECOVERY_GENERATION_MISMATCH
        assert control.get_request(request_id).phase == "staged_verified"
        assert _journal_codes(control, request_id) == codes


def test_should_refuse_control_probe_when_private_root_has_unexpected_entries(tmp_path: Path) -> None:
    config = make_config(tmp_path / "probe_root")
    control_root = Path(config.system_backup_root)
    control_root.mkdir()
    os.chmod(control_root, 0o700)
    (control_root / "unexpected.txt").write_bytes(b"stray")
    with pytest.raises(SystemRecoveryError) as refused:
        control_module.probe_control(config)
    assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
