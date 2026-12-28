"""C8 space accounting: combined peak admission, early preview refusal and robust sizing."""

from __future__ import annotations

import shutil
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

import pytest

import src.services.system_recovery_service as recovery_service_module
import src.services.system_recovery_verify as verify_module
from src.services import system_backup_inventory as inventory_module
from src.services.system_backup_inventory import capture_inventory
from src.services.system_backup_types import MAX_MANIFEST_BYTES
from src.services.system_recovery_types import MAX_PLAN_BYTES
from tests import test_system_recovery_rollback_proof as rollback
from tests import test_system_recovery_switch as switch
from src.services.system_recovery_errors import (
    SYSTEM_RECOVERY_INTEGRITY_FAILED,
    SYSTEM_RECOVERY_STORAGE_INVALID,
    SystemRecoveryError,
)
from src.services.system_recovery_storage import (
    MIN_FREE_BYTES,
    SCRATCH_MARGIN_BYTES,
    build_layout,
)
from tests import test_system_recovery_review_creation as reviews
from tests.recovery_lifecycle_helpers import enable_synthetic_production, initialize_installation
from tests.recovery_storage_helpers import (
    configured_installation_id,
    make_config,
    manifest_sha256,
    seed_business_database,
    write_sealed_full_set,
)
from tests.test_system_recovery_switch import _close_case, _prepare_service_case

_SPACE_OVERHEAD_BYTES = recovery_service_module._SPACE_OVERHEAD_BYTES


@contextmanager
def _prepared_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str = "case"):
    case = _prepare_service_case(tmp_path / name, monkeypatch)
    config, current, source, snapshot, session, control, service, request_id, actor, proof = case
    try:
        yield SimpleNamespace(
            config=config,
            live=Path(config.db_path),
            control=control,
            service=service,
            request_id=request_id,
            actor=actor,
            proof=proof,
        )
    finally:
        _close_case(session, control)


def _protection_bytes(config: Any) -> tuple[int, int]:
    live = Path(config.db_path).stat().st_size
    inventory = capture_inventory(Path(config.db_path), config)
    files = sum(item.byte_count for item in inventory.files)
    return live, live + files


def _scratch_dir(config: Any) -> Path:
    return Path(config.system_backup_root) / "recovery" / "scratch"


def _journal_codes(control: Any, request_id: str) -> list[str]:
    return [item.event_code for item in control.list_journal(request_id, limit=100).items]


# --- B1: scratch copy and protection copy on one volume --------------------


def test_pre_protection_should_sum_scratch_and_protection_copies_on_one_volume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _prepared_case(tmp_path, monkeypatch) as case:
        live_bytes, protection_bytes = _protection_bytes(case.config)
        # Satisfies each check alone (scratch room and protection admission) but not their sum.
        separate_free = MIN_FREE_BYTES + protection_bytes + _SPACE_OVERHEAD_BYTES + 1000
        assert separate_free >= live_bytes + SCRATCH_MARGIN_BYTES
        assert separate_free < MIN_FREE_BYTES + live_bytes + protection_bytes + _SPACE_OVERHEAD_BYTES
        before = case.live.read_bytes()
        initial_events = _journal_codes(case.control, case.request_id)
        monkeypatch.setattr(recovery_service_module, "directory_free_bytes", lambda _path: separate_free)
        monkeypatch.setattr(recovery_service_module, "scratch_free_bytes", lambda _config: separate_free)

        with pytest.raises(SystemRecoveryError) as refused:
            case.service.create_pre_protection(case.request_id)

        assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        assert case.control.get_protection_artifact(case.request_id) is None
        assert case.control.count_retained_pairs() == 0
        assert _journal_codes(case.control, case.request_id) == initial_events
        assert case.control.get_request(case.request_id).phase == "quiescent"
        assert case.live.read_bytes() == before
        assert not _scratch_dir(case.config).exists()

        # Positive control: room for the sum admits the same request.
        enough = MIN_FREE_BYTES + live_bytes + protection_bytes + _SPACE_OVERHEAD_BYTES
        monkeypatch.setattr(recovery_service_module, "directory_free_bytes", lambda _path: enough)
        monkeypatch.setattr(recovery_service_module, "scratch_free_bytes", lambda _config: enough)
        descriptor = case.service.create_pre_protection(case.request_id)
        assert descriptor.request_id == case.request_id


def test_pre_protection_should_admit_scratch_on_another_volume_separately(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _prepared_case(tmp_path, monkeypatch) as case:
        live_bytes, protection_bytes = _protection_bytes(case.config)
        layout_device = build_layout(case.config).db.device
        foreign = layout_device + 17
        layout_free = MIN_FREE_BYTES + protection_bytes + _SPACE_OVERHEAD_BYTES + 1000
        scratch_free = MIN_FREE_BYTES + live_bytes + SCRATCH_MARGIN_BYTES + 10 * 1024 * 1024
        monkeypatch.setattr(recovery_service_module, "directory_free_bytes", lambda _path: layout_free)
        monkeypatch.setattr(recovery_service_module, "scratch_free_bytes", lambda _config: scratch_free)
        monkeypatch.setattr(recovery_service_module, "scratch_device", lambda _config: foreign)

        descriptor = case.service.create_pre_protection(case.request_id)
        assert descriptor.request_id == case.request_id


def test_pre_protection_should_refuse_separate_scratch_one_byte_short(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _prepared_case(tmp_path, monkeypatch) as case:
        live, protection = _protection_bytes(case.config)
        other = build_layout(case.config).db.device + 17
        layout_free = MIN_FREE_BYTES + protection + _SPACE_OVERHEAD_BYTES + 1000
        required = MIN_FREE_BYTES + live + SCRATCH_MARGIN_BYTES
        monkeypatch.setattr(recovery_service_module, "directory_free_bytes", lambda _path: layout_free)
        monkeypatch.setattr(recovery_service_module, "scratch_free_bytes", lambda _config: required - 1)
        monkeypatch.setattr(recovery_service_module, "scratch_device", lambda _config: other)
        initial_events = _journal_codes(case.control, case.request_id)
        with pytest.raises(SystemRecoveryError) as refused:
            case.service.create_pre_protection(case.request_id)
        assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        assert case.control.get_protection_artifact(case.request_id) is None
        assert case.control.count_retained_pairs() == 0
        assert _journal_codes(case.control, case.request_id) == initial_events
        assert not _scratch_dir(case.config).exists()


def test_pre_protection_should_count_the_live_wal_in_the_protection_need(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _prepared_case(tmp_path, monkeypatch) as case:
        import sqlite3

        writer = sqlite3.connect(str(case.live), isolation_level=None)
        try:
            assert writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
            writer.execute("PRAGMA wal_autocheckpoint=0")
            writer.execute("CREATE TABLE synthetic_ballast(value)")
            writer.execute("INSERT INTO synthetic_ballast VALUES(zeroblob(4000000))")
            writer.execute("DROP TABLE synthetic_ballast")
            wal = Path(f"{case.live}-wal")
            assert wal.exists() and wal.stat().st_size > 1_000_000
            main_bytes = case.live.stat().st_size
            wal_bytes = wal.stat().st_size
            inventory = capture_inventory(case.live, case.config)
            files = sum(item.byte_count for item in inventory.files)
            layout_device = build_layout(case.config).db.device
            monkeypatch.setattr(recovery_service_module, "scratch_device", lambda _config: layout_device + 17)
            monkeypatch.setattr(recovery_service_module, "scratch_free_bytes", lambda _config: 1 << 40)
            # Room for the main file only: refused because the WAL pages are copied too.
            main_only_free = MIN_FREE_BYTES + main_bytes + files + _SPACE_OVERHEAD_BYTES + 1000
            monkeypatch.setattr(recovery_service_module, "directory_free_bytes", lambda _path: main_only_free)
            with pytest.raises(SystemRecoveryError) as refused:
                case.service.create_pre_protection(case.request_id)
            assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
            assert case.control.get_protection_artifact(case.request_id) is None
            assert case.control.count_retained_pairs() == 0

            full_free = MIN_FREE_BYTES + main_bytes + wal_bytes + files + _SPACE_OVERHEAD_BYTES
            monkeypatch.setattr(recovery_service_module, "directory_free_bytes", lambda _path: full_free)
            descriptor = case.service.create_pre_protection(case.request_id)
            assert descriptor.request_id == case.request_id
            assert descriptor.database_bytes >= main_bytes
        finally:
            writer.close()


# --- early refusal and disclosure in the preview ----------------------------


def test_preview_below_device_floor_should_publish_no_review_pin_or_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with reviews._full_set_case(tmp_path, monkeypatch) as case, reviews._binding(case):
        live_bytes = Path(case.config.db_path).stat().st_size
        # Passes the live scratch room check but not the per-device peak (1 GiB floor).
        room = live_bytes + SCRATCH_MARGIN_BYTES + 1024 * 1024
        assert room < MIN_FREE_BYTES
        monkeypatch.setattr(recovery_service_module, "directory_free_bytes", lambda _path: room)
        monkeypatch.setattr(recovery_service_module, "scratch_free_bytes", lambda _config: room)

        with pytest.raises(SystemRecoveryError) as refused:
            case.service.create_review(case.actor, **reviews._selector(case))

        assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        assert reviews._review_rows(case.config) == []
        assert reviews._pin_rows(case.config) == []
        assert not _scratch_dir(case.config).exists()


def test_preview_should_refuse_when_large_live_copy_and_protection_exceed_room(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with reviews._full_set_case(tmp_path, monkeypatch) as case, reviews._binding(case):
        import sqlite3

        live_path = Path(case.config.db_path)
        connection = sqlite3.connect(live_path, isolation_level=None)
        connection.execute("CREATE TABLE synthetic_ballast(value)")
        connection.execute("INSERT INTO synthetic_ballast VALUES(zeroblob(8000000))")
        connection.execute("DROP TABLE synthetic_ballast")
        connection.close()
        live_bytes, protection_bytes = _protection_bytes(case.config)
        source_db = (case.directory / "database" / "main.sqlite3").stat().st_size
        assert live_bytes > source_db + 4_000_000
        # Without the simultaneous scratch copy the protection and staged target would fit.
        room = MIN_FREE_BYTES + protection_bytes + source_db + _SPACE_OVERHEAD_BYTES + 1000
        assert room < MIN_FREE_BYTES + live_bytes + protection_bytes + _SPACE_OVERHEAD_BYTES
        monkeypatch.setattr(recovery_service_module, "directory_free_bytes", lambda _path: room)
        monkeypatch.setattr(recovery_service_module, "scratch_free_bytes", lambda _config: room)

        with pytest.raises(SystemRecoveryError) as refused:
            case.service.create_review(case.actor, **reviews._selector(case))

        assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        assert reviews._review_rows(case.config) == []
        assert reviews._pin_rows(case.config) == []
        assert not _scratch_dir(case.config).exists()


# --- Real allocations between admission checks -------------------------------

_BLOCK = 4096
_CONTROL = 4 * 1024 * 1024
_BALLAST = (
    ("CREATE TABLE synthetic_ballast(value)", ()),
    ("INSERT INTO synthetic_ballast VALUES(zeroblob(4000000))", ()),
    ("DROP TABLE synthetic_ballast", ()),
)
_BUDGET = "UPDATE design_quick_safety_state SET scheduled_limit_bytes=?, protection_limit_bytes=? WHERE id=1"


class _ShrinkingDisk:
    """Debit real files and directories, including control, on the simulated device of each path."""

    def __init__(
        self, root: Path, case: SimpleNamespace, split: bool, patch: pytest.MonkeyPatch, *, tight_db: bool = False
    ) -> None:
        self.tight_db = tight_db
        self.root = root
        self.scratch_roots = [Path(case.config.system_backup_root)]
        self.split = split
        self.observed: list[tuple[Path, int]] = []
        if split:
            other = build_layout(case.config).db.device + 1
            patch.setattr(recovery_service_module, "scratch_device", lambda _config: other)
        self.reset(1 << 39)
        patch.setattr(shutil, "disk_usage", self.usage)

    def _on_scratch(self, path: Path) -> bool:
        return any(path.is_relative_to(root) for root in self.scratch_roots)

    def _used(self, backup: bool) -> int:
        total = 0
        for path in self.root.rglob("*"):
            if self.split and self._on_scratch(path) != backup:
                continue
            size = _BLOCK if path.is_dir() else path.stat().st_size
            total += ((size + _BLOCK - 1) // _BLOCK) * _BLOCK
        return total

    def reset(self, room: int) -> None:
        self.initial = {True: room, False: room}
        if self.split:
            self.initial[self.tight_db] = 1 << 40  # True identifies scratch, False the database.
        self.start = {key: self._used(key) for key in self.initial}
        self.observed.clear()

    def usage(self, path: str) -> SimpleNamespace:
        backup = self._on_scratch(Path(path))
        free = self.initial[backup] - (self._used(backup) - self.start[backup])
        self.observed.append((Path(path), free))
        return SimpleNamespace(free=free)


@contextmanager
def _sized_case(root: Path, patch: pytest.MonkeyPatch, variant: str) -> Iterator[SimpleNamespace]:
    statements = _BALLAST if variant == "target" else ()
    if variant == "large_target":
        statements = (_BALLAST[0], ("INSERT INTO synthetic_ballast VALUES(zeroblob(?))", (48 << 20,)), _BALLAST[2])
    if variant == "budget":
        statements = ((_BUDGET, (1 << 20, 9 << 20)),)
    with reviews._full_set_case(root, patch, source_statements=statements) as case:
        case.live = Path(case.config.db_path)
        if variant == "live":
            reviews._sqlite_exec(case.live, list(_BALLAST))
        if variant == "budget":
            reviews._sqlite_exec(case.live, [(_BUDGET, (1 << 20, 3 << 20))])
        with closing(sqlite3.connect(case.live, isolation_level=None)) as writer:
            if variant == "wal":
                assert writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
                writer.execute("PRAGMA wal_autocheckpoint=0")
                for statement, args in _BALLAST:
                    writer.execute(statement, args)
                assert Path(f"{case.live}-wal").stat().st_size > 4_000_000
            else:
                writer.close()
            case.writer = writer
            yield case


def _admit_exactly(case: SimpleNamespace, disk: _ShrinkingDisk) -> int:
    with reviews._binding(case):
        probe = case.service.create_review(case.actor, **reviews._selector(case))
        required = probe.space.required_bytes
        assert case.control.cancel_review(probe.publication.review.review_id, case.actor)
        disk.reset(required - _BLOCK)
        with pytest.raises(SystemRecoveryError) as refused:
            case.service.create_review(case.actor, **reviews._selector(case))
        assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        disk.reset(required)
        accepted = case.service.create_review(case.actor, **reviews._selector(case))
        assert accepted.space.free_bytes == accepted.space.required_bytes == required
    case.request_id = "1" * 32
    case.proof = accepted.publication.review.proof
    case.control.accept_request(
        case.actor,
        request_id=case.request_id,
        review_id=accepted.publication.review.review_id,
        token=accepted.publication.token,
        target_kind="full_set",
        target_id=case.set_id,
        expected_manifest_sha256=case.digest,
        compatibility_digest=reviews.COMPAT,
        contract_digest=reviews.CONTRACT,
    )
    case.control.transition_request(case.request_id, to_phase="admission_closed")
    case.control.transition_request(case.request_id, to_phase="quiescent")
    # The coordinator constructs a different service with the same boot session.
    case.service = recovery_service_module.SystemRecoveryService(
        case.config,
        session=case.session,
        control=case.control,
        callbacks=recovery_service_module.RecoverySecurityCallbacks(switch._revoke_hook, switch._readiness_hook),
    )
    return required


@pytest.mark.parametrize("variant", ["target", "live", "wal", "budget"])
@pytest.mark.parametrize("split", [False, True], ids=["shared", "separate"])
@pytest.mark.parametrize("interrupt", [False, True], ids=["switch", "rollback"])
def test_exact_preview_should_cover_switch_and_interrupted_rollback_on_shrinking_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variant: str, split: bool, interrupt: bool
) -> None:
    with _sized_case(tmp_path, monkeypatch, variant) as case:
        control = rollback.recovery_control_module
        monkeypatch.setattr(control, "current_process_instance_id", control.current_process_instance_id)
        disk = _ShrinkingDisk(tmp_path / "app", case, split, monkeypatch)
        required = _admit_exactly(case, disk)
        case.writer.close()  # normal drain checkpoints any remaining WAL
        if interrupt:
            rollback._interrupt(case, "switched", "in-transaction")
            disk.observed.clear()
            outcome = rollback._resume(case, "c")
            assert (outcome.direction, outcome.detail_code) == ("rollback", "rolled_back")
            assert any(path == _scratch_dir(case.config) for path, _ in disk.observed)
        else:
            rollback._ready(case)
            outcome = rollback._apply(case)
            assert (outcome.direction, outcome.phase) == ("target", "completed")
        assert min(free for _, free in disk.observed) < required


@pytest.mark.parametrize("variant", ["target", "live", "wal", "budget"])
def test_exact_db_volume_with_plenty_of_separate_scratch_should_complete_switch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variant: str
) -> None:
    with _sized_case(tmp_path, monkeypatch, variant) as case:
        disk = _ShrinkingDisk(tmp_path / "app", case, True, monkeypatch, tight_db=True)
        required = _admit_exactly(case, disk)
        assert disk.initial == {False: required, True: 1 << 40}
        case.writer.close()
        rollback._ready(case)
        outcome = rollback._apply(case)
        assert (outcome.direction, outcome.phase) == ("target", "completed")


def test_exact_separate_scratch_should_finish_rollback_after_large_revocation_journal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, record_testsuite_property: Any
) -> None:
    with _sized_case(tmp_path, monkeypatch, "credentials") as case:
        control = rollback.recovery_control_module
        monkeypatch.setattr(control, "current_process_instance_id", control.current_process_instance_id)
        # Dirty enough pages to exhaust even the unused manifest and plan allowances without a floor.
        with closing(sqlite3.connect(case.live)) as writer, writer:
            writer.executemany(
                "INSERT INTO agent_credential(project_id,owner_id,name,token_hash,permission,auth_version,"
                "expires_at,revoked,created_at) SELECT project_id,owner_id,?,?,permission,auth_version,"
                "expires_at,0,created_at FROM agent_credential WHERE id=1",
                ((f"synthetic-{i}", f"{i:064x}") for i in range(262144)),
            )
            assert writer.execute("SELECT count(*) FROM agent_credential WHERE revoked=0").fetchone()[0] >= 262144
        disk = _ShrinkingDisk(tmp_path / "app", case, True, monkeypatch)
        required = _admit_exactly(case, disk)
        rollback._interrupt(case, "switched", "in-transaction")
        logs = (Path(f"{case.live}{suffix}") for suffix in ("-journal", "-wal"))
        journal = max(path.stat().st_size for path in logs if path.exists())
        record_testsuite_property("interrupted_journal_bytes", journal)
        assert journal > 2 << 20
        disk.observed.clear()
        outcome = rollback._resume(case, "c")
        assert (outcome.direction, outcome.detail_code) == ("rollback", "rolled_back")
        assert any(path == _scratch_dir(case.config) and free < required for path, free in disk.observed)


def test_exact_history_and_scratch_volume_should_cover_the_large_target_verification_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _sized_case(tmp_path, monkeypatch, "large_target") as case:
        layout = build_layout(case.config)
        history = layout.spec("history_objects")
        disk = _ShrinkingDisk(tmp_path / "app", case, True, monkeypatch)
        disk.scratch_roots.append(history.parent)
        disk.reset(1 << 39)
        other = replace(history, device=layout.db.device + 1)
        namespaces = tuple(other if spec == history else spec for spec in layout.namespaces)
        monkeypatch.setattr(
            recovery_service_module, "build_layout", lambda _config: replace(layout, namespaces=namespaces)
        )
        target = (case.directory / "database" / "main.sqlite3").stat().st_size
        history_bytes = sum(p.stat().st_size for p in history.active.rglob("*") if p.is_file())
        assert target > history_bytes + case.live.stat().st_size + 2 * MAX_PLAN_BYTES + 2 * _CONTROL
        required = _admit_exactly(case, disk)
        rollback._ready(case)
        outcome = rollback._apply(case)
        assert (outcome.direction, outcome.phase) == ("target", "completed")
        protection = history_bytes + 65536
        assert (
            required == MIN_FREE_BYTES + 2 * _CONTROL + protection + MAX_MANIFEST_BYTES + target + SCRATCH_MARGIN_BYTES
        )


@pytest.mark.parametrize("point", ["protection", "stage", "fence"])
def test_each_later_check_should_refuse_without_rollback_room(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, point: str
) -> None:
    with _sized_case(tmp_path, monkeypatch, "target") as case:
        disk = _ShrinkingDisk(tmp_path / "app", case, False, monkeypatch)
        _admit_exactly(case, disk)
        if point != "protection":
            case.service.create_pre_protection(case.request_id)
        if point == "fence":
            case.service.stage_target(case.request_id)
            case.service.prepare_activation_plans(case.request_id)
        phase = case.control.get_request(case.request_id).phase
        disk.reset(MIN_FREE_BYTES + SCRATCH_MARGIN_BYTES)
        with pytest.raises(SystemRecoveryError) as refused:
            if point == "protection":
                case.service.create_pre_protection(case.request_id)
            elif point == "stage":
                case.service.stage_target(case.request_id)
            else:
                rollback._apply(case)
        assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        assert case.control.get_request(case.request_id).phase == phase


def test_preview_should_refuse_only_the_combined_protection_target_and_rollback_peak(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _sized_case(tmp_path, monkeypatch, "target") as case, reviews._binding(case):
        live, protection = _protection_bytes(case.config)
        target = (case.directory / "database" / "main.sqlite3").stat().st_size
        # Leave room for every pair, the entire overhead and the floor, but not all three.
        overhead = MAX_MANIFEST_BYTES + 2 * MAX_PLAN_BYTES + 4 * _CONTROL + 2 * 65536
        remaining = target + live + SCRATCH_MARGIN_BYTES + protection // 2
        assert remaining >= max(
            protection + live + SCRATCH_MARGIN_BYTES, protection + target, live + target + SCRATCH_MARGIN_BYTES
        )
        assert remaining < protection + target + live + SCRATCH_MARGIN_BYTES
        room = MIN_FREE_BYTES + overhead + remaining
        monkeypatch.setattr(shutil, "disk_usage", lambda _path: SimpleNamespace(free=room))
        with pytest.raises(SystemRecoveryError) as refused:
            case.service.create_review(case.actor, **reviews._selector(case))
        assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        assert reviews._review_rows(case.config) == []


def test_separate_scratch_should_include_twice_all_companions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _sized_case(tmp_path, monkeypatch, "wal") as case, reviews._binding(case):
        _ShrinkingDisk(tmp_path / "app", case, True, monkeypatch)
        companions = sum(Path(f"{case.live}{suffix}").stat().st_size for suffix in ("-wal", "-shm"))
        expected = MIN_FREE_BYTES + case.live.stat().st_size + 2 * companions + SCRATCH_MARGIN_BYTES
        expected += MAX_MANIFEST_BYTES + 2 * MAX_PLAN_BYTES + 4 * _CONTROL
        result = case.service.create_review(case.actor, **reviews._selector(case))
        assert result.space.required_bytes == expected


def test_many_small_files_and_directories_should_exceed_the_minimum_allocation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _prepared_case(tmp_path, monkeypatch) as case:
        layout = build_layout(case.config)
        files = [(f"history/objects/{index:032x}/ecrf.docx", 1) for index in range(32)]
        copy = recovery_service_module._copy_sizes(_BLOCK, files)
        # One DB, three namespace directories, 32 files and 32 distinct parents.
        assert copy.by_device(layout)[layout.db.device] == _BLOCK + 32 + (4 + 64) * _BLOCK


@pytest.mark.parametrize("namespace", ["logos", "organization-logos"])
def test_many_small_logos_should_budget_two_blocks_each(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, namespace: str
) -> None:
    with _prepared_case(tmp_path, monkeypatch) as case:
        layout = build_layout(case.config)
        files = [(f"{namespace}/{index:032x}.png", 1) for index in range(32)]
        copy = recovery_service_module._copy_sizes(_BLOCK, files)
        assert copy.by_device(layout)[layout.db.device] == _BLOCK + 32 + (4 + 2 * 32) * _BLOCK


def test_preview_should_read_control_before_every_free_space_query(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with reviews._full_set_case(tmp_path, monkeypatch) as case, reviews._binding(case):
        events = []
        count = case.control.count_retained_pairs
        usage = shutil.disk_usage

        def read_control() -> int:
            retained = count()
            events.append("control closed")
            return retained

        def free_space(path: Any) -> Any:
            events.append("free")
            return usage(path)

        monkeypatch.setattr(case.control, "count_retained_pairs", read_control)
        monkeypatch.setattr(shutil, "disk_usage", free_space)
        case.service.create_review(case.actor, **reviews._selector(case))
        assert events.count("free") >= 3  # live scratch, layout and candidate scratch
        assert events[0] == "control closed", events


_REFERENCE_FAILURE = "无法核对当前业务文件引用，请稍后重试；如果反复出现，请检查正式记录和 Logo 文件是否缺失或损坏"


def _assert_reference_refusal(case: SimpleNamespace) -> None:
    with pytest.raises(SystemRecoveryError) as refused:
        case.service.create_review(case.actor, **reviews._selector(case))
    assert (refused.value.code, refused.value.status) == (SYSTEM_RECOVERY_INTEGRITY_FAILED, 422)
    assert refused.value.detail == _REFERENCE_FAILURE
    assert reviews._review_rows(case.config) == []
    assert reviews._pin_rows(case.config) == []
    assert not _scratch_dir(case.config).exists()


@pytest.mark.parametrize(
    "error", [inventory_module._invalid(), FileNotFoundError("private-name")], ids=["domain", "io"]
)
def test_preview_should_retry_history_once_then_refuse_without_publishing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    with reviews._full_set_case(tmp_path, monkeypatch) as case, reviews._binding(case):
        original = inventory_module._history_entries
        attempts = []

        def unstable(db: sqlite3.Connection, history: Path) -> Any:
            attempts.append(history)
            if len(attempts) <= 3:
                raise error
            return original(db, history)

        monkeypatch.setattr(inventory_module, "_history_entries", unstable)
        _assert_reference_refusal(case)
        assert len(attempts) == 2
        reason = "history_io_error" if isinstance(error, OSError) else inventory_module.SYSTEM_BACKUP_INVALID_INPUT
        assert (recovery_service_module.logger.name, 30, f"recovery preview refused: {reason}") in caplog.record_tuples
        assert "private-name" not in caplog.text
        # On a new preview one more failure, then a successful re-read.
        created = case.service.create_review(case.actor, **reviews._selector(case))
        assert created.space.required_bytes > MIN_FREE_BYTES
        assert len(attempts) == 4


def test_unreadable_logo_should_refuse_preview_after_exactly_two_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with reviews._full_set_case(tmp_path, monkeypatch) as case, reviews._binding(case):
        logical = f"logos/{case.live.logo_name}"
        logo = Path(case.config.upload_path) / logical
        lstat = recovery_service_module.os.lstat
        attempts = []

        def unreadable(path: Any, *args: Any, **kwargs: Any) -> Any:
            if path == logo:
                attempts.append(path)
                raise PermissionError(path)
            return lstat(path, *args, **kwargs)

        monkeypatch.setattr(recovery_service_module.os, "lstat", unreadable)
        _assert_reference_refusal(case)
        assert attempts == [logo, logo]
        assert (
            recovery_service_module.logger.name,
            30,
            "recovery preview refused: logo_unreadable",
        ) in caplog.record_tuples
        assert case.live.logo_name not in caplog.text


@pytest.mark.parametrize("kind", ["project", "organization", "history"])
@pytest.mark.parametrize("fault", ["empty", "oversized", "symlink"])
def test_preview_should_refuse_persistently_invalid_referenced_logos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, fault: str
) -> None:
    with reviews._full_set_case(tmp_path, monkeypatch) as case, reviews._binding(case):
        upload = Path(case.config.upload_path)
        logo = {
            "project": upload / "logos" / case.live.logo_name,
            "organization": upload / "organization-logos" / case.live.org_logo_name,
            "history": Path(case.config.design_history_path) / "objects" / case.live.history_key / "logo.bitmap",
        }[kind]
        assert logo.is_file() and not logo.is_symlink() and logo.stat().st_nlink == 1
        original = logo.rename(tmp_path / "original.bitmap")
        if fault == "symlink":
            logo.symlink_to(original)
        else:
            with logo.open("xb") as stream:
                stream.truncate(0 if fault == "empty" else inventory_module.MAX_LOGO_BYTES + 1)
        _assert_reference_refusal(case)


def test_preview_should_keep_the_larger_h2_reserve_for_the_second_moment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _sized_case(tmp_path, monkeypatch, "budget") as case, reviews._binding(case):
        result = case.service.create_review(case.actor, **reviews._selector(case))
        live, protection = _protection_bytes(case.config)
        target = (case.directory / "database" / "main.sqlite3").stat().st_size
        target += sum(item.byte_count for item in capture_inventory(case.live, case.config).files)
        overhead = MAX_MANIFEST_BYTES + 2 * MAX_PLAN_BYTES + 4 * _CONTROL + 2 * 65536
        expected = MIN_FREE_BYTES + protection + target + live + SCRATCH_MARGIN_BYTES + overhead
        assert result.space.required_bytes == expected + (9 << 20)


def test_preview_should_use_the_larger_complete_moment_not_the_larger_reserve_for_both() -> None:
    # Device-local bytes and reserves can peak in different phases.
    assert recovery_service_module._peak_bytes(100, 30, 50, 70) == 130
    assert recovery_service_module._peak_bytes(100, 30, 80, 70) == 150


@pytest.mark.parametrize("change", ["replaced", "replaced_on_retry", "missing"])
def test_preview_should_tolerate_live_logo_changes_without_reading_contents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    with reviews._full_set_case(tmp_path, monkeypatch) as case, reviews._binding(case):
        logo = Path(case.config.upload_path) / "logos" / case.live.logo_name
        original = inventory_module._project_logos
        calls = []

        def names(connection: sqlite3.Connection) -> list[str]:
            result = original(connection)
            calls.append(1)
            if len(calls) == 1:
                logo.rename(logo.with_suffix(".previous"))
                if change == "replaced":
                    logo.write_bytes(b"being replaced")
            elif change == "replaced_on_retry":
                logo.write_bytes(b"now replaced")
            return result

        monkeypatch.setattr(inventory_module, "_project_logos", names)
        if change == "missing":
            _assert_reference_refusal(case)
            assert len(calls) == 2
            return
        created = case.service.create_review(case.actor, **reviews._selector(case))
        assert created.space.required_bytes > MIN_FREE_BYTES
        assert 1 <= len(calls) <= 2
        if change == "replaced_on_retry":
            assert len(calls) == 2


@pytest.mark.parametrize(
    ("volume", "role"),
    [("shared", "数据库所在磁盘"), ("backup", "备份目录所在磁盘"), ("files", "上传或历史文件所在磁盘")],
)
def test_one_byte_shortage_should_identify_volume_and_round_outward(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, volume: str, role: str
) -> None:
    with _prepared_case(tmp_path, monkeypatch) as case:
        layout = build_layout(case.config)
        db = layout.db.device
        other = db + 1
        scratch = other if volume == "backup" else db
        if volume != "shared":
            specs = tuple(replace(s, device=other) if s.name == "history_objects" else s for s in layout.namespaces)
            layout = replace(layout, namespaces=specs)
        monkeypatch.setattr(recovery_service_module, "scratch_device", lambda _config: scratch)
        free = {db: MIN_FREE_BYTES} if volume == "shared" else {db: 1 << 40, other: MIN_FREE_BYTES}
        monkeypatch.setattr(case.service, "_free_bytes_for_layout", lambda _layout: free)
        with pytest.raises(SystemRecoveryError) as refused:
            case.service._admit_devices(layout, dict.fromkeys(free, 1), 0)
        assert (refused.value.code, refused.value.status) == (SYSTEM_RECOVERY_STORAGE_INVALID, 500)
        assert refused.value.detail == f"{role}的可用空间不足，拒绝恢复：现在可用 1.00 GiB，需要至少有 1.01 GiB 可用"


def test_early_scratch_shortage_should_show_available_and_required_space(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _prepared_case(tmp_path, monkeypatch) as case:
        other = build_layout(case.config).db.device + 1
        monkeypatch.setattr(recovery_service_module, "scratch_device", lambda _config: other)
        monkeypatch.setattr(recovery_service_module, "scratch_free_bytes", lambda _config: (64 << 20) - 1)
        with pytest.raises(SystemRecoveryError) as refused:
            case.service._require_scratch_room()
        assert (refused.value.code, refused.value.status) == (SYSTEM_RECOVERY_STORAGE_INVALID, 500)
        required = case.live.stat().st_size + SCRATCH_MARGIN_BYTES
        hundredths = (required * 100 + (1 << 20) - 1) // (1 << 20)
        assert refused.value.detail == (
            f"备份目录所在磁盘的可用空间不足，拒绝恢复：现在可用 63.99 MiB，需要至少有 {hundredths / 100:.2f} MiB 可用"
        )


@pytest.mark.parametrize("current", [True, False], ids=["current", "candidate"])
def test_preview_should_identify_the_database_with_a_damaged_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, current: bool
) -> None:
    with reviews._full_set_case(tmp_path, monkeypatch) as case, reviews._binding(case):
        read = recovery_service_module.read_database_h2_state

        def damaged(path: Path, *, immutable: bool = False) -> Any:
            state = read(path, immutable=immutable)
            return replace(state, valid=False) if current == (path == Path(case.config.db_path)) else state

        monkeypatch.setattr(recovery_service_module, "read_database_h2_state", damaged)
        with pytest.raises(SystemRecoveryError) as refused:
            case.service.create_review(case.actor, **reviews._selector(case))
        assert refused.value.code == SYSTEM_RECOVERY_INTEGRITY_FAILED
        assert refused.value.detail == (
            "当前数据库的安全预算记录损坏，拒绝恢复" if current else "恢复候选 H2 安全预算损坏，拒绝恢复"
        )


def test_live_sizing_should_not_lose_wal_pages_during_a_checkpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _sized_case(tmp_path, monkeypatch, "wal") as case:
        wal = Path(f"{case.live}-wal")
        lstat = recovery_service_module.os.lstat
        observed = []
        before = case.live.stat().st_size
        wal_size = wal.stat().st_size

        def checkpoint(path: Any, *args: Any, **kwargs: Any) -> Any:
            info = lstat(path, *args, **kwargs)
            if path in (case.live, wal):
                observed.append(path)
                if len(observed) == 1:
                    assert case.writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
            return info

        with monkeypatch.context() as patch:
            patch.setattr(recovery_service_module.os, "lstat", checkpoint)
            sizes = recovery_service_module._live_database_sizes(case.live)
        after = case.live.stat().st_size
        assert after > before and wal.stat().st_size == 0
        assert sizes.scratch == after + wal_size
        assert observed == [wal, case.live]


def test_preview_should_translate_inventory_sqlite_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_connection: sqlite3.Connection) -> list[str]:
        raise sqlite3.OperationalError("synthetic unavailable inventory")

    with reviews._full_set_case(tmp_path, monkeypatch) as case, reviews._binding(case):
        monkeypatch.setattr(inventory_module, "_project_logos", broken)
        with pytest.raises(SystemRecoveryError) as refused:
            case.service.create_review(case.actor, **reviews._selector(case))
        assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID


def test_incompatible_source_should_win_even_on_a_full_disk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with reviews._full_set_case(tmp_path, monkeypatch) as case, reviews._binding(case):
        monkeypatch.setattr(verify_module, "current_app_version", lambda: "different")
        monkeypatch.setattr(shutil, "disk_usage", lambda _path: SimpleNamespace(free=0))
        with pytest.raises(SystemRecoveryError) as refused:
            case.service.create_review(case.actor, **reviews._selector(case))
        assert refused.value.code == verify_module.SYSTEM_RECOVERY_UNSUPPORTED
        assert reviews._review_rows(case.config) == []


# --- B2: preview refusal before creating the scratch directory --------------


def test_preview_refusal_should_not_create_the_scratch_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_config(tmp_path / "app")
    seed_business_database(config, project_revisions={1: 5})
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    source = seed_business_database(make_config(tmp_path / "source"), project_revisions={1: 9})
    directory = write_sealed_full_set(
        config,
        source,
        set_id="a" * 32,
        installation_id_override=configured_installation_id(config),
    )
    scratch = _scratch_dir(config)
    assert not scratch.exists()
    monkeypatch.setattr(verify_module, "scratch_free_bytes", lambda _config: 0)

    with pytest.raises(SystemRecoveryError) as refused:
        verify_module.preview_recovery_source(
            config,
            target_kind="full_set",
            target_id="a" * 32,
            expected_manifest_sha256=manifest_sha256(directory),
            snapshot=snapshot,
        )

    assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
    assert not scratch.exists()


# --- B3: robust sizing of the live database and its log ---------------------


def test_scratch_room_should_ignore_a_wal_that_vanishes_before_stat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _prepared_case(tmp_path, monkeypatch) as case:
        real_exists = Path.exists
        real_stat = Path.stat

        def racing_exists(self: Path) -> bool:
            if self.name.endswith("-wal"):
                return True
            return real_exists(self)

        def racing_stat(self: Path, *args: Any, **kwargs: Any) -> Any:
            if self.name.endswith("-wal"):
                raise FileNotFoundError(self)
            return real_stat(self, *args, **kwargs)

        real_lstat = recovery_service_module.os.lstat

        def racing_lstat(path: Any, *args: Any, **kwargs: Any) -> Any:
            if str(path).endswith("-wal"):
                raise FileNotFoundError(path)
            return real_lstat(path, *args, **kwargs)

        monkeypatch.setattr(recovery_service_module, "scratch_free_bytes", lambda _config: 1 << 40)
        with monkeypatch.context() as patch:
            patch.setattr(Path, "exists", racing_exists)
            patch.setattr(Path, "stat", racing_stat)
            patch.setattr(recovery_service_module.os, "lstat", racing_lstat)
            case.service._require_scratch_room()


def test_scratch_room_should_report_storage_error_for_a_missing_main_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _prepared_case(tmp_path, monkeypatch) as case:
        missing = tmp_path / "missing.db"
        monkeypatch.setattr(case.service, "_config", SimpleNamespace(db_path=str(missing)))
        monkeypatch.setattr(recovery_service_module, "scratch_free_bytes", lambda _config: 1 << 40)
        with pytest.raises(SystemRecoveryError) as refused:
            case.service._require_scratch_room()
        assert (refused.value.code, refused.value.status) == (SYSTEM_RECOVERY_STORAGE_INVALID, 500)
        assert not missing.exists()


def test_pre_protection_should_refuse_when_scratch_room_is_insufficient(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _prepared_case(tmp_path, monkeypatch) as case:
        live_bytes = case.live.stat().st_size
        before = case.live.read_bytes()
        initial_events = _journal_codes(case.control, case.request_id)
        room = live_bytes + SCRATCH_MARGIN_BYTES - 1
        monkeypatch.setattr(recovery_service_module, "scratch_free_bytes", lambda _config: room)
        monkeypatch.setattr(recovery_service_module, "directory_free_bytes", lambda _path: 1 << 40)

        with pytest.raises(SystemRecoveryError) as refused:
            case.service.create_pre_protection(case.request_id)

        assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        assert case.control.get_protection_artifact(case.request_id) is None
        assert case.control.count_retained_pairs() == 0
        assert _journal_codes(case.control, case.request_id) == initial_events
        assert case.live.read_bytes() == before
        assert not _scratch_dir(case.config).exists()


@pytest.mark.parametrize("immutable", [False, True], ids=["live", "sealed"])
def test_read_database_h2_state_should_refuse_missing_database_without_creating_it(
    tmp_path: Path, immutable: bool
) -> None:
    path = tmp_path / "missing.db"

    with pytest.raises(SystemRecoveryError) as refused:
        verify_module.read_database_h2_state(path, immutable=immutable)

    assert (refused.value.code, refused.value.status) == (SYSTEM_RECOVERY_INTEGRITY_FAILED, 422)
    assert refused.value.detail == "恢复候选数据库不可读取"
    assert str(path) not in refused.value.detail
    assert not path.exists()


@pytest.mark.parametrize("immutable", [False, True], ids=["live", "sealed"])
def test_read_database_h2_state_should_refuse_invalid_database_without_changing_bytes(
    tmp_path: Path, immutable: bool
) -> None:
    path = tmp_path / "invalid.db"
    original = b"not a SQLite database"
    path.write_bytes(original)

    with pytest.raises(SystemRecoveryError) as refused:
        verify_module.read_database_h2_state(path, immutable=immutable)

    assert (refused.value.code, refused.value.status) == (SYSTEM_RECOVERY_INTEGRITY_FAILED, 422)
    assert refused.value.detail == "恢复候选数据库校验失败"
    assert str(path) not in refused.value.detail
    assert path.read_bytes() == original
