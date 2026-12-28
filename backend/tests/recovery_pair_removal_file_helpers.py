"""Helpers for C8 pair-removal file deletion tests."""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import os
import stat
import sqlite3
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.services.auth_service import hash_password
from src.services import system_recovery_control as recovery_control
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_protection import (
    capture_protection,
    load_protection,
    protection_artifact_paths,
)
from src.services.system_recovery_service import (
    RecoverySecurityCallbacks,
    SystemRecoveryService,
    _step_id,
)
from src.services.system_recovery_startup import startup_callbacks
from src.services.system_recovery_storage import build_layout
from src.services.system_recovery_types import (
    MAX_RETENTION_PAIRS,
    RecoveryActor,
    TargetAdminProof,
    recovery_contract_digest,
)
from tests.recovery_control_helpers import FakeClock, direct_control_connect
from tests.recovery_lifecycle_helpers import (
    admit_registered_full_set,
    enable_synthetic_production,
    initialize_installation,
    run_application,
)
from tests.recovery_storage_helpers import (
    configured_installation_id,
    make_config,
    manifest_sha256,
    seed_business_database,
    write_sealed_full_set,
)
from tests.test_system_recovery_switch import _readiness_hook, _revoke_hook


@pytest.fixture
def non_decreasing_control_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Clamp real SystemRecoveryControl wall-clock reads to be non-decreasing within one test."""
    real_now_dt = SystemRecoveryControl._now_dt
    latest: datetime | None = None

    def guarded_now_dt(self: SystemRecoveryControl) -> datetime:
        nonlocal latest
        value = real_now_dt(self)
        if self._clock is not None:
            return value
        if latest is None or value > latest:
            latest = value
        return latest

    monkeypatch.setattr(SystemRecoveryControl, "_now_dt", guarded_now_dt)


from tests.test_system_recovery_pair_removal import (
    _actor,
    _fence,
    _plan,
    _quiescent,
    _write_file,
    _write_stage_files,
)

_FINISHED = {"completed", "rolled_back", "aborted_before_switch"}
_MAIN_ROLES = ("database", "logos", "organization_logos", "history_objects")
_PARK_LABELS = {
    "database": "db-main-park",
    "logos": "logos-park",
    "organization_logos": "organization_logos-park",
    "history_objects": "history_objects-park",
}
_STAGED_COMPANIONS = {
    "-wal": "db-wal-restore-staged",
    "-shm": "db-shm-restore-staged",
    "-journal": "db-journal-restore-staged",
}
_PARK_COMPANIONS = {"-wal": "dbwal-park", "-shm": "dbshm-park", "-journal": "dbjournal-park"}


def _retention():
    return importlib.import_module("src.services.system_recovery_retention")


def _run_main_with_session(config, monkeypatch: pytest.MonkeyPatch, session) -> list[str]:
    import main
    from tests.test_system_recovery_lifecycle_auth_bridge import _install_main_stubs

    events: list[str] = []
    _install_main_stubs(monkeypatch, config, events)

    async def start(_config):
        return session

    monkeypatch.setattr(main.system_recovery_bootstrap, "start_application", start)
    for name in ("recovery_session", "recovery_loop", "recovery_coordinator"):
        monkeypatch.setattr(main.app.state, name, None, raising=False)

    async def run() -> None:
        async with main.lifespan(main.app):
            assert main.app.state.recovery_session is session

    asyncio.run(run())
    return events


def _fake_session(mode: str, *, starts_business: bool = True, audit_only: bool = False):
    return SimpleNamespace(
        mode=mode,
        starts_business=starts_business,
        audit_only=audit_only,
        reason_code="ok",
        bind_recovery_auth=lambda: None,
        normal_shutdown_allowed=lambda: False,
        owned_work_drained=lambda: True,
        note_shutdown_failure=lambda: None,
        shutdown=lambda: SimpleNamespace(closed=True, retained_reason=None),
    )


def _normal_start(config, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    import main
    from tests.test_system_recovery_lifecycle_auth_bridge import _install_main_stubs

    events: list[str] = []
    _install_main_stubs(monkeypatch, config, events)
    for name in ("recovery_session", "recovery_loop", "recovery_coordinator"):
        monkeypatch.setattr(main.app.state, name, None, raising=False)

    async def run() -> None:
        async with main.lifespan(main.app):
            session = main.app.state.recovery_session
            assert session.mode == "normal", (session.mode, session.reason_code)

    asyncio.run(run())
    return events


def _child(function) -> int:
    pid = os.fork()
    if pid == 0:
        code = 4
        try:
            function()
            code = 3
        finally:
            os._exit(code)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])


def _write_switch_intent(control: SystemRecoveryControl, request_id: str, role: str, action: str, label: str) -> None:
    step = _step_id(request_id, label, 0)
    intent = control.record_switch_intent(
        request_id,
        resource_kind=role,
        action=action,
        expected_identity_sha256="a" * 64,
        step_id=step,
    )
    control.complete_switch_intent(request_id, intent.intent_seq, actual_identity_sha256="a" * 64, verified=True)


def _finish_pair(control: SystemRecoveryControl, request_id: str, *, kind: str, wal: bool = False) -> None:
    layout = build_layout(control._config)
    if kind == "rolled_back":
        _write_stage_files(control._config, request_id)
        if wal:
            for suffix, label in _STAGED_COMPANIONS.items():
                _write_file(layout.db.artifact_path("stage", request_id, companion=suffix))
                _write_switch_intent(control, request_id, "database", "restore_staged", label)
        original_boot = recovery_control.current_process_instance_id
        recovery_control.current_process_instance_id = lambda: request_id
        try:
            control.begin_rollback_attempt(request_id)
            control.complete_rollback_attempt(request_id, 1)
        finally:
            recovery_control.current_process_instance_id = original_boot
        return
    _write_file(layout.db.artifact_path("old", request_id))
    for role in ("logos", "organization_logos", "history_objects"):
        path = layout.spec(role).artifact_path("old", request_id)
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if wal:
        for suffix, label in _PARK_COMPANIONS.items():
            _write_file(layout.db.artifact_path("old", request_id, companion=suffix))
            _write_switch_intent(control, request_id, "database", "park_old", label)
    for role in _MAIN_ROLES:
        _write_switch_intent(control, request_id, role, "park_old", _PARK_LABELS[role])
    for phase in ("switching", "verifying", "completed"):
        control.transition_request(request_id, to_phase=phase)


def _make_pair(
    control,
    config,
    clock,
    snapshot,
    request_id,
    *,
    target_kind="full_set",
    target_id=None,
    manifest="d" * 64,
    contract="f" * 64,
    seed=True,
):
    actor = _actor(snapshot.generation)
    _quiescent(
        control,
        actor,
        request_id,
        target_kind=target_kind,
        target_id=target_id,
        manifest=manifest,
        contract=contract,
        seed=seed,
    )
    intent = control.register_protection_intent(request_id)
    descriptor = capture_protection(
        config, request_id=request_id, protection_id=intent.protection_id, snapshot=snapshot
    )
    control.complete_protection(
        request_id,
        protection_id=intent.protection_id,
        manifest_sha256=descriptor.manifest_sha256,
        database_bytes=descriptor.database_bytes,
        file_count=descriptor.file_count,
        total_bytes=descriptor.total_bytes,
        stored_bytes=descriptor.stored_bytes,
    )
    control.transition_request(request_id, to_phase="staged_verified")
    control.record_activation_plan(request_id, _plan("target", "c" * 24 + request_id[:8]))
    control.record_activation_plan(request_id, _plan("rollback", "d" * 24 + request_id[:8]))
    fenced = _fence(config, clock, request_id)
    control.activate_retained_pair(
        intent.pair_id, protection_id=intent.protection_id, old_generation_id=snapshot.generation[:32]
    )
    return SimpleNamespace(
        request_id=request_id,
        pair_id=intent.pair_id,
        protection_id=intent.protection_id,
        manifest_sha256=descriptor.manifest_sha256,
        descriptor=descriptor,
    ), fenced


def _four_historical(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    victim_kind: str = "stage",
    wal: bool = False,
):
    config = make_config(tmp_path / "case")
    seed_business_database(config, project_revisions={1: 5}, extra_logo_file=b"unrelated-bytes")
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    clock = FakeClock()
    control = SystemRecoveryControl(config, clock=clock)
    pairs = []
    for index, rid in enumerate(("1" * 32, "3" * 32, "4" * 32, "5" * 32)):
        pair, snapshot = _make_pair(control, config, clock, snapshot, rid)
        kind = ("completed" if victim_kind == "old" else "rolled_back") if index == 0 else "rolled_back"
        _finish_pair(control, rid, kind=kind, wal=wal and index == 0)
        pairs.append(pair)
    assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
    return SimpleNamespace(config=config, control=control, clock=clock, snapshot=snapshot, pairs=pairs)


def _historical_case(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    outcome: str,
    victim_kind: str = "stage",
    wal: bool = False,
    target_oldest: bool = False,
    finish_current: bool = True,
):
    base = _four_historical(tmp_path, monkeypatch, victim_kind=victim_kind, wal=wal)
    config, control, clock, snapshot, pairs = base.config, base.control, base.clock, base.snapshot, base.pairs
    current = "2" * 32
    target_kind = "protection" if target_oldest else "full_set"
    target_id = pairs[0].protection_id if target_oldest else current
    manifest = pairs[0].manifest_sha256 if target_oldest else "d" * 64
    victim_pair_id = control.replaced_pair(target_kind, target_id)
    assert victim_pair_id is not None
    current_pair, snapshot = _make_pair(
        control,
        config,
        clock,
        snapshot,
        current,
        target_kind=target_kind,
        target_id=target_id,
        manifest=manifest,
        contract=recovery_contract_digest(victim_pair_id),
        seed=not target_oldest,
    )
    if finish_current:
        _finish_pair(control, current, kind=outcome)
        removals = control.list_pair_removals()
        assert len(removals) == 1 and removals[0].pair_id == victim_pair_id
    victim = next(pair for pair in pairs if pair.pair_id == victim_pair_id)
    remaining = [pair for pair in [*pairs, current_pair] if pair.pair_id != victim_pair_id]
    return SimpleNamespace(
        config=config,
        control=control,
        clock=clock,
        snapshot=snapshot,
        current=current,
        current_pair=current_pair,
        victim=victim,
        remaining=remaining,
        outcome=outcome,
        victim_kind=victim_kind,
        wal=wal,
    )


def _file_hashes(path: Path) -> dict[str, str]:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return {"": "<missing>"}
    if stat.S_ISLNK(info.st_mode):
        return {"": "<symlink>"}
    if stat.S_ISREG(info.st_mode):
        return {"": hashlib.sha256(path.read_bytes()).hexdigest()}
    if not stat.S_ISDIR(info.st_mode):
        return {"": "<other>"}
    result: dict[str, str] = {}
    for root, dirs, files in os.walk(path):
        dirs.sort()
        for name in sorted(dirs):
            relative = str((Path(root) / name).relative_to(path))
            result[relative + "/"] = "<dir>"
        for name in sorted(files):
            file_path = Path(root) / name
            relative = str(file_path.relative_to(path))
            result[relative] = (
                "<symlink>" if file_path.is_symlink() else hashlib.sha256(file_path.read_bytes()).hexdigest()
            )
    return result or {"": "<empty-dir>"}


def _case_paths(config, pair) -> list[Path]:
    layout = build_layout(config)
    paths = list(protection_artifact_paths(config, layout, pair.protection_id))
    for kind in ("stage", "old"):
        paths.append(layout.db.artifact_path(kind, pair.request_id))
        paths.extend(layout.db.artifact_path(kind, pair.request_id, companion=s) for s in ("-wal", "-shm", "-journal"))
        paths.extend(
            layout.spec(role).artifact_path(kind, pair.request_id)
            for role in ("logos", "organization_logos", "history_objects")
        )
    return paths


def _live_hashes(config) -> dict[str, Any]:
    return {
        "db": hashlib.sha256(Path(config.db_path).read_bytes()).hexdigest(),
        "logos": _file_hashes(Path(config.upload_path) / "logos"),
        "org_logos": _file_hashes(Path(config.upload_path) / "organization-logos"),
        "history": _file_hashes(Path(config.design_history_path) / "objects"),
    }


def _business_state(config) -> tuple[list[tuple], list[tuple]]:
    connection = sqlite3.connect(f"file:{config.db_path}?mode=ro", uri=True)
    try:
        projects = [
            tuple(row) for row in connection.execute("SELECT id,name,version,deleted_at FROM project ORDER BY id")
        ]
        designs = [
            tuple(row)
            for row in connection.execute(
                "SELECT project_id,incarnation,revision FROM project_design_state ORDER BY project_id"
            )
        ]
        return projects, designs
    finally:
        connection.close()


def _snapshot_case(case) -> dict[str, Any]:
    remaining_hashes = {
        str(path): _file_hashes(path) for pair in case.remaining for path in _case_paths(case.config, pair)
    }
    return {"remaining": remaining_hashes, "live": _live_hashes(case.config)}


def _assert_crash_recovery(case, monkeypatch: pytest.MonkeyPatch, live_before: dict[str, Any]) -> None:
    session = run_application(case.config, startup_callbacks())
    try:
        assert session.mode == "normal", (session.mode, session.reason_code)
    finally:
        session.shutdown()
    assert _snapshot_case(case)["live"] == live_before
    for pair in case.remaining:
        assert (
            load_protection(case.config, pair.protection_id, pair.manifest_sha256, snapshot=case.snapshot).source_id
            == pair.protection_id
        )
    _normal_start(case.config, monkeypatch)
    assert all(not os.path.lexists(path) for path in _case_paths(case.config, case.victim))
    assert _snapshot_case(case)["live"] == live_before
    control = SystemRecoveryControl(case.config)
    try:
        removal = control.list_pair_removals()[0]
        assert removal.removed_at is not None
    finally:
        control.close()
    after_second = _snapshot_case(case)
    _normal_start(case.config, monkeypatch)
    assert _snapshot_case(case) == after_second


def _service_four_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, ready: bool):
    base = _four_historical(tmp_path, monkeypatch, victim_kind="stage")
    base.control.close()
    config = base.config
    connection = sqlite3.connect(config.db_path)
    try:
        connection.execute('UPDATE "user" SET hashed_password=? WHERE id=1', (hash_password("synthetic-pass-1"),))
        connection.commit()
    finally:
        connection.close()
    source_config = make_config(tmp_path / "source")
    source = seed_business_database(source_config, project_revisions={1: 9, 2: 3}, target_admin=True)
    directory = write_sealed_full_set(
        config, source, set_id="a" * 32, installation_id_override=configured_installation_id(config)
    )
    sha = manifest_sha256(directory)
    snapshot = base.snapshot
    session = run_application(config)
    assert session.mode == "normal", session.reason_code
    control = SystemRecoveryControl(config)
    request_id = "2" * 32
    actor = RecoveryActor(user_id=1, username="admin", auth_version=7, generation=snapshot.generation)
    proof = TargetAdminProof(target_user_id=2, target_username="backup-admin", verified_at="2026-12-17T12:00:00Z")
    admit_registered_full_set(config, "a" * 32)
    victim_pair_id = control.replaced_pair("full_set", "a" * 32)
    assert victim_pair_id is not None
    contract = recovery_contract_digest(victim_pair_id)
    publication = control.publish_review(
        actor,
        target_kind="full_set",
        target_id="a" * 32,
        expected_manifest_sha256=sha,
        compatibility_digest="e" * 64,
        contract_digest=contract,
        proof=proof,
    )
    control.accept_request(
        actor,
        request_id=request_id,
        review_id=publication.review.review_id,
        token=publication.token,
        target_kind="full_set",
        target_id="a" * 32,
        expected_manifest_sha256=sha,
        compatibility_digest="e" * 64,
        contract_digest=contract,
    )
    control.transition_request(request_id, to_phase="admission_closed")
    control.transition_request(request_id, to_phase="quiescent")
    callbacks = RecoverySecurityCallbacks(
        soft_revoke_agent_credentials=_revoke_hook,
        verify_admin_readiness=_readiness_hook,
    )
    service = SystemRecoveryService(config, session=session, control=control, callbacks=callbacks)
    if ready:
        service.create_pre_protection(request_id)
        service.stage_target(request_id)
        service.prepare_activation_plans(request_id)
    return SimpleNamespace(
        config=config,
        session=session,
        control=control,
        service=service,
        request_id=request_id,
        actor=actor,
        proof=proof,
        snapshot=snapshot,
        base=base,
        victim_pair_id=victim_pair_id,
    )


def _add_aborted_removal_row(case):
    other = next(pair for pair in case.remaining if pair.request_id != case.current)
    connection = direct_control_connect(case.config)
    try:
        connection.execute(
            "UPDATE recovery_request SET phase = 'aborted_before_switch' WHERE request_id = ?",
            (other.request_id,),
        )
        connection.commit()
    finally:
        connection.close()
    case.control.begin_pair_removals()
    assert len(case.control.list_pair_removals()) == 2
    return other
