"""Fail-closed bootstrap, process lock and blocked-shell tests for C8 slice B."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.services import system_recovery_bootstrap as bootstrap
from src.services import system_maintenance as maintenance
from src.services import system_recovery_generation as generation
from src.services import system_recovery_types as recovery_types
from src.services.docx_screenshot_service import DocxScreenshotService
from tests.recovery_lifecycle_helpers import (
    StagedCallbacks,
    enable_synthetic_production,
    make_lifecycle_config,
    prepare_private_dir,
    replace_lifecycle_lock,
    run_application,
    snapshot_tree,
    write_business_db_placeholder,
)

MARKER_NAME = ".crf-recovery-installation.json"
LOCK_NAME = "crf-recovery-lifecycle.lock"


def _initialize(config: AppConfig) -> Any:
    write_business_db_placeholder(config)
    return bootstrap.initialize_hermetic_installation(config)


def _accepted_request(config: AppConfig) -> str:
    from src.services.system_recovery_control import SystemRecoveryControl

    inspection = generation.inspect_installation(config)
    assert inspection.snapshot is not None
    actor = recovery_types.RecoveryActor(
        user_id=1,
        username="admin",
        auth_version=3,
        generation=inspection.snapshot.generation,
    )
    proof = recovery_types.TargetAdminProof(
        target_user_id=7,
        target_username="backup-admin",
        verified_at="2026-12-17T12:00:00Z",
    )
    control = SystemRecoveryControl(config)
    from tests.recovery_lifecycle_helpers import seed_full_set_review_metadata

    seed_full_set_review_metadata(config, "c" * 32)
    publication = control.publish_review(
        actor,
        target_kind="full_set",
        target_id="c" * 32,
        expected_manifest_sha256="d" * 64,
        compatibility_digest="e" * 64,
        contract_digest="f" * 64,
        proof=proof,
    )
    accepted = control.accept_request(
        actor,
        request_id="a" * 32,
        review_id=publication.review.review_id,
        token=publication.token,
        target_kind="full_set",
        target_id="c" * 32,
        expected_manifest_sha256="d" * 64,
        compatibility_digest="e" * 64,
        contract_digest="f" * 64,
    )
    return accepted.request.request_id


def _product_entries(root: Path, lock_name: str = LOCK_NAME) -> dict[str, Any]:
    data = root / "data"
    result = snapshot_tree(data)
    result.pop(lock_name, None)
    return result


@pytest.mark.integration
def test_fresh_startup_should_initialize_once_and_second_start_should_load_same_generation(tmp_path: Path) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    session = run_application(config)
    try:
        assert session.mode == "normal"
        assert session.starts_business is True
        assert session.controller is maintenance.active_controller()
        assert session.capability.supported_platform is True
        assert session.capability.supported_filesystems is True
        marker = Path(config.db_path).parent / MARKER_NAME
        assert marker.exists()
        assert session.snapshot is not None
        write_business_db_placeholder(config)
        inspection = generation.inspect_installation(config)
        assert inspection.state == recovery_types.INITIALIZED
        assert inspection.snapshot == session.snapshot
        marker = Path(config.db_path).parent / MARKER_NAME
        marker_before = marker.read_bytes()
    finally:
        session.shutdown()

    second = run_application(config)
    try:
        assert second.mode == "normal"
        assert second.snapshot == session.snapshot
        assert Path(config.db_path).parent.joinpath(MARKER_NAME).read_bytes() == marker_before
    finally:
        second.shutdown()


@pytest.mark.integration
def test_initialized_clean_startup_should_load_existing_generation(tmp_path: Path) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    expected = _initialize(config)
    marker = Path(config.db_path).parent / MARKER_NAME
    marker_before = marker.read_bytes()
    session = run_application(config)
    try:
        assert session.mode == "normal"
        assert session.snapshot == expected
        assert marker.read_bytes() == marker_before
        assert recovery_types.INITIALIZED == generation.inspect_installation(config).state
    finally:
        session.shutdown()


@pytest.mark.integration
@pytest.mark.parametrize(
    "scenario",
    ["missing_marker", "missing_control", "missing_db", "unknown_artifact", "corrupt_marker"],
)
def test_unclean_or_non_fresh_installation_should_block_before_mutation(tmp_path: Path, scenario: str) -> None:
    root = tmp_path / "install"
    config = make_lifecycle_config(root)
    db_path = Path(config.db_path)
    _initialize(config)

    if scenario == "missing_marker":
        (db_path.parent / MARKER_NAME).unlink()
    elif scenario == "missing_control":
        (Path(config.system_backup_root) / "control.sqlite3").unlink()
    elif scenario == "missing_db":
        db_path.unlink()
    elif scenario == "unknown_artifact":
        artifact = db_path.parent / ".crf-recovery-unexpected-name"
        artifact.write_bytes(b"x")
    elif scenario == "corrupt_marker":
        marker = db_path.parent / MARKER_NAME
        marker.write_bytes(b"{not-json")
        os.chmod(marker, 0o600)

    before = _product_entries(root)
    session = run_application(config)
    try:
        assert session.mode == "blocked"
        assert session.starts_business is False
        assert session.public_code == recovery_types.MAINTENANCE_RECOVERY_BLOCKED
        assert session.controller is not None
        snapshot = session.controller.snapshot()
        assert snapshot.admission_open is False
        assert snapshot.engine_allowed is False
        assert session.normal_shutdown_allowed() is False
        after = _product_entries(root)
        assert after == before
        if scenario == "missing_db":
            assert db_path.exists() is False
    finally:
        session.shutdown()


@pytest.mark.integration
def test_unrelated_backup_root_entry_without_recovery_state_should_only_disable_restore(tmp_path: Path) -> None:
    root = tmp_path / "install"
    config = make_lifecycle_config(root)
    write_business_db_placeholder(config)
    backup_root = Path(config.system_backup_root)
    prepare_private_dir(backup_root)
    (backup_root / "stray.bin").write_bytes(b"x")
    before = _product_entries(root)
    session = run_application(config)
    try:
        assert session.mode == "normal_unavailable"
        assert session.starts_business is True
        assert session.capability.available is False
        assert _product_entries(root) == before
    finally:
        session.shutdown()


@pytest.mark.integration
def test_should_reject_symlink_db_parent_before_creating_anchor(tmp_path: Path) -> None:
    root = prepare_private_dir(tmp_path / "install")
    real_data = prepare_private_dir(root / "real_data")
    alias = root / "alias_data"
    alias.symlink_to(real_data, target_is_directory=True)
    config = AppConfig(
        database=DatabaseConfig(path=str(alias / "crf_editor.db")),
        storage=StorageConfig(upload_path=str(root / "uploads")),
    )
    session = run_application(config)
    try:
        assert session.mode == "normal_unavailable"
        assert session.reason_code == "unsafe_path"
        assert session.starts_business is True
        assert not (real_data / MARKER_NAME).exists()
        assert not (real_data / "system_backups").exists()
    finally:
        session.shutdown()


@pytest.mark.integration
def test_should_reject_symlink_switched_namespace_before_initializing(tmp_path: Path) -> None:
    root = prepare_private_dir(tmp_path / "install")
    config = make_lifecycle_config(root)
    prepare_private_dir(Path(config.db_path).parent)
    upload = prepare_private_dir(Path(config.upload_path))
    (upload / "logos").symlink_to(Path(config.db_path).parent, target_is_directory=True)
    session = run_application(config)
    try:
        assert session.mode == "normal_unavailable"
        assert session.reason_code == "unsafe_path"
        assert session.starts_business is True
        assert not (Path(config.db_path).parent / MARKER_NAME).exists()
        assert not (Path(config.system_backup_root) / "control.sqlite3").exists()
    finally:
        session.shutdown()


@pytest.mark.integration
@pytest.mark.parametrize("overlap", ["backup_inside_logos", "db_inside_logos"])
def test_should_reject_real_containment_overlap_before_anchor(tmp_path: Path, overlap: str) -> None:
    root = prepare_private_dir(tmp_path / "install")
    logos = prepare_private_dir(root / "uploads" / "logos")
    if overlap == "backup_inside_logos":
        config = make_lifecycle_config(root, backup_root=logos / "backups")
    else:
        config = AppConfig(
            database=DatabaseConfig(path=str(logos / "nested" / "crf_editor.db")),
            storage=StorageConfig(upload_path=str(root / "uploads")),
        )
    session = run_application(config)
    try:
        assert session.mode == "normal_unavailable"
        assert session.reason_code == "path_overlap"
        assert session.starts_business is True
        assert not any(logos.rglob(MARKER_NAME))
        assert not any(logos.rglob("control.sqlite3"))
    finally:
        session.shutdown()


@pytest.mark.integration
def test_should_classify_filesystems_per_namespace_without_global_same_device_requirement(tmp_path: Path) -> None:
    mountinfo = (
        "36 35 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "37 35 8:2 / /data2 rw - xfs /dev/sdb1 rw\n"
        "38 35 0:50 / /mnt/bad rw - nfs server:/x rw\n"
        "39 35 0:51 / /mnt/escape\\040space rw - btrfs /dev/sdc1 rw\n"
    )
    records = bootstrap.parse_mountinfo(mountinfo)
    assert bootstrap.filesystem_for_path("/data2/project", records) == "xfs"
    assert bootstrap.filesystem_for_path("/data2", records) == "xfs"
    assert bootstrap.filesystem_for_path("/mnt/bad/file", records) == "nfs"
    assert bootstrap.filesystem_for_path("/mnt/bad2/file", records) == "ext4"
    assert bootstrap.filesystem_for_path("/mnt/escape space/file", records) == "btrfs"
    assert {"ext4", "xfs", "btrfs"} <= bootstrap.ALLOWED_FILESYSTEMS
    assert "nfs" not in bootstrap.ALLOWED_FILESYSTEMS

    config = make_lifecycle_config(tmp_path / "install")
    report = bootstrap.validate_trusted_paths(config)
    names = {item.namespace for item in report.namespaces}
    assert names == {"database", "logos", "organization_logos", "design_history_objects", "system_backup_control"}
    assert all(item.supported for item in report.namespaces)
    # Two different devices are recorded as separate identities; no global single-device check.
    assert all(isinstance(item.device, int) for item in report.namespaces)


@pytest.mark.unit
def test_unsupported_platform_should_keep_fresh_ordinary_startup_unavailable_and_block_initialized(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    initialized_config = make_lifecycle_config(tmp_path / "initialized")
    _initialize(initialized_config)
    fresh_config = make_lifecycle_config(tmp_path / "fresh")

    monkeypatch.setattr(bootstrap.sys, "platform", "win32")
    fresh_session = run_application(fresh_config)
    try:
        assert fresh_session.mode == "normal_unavailable"
        assert fresh_session.starts_business is True
        assert fresh_session.controller is None
        assert fresh_session.capability.supported_platform is False
        assert fresh_session.capability.available is False
        assert not (Path(fresh_config.db_path).parent / MARKER_NAME).exists()
    finally:
        fresh_session.shutdown()

    initialized_session = run_application(initialized_config)
    try:
        assert initialized_session.mode == "blocked"
        assert initialized_session.starts_business is False
        assert initialized_session.capability.supported_platform is False
    finally:
        initialized_session.shutdown()


@pytest.mark.integration
def test_recovery_capability_should_require_production_no_reload_and_process_lock(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "prod")
    monkeypatch.setenv("CRF_ENV", "production")
    monkeypatch.setattr(sys, "argv", ["main.py"])
    session = run_application(config)
    try:
        assert session.mode == "normal"
        assert session.capability.production_mode is True
        assert session.capability.reload_disabled is True
        assert session.capability.single_process_lock is True
        assert session.capability.available is True
    finally:
        session.shutdown()

    reload_config = make_lifecycle_config(tmp_path / "reload")
    monkeypatch.setattr(sys, "argv", ["main.py", "--reload"])
    reload_session = run_application(reload_config)
    try:
        assert reload_session.mode == "normal"
        assert reload_session.capability.reload_disabled is False
        assert reload_session.capability.available is False
    finally:
        reload_session.shutdown()


@pytest.mark.integration
def test_hermetic_conftest_installation_should_be_real_initialized_generation(test_root: Path) -> None:
    from src.config import get_config

    config = get_config()
    inspection = generation.inspect_installation(config)
    assert inspection.state == recovery_types.INITIALIZED
    assert inspection.snapshot is not None
    marker = Path(config.db_path).parent / MARKER_NAME
    control = Path(config.system_backup_root) / "control.sqlite3"
    assert marker.exists()
    assert control.exists()
    assert str(marker).startswith(str(test_root))
    assert str(control).startswith(str(test_root))
    lock_path = Path(config.db_path).parent / LOCK_NAME
    assert lock_path.exists()
    handle = bootstrap.acquire_process_lock(config.db_path)
    handle.release()


@pytest.mark.integration
def test_second_startup_in_same_process_should_be_blocked_until_lock_released(tmp_path: Path) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    _initialize(config)
    db_before = Path(config.db_path).read_bytes()
    first = run_application(config)
    try:
        assert first.mode == "normal"
        second = run_application(config)
        try:
            assert second.mode == "blocked"
            assert second.reason_code == "lock_busy"
            assert second.starts_business is False
            assert second.controller is not None
            assert second.controller.snapshot().admission_open is False
            assert Path(config.db_path).read_bytes() == db_before
        finally:
            second.shutdown()
        assert maintenance.active_controller() is first.controller
    finally:
        first.shutdown()

    third = run_application(config)
    try:
        assert third.mode == "normal"
    finally:
        third.shutdown()


_SUBPROCESS_BLOCK_SCRIPT = """
import asyncio, json, sys
from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.services.system_recovery_bootstrap import start_application

config = AppConfig(
    database=DatabaseConfig(path=sys.argv[1]),
    storage=StorageConfig(upload_path=sys.argv[2], system_backup_path=sys.argv[3]),
)
session = asyncio.run(start_application(config))
print(json.dumps({"mode": session.mode, "reason": session.reason_code, "business": session.starts_business}))
session.shutdown()
"""


@pytest.mark.integration
def test_second_os_process_should_receive_blocked_mode_without_opening_business_db(tmp_path: Path) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    _initialize(config)
    db_before = Path(config.db_path).read_bytes()
    first = run_application(config)
    backend_dir = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(backend_dir)
    try:
        completed = subprocess.run(
            [
                sys.executable,
                "-c",
                _SUBPROCESS_BLOCK_SCRIPT,
                config.db_path,
                config.upload_path,
                config.system_backup_root,
            ],
            cwd=str(backend_dir),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr
        payload = json.loads(completed.stdout.strip().splitlines()[-1])
        assert payload == {"mode": "blocked", "reason": "lock_busy", "business": False}
        assert Path(config.db_path).read_bytes() == db_before
    finally:
        first.shutdown()


_FORK_PROBE_SCRIPT = """
import asyncio, json, os, sys
from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.services import system_maintenance as maintenance
from src.services import system_recovery_bootstrap as bootstrap

config = AppConfig(
    database=DatabaseConfig(path=sys.argv[1]),
    storage=StorageConfig(upload_path=sys.argv[2], system_backup_path=sys.argv[3]),
)
session = asyncio.run(bootstrap.start_application(config))
assert session.mode == "normal", session.mode
r, w = os.pipe()
pid = os.fork()
if pid == 0:
    os.close(r)
    result = {}
    try:
        try:
            bootstrap.acquire_process_lock(config.db_path)
            result["lock"] = "acquired"
        except bootstrap.ProcessLockBusy:
            result["lock"] = "busy"
        controller = maintenance.active_controller()
        try:
            controller.acquire_root("forked_request")
            result["controller"] = "acquired"
        except maintenance.AdmissionClosed as exc:
            result["controller"] = "blocked:" + exc.public_code
    finally:
        os.write(w, json.dumps(result).encode())
        os.close(w)
        os._exit(0)
os.close(w)
raw = os.read(r, 4096)
_, status = os.waitpid(pid, 0)
assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0
try:
    bootstrap.acquire_process_lock(config.db_path)
    relock = "acquired"
except bootstrap.ProcessLockBusy:
    relock = "busy"
output = {"child": json.loads(raw), "parent_relock": relock, "parent_controller": maintenance.active_controller() is session.controller}
session.shutdown()
print(json.dumps(output))
"""


@pytest.mark.integration
def test_forked_process_should_not_share_lock_or_authoritative_controller(tmp_path: Path) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    _initialize(config)
    backend_dir = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(backend_dir)
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            _FORK_PROBE_SCRIPT,
            config.db_path,
            config.upload_path,
            config.system_backup_root,
        ],
        cwd=str(backend_dir),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout.strip().splitlines()[-1])
    assert payload["child"] == {"lock": "busy", "controller": "blocked:recovery_blocked"}
    assert payload["parent_relock"] == "busy"
    assert payload["parent_controller"] is True


@pytest.mark.integration
def test_incomplete_recovery_should_require_both_callbacks_and_verified_post_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    _initialize(config)
    request_id = _accepted_request(config)
    db_before = Path(config.db_path).read_bytes()
    enable_synthetic_production(monkeypatch)

    # No callbacks at all -> blocked.
    no_callbacks = run_application(config)
    try:
        assert no_callbacks.mode == "blocked"
        assert no_callbacks.reason_code in {"incomplete_recovery", "callbacks_missing"}
        assert Path(config.db_path).read_bytes() == db_before
    finally:
        no_callbacks.shutdown()

    # Only one callback -> blocked.
    storage = StagedCallbacks()
    one_callback = run_application(config, callbacks=bootstrap.RecoveryStartupCallbacks(storage=storage, auth=None))
    try:
        assert one_callback.mode == "blocked"
        assert storage.storage_calls == []
    finally:
        one_callback.shutdown()

    # Both no-op callbacks -> blocked.
    noop_storage = StagedCallbacks()
    noop_auth = StagedCallbacks()
    noop = run_application(
        config,
        callbacks=bootstrap.RecoveryStartupCallbacks(storage=noop_storage, auth=noop_auth),
    )
    try:
        assert noop.mode == "blocked"
        assert len(noop_storage.storage_calls) == 1
        assert len(noop_auth.auth_calls) == 1
    finally:
        noop.shutdown()

    # Both report success but leave recovery state pending -> still blocked.
    liar_storage = StagedCallbacks(
        storage=lambda ctx: bootstrap.RecoveryResumeOutcome(completed=True, quiescent=True, direction="pre_fence_abort")
    )
    liar_auth = StagedCallbacks(
        auth=lambda ctx: bootstrap.RecoveryResumeOutcome(completed=True, quiescent=True, direction="pre_fence_abort")
    )
    liar = run_application(
        config,
        callbacks=bootstrap.RecoveryStartupCallbacks(storage=liar_storage, auth=liar_auth),
    )
    try:
        assert liar.mode == "blocked"
        assert liar.controller is not None
        assert liar.controller.snapshot().engine_allowed is False
    finally:
        liar.shutdown()

    # Real state clearing with both callbacks and verified clean re-inspection -> audit-only.
    from src.services.system_recovery_control import SystemRecoveryControl

    def clear_request(_ctx: Any) -> Any:
        control = SystemRecoveryControl(config)
        try:
            control.transition_request(request_id, to_phase="aborted_before_switch")
        finally:
            control.close()
        return bootstrap.RecoveryResumeOutcome(completed=True, quiescent=True, direction="pre_fence_abort")

    real_storage = StagedCallbacks(storage=clear_request)
    real_auth = StagedCallbacks(
        auth=lambda ctx: bootstrap.RecoveryResumeOutcome(completed=True, quiescent=True, direction="pre_fence_abort")
    )
    recovered = run_application(
        config,
        callbacks=bootstrap.RecoveryStartupCallbacks(storage=real_storage, auth=real_auth),
    )
    try:
        assert recovered.mode == "recovery_audit"
        assert recovered.audit_only is True
        assert recovered.starts_business is True
        snapshot = generation.inspect_installation(config)
        assert snapshot.state == recovery_types.INITIALIZED
        assert snapshot.active_request_pending is False
        assert Path(config.db_path).read_bytes() == db_before
    finally:
        recovered.shutdown()


@pytest.mark.integration
def test_recovery_callbacks_should_require_available_capability_without_invoking(
    tmp_path: Path,
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    _initialize(config)
    _accepted_request(config)
    db_before = Path(config.db_path).read_bytes()
    storage_calls: list[Any] = []
    auth_calls: list[Any] = []
    session = run_application(
        config,
        callbacks=bootstrap.RecoveryStartupCallbacks(
            storage=StagedCallbacks(storage=lambda ctx: storage_calls.append(ctx)),
            auth=StagedCallbacks(auth=lambda ctx: auth_calls.append(ctx)),
        ),
    )
    try:
        assert session.mode == "blocked"
        assert session.reason_code == "recovery_unavailable"
        assert storage_calls == []
        assert auth_calls == []
        assert Path(config.db_path).read_bytes() == db_before
    finally:
        session.shutdown()


@pytest.mark.integration
def test_recovery_startup_callback_should_observe_fenced_engine(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    _initialize(config)
    _accepted_request(config)
    enable_synthetic_production(monkeypatch)
    observed: list[str] = []

    def observe(_ctx: Any) -> Any:
        try:
            maintenance.ensure_engine_allowed()
        except maintenance.EngineFencedError:
            observed.append("fenced")
        else:
            observed.append("allowed")
        return None

    session = run_application(
        config,
        callbacks=bootstrap.RecoveryStartupCallbacks(storage=StagedCallbacks(storage=observe), auth=StagedCallbacks()),
    )
    try:
        assert session.mode == "blocked"
    finally:
        session.shutdown()
    assert observed == ["fenced"]


@pytest.mark.integration
def test_audit_only_resume_should_skip_ordinary_init_and_jobs_in_lifespan(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import main
    from src import background_jobs

    config = make_lifecycle_config(tmp_path / "install")
    _initialize(config)
    request_id = _accepted_request(config)
    enable_synthetic_production(monkeypatch)
    calls: list[str] = []
    outcome = bootstrap.RecoveryResumeOutcome(completed=True, quiescent=True, direction="pre_fence_abort")
    original_start = bootstrap.start_application

    def clear_request(_context: Any) -> Any:
        from src.services.system_recovery_control import SystemRecoveryControl

        control = SystemRecoveryControl(config)
        try:
            control.transition_request(request_id, to_phase="aborted_before_switch")
        finally:
            control.close()
        return outcome

    callbacks = bootstrap.RecoveryStartupCallbacks(
        storage=StagedCallbacks(storage=clear_request),
        auth=StagedCallbacks(auth=lambda ctx: outcome),
    )

    async def start(config_arg: Any) -> Any:
        return await original_start(config_arg, callbacks=callbacks)

    async def stop(app: Any) -> None:
        calls.append("stop_jobs")

    monkeypatch.setattr(bootstrap, "start_application", start)
    monkeypatch.setattr(main.config_module, "get_config", lambda: config)
    monkeypatch.setattr(main, "get_config", lambda: config)
    monkeypatch.setattr(main, "_setup_app_logging", lambda: None)
    monkeypatch.setattr(main, "init_db", lambda: calls.append("init_db"))
    monkeypatch.setattr(DocxScreenshotService, "log_render_backend_status", lambda: calls.append("status"))
    monkeypatch.setattr(
        DocxScreenshotService,
        "cleanup_old_caches",
        lambda **kw: calls.append("cleanup") or {"deleted_count": 0, "freed_bytes": 0},
    )
    monkeypatch.setattr(background_jobs, "start_background_jobs", lambda app: calls.append("start_jobs"))
    monkeypatch.setattr(background_jobs, "stop_background_jobs", stop)

    async def lifespan() -> None:
        async with main.lifespan(main.app):
            session = main.app.state.recovery_session
            assert session.mode == "recovery_audit"
            assert session.audit_only is True
            assert session.starts_business is True

    asyncio.run(lifespan())
    assert "init_db" not in calls
    assert "start_jobs" not in calls
    assert "cleanup" not in calls
    assert not Path(config.upload_path).exists()


@pytest.mark.unit
def test_replaced_lifecycle_lock_handle_should_fail_verification(tmp_path: Path) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    prepare_private_dir(Path(config.db_path).parent)
    handle = bootstrap.acquire_process_lock(config.db_path)
    try:
        handle.verify()
        replace_lifecycle_lock(config.db_path)
        with pytest.raises(bootstrap.BootstrapRefused) as exc_info:
            handle.verify()
        assert exc_info.value.reason_code == "lock_replaced"
    finally:
        handle.release()


@pytest.mark.integration
def test_startup_should_detect_replaced_lock_before_fresh_initialization(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    original_inspect = bootstrap.generation.inspect_installation
    replaced = {"done": False}

    def replace_during_inspect(cfg: Any) -> Any:
        result = original_inspect(cfg)
        if not replaced["done"]:
            replace_lifecycle_lock(cfg.db_path)
            replaced["done"] = True
        return result

    monkeypatch.setattr(bootstrap.generation, "inspect_installation", replace_during_inspect)
    session = run_application(config)
    try:
        assert session.mode == "blocked"
        assert session.reason_code == "lock_replaced"
        assert not (Path(config.db_path).parent / MARKER_NAME).exists()
        assert not (Path(config.system_backup_root) / "control.sqlite3").exists()
    finally:
        session.shutdown()


@pytest.mark.integration
def test_startup_should_detect_lock_replaced_during_recovery_callbacks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    _initialize(config)
    request_id = _accepted_request(config)
    enable_synthetic_production(monkeypatch)
    outcome = bootstrap.RecoveryResumeOutcome(completed=True, quiescent=True, direction="pre_fence_abort")

    def clear_and_replace(_context: Any) -> Any:
        from src.services.system_recovery_control import SystemRecoveryControl

        control = SystemRecoveryControl(config)
        try:
            control.transition_request(request_id, to_phase="aborted_before_switch")
        finally:
            control.close()
        replace_lifecycle_lock(config.db_path)
        return outcome

    session = run_application(
        config,
        callbacks=bootstrap.RecoveryStartupCallbacks(
            storage=StagedCallbacks(storage=clear_and_replace),
            auth=StagedCallbacks(auth=lambda ctx: outcome),
        ),
    )
    try:
        assert session.mode == "blocked"
        assert session.reason_code == "lock_replaced"
        assert session.starts_business is False
    finally:
        session.shutdown()


@pytest.mark.integration
def test_should_validate_trusted_paths_before_creating_lock_parent(tmp_path: Path) -> None:
    root = prepare_private_dir(tmp_path / "install")
    logos = prepare_private_dir(root / "uploads" / "logos")
    config = make_lifecycle_config(root, backup_root=logos / "backups")
    session = run_application(config)
    try:
        assert session.mode == "normal_unavailable"
        assert session.reason_code == "path_overlap"
        assert not (root / "data").exists()
    finally:
        session.shutdown()


@pytest.mark.integration
def test_missing_database_parent_with_existing_control_should_block_not_initialize(tmp_path: Path) -> None:
    import shutil

    root = prepare_private_dir(tmp_path / "install")
    config = make_lifecycle_config(root, backup_root=root / "external_backups")
    _initialize(config)
    data_dir = Path(config.db_path).parent
    shutil.rmtree(data_dir)
    session = run_application(config)
    try:
        assert session.mode == "blocked"
        assert session.reason_code == "inspection_blocked"
        entries = {entry.name for entry in data_dir.iterdir()}
        assert entries <= {LOCK_NAME}
        assert (Path(config.system_backup_root) / "control.sqlite3").exists()
    finally:
        session.shutdown()


@pytest.mark.unit
def test_unsupported_platform_should_treat_c7_only_control_as_fresh_unavailable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from src.services.system_backup_control import ControlStore

    config = make_lifecycle_config(tmp_path / "install")
    store = ControlStore(config)
    try:
        store.initialize()
    finally:
        store.close()
    assert (Path(config.system_backup_root) / "control.sqlite3").exists()
    monkeypatch.setattr(bootstrap.sys, "platform", "win32")
    session = run_application(config)
    try:
        assert session.mode == "normal_unavailable"
        assert session.starts_business is True
        assert session.reason_code == "unsupported_platform"
    finally:
        session.shutdown()


@pytest.mark.unit
def test_mountinfo_overmount_should_select_actual_device_identity() -> None:
    records = bootstrap.parse_mountinfo(
        "36 35 8:1 / /data rw - ext4 /dev/sda1 rw\n37 35 0:50 / /data rw - nfs server:/x rw\n"
    )
    assert bootstrap.filesystem_for_path("/data/file", records, st_dev=os.makedev(0, 50)) == "nfs"
    assert bootstrap.filesystem_for_path("/data/file", records, st_dev=os.makedev(8, 1)) == "ext4"
    assert bootstrap.filesystem_for_path("/data/file", records) == "nfs"


@pytest.mark.integration
def test_validate_trusted_paths_should_reject_overmounted_network_filesystem(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    root = prepare_private_dir(tmp_path / "install")
    config = make_lifecycle_config(root)
    actual = os.stat(root).st_dev
    major, minor = os.major(actual), os.minor(actual)
    wrong = f"{major + 100}:{minor + 100}"
    records = bootstrap.parse_mountinfo(
        f"36 35 {wrong} / / rw - ext4 /dev/fake rw\n37 35 {major}:{minor} / / rw - nfs server:/x rw\n"
    )
    monkeypatch.setattr(bootstrap, "_read_mountinfo", lambda: records)
    report = bootstrap.validate_trusted_paths(config)
    assert report.supported_filesystems is False
    assert all(item.filesystem == "nfs" for item in report.namespaces)


@pytest.mark.integration
def test_shutdown_should_retain_lock_and_fenced_controller_until_worker_ends(tmp_path: Path) -> None:
    import threading

    config = make_lifecycle_config(tmp_path / "install")
    _initialize(config)
    session = run_application(config)
    controller = session.controller
    release = threading.Event()
    started = threading.Event()
    ticket = controller.acquire_root("synthetic_worker")
    thread = None
    try:

        def worker() -> None:
            started.set()
            try:
                release.wait(timeout=5)
            finally:
                ticket.close()

        thread = threading.Thread(target=worker)
        controller.attach_worker(ticket, thread)
        thread.start()
        assert started.wait(timeout=2)
        outcome = session.shutdown()
        assert outcome.closed is False
        assert outcome.retained_reason == "owned_work_active"
        assert maintenance.active_controller() is controller
        assert controller.snapshot().public_code == "recovery_blocked"
        assert session.provider is not None
        with pytest.raises(bootstrap.ProcessLockBusy):
            bootstrap.acquire_process_lock(config.db_path)
    finally:
        release.set()
        if thread is not None:
            thread.join(timeout=2)
        ticket.close()
        final = session.shutdown()
        assert final.closed is True
        assert maintenance.active_controller() is None
    probe = bootstrap.acquire_process_lock(config.db_path)
    probe.release()


@pytest.mark.integration
def test_shutdown_should_retain_lock_for_active_coordinator(tmp_path: Path) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    _initialize(config)
    session = run_application(config)
    coordinator = session.controller.acquire_coordinator()
    try:
        outcome = session.shutdown()
        assert outcome.closed is False
        with pytest.raises(bootstrap.ProcessLockBusy):
            bootstrap.acquire_process_lock(config.db_path)
    finally:
        coordinator.close()
        final = session.shutdown()
        assert final.closed is True


@pytest.mark.integration
def test_lifespan_stop_failure_should_keep_lock_and_blocked_controller(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import main
    from src import background_jobs

    config = make_lifecycle_config(tmp_path / "install")
    _initialize(config)
    stopped: list[bool] = []
    cleaned: list[bool] = []

    monkeypatch.setattr(main, "get_config", lambda: config)
    monkeypatch.setattr("src.config.get_config", lambda: config)
    monkeypatch.setattr(main, "init_db", lambda: None)
    monkeypatch.setattr(DocxScreenshotService, "log_render_backend_status", lambda: None)
    monkeypatch.setattr(
        DocxScreenshotService,
        "cleanup_old_caches",
        lambda **kw: cleaned.append(True) or {"deleted_count": 0, "freed_bytes": 0},
    )
    monkeypatch.setattr(background_jobs, "start_background_jobs", lambda app: None)

    async def failing_stop(app: Any) -> None:
        stopped.append(True)
        raise RuntimeError("synthetic host shutdown failure")

    monkeypatch.setattr(background_jobs, "stop_background_jobs", failing_stop)

    with TestClient(main.app, raise_server_exceptions=False):
        session = main.app.state.recovery_session
        assert session.mode == "normal"
    assert stopped == [True]
    assert cleaned == []
    assert maintenance.active_controller() is not None
    assert maintenance.active_controller().snapshot().public_code == "recovery_blocked"
    with pytest.raises(bootstrap.ProcessLockBusy):
        bootstrap.acquire_process_lock(config.db_path)
    # Test-only release of the captured synthetic lock; production retains it until process end.
    # The managed auth binding must close before the manually released lock/registration.
    session.close_recovery_auth_binding()
    registration = getattr(session, "_registration", None)
    if registration is not None:
        registration.close()
    session.lock.release()


@pytest.mark.integration
def test_cancelled_recovery_callback_should_release_resources_safely(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    _initialize(config)
    _accepted_request(config)
    enable_synthetic_production(monkeypatch)
    entered = asyncio.Event()

    class HangingStorage:
        async def resume_startup(self, context: Any) -> Any:
            entered.set()
            await asyncio.Event().wait()

    callbacks = bootstrap.RecoveryStartupCallbacks(
        storage=HangingStorage(),
        auth=StagedCallbacks(auth=lambda ctx: bootstrap.RecoveryResumeOutcome(completed=True, quiescent=True)),
    )

    async def scenario() -> None:
        task = asyncio.create_task(bootstrap.start_application(config, callbacks=callbacks))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert maintenance.active_controller() is None
    probe = bootstrap.acquire_process_lock(config.db_path)
    probe.release()


@pytest.mark.integration
def test_recovery_operations_should_require_available_capability(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    _initialize(config)
    dev_session = run_application(config)
    try:
        assert dev_session.mode == "normal"
        with pytest.raises(bootstrap.RecoveryCapabilityUnavailable):
            dev_session.require_recovery_capability()
    finally:
        dev_session.shutdown()
    enable_synthetic_production(monkeypatch)
    prod_session = run_application(config)
    try:
        assert prod_session.capability.available is True
        prod_session.require_recovery_capability()
    finally:
        prod_session.shutdown()


@pytest.mark.integration
def test_blocked_shell_lifespan_should_skip_startup_cleanup_and_reject_route_matrix(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import main
    from src import background_jobs

    config = make_lifecycle_config(tmp_path / "install")
    _initialize(config)
    Path(config.db_path).unlink()
    upload = Path(config.upload_path)
    assert not upload.exists()

    init_calls: list[bool] = []
    status_calls: list[bool] = []
    cleanup_calls: list[int] = []
    start_jobs: list[bool] = []
    stop_jobs: list[bool] = []

    monkeypatch.setattr(main, "get_config", lambda: config)
    monkeypatch.setattr("src.config.get_config", lambda: config)
    monkeypatch.setattr(main, "init_db", lambda: init_calls.append(True))
    monkeypatch.setattr(
        DocxScreenshotService,
        "log_render_backend_status",
        classmethod(lambda cls: status_calls.append(True)),
    )
    monkeypatch.setattr(
        DocxScreenshotService,
        "cleanup_old_caches",
        classmethod(lambda cls, days=0: cleanup_calls.append(days) or {"deleted_count": 0, "freed_bytes": 0}),
    )
    monkeypatch.setattr(background_jobs, "start_background_jobs", lambda app: start_jobs.append(True))

    async def fake_stop(app: Any) -> None:
        stop_jobs.append(True)

    monkeypatch.setattr(background_jobs, "stop_background_jobs", fake_stop)

    cases = [
        ("GET", "/", None, None),
        ("GET", "/favicon.ico", None, None),
        ("GET", "/assets/nonexistent.js", None, None),
        ("POST", "/api/auth/login", {"json": {"username": "synthetic", "password": "synthetic"}}, None),
        ("GET", "/api/projects", None, None),
        ("GET", "/api/agent/tools", None, {"Authorization": "Bearer synthetic"}),
        (
            "POST",
            "/api/agent/tools/read_project",
            {"json": {}},
            {"Authorization": "Bearer synthetic"},
        ),
        (
            "POST",
            "/api/projects/1/import-docx/preview",
            {"content": b"synthetic", "headers": {"content-type": "application/octet-stream"}},
            None,
        ),
        ("POST", "/api/projects/1/import-docx/execute", {"json": {}}, None),
        ("POST", "/api/projects/1/export/word", {"json": {}}, None),
        ("GET", "/api/export/database", None, None),
        ("GET", "/api/admin/system-backups/status", None, None),
        ("GET", "/api/admin/system-backups/sets/" + "a" * 32 + "/download", None, None),
    ]

    with TestClient(main.app, raise_server_exceptions=False) as client:
        session = main.app.state.recovery_session
        assert session.mode == "blocked"
        assert not upload.exists()
        for method, path, kwargs, headers in cases:
            request_kwargs = dict(kwargs or {})
            if headers:
                request_kwargs["headers"] = headers
            response = client.request(method, path, **request_kwargs)
            assert response.status_code == 503, (method, path, response.status_code)
            payload = response.json()
            assert set(payload) == {"detail", "code"}
            assert payload["code"] == "recovery_blocked"
            assert "set-cookie" not in {key.lower() for key in response.headers}
            assert response.headers.get("cache-control") == "no-store"
            assert response.headers.get("x-content-type-options") == "nosniff"
            rendered = json.dumps(payload)
            for forbidden in (path, "synthetic", "phase", "request_id"):
                assert forbidden not in rendered

    assert init_calls == []
    assert status_calls == []
    assert cleanup_calls == []
    assert start_jobs == []
    assert stop_jobs == []
    lock_probe = bootstrap.acquire_process_lock(config.db_path)
    lock_probe.release()


@pytest.mark.integration
def test_normal_lifespan_should_run_existing_startup_and_shutdown_behavior(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import main
    from src import background_jobs

    config = make_lifecycle_config(tmp_path / "install")
    events: list[str] = []
    monkeypatch.setattr(main, "get_config", lambda: config)
    monkeypatch.setattr("src.config.get_config", lambda: config)
    monkeypatch.setattr(main, "init_db", lambda: events.append("init_db"))
    monkeypatch.setattr(
        DocxScreenshotService,
        "log_render_backend_status",
        classmethod(lambda cls: events.append("status")),
    )
    monkeypatch.setattr(
        DocxScreenshotService,
        "cleanup_old_caches",
        classmethod(lambda cls, days=0: events.append("cleanup") or {"deleted_count": 0, "freed_bytes": 0}),
    )
    monkeypatch.setattr(background_jobs, "start_background_jobs", lambda app: events.append("start_jobs"))

    async def fake_stop(app: Any) -> None:
        events.append("stop_jobs")

    monkeypatch.setattr(background_jobs, "stop_background_jobs", fake_stop)

    with TestClient(main.app, raise_server_exceptions=False) as client:
        session = main.app.state.recovery_session
        assert session.mode == "normal"
        assert Path(config.upload_path).is_dir()
        response = client.get("/api/projects")
        assert response.status_code in {401, 403}

    assert events == ["init_db", "status", "start_jobs", "stop_jobs", "cleanup"]
    assert maintenance.active_controller() is None
    lock_probe = bootstrap.acquire_process_lock(config.db_path)
    lock_probe.release()


@pytest.mark.integration
def test_recovery_callback_failures_should_block_and_release_lock(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    _initialize(config)
    _accepted_request(config)
    enable_synthetic_production(monkeypatch)
    outcome = bootstrap.RecoveryResumeOutcome(completed=True, quiescent=True, direction="pre_fence_abort")

    def raising_storage(_context: Any) -> Any:
        raise RuntimeError("synthetic storage resume failure")

    def raising_auth(_context: Any) -> Any:
        raise RuntimeError("synthetic auth readiness failure")

    cases = [
        (
            bootstrap.RecoveryStartupCallbacks(
                storage=StagedCallbacks(storage=raising_storage),
                auth=StagedCallbacks(auth=lambda ctx: outcome),
            ),
            "callback_failed",
        ),
        (
            bootstrap.RecoveryStartupCallbacks(
                storage=StagedCallbacks(storage=lambda ctx: outcome),
                auth=StagedCallbacks(auth=raising_auth),
            ),
            "callback_failed",
        ),
        (
            bootstrap.RecoveryStartupCallbacks(
                storage=StagedCallbacks(storage=lambda ctx: object()),
                auth=StagedCallbacks(auth=lambda ctx: object()),
            ),
            "callbacks_unverified",
        ),
        (
            bootstrap.RecoveryStartupCallbacks(storage=object(), auth=StagedCallbacks()),
            "callbacks_invalid",
        ),
    ]
    for callbacks, expected_reason in cases:
        session = run_application(config, callbacks=callbacks)
        try:
            assert session.mode == "blocked"
            assert session.reason_code == expected_reason
        finally:
            assert session.shutdown().closed is True

    probe = bootstrap.acquire_process_lock(config.db_path)
    probe.release()


@pytest.mark.integration
def test_fresh_initialize_and_initialized_load_failures_should_block_and_release_lock(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fresh_config = make_lifecycle_config(tmp_path / "fresh_provider_fail")

    def failing_initialize(self: Any) -> Any:
        raise RuntimeError("synthetic initialize failure")

    monkeypatch.setattr(bootstrap.generation.SystemRecoveryGenerationProvider, "initialize", failing_initialize)
    fresh = run_application(fresh_config)
    try:
        assert fresh.mode == "blocked"
        assert fresh.reason_code == "initialize_failed"
    finally:
        assert fresh.shutdown().closed is True
    monkeypatch.undo()

    config = make_lifecycle_config(tmp_path / "load_fail")
    _initialize(config)

    def failing_load(self: Any) -> Any:
        raise RuntimeError("synthetic load failure")

    monkeypatch.setattr(bootstrap.generation.SystemRecoveryGenerationProvider, "load", failing_load)
    failed = run_application(config)
    try:
        assert failed.mode == "blocked"
        assert failed.reason_code == "load_failed"
    finally:
        assert failed.shutdown().closed is True
    probe = bootstrap.acquire_process_lock(config.db_path)
    probe.release()


@pytest.mark.integration
def test_unsupported_filesystem_should_keep_fresh_unavailable_and_block_initialized(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fresh_config = make_lifecycle_config(tmp_path / "fresh_network_fs")
    actual = os.stat(tmp_path / "fresh_network_fs").st_dev
    records = bootstrap.parse_mountinfo(f"36 35 {os.major(actual)}:{os.minor(actual)} / / rw - nfs server:/x rw\n")
    monkeypatch.setattr(bootstrap, "_read_mountinfo", lambda: records)
    fresh = run_application(fresh_config)
    try:
        assert fresh.mode == "normal_unavailable"
        assert fresh.reason_code == "unsupported_filesystem"
        assert fresh.controller is None
        assert fresh.capability.supported_filesystems is False
        assert not (Path(fresh_config.db_path).parent / MARKER_NAME).exists()
    finally:
        fresh.shutdown()
    probe = bootstrap.acquire_process_lock(fresh_config.db_path)
    probe.release()

    initialized_config = make_lifecycle_config(tmp_path / "initialized_network_fs")
    monkeypatch.undo()
    _initialize(initialized_config)
    actual_initialized = os.stat(tmp_path / "initialized_network_fs").st_dev
    records_initialized = bootstrap.parse_mountinfo(
        f"36 35 {os.major(actual_initialized)}:{os.minor(actual_initialized)} / / rw - nfs server:/x rw\n"
    )
    monkeypatch.setattr(bootstrap, "_read_mountinfo", lambda: records_initialized)
    blocked = run_application(initialized_config)
    try:
        assert blocked.mode == "blocked"
        assert blocked.reason_code == "unsupported_filesystem"
    finally:
        assert blocked.shutdown().closed is True
    probe2 = bootstrap.acquire_process_lock(initialized_config.db_path)
    probe2.release()


@pytest.mark.unit
def test_released_or_nonprivate_lifecycle_lock_should_be_refused(tmp_path: Path) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    prepare_private_dir(Path(config.db_path).parent)
    handle = bootstrap.acquire_process_lock(config.db_path)
    handle.release()
    with pytest.raises(bootstrap.BootstrapRefused) as exc_info:
        handle.verify()
    assert exc_info.value.reason_code == "lock_replaced"

    lock_path = Path(config.db_path).parent / LOCK_NAME
    os.chmod(lock_path, 0o644)
    with pytest.raises(bootstrap.BootstrapRefused) as mode_exc:
        bootstrap.acquire_process_lock(config.db_path)
    assert mode_exc.value.reason_code == "unsafe_path"
    os.chmod(lock_path, 0o600)
    probe = bootstrap.acquire_process_lock(config.db_path)
    probe.release()


@pytest.mark.unit
def test_session_shutdown_should_retain_ownership_when_provider_or_registration_fails(tmp_path: Path) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    capability = bootstrap.RecoveryCapability(
        supported_platform=True,
        supported_filesystems=True,
        production_mode=True,
        reload_disabled=True,
        single_process_lock=True,
    )

    class FailingProvider:
        def __init__(self) -> None:
            self.fail = True
            self.closed = False

        def close(self) -> None:
            if self.fail:
                raise RuntimeError("synthetic provider close failure")
            self.closed = True

    provider = FailingProvider()
    blocked = bootstrap._blocked_session(
        config,
        capability=capability,
        lock=None,
        provider=provider,
        reason_code="synthetic",
    )
    assert blocked.mode == "blocked"
    assert blocked.provider is provider
    provider.fail = False
    assert blocked.shutdown().closed is True
    assert provider.closed is True

    still_failing = FailingProvider()
    session = bootstrap.ApplicationBootstrapSession(
        config=config,
        mode="blocked",
        capability=capability,
        provider=still_failing,
    )
    first = session.shutdown()
    assert first.closed is False
    assert first.retained_reason == "provider_close_failed"
    still_failing.fail = False
    second = session.shutdown()
    assert second.closed is True
    assert still_failing.closed is True

    class FailingRegistration:
        def close(self) -> bool:
            raise RuntimeError("synthetic registration close failure")

    controller = maintenance.MaintenanceController.blocked(config=config)
    registration_session = bootstrap.ApplicationBootstrapSession(
        config=config,
        mode="blocked",
        capability=capability,
        controller=controller,
        controller_registration=FailingRegistration(),
    )
    retained = registration_session.shutdown()
    assert retained.closed is False
    assert retained.retained_reason == "registration_close_failed"
    assert controller.snapshot().public_code == "recovery_blocked"


@pytest.mark.integration
def test_callback_leftover_worker_should_block_handoff_and_retain_lock_until_joined(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import threading

    config = make_lifecycle_config(tmp_path / "install")
    _initialize(config)
    request_id = _accepted_request(config)
    enable_synthetic_production(monkeypatch)
    outcome = bootstrap.RecoveryResumeOutcome(completed=True, quiescent=True, direction="pre_fence_abort")
    started = threading.Event()
    release = threading.Event()
    captured: dict[str, Any] = {}

    def storage(_context: Any) -> Any:
        from src.services.system_recovery_control import SystemRecoveryControl

        control = SystemRecoveryControl(config)
        try:
            control.transition_request(request_id, to_phase="aborted_before_switch")
        finally:
            control.close()
        controller = maintenance.active_controller()
        assert controller is not None
        ticket = controller.acquire_coordinator("synthetic_callback")
        captured["controller"] = controller
        captured["ticket"] = ticket

        def worker() -> None:
            started.set()
            try:
                release.wait(timeout=5.0)
            finally:
                ticket.close()

        thread = threading.Thread(target=worker)
        captured["thread"] = thread
        controller.attach_worker(ticket, thread)
        thread.start()
        assert started.wait(timeout=2.0)
        return outcome

    session = None
    try:
        session = run_application(
            config,
            callbacks=bootstrap.RecoveryStartupCallbacks(
                storage=StagedCallbacks(storage=storage),
                auth=StagedCallbacks(auth=lambda context: outcome),
            ),
        )
        assert session.mode == "blocked"
        assert session.starts_business is False
        assert session.reason_code == "owned_work_active"
        assert session.controller is captured["controller"]
        assert maintenance.active_controller() is captured["controller"]
        first_shutdown = session.shutdown()
        assert first_shutdown.closed is False
        assert first_shutdown.retained_reason == "owned_work_active"
        with pytest.raises(bootstrap.ProcessLockBusy):
            bootstrap.acquire_process_lock(config.db_path)
    finally:
        release.set()
        thread = captured.get("thread")
        if thread is not None:
            thread.join(timeout=2.0)
            assert not thread.is_alive()
        if session is not None:
            final_shutdown = session.shutdown()
            assert final_shutdown.closed is True
    probe = bootstrap.acquire_process_lock(config.db_path)
    probe.release()


@pytest.mark.integration
def test_clean_callback_audit_should_still_start_without_owned_work(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    _initialize(config)
    request_id = _accepted_request(config)
    enable_synthetic_production(monkeypatch)
    outcome = bootstrap.RecoveryResumeOutcome(completed=True, quiescent=True, direction="pre_fence_abort")

    def storage(_context: Any) -> Any:
        from src.services.system_recovery_control import SystemRecoveryControl

        control = SystemRecoveryControl(config)
        try:
            control.transition_request(request_id, to_phase="aborted_before_switch")
        finally:
            control.close()
        return outcome

    session = run_application(
        config,
        callbacks=bootstrap.RecoveryStartupCallbacks(
            storage=StagedCallbacks(storage=storage),
            auth=StagedCallbacks(auth=lambda context: outcome),
        ),
    )
    try:
        assert session.mode == "recovery_audit"
        assert session.audit_only is True
        assert session.starts_business is True
        assert session.controller is not None
        assert session.controller.has_owned_work() is False
    finally:
        final_shutdown = session.shutdown()
        assert final_shutdown.closed is True
    probe = bootstrap.acquire_process_lock(config.db_path)
    probe.release()
