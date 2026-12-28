"""C8 step 2: delete the files of replaced protection pairs."""

from __future__ import annotations

import asyncio
import os
import shutil
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_errors import SystemRecoveryError
from src.services.system_recovery_protection import (
    capture_protection,
    load_protection,
    protection_artifact_paths,
)
from src.services.system_recovery_storage import build_layout
from src.services.system_recovery_types import (
    MAX_RETENTION_PAIRS,
    MAX_STORED_PAIRS,
    recovery_contract_digest,
)
from tests.recovery_control_helpers import direct_control_connect
from tests.recovery_lifecycle_helpers import (
    enable_synthetic_production,
    initialize_installation,
    run_application,
)
from tests.recovery_pair_removal_file_helpers import (
    _add_aborted_removal_row,
    _business_state,
    _case_paths,
    _child,
    _fake_session,
    _file_hashes,
    _four_historical,
    _historical_case,
    _live_hashes,
    _normal_start,
    _retention,
    _run_main_with_session,
    _service_four_case,
    _snapshot_case,
    non_decreasing_control_clock,
)
from tests.recovery_storage_helpers import make_config, seed_business_database
from src.services.system_recovery_startup import startup_callbacks
from tests.test_system_recovery_switch import _close_case
from tests.test_system_recovery_pair_removal import _actor, _quiescent, _write_file, _write_stage_files
import tests.test_system_recovery_coordinator as coordinator_tests

pytestmark = pytest.mark.usefixtures(non_decreasing_control_clock.__name__)


@pytest.fixture(name="coordinator_case")
def _coordinator_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    generator = coordinator_tests.accepted.__wrapped__(tmp_path, monkeypatch)
    case = next(generator)
    try:
        yield case
    finally:
        try:
            next(generator)
        except StopIteration:
            pass


@pytest.mark.parametrize(
    ("mode", "starts_business", "audit_only", "expect_finish", "expect_init"),
    [
        ("normal", True, False, True, True),
        ("recovery_audit", True, True, False, False),
        ("normal_unavailable", True, False, False, True),
        ("blocked", False, False, False, False),
    ],
)
def test_main_should_call_finish_before_init_db_only_in_normal_mode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    starts_business: bool,
    audit_only: bool,
    expect_finish: bool,
    expect_init: bool,
) -> None:
    config = make_config(tmp_path / mode)
    session = _fake_session(mode, starts_business=starts_business, audit_only=audit_only)
    events: list[str] = []
    import main
    from tests.test_system_recovery_lifecycle_auth_bridge import _install_main_stubs

    _install_main_stubs(monkeypatch, config, events)
    monkeypatch.setattr(
        main.system_recovery_retention,
        "finish_pair_removals",
        lambda _config: events.append("finish") or True,
    )

    async def start(_config):
        return session

    monkeypatch.setattr(main.system_recovery_bootstrap, "start_application", start)
    for name in ("recovery_session", "recovery_loop", "recovery_coordinator"):
        monkeypatch.setattr(main.app.state, name, None, raising=False)

    async def run() -> None:
        async with main.lifespan(main.app):
            assert main.app.state.recovery_session is session

    asyncio.run(run())
    assert ("finish" in events) is expect_finish
    assert ("init_db" in events) is expect_init
    if expect_finish:
        assert events.index("finish") < events.index("init_db")


def test_audit_start_should_delete_nothing_and_next_normal_start_should_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed", victim_kind="old")
    case.control.close()
    victim_paths = _case_paths(case.config, case.victim)
    existing_before = {str(path): _file_hashes(path) for path in victim_paths if os.path.lexists(path)}
    assert existing_before
    _run_main_with_session(case.config, monkeypatch, _fake_session("recovery_audit", audit_only=True))
    assert {str(path): _file_hashes(path) for path in victim_paths if os.path.lexists(path)} == existing_before
    _run_main_with_session(case.config, monkeypatch, _fake_session("normal"))
    assert all(not os.path.lexists(path) for path in victim_paths)
    control = SystemRecoveryControl(case.config)
    try:
        assert all(row.removed_at is not None for row in control.list_pair_removals())
    finally:
        control.close()


def test_should_report_nothing_left_when_no_pair_removals(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = make_config(tmp_path / "empty")
    seed_business_database(config, project_revisions={1: 5})
    enable_synthetic_production(monkeypatch)
    initialize_installation(config)
    assert _retention().finish_pair_removals(config) is True


@pytest.mark.parametrize("outcome", ["completed", "rolled_back"])
@pytest.mark.parametrize("victim_kind", ["stage", "old"])
@pytest.mark.parametrize("wal", [False, True], ids=["no-wal", "wal"])
def test_should_delete_exact_victim_files_and_keep_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str, victim_kind: str, wal: bool
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome=outcome, victim_kind=victim_kind, wal=wal)
    try:
        victim_paths = _case_paths(case.config, case.victim)
        assert any(path.exists() for path in victim_paths)
        before = _snapshot_case(case)
        assert _retention().leftovers_recognised(case.config, case.snapshot) is True
        assert _retention().finish_pair_removals(case.config) is True
        assert all(not os.path.lexists(path) for path in victim_paths)
        assert _snapshot_case(case) == before
        for pair in case.remaining:
            loaded = load_protection(case.config, pair.protection_id, pair.manifest_sha256, snapshot=case.snapshot)
            assert loaded.source_id == pair.protection_id
        assert _retention().leftovers_recognised(case.config, case.snapshot) is True
    finally:
        case.control.close()


@pytest.mark.parametrize("outcome", ["completed", "rolled_back"])
def test_should_keep_oldest_pair_when_it_is_the_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome=outcome, victim_kind="old", target_oldest=True)
    try:
        oldest = next(pair for pair in case.remaining if pair.request_id == "1" * 32)
        assert case.victim.request_id != oldest.request_id
        oldest_paths = _case_paths(case.config, oldest)
        oldest_before = {str(path): _file_hashes(path) for path in oldest_paths}
        victim_paths = _case_paths(case.config, case.victim)
        assert _retention().finish_pair_removals(case.config) is True
        assert all(not os.path.lexists(path) for path in victim_paths)
        assert {str(path): _file_hashes(path) for path in oldest_paths} == oldest_before
        assert (
            load_protection(case.config, oldest.protection_id, oldest.manifest_sha256, snapshot=case.snapshot).source_id
            == oldest.protection_id
        )
    finally:
        case.control.close()


def test_should_keep_oldest_when_fifth_restore_aborted_before_protection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = _four_historical(tmp_path, monkeypatch)
    try:
        before = {str(path): _file_hashes(path) for pair in base.pairs for path in _case_paths(base.config, pair)}
        current = "2" * 32
        _quiescent(
            base.control,
            _actor(base.snapshot.generation),
            current,
            contract=recovery_contract_digest(base.pairs[0].pair_id),
        )
        base.control.transition_request(current, to_phase="aborted_before_switch")
        assert _retention().finish_pair_removals(base.config) is True
        assert base.control.list_pair_removals() == ()
        assert base.control.count_retained_pairs() == MAX_RETENTION_PAIRS
        assert {
            str(path): _file_hashes(path) for pair in base.pairs for path in _case_paths(base.config, pair)
        } == before
    finally:
        base.control.close()


def test_should_keep_oldest_and_delete_fifth_leftovers_when_aborted_after_protection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = _four_historical(tmp_path, monkeypatch)
    try:
        current = "2" * 32
        _quiescent(
            base.control,
            _actor(base.snapshot.generation),
            current,
            contract=recovery_contract_digest(base.pairs[0].pair_id),
        )
        intent = base.control.register_protection_intent(current)
        descriptor = capture_protection(
            base.config, request_id=current, protection_id=intent.protection_id, snapshot=base.snapshot
        )
        base.control.complete_protection(
            current,
            protection_id=intent.protection_id,
            manifest_sha256=descriptor.manifest_sha256,
            database_bytes=descriptor.database_bytes,
            file_count=descriptor.file_count,
            total_bytes=descriptor.total_bytes,
            stored_bytes=descriptor.stored_bytes,
        )
        _write_stage_files(base.config, current)
        layout = build_layout(base.config)
        for suffix in ("-wal", "-shm", "-journal"):
            _write_file(layout.db.artifact_path("protection", intent.protection_id, companion=suffix))
        base.control.transition_request(current, to_phase="aborted_before_switch")
        before = {str(path): _file_hashes(path) for pair in base.pairs for path in _case_paths(base.config, pair)}
        current_paths = protection_artifact_paths(base.config, layout, intent.protection_id)
        assert all(os.path.lexists(path) for path in current_paths)
        assert _retention().finish_pair_removals(base.config) is True
        assert all(not os.path.lexists(path) for path in current_paths)
        assert base.control.removed_request_ids() == frozenset({current})
        assert base.control.count_retained_pairs() == MAX_RETENTION_PAIRS
        assert {
            str(path): _file_hashes(path) for pair in base.pairs for path in _case_paths(base.config, pair)
        } == before
        for pair in base.pairs:
            assert (
                load_protection(base.config, pair.protection_id, pair.manifest_sha256, snapshot=base.snapshot).source_id
                == pair.protection_id
            )
    finally:
        base.control.close()


def test_should_keep_all_five_when_fifth_restore_is_blocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    base = _four_historical(tmp_path, monkeypatch)
    try:
        current = "2" * 32
        _quiescent(
            base.control,
            _actor(base.snapshot.generation),
            current,
            contract=recovery_contract_digest(base.pairs[0].pair_id),
        )
        intent = base.control.register_protection_intent(current)
        descriptor = capture_protection(
            base.config, request_id=current, protection_id=intent.protection_id, snapshot=base.snapshot
        )
        base.control.complete_protection(
            current,
            protection_id=intent.protection_id,
            manifest_sha256=descriptor.manifest_sha256,
            database_bytes=descriptor.database_bytes,
            file_count=descriptor.file_count,
            total_bytes=descriptor.total_bytes,
            stored_bytes=descriptor.stored_bytes,
        )
        _write_stage_files(base.config, current)
        connection = direct_control_connect(base.config)
        try:
            connection.execute(
                "UPDATE recovery_request SET phase = 'blocked', outcome = 'blocked' WHERE request_id = ?",
                (current,),
            )
        finally:
            connection.close()
        paths = [
            path
            for pair in [*base.pairs, SimpleNamespace(protection_id=intent.protection_id, request_id=current)]
            for path in _case_paths(base.config, pair)
        ]
        before = {str(path): _file_hashes(path) for path in paths}
        assert _retention().finish_pair_removals(base.config) is True
        assert base.control.count_retained_pairs() == MAX_STORED_PAIRS
        assert base.control.list_pair_removals() == ()
        assert {str(path): _file_hashes(path) for path in paths} == before
    finally:
        base.control.close()


@pytest.mark.parametrize("kind", ["symlink", "hard_link", "wrong_type", "foreign_owner", "cross_device"])
def test_should_refuse_unsafe_victim_path_and_delete_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed", victim_kind="old")
    try:
        layout = build_layout(case.config)
        victim_paths = _case_paths(case.config, case.victim)
        manifest = victim_paths[0]
        db_path = layout.db.artifact_path("protection", case.victim.protection_id)
        dir_path = layout.spec("logos").artifact_path("protection", case.victim.protection_id)
        before_existing = {str(path) for path in victim_paths if os.path.lexists(path)}
        target = tmp_path / "outside-target"
        target.write_bytes(b"outside-target-bytes")
        mutated = db_path
        if kind == "symlink":
            db_path.unlink()
            os.symlink(target, db_path)
        elif kind == "hard_link":
            db_path.unlink()
            os.link(target, db_path)
        elif kind == "wrong_type":
            db_path.unlink()
            db_path.mkdir(mode=0o700)
        elif kind == "foreign_owner":
            mutated = db_path
        else:
            mutated = dir_path
        if kind in {"foreign_owner", "cross_device"}:
            retention = _retention()
            real_lstat = os.lstat

            def lstat(path):
                info = real_lstat(path)
                if Path(path) == mutated:
                    return SimpleNamespace(
                        st_mode=info.st_mode,
                        st_nlink=info.st_nlink,
                        st_uid=os.geteuid() + 1 if kind == "foreign_owner" else info.st_uid,
                        st_dev=info.st_dev if kind == "foreign_owner" else info.st_dev + 1,
                    )
                return info

            with monkeypatch.context() as patch:
                patch.setattr(retention.os, "lstat", lstat)
                assert retention.finish_pair_removals(case.config) is False
        else:
            assert _retention().finish_pair_removals(case.config) is False
        assert os.path.lexists(manifest)
        assert target.read_bytes() == b"outside-target-bytes"
        assert case.control.list_pair_removals()[0].removed_at is None
        for path in victim_paths:
            if str(path) in before_existing and path != mutated:
                assert os.path.lexists(path), path
    finally:
        case.control.close()


@pytest.mark.parametrize("point", ["unlink", "rmtree", "fsync", "control"])
def test_should_keep_app_running_and_finish_after_io_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, point: str
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed", victim_kind="old")
    case.control.close()
    layout = build_layout(case.config)
    victim_paths = _case_paths(case.config, case.victim)
    manifest = victim_paths[0]
    logos_dir = layout.spec("logos").artifact_path("protection", case.victim.protection_id)
    retention = _retention()
    if point == "unlink":
        real_unlink = os.unlink

        def failing_unlink(path, *args, **kwargs):
            if Path(path) == manifest:
                raise OSError(5, "injected unlink")
            return real_unlink(path, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(retention.os, "unlink", failing_unlink)
            _normal_start(case.config, patch)
    elif point == "rmtree":
        real_rmtree = shutil.rmtree

        def failing_rmtree(path, *args, **kwargs):
            if Path(path) == logos_dir:
                raise OSError(5, "injected rmtree")
            return real_rmtree(path, *args, **kwargs)

        failing_rmtree.avoids_symlink_attacks = real_rmtree.avoids_symlink_attacks
        with monkeypatch.context() as patch:
            patch.setattr(retention.shutil, "rmtree", failing_rmtree)
            _normal_start(case.config, patch)
    elif point == "fsync":
        with monkeypatch.context() as patch:
            patch.setattr(
                retention, "fsync_directory", lambda _path: (_ for _ in ()).throw(OSError(5, "injected fsync"))
            )
            _normal_start(case.config, patch)
    else:
        real_finish = SystemRecoveryControl.finish_pair_removal

        def failing_finish(self, pair_id, **kwargs):
            if pair_id == case.victim.pair_id:
                raise sqlite3.OperationalError("injected control error")
            return real_finish(self, pair_id, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(SystemRecoveryControl, "finish_pair_removal", failing_finish)
            _normal_start(case.config, patch)
    control = SystemRecoveryControl(case.config)
    try:
        assert control.list_pair_removals()[0].removed_at is None
        with pytest.raises(SystemRecoveryError) as refused:
            control.replaced_pair("full_set", "a" * 32)
        assert refused.value.code == "SYSTEM_RECOVERY_RETAINED_LIMIT"
        assert refused.value.status_code == 507
    finally:
        control.close()
    _normal_start(case.config, monkeypatch)
    assert all(not os.path.lexists(path) for path in victim_paths)
    control = SystemRecoveryControl(case.config)
    try:
        assert control.list_pair_removals()[0].removed_at is not None
    finally:
        control.close()
    for pair in case.remaining:
        assert (
            load_protection(case.config, pair.protection_id, pair.manifest_sha256, snapshot=case.snapshot).source_id
            == pair.protection_id
        )


def test_should_recover_after_killed_during_capture_with_four_pairs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _service_four_case(tmp_path, monkeypatch, ready=False)
    live_before = _live_hashes(case.config)
    protection_dir = Path(case.config.system_backup_root) / "recovery" / "protection"

    def run_child() -> None:
        import src.services.system_recovery_protection as protection_module

        real_write = protection_module.write_immutable_file

        def dying_write(path, payload, *, scratch=None):
            result = real_write(path, payload) if scratch is None else real_write(path, payload, scratch=scratch)
            if Path(path).parent == protection_dir:
                os._exit(9)
            return result

        protection_module.write_immutable_file = dying_write
        case.service.create_pre_protection(case.request_id)

    try:
        assert _child(run_child) == 9
    finally:
        _close_case(case.session, case.control)
    session = run_application(case.config, startup_callbacks())
    try:
        assert session.mode != "blocked", session.reason_code
        assert _live_hashes(case.config) == live_before
        for pair in case.base.pairs:
            assert (
                load_protection(
                    case.config, pair.protection_id, pair.manifest_sha256, snapshot=session.snapshot
                ).source_id
                == pair.protection_id
            )
    finally:
        session.shutdown()
    control = SystemRecoveryControl(case.config)
    try:
        artifact = control.get_protection_artifact(case.request_id)
        assert artifact is not None
        own_paths = protection_artifact_paths(case.config, build_layout(case.config), artifact.protection_id)
    finally:
        control.close()
    _normal_start(case.config, monkeypatch)
    assert all(not os.path.lexists(path) for path in own_paths)
    assert _live_hashes(case.config) == live_before
    control = SystemRecoveryControl(case.config)
    try:
        assert control.get_request(case.request_id).phase == "aborted_before_switch"
        assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
        assert all(row.removed_at is not None for row in control.list_pair_removals())
    finally:
        control.close()
    remaining_before = {
        str(path): _file_hashes(path) for pair in case.base.pairs for path in _case_paths(case.config, pair)
    }
    _normal_start(case.config, monkeypatch)
    assert {
        str(path): _file_hashes(path) for pair in case.base.pairs for path in _case_paths(case.config, pair)
    } == remaining_before


def test_should_recover_after_killed_after_fence_with_four_pairs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _service_four_case(tmp_path, monkeypatch, ready=True)
    files_before = {k: v for k, v in _live_hashes(case.config).items() if k != "db"}

    def run_child() -> None:
        real_fence = case.session.provider.fence

        def fence_then_die(**kwargs):
            result = real_fence(**kwargs)
            os._exit(9)
            return result

        case.session.provider.fence = fence_then_die
        case.service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof)

    try:
        assert _child(run_child) == 9
    finally:
        _close_case(case.session, case.control)
    session = run_application(case.config, startup_callbacks())
    try:
        assert session.mode != "blocked", session.reason_code
        assert {k: v for k, v in _live_hashes(case.config).items() if k != "db"} == files_before
        business_after_recovery = _business_state(case.config)
        control = SystemRecoveryControl(case.config)
        try:
            assert control.get_request(case.request_id).phase == "rolled_back"
            artifacts = control.list_protection_artifacts(limit=10)
            assert artifacts.total == MAX_RETENTION_PAIRS
            for artifact in artifacts.items:
                assert (
                    load_protection(
                        case.config, artifact.protection_id, artifact.manifest_sha256, snapshot=session.snapshot
                    ).source_id
                    == artifact.protection_id
                )
        finally:
            control.close()
    finally:
        session.shutdown()
    victim_paths = _case_paths(case.config, case.base.pairs[0])
    assert any(os.path.lexists(path) for path in victim_paths)
    _normal_start(case.config, monkeypatch)
    assert all(not os.path.lexists(path) for path in victim_paths)
    assert _business_state(case.config) == business_after_recovery
    assert {k: v for k, v in _live_hashes(case.config).items() if k != "db"} == files_before
    control = SystemRecoveryControl(case.config)
    try:
        assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
        assert all(row.removed_at is not None for row in control.list_pair_removals())
    finally:
        control.close()
    _normal_start(case.config, monkeypatch)
    assert _business_state(case.config) == business_after_recovery


def test_should_stop_between_paths_and_leave_row_unfinished(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed", victim_kind="old")
    try:
        victim_paths = _case_paths(case.config, case.victim)
        manifest = victim_paths[0]
        assert _retention().finish_pair_removals(case.config, should_stop=lambda: True) is False
        assert os.path.lexists(manifest)
        assert (
            _retention().finish_pair_removals(case.config, should_stop=lambda: not os.path.lexists(manifest)) is False
        )
        assert not os.path.lexists(manifest)
        assert os.path.lexists(victim_paths[1])
        assert case.control.list_pair_removals()[0].removed_at is None
        assert _retention().finish_pair_removals(case.config) is True
        assert all(not os.path.lexists(path) for path in victim_paths)
        assert case.control.list_pair_removals()[0].removed_at is not None
    finally:
        case.control.close()


def test_should_refuse_deletion_while_restore_owner_is_active(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed", victim_kind="old")
    try:
        victim_paths = _case_paths(case.config, case.victim)
        manifest = victim_paths[0]
        connection = direct_control_connect(case.config)
        try:
            connection.execute("INSERT INTO owner(id, kind, run_id) VALUES(1, 'restore', ?)", ("2" * 32,))
        finally:
            connection.close()
        assert _retention().finish_pair_removals(case.config) is False
        assert os.path.lexists(manifest)
        assert case.control.list_pair_removals()[0].removed_at is None
        connection = direct_control_connect(case.config)
        try:
            connection.execute("DELETE FROM owner WHERE kind = 'restore'")
        finally:
            connection.close()
        assert _retention().finish_pair_removals(case.config) is True
        assert all(not os.path.lexists(path) for path in victim_paths)
    finally:
        case.control.close()


def test_should_refuse_deletion_when_request_is_not_finished(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed", victim_kind="old")
    try:
        victim_paths = _case_paths(case.config, case.victim)
        manifest = victim_paths[0]
        connection = direct_control_connect(case.config)
        try:
            connection.execute(
                "UPDATE recovery_request SET phase = 'blocked', outcome = 'blocked' WHERE request_id = ?",
                (case.victim.request_id,),
            )
        finally:
            connection.close()
        assert _retention().finish_pair_removals(case.config) is False
        assert os.path.lexists(manifest)
        assert case.control.list_pair_removals()[0].removed_at is None
    finally:
        case.control.close()


def test_should_refuse_deletion_when_removed_row_is_still_referenced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed", victim_kind="old")
    try:
        victim_paths = _case_paths(case.config, case.victim)
        manifest = victim_paths[0]
        connection = direct_control_connect(case.config)
        try:
            connection.execute(
                "INSERT INTO recovery_retained_pair(pair_id, request_id, state, protection_id, "
                "old_generation_id, created_at, activated_at) VALUES(?, ?, 'incomplete', NULL, NULL, ?, NULL)",
                ("e" * 32, case.victim.request_id, "2026-12-17T00:00:00Z"),
            )
        finally:
            connection.close()
        assert _retention().finish_pair_removals(case.config) is False
        assert os.path.lexists(manifest)
        assert case.control.list_pair_removals()[0].removed_at is None
    finally:
        case.control.close()


def test_should_refuse_deletion_when_path_remains_after_unlink(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed", victim_kind="old")
    try:
        victim_paths = _case_paths(case.config, case.victim)
        manifest = victim_paths[0]
        retention = _retention()
        real_unlink = retention.os.unlink

        def silent_unlink(path, *args, **kwargs):
            if Path(path) == manifest:
                return None
            return real_unlink(path, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(retention.os, "unlink", silent_unlink)
            assert retention.finish_pair_removals(case.config) is False
        assert os.path.lexists(manifest)
        assert case.control.list_pair_removals()[0].removed_at is None
        assert retention.finish_pair_removals(case.config) is True
        assert all(not os.path.lexists(path) for path in victim_paths)
    finally:
        case.control.close()


def test_should_continue_after_one_row_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed", victim_kind="old")
    try:
        other = _add_aborted_removal_row(case)
        victim_manifest = _case_paths(case.config, case.victim)[0]
        retention = _retention()
        real_unlink = retention.os.unlink

        def failing_unlink(path, *args, **kwargs):
            if Path(path) == victim_manifest:
                raise OSError(5, "injected unlink")
            return real_unlink(path, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(retention.os, "unlink", failing_unlink)
            assert retention.finish_pair_removals(case.config) is False
        rows = {row.pair_id: row for row in case.control.list_pair_removals()}
        assert rows[case.victim.pair_id].removed_at is None
        assert rows[other.pair_id].removed_at is not None
        assert os.path.lexists(victim_manifest)
        assert all(not os.path.lexists(path) for path in _case_paths(case.config, other))
    finally:
        case.control.close()


def test_should_stop_between_rows_and_leave_second_unfinished(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed", victim_kind="old")
    try:
        other = _add_aborted_removal_row(case)
        stop = False
        real_finish = SystemRecoveryControl.finish_pair_removal

        def finish_then_stop(self, pair_id, **kwargs):
            nonlocal stop
            result = real_finish(self, pair_id, **kwargs)
            stop = True
            return result

        with monkeypatch.context() as patch:
            patch.setattr(SystemRecoveryControl, "finish_pair_removal", finish_then_stop)
            assert _retention().finish_pair_removals(case.config, should_stop=lambda: stop) is False
        rows = {row.pair_id: row for row in case.control.list_pair_removals()}
        assert sum(row.removed_at is not None for row in rows.values()) == 1
        unfinished_id = next(pair_id for pair_id, row in rows.items() if row.removed_at is None)
        unfinished = case.victim if case.victim.pair_id == unfinished_id else other
        assert os.path.lexists(_case_paths(case.config, unfinished)[0])
        assert _retention().finish_pair_removals(case.config) is True
        assert all(row.removed_at is not None for row in case.control.list_pair_removals())
    finally:
        case.control.close()


def test_coordinator_should_skip_deletion_when_stop_arrives_during_job_restart(
    coordinator_case: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[bool] = []
    monkeypatch.setattr(
        coordinator_tests.coordinator_module,
        "finish_pair_removals",
        lambda *args, **kwargs: calls.append(True) or True,
    )
    real_restart = coordinator_tests.coordinator_module.RecoveryCoordinator._restart_jobs

    def stopping_restart(self):
        result = real_restart(self)
        self.request_stop()
        return result

    monkeypatch.setattr(
        coordinator_tests.coordinator_module.RecoveryCoordinator,
        "_restart_jobs",
        stopping_restart,
    )
    state = coordinator_tests._run(coordinator_case)
    assert calls == []
    assert coordinator_tests._phase(coordinator_case) == "completed"
    assert state.state == "normal"


def test_coordinator_should_delete_before_requests_released_and_keep_result_on_failure(
    coordinator_case: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    counter = coordinator_case.session.snapshot.counter
    calls: list[tuple[bool, bool]] = []

    def spy(config, *, should_stop=None):
        calls.append(
            (
                coordinator_case.session.controller._requests_held,
                coordinator_case.session.controller.snapshot().admission_open,
            )
        )
        return False

    monkeypatch.setattr(coordinator_tests.coordinator_module, "finish_pair_removals", spy)
    state = coordinator_tests._run(coordinator_case)
    assert calls and calls[0][0] is True
    assert coordinator_tests._phase(coordinator_case) == "completed"
    coordinator_tests._assert_serving(coordinator_case, state, counter=counter + 1)


def test_coordinator_should_skip_deletion_when_stopping(
    coordinator_case: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[bool] = []
    monkeypatch.setattr(
        coordinator_tests.coordinator_module,
        "finish_pair_removals",
        lambda *args, **kwargs: calls.append(True) or True,
    )
    real = coordinator_tests.recovery_service.SystemRecoveryService.read_authoritative_receipt

    def stopping(self, request_id, **kwargs):
        result = real(self, request_id, **kwargs)
        coordinator_case.coordinator.request_stop()
        return result

    monkeypatch.setattr(
        coordinator_tests.recovery_service.SystemRecoveryService, "read_authoritative_receipt", stopping
    )
    state = coordinator_tests._run(coordinator_case)
    assert calls == []
    assert coordinator_tests._phase(coordinator_case) == "completed"
    coordinator_tests._assert_closed(state)
