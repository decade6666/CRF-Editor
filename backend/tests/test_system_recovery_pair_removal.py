"""C8 step 1: automatic replacement of the oldest protection pair (control and recognition)."""

from __future__ import annotations

import importlib
import logging
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.config import AppConfig
from src.services import system_recovery_control as recovery_control
from src.services import system_recovery_generation as generation
from src.services import system_recovery_types as recovery_types
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_errors import SystemRecoveryError
from src.services.system_recovery_protection import protection_artifact_paths
from src.services.system_recovery_service import SystemRecoveryService, _step_id
from src.services.system_recovery_storage import build_layout
from src.services.system_recovery_types import (
    CONTRACT_VERSION,
    MAX_RETENTION_PAIRS,
    MAX_STORED_PAIRS,
    PairRemoval,
    RecoveryActor,
    TargetAdminProof,
    recovery_contract_digest,
)
from tests.recovery_control_helpers import (
    FakeClock,
    direct_control_connect,
    make_config,
    write_sentinel_db,
)
from tests.recovery_lifecycle_helpers import (
    enable_synthetic_production,
    initialize_installation,
    make_lifecycle_config,
    run_application,
    seed_full_set_review_metadata,
    write_business_db_placeholder,
)
from tests.test_system_recovery_switch import _close_case, _prepare_service_case

RETAINED_LIMIT = "SYSTEM_RECOVERY_RETAINED_LIMIT"
REVIEW_MISMATCH = "SYSTEM_RECOVERY_REVIEW_MISMATCH"
STORAGE_INVALID = "SYSTEM_RECOVERY_STORAGE_INVALID"
NOT_FOUND = "SYSTEM_RECOVERY_NOT_FOUND"
NOW = "2026-12-17T12:00:00Z"


def _actor(generation_id: str, *, auth_version: int = 3) -> RecoveryActor:
    return RecoveryActor(user_id=1, username="admin", auth_version=auth_version, generation=generation_id)


def _proof() -> TargetAdminProof:
    return TargetAdminProof(target_user_id=7, target_username="backup-admin", verified_at=NOW)


def _plan(kind: str, plan_id: str) -> recovery_types.ActivationPlanDescriptor:
    return recovery_types.ActivationPlanDescriptor(
        plan_kind=kind,
        plan_id=plan_id,
        plan_sha256="a" * 64,
        byte_length=1024,
        binding_digest="b" * 64,
    )


def _initialized(tmp_path: Path):
    clock = FakeClock()
    config = make_config(tmp_path)
    write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    snapshot = provider.initialize()
    provider.close()
    control = SystemRecoveryControl(config, clock=clock)
    return config, clock, snapshot, control


def _publish(
    control: SystemRecoveryControl,
    actor: RecoveryActor,
    *,
    request_id: str,
    target_kind: str = "full_set",
    target_id: str | None = None,
    manifest: str = "d" * 64,
    contract: str = "f" * 64,
    seed: bool = True,
    proof: TargetAdminProof | None = None,
):
    target_id = target_id or request_id
    if target_kind == "full_set" and seed:
        seed_full_set_review_metadata(control._config, target_id, manifest_sha256=manifest)
    return control.publish_review(
        actor,
        target_kind=target_kind,
        target_id=target_id,
        expected_manifest_sha256=manifest,
        compatibility_digest="e" * 64,
        contract_digest=contract,
        proof=proof if proof is not None else _proof(),
    )


def _accept(
    control: SystemRecoveryControl,
    actor: RecoveryActor,
    *,
    request_id: str,
    target_kind: str = "full_set",
    target_id: str | None = None,
    manifest: str = "d" * 64,
    contract: str = "f" * 64,
    seed: bool = True,
    proof: TargetAdminProof | None = None,
):
    target_id = target_id or request_id
    publication = _publish(
        control,
        actor,
        request_id=request_id,
        target_kind=target_kind,
        target_id=target_id,
        manifest=manifest,
        contract=contract,
        seed=seed,
        proof=proof,
    )
    return control.accept_request(
        actor,
        request_id=request_id,
        review_id=publication.review.review_id,
        token=publication.token,
        target_kind=target_kind,
        target_id=target_id,
        expected_manifest_sha256=manifest,
        compatibility_digest="e" * 64,
        contract_digest=contract,
    )


def _quiescent(
    control: SystemRecoveryControl,
    actor: RecoveryActor,
    request_id: str,
    *,
    target_kind: str = "full_set",
    target_id: str | None = None,
    manifest: str = "d" * 64,
    contract: str = "f" * 64,
    seed: bool = True,
):
    accepted = _accept(
        control,
        actor,
        request_id=request_id,
        target_kind=target_kind,
        target_id=target_id,
        manifest=manifest,
        contract=contract,
        seed=seed,
    )
    for phase in ("admission_closed", "quiescent"):
        control.transition_request(request_id, to_phase=phase)
    return accepted


def _abort_pair(control: SystemRecoveryControl, actor: RecoveryActor, request_id: str, *, contract: str = "f" * 64):
    _accept(control, actor, request_id=request_id, contract=contract)
    pair = control.record_retained_pair(request_id)
    control.transition_request(request_id, to_phase="aborted_before_switch")
    return pair


def _mark_completed(config: AppConfig, request_ids: list[str]) -> None:
    connection = direct_control_connect(config)
    try:
        for request_id in request_ids:
            connection.execute(
                "UPDATE recovery_request SET phase = 'completed', outcome = 'completed' WHERE request_id = ?",
                (request_id,),
            )
    finally:
        connection.close()


def _fence(config: AppConfig, clock: FakeClock, request_id: str):
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    try:
        provider.load()
        return provider.fence(request_id=request_id)
    finally:
        provider.close()


def _prepare_activated(
    config: AppConfig,
    clock: FakeClock,
    control: SystemRecoveryControl,
    request_id: str,
):
    intent = control.register_protection_intent(request_id)
    control.complete_protection(
        request_id,
        protection_id=intent.protection_id,
        manifest_sha256="9" * 64,
        database_bytes=1024,
        file_count=2,
        total_bytes=4096,
        stored_bytes=4608,
    )
    control.transition_request(request_id, to_phase="staged_verified")
    control.record_activation_plan(request_id, _plan("target", "c" * 24 + request_id[:8]))
    control.record_activation_plan(request_id, _plan("rollback", "d" * 24 + request_id[:8]))
    before = control.read_artifact_metadata().snapshot
    fenced = _fence(config, clock, request_id)
    pair = next(item for item in control.list_retained_pairs(limit=10).items if item.request_id == request_id)
    control.activate_retained_pair(
        pair.pair_id,
        protection_id=intent.protection_id,
        old_generation_id=before.generation[:32],
    )
    return intent, fenced


def _drive_quiescent_to_terminal(
    config: AppConfig,
    clock: FakeClock,
    control: SystemRecoveryControl,
    request_id: str,
    *,
    outcome: str,
):
    intent, fenced = _prepare_activated(config, clock, control, request_id)
    if outcome == "completed":
        for phase in ("switching", "verifying", "completed"):
            control.transition_request(request_id, to_phase=phase)
    else:
        control.begin_rollback_attempt(request_id)
        control.complete_rollback_attempt(request_id, 1)
    return intent, fenced


def _table_present(config: AppConfig, table: str = "recovery_pair_removal") -> bool:
    connection = direct_control_connect(config)
    try:
        return (
            connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type IN ('table','index','view')"
                " AND (name COLLATE NOCASE = ? OR tbl_name COLLATE NOCASE = ?)",
                (table, table),
            ).fetchone()
            is not None
        )
    finally:
        connection.close()


def _schema_rows(config: AppConfig) -> list[tuple]:
    connection = direct_control_connect(config)
    try:
        rows = connection.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name").fetchall()
        return [tuple(row) for row in rows]
    finally:
        connection.close()


def _retention_module() -> Any:
    return importlib.import_module("src.services.system_recovery_retention")


def _artifact_path(config: AppConfig, role: str, kind: str, token: str, companion: str | None = None) -> Path:
    layout = build_layout(config)
    if role == "database":
        return layout.db.artifact_path(kind, token, companion=companion)
    return layout.spec(role).artifact_path(kind, token)


def _sqlite_wal(config: AppConfig) -> None:
    connection = sqlite3.connect(config.db_path)
    try:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        connection.execute("UPDATE project SET version = '1.0' WHERE id = 1")
        connection.commit()
    finally:
        connection.close()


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


# --- types / digest ---------------------------------------------------------


def test_should_raise_contract_version_and_bind_digest_to_replaced_pair() -> None:
    assert MAX_RETENTION_PAIRS == 4
    assert MAX_STORED_PAIRS == MAX_RETENTION_PAIRS + 1 == 5
    assert CONTRACT_VERSION != "c8-recovery-contract-v1"
    assert recovery_contract_digest(None) != recovery_contract_digest("a" * 32)
    assert recovery_contract_digest("a" * 32) == recovery_contract_digest("a" * 32)
    assert recovery_contract_digest("a" * 32) != recovery_contract_digest("b" * 32)
    with pytest.raises(ValueError):
        recovery_contract_digest("not-hex")
    removal = PairRemoval(
        pair_id="1" * 32,
        request_id="2" * 32,
        protection_id=None,
        created_at=NOW,
        requested_at=NOW,
        removed_at=None,
    )
    assert removal.removed_at is None


# --- victim rule ------------------------------------------------------------


def test_should_choose_oldest_pair_by_created_at_then_rowid(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    pairs = []
    for request_id in ("4" * 32, "3" * 32, "1" * 32, "2" * 32):
        pairs.append(_abort_pair(control, actor, request_id))
    assert control.replaced_pair("full_set", "f" * 32) == pairs[0].pair_id
    connection = direct_control_connect(config)
    try:
        connection.execute(
            "UPDATE recovery_retained_pair SET created_at = ? WHERE pair_id = ?",
            ("2026-12-17T11:00:00Z", pairs[2].pair_id),
        )
    finally:
        connection.close()
    assert control.replaced_pair("full_set", "f" * 32) == pairs[2].pair_id
    control.close()


@pytest.mark.parametrize("outcome", ["completed", "rolled_back"])
def test_should_exclude_oldest_protection_target_and_keep_it(tmp_path: Path, outcome: str) -> None:
    config, clock, snapshot, control = _initialized(tmp_path / "oldest")
    actor = _actor(snapshot.generation)
    target_id = "1" * 32
    _quiescent(control, actor, target_id)
    intent, fenced = _drive_quiescent_to_terminal(config, clock, control, target_id, outcome="completed")
    actor = _actor(fenced.generation)
    aborted = [_abort_pair(control, actor, rid) for rid in ("3" * 32, "4" * 32, "5" * 32)]
    assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
    victim = control.replaced_pair("protection", intent.protection_id)
    assert victim == aborted[0].pair_id
    digest = recovery_contract_digest(victim)
    request_id = "2" * 32
    _quiescent(
        control,
        actor,
        request_id,
        target_kind="protection",
        target_id=intent.protection_id,
        manifest="9" * 64,
        contract=digest,
        seed=False,
    )
    own, _fenced2 = _drive_quiescent_to_terminal(config, clock, control, request_id, outcome=outcome)
    assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
    pairs = {item.pair_id: item for item in control.list_retained_pairs(limit=10).items}
    assert intent.pair_id in pairs and own.pair_id in pairs
    assert aborted[0].pair_id not in pairs
    assert control.get_protection_artifact(target_id) is not None
    sources = {item.protection_id for item in control.list_protection_sources()}
    assert intent.protection_id in sources and own.protection_id in sources
    assert [row.pair_id for row in control.list_pair_removals()] == [aborted[0].pair_id]
    control.close()


def test_should_exclude_protection_target_when_it_is_not_oldest(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    first = _abort_pair(control, actor, "3" * 32)
    second = _abort_pair(control, actor, "4" * 32)
    target_id = "1" * 32
    _quiescent(control, actor, target_id)
    intent, fenced = _drive_quiescent_to_terminal(config, clock, control, target_id, outcome="completed")
    actor = _actor(fenced.generation)
    later = _abort_pair(control, actor, "5" * 32)
    assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
    assert control.replaced_pair("protection", intent.protection_id) == first.pair_id
    assert {first.pair_id, second.pair_id, later.pair_id, intent.pair_id} == {
        item.pair_id for item in control.list_retained_pairs(limit=10).items
    }
    control.close()


def test_should_never_choose_own_pair_even_when_it_has_the_oldest_timestamp(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    pairs = [_abort_pair(control, actor, rid) for rid in ("3" * 32, "4" * 32, "5" * 32, "6" * 32)]
    digest = recovery_contract_digest(pairs[0].pair_id)
    request_id = "2" * 32
    _quiescent(control, actor, request_id, contract=digest)
    intent = control.register_protection_intent(request_id)
    connection = direct_control_connect(config)
    try:
        connection.execute(
            "UPDATE recovery_retained_pair SET created_at = ? WHERE pair_id = ?",
            ("2020-01-01T00:00:00Z", intent.pair_id),
        )
    finally:
        connection.close()
    control.complete_protection(
        request_id,
        protection_id=intent.protection_id,
        manifest_sha256="9" * 64,
        database_bytes=1024,
        file_count=2,
        total_bytes=4096,
        stored_bytes=4608,
    )
    control.transition_request(request_id, to_phase="staged_verified")
    control.record_activation_plan(request_id, _plan("target", "c" * 24 + request_id[:8]))
    control.record_activation_plan(request_id, _plan("rollback", "d" * 24 + request_id[:8]))
    before = control.read_artifact_metadata().snapshot
    _fence(config, clock, request_id)
    control.activate_retained_pair(
        intent.pair_id, protection_id=intent.protection_id, old_generation_id=before.generation[:32]
    )
    for phase in ("switching", "verifying", "completed"):
        control.transition_request(request_id, to_phase=phase)
    removals = control.list_pair_removals()
    assert [row.pair_id for row in removals] == [pairs[0].pair_id]
    remaining = {item.pair_id for item in control.list_retained_pairs(limit=10).items}
    assert intent.pair_id in remaining and pairs[0].pair_id not in remaining
    control.close()


# --- limits / old stores ----------------------------------------------------


def test_should_allow_fifth_pair_temporarily_and_refuse_sixth(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    pairs = [_abort_pair(control, actor, rid) for rid in ("3" * 32, "4" * 32, "5" * 32, "6" * 32)]
    digest = recovery_contract_digest(pairs[0].pair_id)
    request_id = "2" * 32
    accepted = _quiescent(control, actor, request_id, contract=digest)
    assert accepted.request.phase == "accepted"
    assert control.get_request(request_id).phase == "quiescent"
    control.register_protection_intent(request_id)
    assert control.count_retained_pairs() == MAX_STORED_PAIRS
    assert control.list_retained_pairs(limit=10).total == MAX_STORED_PAIRS
    metadata = control.read_artifact_metadata()
    assert metadata.pairs.total == MAX_STORED_PAIRS
    assert metadata.protections.total == 1
    assert control.count_retained_pairs_for_admission(request_id) == MAX_RETENTION_PAIRS
    with pytest.raises(SystemRecoveryError) as over:
        control.replaced_pair("full_set", "a" * 32)
    assert over.value.code == RETAINED_LIMIT and over.value.status_code == 507
    publication = _publish(control, actor, request_id="a" * 32)
    with pytest.raises(SystemRecoveryError) as refused:
        control.accept_request(
            actor,
            request_id="a" * 32,
            review_id=publication.review.review_id,
            token=publication.token,
            target_kind="full_set",
            target_id="a" * 32,
            expected_manifest_sha256="d" * 64,
            compatibility_digest="e" * 64,
            contract_digest="f" * 64,
        )
    assert refused.value.code == RETAINED_LIMIT and refused.value.status_code == 507
    connection = direct_control_connect(config)
    try:
        assert (
            connection.execute("SELECT COUNT(*) FROM recovery_request WHERE request_id = ?", ("a" * 32,)).fetchone()[0]
            == 0
        )
    finally:
        connection.close()
    control.close()


def test_should_read_old_store_without_removal_table_as_empty_and_not_create_it(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    before = _schema_rows(config)
    assert not _table_present(config)
    assert control.list_pair_removals() == ()
    assert control.removed_request_ids() == frozenset()
    assert control.replaced_pair("full_set", "a" * 32) is None
    assert control.begin_pair_removals() == ()
    assert _schema_rows(config) == before
    pairs = [_abort_pair(control, actor, rid) for rid in ("3" * 32, "4" * 32, "5" * 32, "6" * 32)]
    assert control.list_retained_pairs(limit=10).total == MAX_RETENTION_PAIRS
    assert control.replaced_pair("full_set", "a" * 32) == pairs[0].pair_id
    assert control.read_artifact_metadata().pairs.total == MAX_RETENTION_PAIRS
    assert not _table_present(config)
    assert _schema_rows(config) == before
    provider = generation.SystemRecoveryGenerationProvider(config)
    try:
        assert provider.load() == snapshot
    finally:
        provider.close()
    assert not _table_present(config)
    control.close()


# --- abort / blocked / final transaction moves -----------------------------


def test_should_move_only_aborted_own_pair_at_begin_pair_removals(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    pairs = [_abort_pair(control, actor, rid) for rid in ("3" * 32, "4" * 32, "5" * 32, "6" * 32)]
    _mark_completed(config, ["3" * 32, "4" * 32, "5" * 32, "6" * 32])
    digest = recovery_contract_digest(pairs[0].pair_id)
    request_id = "2" * 32
    _quiescent(control, actor, request_id, contract=digest)
    intent = control.register_protection_intent(request_id)
    assert control.count_retained_pairs() == MAX_STORED_PAIRS
    control.transition_request(request_id, to_phase="aborted_before_switch")
    assert control.count_retained_pairs() == MAX_STORED_PAIRS
    assert not _table_present(config)
    assert control.list_pair_removals() == ()
    unfinished = control.begin_pair_removals()
    assert len(unfinished) == 1
    removal = unfinished[0]
    assert (removal.pair_id, removal.request_id, removal.protection_id) == (
        intent.pair_id,
        request_id,
        intent.protection_id,
    )
    assert removal.removed_at is None
    assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
    assert {item.pair_id for item in control.list_retained_pairs(limit=10).items} == {pair.pair_id for pair in pairs}
    assert control.get_protection_artifact(request_id) is None
    assert control.begin_pair_removals() == unfinished
    assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
    control.close()


def test_should_move_aborted_pair_without_artifact_with_null_protection_id(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    pairs = [_abort_pair(control, actor, rid) for rid in ("3" * 32, "4" * 32, "5" * 32, "6" * 32)]
    _mark_completed(config, ["3" * 32, "4" * 32, "5" * 32, "6" * 32])
    request_id = "2" * 32
    _quiescent(control, actor, request_id, contract=recovery_contract_digest(pairs[0].pair_id))
    pair = control.record_retained_pair(request_id)
    control.transition_request(request_id, to_phase="aborted_before_switch")
    unfinished = control.begin_pair_removals()
    assert [(row.pair_id, row.request_id, row.protection_id) for row in unfinished] == [
        (pair.pair_id, request_id, None)
    ]
    assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
    control.close()


def test_should_keep_oldest_when_aborted_before_protection(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    pairs = [_abort_pair(control, actor, rid) for rid in ("3" * 32, "4" * 32, "5" * 32, "6" * 32)]
    _mark_completed(config, ["3" * 32, "4" * 32, "5" * 32, "6" * 32])
    request_id = "2" * 32
    _quiescent(control, actor, request_id, contract=recovery_contract_digest(pairs[0].pair_id))
    control.transition_request(request_id, to_phase="aborted_before_switch")
    assert control.get_request(request_id).phase == "aborted_before_switch"
    assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
    assert {item.pair_id for item in control.list_retained_pairs(limit=10).items} == {pair.pair_id for pair in pairs}
    assert control.list_pair_removals() == ()
    assert not _table_present(config)
    assert control.begin_pair_removals() == ()
    assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
    control.close()


def test_should_move_nothing_when_request_is_blocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    pairs = [_abort_pair(control, actor, rid) for rid in ("3" * 32, "4" * 32, "5" * 32, "6" * 32)]
    _mark_completed(config, ["3" * 32, "4" * 32, "5" * 32, "6" * 32])
    request_id = "2" * 32
    _quiescent(control, actor, request_id, contract=recovery_contract_digest(pairs[0].pair_id))
    intent = control.register_protection_intent(request_id)
    control.complete_protection(
        request_id,
        protection_id=intent.protection_id,
        manifest_sha256="9" * 64,
        database_bytes=1024,
        file_count=2,
        total_bytes=4096,
        stored_bytes=4608,
    )
    control.transition_request(request_id, to_phase="staged_verified")
    control.record_activation_plan(request_id, _plan("target", "c" * 24 + request_id[:8]))
    control.record_activation_plan(request_id, _plan("rollback", "d" * 24 + request_id[:8]))
    _fence(config, clock, request_id)
    control.begin_rollback_attempt(request_id)
    control.fail_rollback_attempt(request_id, 1, detail_code="rollback_failed")
    monkeypatch.setattr(recovery_control, "current_process_instance_id", lambda: "b" * 32)
    control.begin_rollback_attempt(request_id)
    control.fail_rollback_attempt(request_id, 2, detail_code="rollback_failed")
    assert control.get_request(request_id).phase == "blocked"
    assert control.count_retained_pairs() == MAX_STORED_PAIRS
    assert control.list_pair_removals() == ()
    assert not _table_present(config)
    control.close()


@pytest.mark.parametrize("outcome", ["completed", "rolled_back"])
def test_should_move_victim_in_completed_and_rolled_back_final_transactions(tmp_path: Path, outcome: str) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    victim_id = "1" * 32
    _quiescent(control, actor, victim_id)
    victim_artifact = control.register_protection_intent(victim_id)
    control.transition_request(victim_id, to_phase="aborted_before_switch")
    others = []
    for rid in ("3" * 32, "4" * 32, "5" * 32):
        _accept(control, actor, request_id=rid)
        others.append(control.record_retained_pair(rid))
        control.transition_request(rid, to_phase="aborted_before_switch")
    assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
    assert control.replaced_pair("full_set", "a" * 32) == victim_artifact.pair_id
    request_id = "2" * 32
    _quiescent(control, actor, request_id, contract=recovery_contract_digest(victim_artifact.pair_id))
    own, _fenced = _drive_quiescent_to_terminal(config, clock, control, request_id, outcome=outcome)
    removals = control.list_pair_removals()
    assert len(removals) == 1
    removal = removals[0]
    assert (removal.pair_id, removal.request_id, removal.protection_id) == (
        victim_artifact.pair_id,
        victim_id,
        victim_artifact.protection_id,
    )
    assert removal.created_at == victim_artifact.created_at
    assert removal.removed_at is None
    assert control.get_protection_artifact(victim_id) is None
    assert control.removed_request_ids() == frozenset()
    assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
    assert {item.pair_id for item in control.list_retained_pairs(limit=10).items} == {
        own.pair_id,
        *(pair.pair_id for pair in others),
    }
    assert control.get_request(request_id).phase == outcome
    control.close()


def test_should_complete_without_removal_when_store_is_not_full(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    for rid in ("3" * 32, "4" * 32, "5" * 32):
        _abort_pair(control, actor, rid)
    request_id = "2" * 32
    _quiescent(control, actor, request_id)
    _drive_quiescent_to_terminal(config, clock, control, request_id, outcome="completed")
    assert control.get_request(request_id).phase == "completed"
    assert control.list_pair_removals() == ()
    assert not _table_present(config)
    assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
    control.close()


def test_should_refuse_accept_while_pair_removal_is_unfinished_without_request_row(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    for rid in ("3" * 32, "4" * 32, "5" * 32, "6" * 32):
        _abort_pair(control, actor, rid)
    assert len(control.begin_pair_removals()) == MAX_RETENTION_PAIRS
    request_id = "2" * 32
    publication = _publish(control, actor, request_id=request_id)
    with pytest.raises(SystemRecoveryError) as pending:
        control.accept_request(
            actor,
            request_id=request_id,
            review_id=publication.review.review_id,
            token=publication.token,
            target_kind="full_set",
            target_id=request_id,
            expected_manifest_sha256="d" * 64,
            compatibility_digest="e" * 64,
            contract_digest="f" * 64,
        )
    assert pending.value.code == RETAINED_LIMIT and pending.value.status_code == 507
    connection = direct_control_connect(config)
    try:
        assert (
            connection.execute("SELECT COUNT(*) FROM recovery_request WHERE request_id = ?", (request_id,)).fetchone()[
                0
            ]
            == 0
        )
        assert connection.execute("SELECT COUNT(*) FROM owner WHERE kind = 'restore'").fetchone()[0] == 0
    finally:
        connection.close()
    control.close()


def test_should_complete_without_removal_when_removal_selection_sees_corrupt_artifact_schema(
    tmp_path: Path,
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    victim = _abort_pair(control, actor, "3" * 32)
    for rid in ("4" * 32, "5" * 32, "6" * 32):
        _abort_pair(control, actor, rid)
    request_id = "2" * 32
    _quiescent(control, actor, request_id, contract=recovery_contract_digest(victim.pair_id))
    _prepare_activated(config, clock, control, request_id)
    for phase in ("switching", "verifying"):
        control.transition_request(request_id, to_phase=phase)
    connection = direct_control_connect(config)
    try:
        connection.execute("DROP TABLE recovery_protection_artifact")
        connection.execute("CREATE VIEW recovery_protection_artifact AS SELECT 1 AS pair_id")
    finally:
        connection.close()
    control.transition_request(request_id, to_phase="completed")
    assert control.get_request(request_id).phase == "completed"
    assert control.list_pair_removals() == ()
    assert not _table_present(config)
    assert control.count_retained_pairs() == MAX_STORED_PAIRS
    control.close()


def test_should_finish_pair_removal_idempotently_and_reject_corrupt_schema_or_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    pairs = [_abort_pair(control, actor, rid) for rid in ("3" * 32, "4" * 32, "5" * 32, "6" * 32)]
    request_id = "2" * 32
    _quiescent(control, actor, request_id, contract=recovery_contract_digest(pairs[0].pair_id))
    _drive_quiescent_to_terminal(config, clock, control, request_id, outcome="completed")
    removal = control.list_pair_removals()[0]
    finished = control.finish_pair_removal(removal.pair_id)
    assert finished.removed_at is not None
    repeated = control.finish_pair_removal(removal.pair_id, removed_at="2030-01-01T00:00:00Z")
    assert repeated == finished
    with pytest.raises(SystemRecoveryError) as missing:
        control.finish_pair_removal("f" * 32)
    assert missing.value.code == NOT_FOUND
    with pytest.raises(SystemRecoveryError):
        control.finish_pair_removal(removal.pair_id, removed_at="bad-time")
    assert control.removed_request_ids() == frozenset({"3" * 32})
    assert control.replaced_pair("full_set", "a" * 32) == pairs[1].pair_id
    connection = direct_control_connect(config)
    try:
        connection.execute("PRAGMA ignore_check_constraints = ON")
        connection.execute(
            "UPDATE recovery_pair_removal SET requested_at = 'bad' WHERE pair_id = ?", (removal.pair_id,)
        )
        connection.execute("PRAGMA ignore_check_constraints = OFF")
    finally:
        connection.close()
    with pytest.raises(SystemRecoveryError) as malformed:
        control.list_pair_removals()
    assert malformed.value.code == STORAGE_INVALID
    control.close()

    config2, _clock2, snapshot2, control2 = _initialized(tmp_path / "view")
    connection = direct_control_connect(config2)
    try:
        connection.execute("CREATE VIEW recovery_pair_removal AS SELECT 1 AS pair_id")
    finally:
        connection.close()
    before = _schema_rows(config2)
    with pytest.raises(SystemRecoveryError) as corrupt:
        control2.list_pair_removals()
    assert corrupt.value.code == STORAGE_INVALID
    assert _schema_rows(config2) == before
    control2.close()


# --- digest binding and replay ----------------------------------------------


def test_should_refuse_changed_victim_digest_without_request_row_and_replay_confirmation(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    pairs = [_abort_pair(control, actor, rid) for rid in ("3" * 32, "4" * 32, "5" * 32, "6" * 32)]
    victim = pairs[0].pair_id
    request_id = "2" * 32
    connection = direct_control_connect(config)
    try:
        connection.execute(
            "UPDATE recovery_retained_pair SET created_at = ? WHERE pair_id = ?",
            ("2026-12-17T11:00:00Z", pairs[1].pair_id),
        )
    finally:
        connection.close()
    changed_victim = pairs[1].pair_id
    wrong = _publish(control, actor, request_id=request_id, contract=recovery_contract_digest(victim))
    with pytest.raises(SystemRecoveryError) as mismatch:
        control.accept_request(
            actor,
            request_id=request_id,
            review_id=wrong.review.review_id,
            token=wrong.token,
            target_kind="full_set",
            target_id=request_id,
            expected_manifest_sha256="d" * 64,
            compatibility_digest="e" * 64,
            contract_digest=recovery_contract_digest(victim),
        )
    assert mismatch.value.code == REVIEW_MISMATCH and mismatch.value.status_code == 409
    connection = direct_control_connect(config)
    try:
        assert (
            connection.execute("SELECT COUNT(*) FROM recovery_request WHERE request_id = ?", (request_id,)).fetchone()[
                0
            ]
            == 0
        )
        assert connection.execute("SELECT COUNT(*) FROM owner WHERE kind = 'restore'").fetchone()[0] == 0
    finally:
        connection.close()
    digest = recovery_contract_digest(changed_victim)
    publication = _publish(control, actor, request_id=request_id, contract=digest)
    kwargs = {
        "request_id": request_id,
        "review_id": publication.review.review_id,
        "token": publication.token,
        "target_kind": "full_set",
        "target_id": request_id,
        "expected_manifest_sha256": "d" * 64,
        "compatibility_digest": "e" * 64,
        "contract_digest": digest,
    }
    accepted = control.accept_request(actor, **kwargs)
    assert accepted.replayed is False
    replayed = control.accept_request(actor, **kwargs)
    assert replayed.replayed is True
    assert replayed.request.request_id == request_id
    connection = direct_control_connect(config)
    try:
        assert connection.execute("SELECT COUNT(*) FROM recovery_request").fetchone()[0] == 5
    finally:
        connection.close()
    control.close()


# --- real service receipts and reads after move -----------------------------


def _post_removal_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, outcome: str, wal: bool):
    config, _current, _source, _snapshot, session, control, service, r1, actor1, proof1 = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        service.create_pre_protection(r1)
        service.stage_target(r1)
        service.prepare_activation_plans(r1)
        result = service.apply_recovery(r1, previous_admin=actor1, target_admin_proof=proof1)
        assert result.phase == "completed"
        snapshot1 = session.provider.snapshot()
        actor2 = _actor(snapshot1.generation, auth_version=7)
        r1_pair = next(item for item in control.list_retained_pairs(limit=10).items if item.request_id == r1)
        assert r1_pair.state == "active" and r1_pair.protection_id is not None
        r1_view = control.get_request(r1)
        for rid in ("3" * 32, "4" * 32, "5" * 32):
            _accept(
                control,
                actor2,
                request_id=rid,
                target_id="a" * 32,
                manifest=r1_view.expected_manifest_sha256,
                contract=recovery_contract_digest(None),
                seed=False,
                proof=proof1,
            )
            control.transition_request(rid, to_phase="admission_closed")
            control.transition_request(rid, to_phase="quiescent")
            filler = SystemRecoveryService(config, session=session, control=control, callbacks=service._callbacks)
            filler.create_pre_protection(rid)
            filler.stage_target(rid)
            filler.prepare_activation_plans(rid)
            filled = filler.apply_recovery(rid, previous_admin=actor2, target_admin_proof=proof1)
            assert filled.phase == "completed"
            actor2 = _actor(session.provider.snapshot().generation, auth_version=7)
        assert control.replaced_pair("full_set", "a" * 32) == r1_pair.pair_id
        r2 = "2" * 32
        digest = recovery_contract_digest(r1_pair.pair_id)
        _accept(
            control,
            actor2,
            request_id=r2,
            target_id="a" * 32,
            manifest=r1_view.expected_manifest_sha256,
            contract=digest,
            seed=False,
            proof=proof1,
        )
        control.transition_request(r2, to_phase="admission_closed")
        control.transition_request(r2, to_phase="quiescent")
        if wal:
            _sqlite_wal(config)
        service2 = SystemRecoveryService(config, session=session, control=control, callbacks=service._callbacks)
        service2.create_pre_protection(r2)
        service2.stage_target(r2)
        service2.prepare_activation_plans(r2)
        if outcome == "rolled_back":
            real_switch = service2.__class__._switch_resources

            def failing_switch(self: Any, *args: Any, **kwargs: Any) -> Any:
                real_switch(self, *args, **kwargs)
                raise RuntimeError("after switch")

            with monkeypatch.context() as scoped:
                scoped.setattr(service2.__class__, "_switch_resources", failing_switch)
                result = service2.apply_recovery(r2, previous_admin=actor2, target_admin_proof=proof1)
        else:
            result = service2.apply_recovery(r2, previous_admin=actor2, target_admin_proof=proof1)
        assert result.phase == outcome
        snapshot2 = session.provider.snapshot()
        removals = control.list_pair_removals()
        assert len(removals) == 1
        removal = removals[0]
        assert (removal.pair_id, removal.request_id, removal.protection_id) == (
            r1_pair.pair_id,
            r1,
            r1_pair.protection_id,
        )
        assert removal.removed_at is None
        receipt = service2.read_authoritative_receipt(r2)
        assert receipt is not None and receipt["outcome"] == outcome
        assert control.get_request(r1).phase == "completed"
        assert control.get_request_record(r1).view.phase == "completed"
        assert r1 in {item.request_id for item in control.list_requests().items}
        assert control.get_protection_artifact(r1) is None
        assert control.get_request_fence(r1) is not None
        sources = {item.protection_id for item in control.list_protection_sources()}
        assert r1_pair.protection_id not in sources
        own_artifact = control.get_protection_artifact(r2)
        assert own_artifact is not None and own_artifact.protection_id in sources
        assert r2 in {item.request_id for item in control.list_retained_pairs(limit=10).items}
        metadata = control.read_artifact_metadata()
        assert metadata.pairs.total == MAX_RETENTION_PAIRS
        assert metadata.protections.total == 4
        with pytest.raises(SystemRecoveryError) as unavailable:
            control.publish_review(
                _actor(snapshot2.generation, auth_version=7),
                target_kind="protection",
                target_id=r1_pair.protection_id,
                expected_manifest_sha256="d" * 64,
                compatibility_digest="e" * 64,
                contract_digest="f" * 64,
                proof=_proof(),
            )
        assert unavailable.value.status_code == 404
        with pytest.raises(SystemRecoveryError) as pending:
            control.replaced_pair("full_set", "a" * 32)
        assert pending.value.code == RETAINED_LIMIT and pending.value.status_code == 507
    finally:
        _close_case(session, control)
    return SimpleNamespace(
        config=config,
        r1=r1,
        r2=r2,
        victim_pair_id=r1_pair.pair_id,
        victim_protection_id=r1_pair.protection_id,
        snapshot=snapshot2,
        outcome=outcome,
        wal=wal,
    )


@pytest.mark.parametrize("wal", [False, True], ids=["delete", "wal"])
@pytest.mark.parametrize("outcome", ["completed", "rolled_back"])
def test_should_recognise_removed_pair_leftovers_and_restart_normally(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str, wal: bool
) -> None:
    case = _post_removal_case(tmp_path, monkeypatch, outcome=outcome, wal=wal)
    control = SystemRecoveryControl(case.config)
    try:
        removals = control.list_pair_removals()
        assert len(removals) == 1 and removals[0].removed_at is None
        assert control.removed_request_ids() == frozenset()
    finally:
        control.close()
    retention = _retention_module()
    assert retention.leftovers_recognised(case.config, case.snapshot) is True
    inspection = generation.inspect_startup(case.config)
    assert inspection.state == "initialized"
    assert inspection.artifact_count > 0
    provider = generation.SystemRecoveryGenerationProvider(case.config)
    try:
        assert provider.load() == case.snapshot
    finally:
        provider.close()
    session = run_application(case.config)
    try:
        assert session.mode == "normal", (session.mode, session.reason_code)
        assert session.snapshot == case.snapshot
    finally:
        session.shutdown()
    assert _artifact_path(case.config, "database", "protection", case.victim_protection_id).exists()
    assert _artifact_path(case.config, "database", "old", case.r1).exists()


def test_should_accept_any_subset_of_removal_files_and_every_single_missing_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _post_removal_case(tmp_path, monkeypatch, outcome="completed", wal=True)
    retention = _retention_module()
    recognised = lambda: retention.leftovers_recognised(case.config, case.snapshot)  # noqa: E731
    assert recognised() is True
    layout = build_layout(case.config)
    paths = list(protection_artifact_paths(case.config, layout, case.victim_protection_id))
    for spec in layout.namespaces:
        paths.append(spec.artifact_path("old", case.r1))
        if spec.allow_companions:
            for companion in ("-wal", "-shm", "-journal"):
                paths.append(spec.artifact_path("old", case.r1, companion=companion))
    existing = [path for path in paths if path.exists() or path.is_symlink()]
    assert len(existing) >= 8
    stash = tmp_path / "stash"
    stash.mkdir(mode=0o700)
    moved: list[tuple[Path, Path]] = []

    def put_aside(path: Path, index: int) -> None:
        target = stash / f"item-{index}"
        os.rename(path, target)
        moved.append((path, target))

    def restore_all() -> None:
        for path, target in reversed(moved):
            if target.exists() or target.is_symlink():
                os.rename(target, path)
        moved.clear()

    try:
        for index, path in enumerate(existing):
            put_aside(path, index)
            assert recognised() is True, str(path)
            restore_all()
        for index, path in enumerate(existing):
            put_aside(path, index)
        assert recognised() is True
        restore_all()
        old_paths = [path for path in existing if "crf-recovery-old-" in path.name]
        protection_paths = [path for path in existing if path not in old_paths]
        for index, path in enumerate(old_paths):
            put_aside(path, index)
        assert recognised() is True
        restore_all()
        for index, path in enumerate(protection_paths):
            put_aside(path, index)
        assert recognised() is True
        restore_all()
    finally:
        restore_all()
    assert recognised() is True


def test_should_still_refuse_foreign_links_wrong_types_and_unknown_tokens_during_pending_removal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _post_removal_case(tmp_path, monkeypatch, outcome="completed", wal=False)
    retention = _retention_module()
    recognised = lambda: retention.leftovers_recognised(case.config, case.snapshot)  # noqa: E731
    assert recognised() is True
    layout = build_layout(case.config)
    db_path = layout.db.artifact_path("protection", case.victim_protection_id)
    logos_dir = layout.spec("logos").artifact_path("protection", case.victim_protection_id)
    old_db = layout.db.artifact_path("old", case.r1)
    stash = tmp_path / "stash-refusals"
    stash.mkdir(mode=0o700)

    unknown = layout.db.artifact_path("protection", "f" * 32)
    unknown.write_bytes(b"unknown")
    unknown.chmod(0o600)
    assert recognised() is False
    assert generation.inspect_startup(case.config).state == "blocked_artifacts"
    session = run_application(case.config)
    try:
        assert session.mode == "blocked"
        assert session.starts_business is False
    finally:
        session.shutdown()
    unknown.unlink()
    assert recognised() is True

    foreign = Path(case.config.db_path).parent / "plain.crf-recovery-foreign"
    foreign.write_bytes(b"foreign")
    foreign.chmod(0o600)
    assert recognised() is False
    foreign.unlink()
    assert recognised() is True

    backup = stash / "db"
    os.rename(db_path, backup)
    target = stash / "link-target"
    target.write_bytes(b"target")
    target.chmod(0o600)
    db_path.symlink_to(target)
    assert recognised() is False
    assert target.read_bytes() == b"target"
    db_path.unlink()
    os.rename(backup, db_path)
    assert recognised() is True

    backup = stash / "db2"
    os.rename(db_path, backup)
    backing = stash / "backing"
    backing.write_bytes(b"backing")
    backing.chmod(0o600)
    os.link(backing, db_path)
    assert recognised() is False
    db_path.unlink()
    backing.unlink()
    os.rename(backup, db_path)
    assert recognised() is True

    backup = stash / "logos"
    os.rename(logos_dir, backup)
    logos_dir.write_bytes(b"not-a-directory")
    logos_dir.chmod(0o600)
    assert recognised() is False
    logos_dir.unlink()
    os.rename(backup, logos_dir)
    assert recognised() is True

    backup = stash / "old-db"
    os.rename(old_db, backup)
    old_db.mkdir(mode=0o700)
    assert recognised() is False
    old_db.rmdir()
    os.rename(backup, old_db)
    assert recognised() is True

    alias = db_path.with_name(db_path.name + "\n")
    os.rename(db_path, alias)
    assert recognised() is False
    os.rename(alias, db_path)
    assert recognised() is True


# --- killed process just before / after final commit ------------------------


def _write_file(path: Path, data: bytes = b"artifact") -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(0o600)


def _write_dir(path: Path) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.mkdir(mode=0o700, exist_ok=True)


def _write_protection_files(config: AppConfig, protection_id: str) -> None:
    layout = build_layout(config)
    manifest = Path(config.system_backup_root) / "recovery" / "protection" / f"{protection_id}.json"
    _write_file(manifest)
    _write_file(layout.db.artifact_path("protection", protection_id))
    for role in ("logos", "organization_logos", "history_objects"):
        _write_dir(layout.spec(role).artifact_path("protection", protection_id))


def _write_old_files(config: AppConfig, request_id: str) -> None:
    layout = build_layout(config)
    _write_file(layout.db.artifact_path("old", request_id))
    for role in ("logos", "organization_logos", "history_objects"):
        _write_dir(layout.spec(role).artifact_path("old", request_id))


def _write_stage_files(config: AppConfig, request_id: str) -> None:
    layout = build_layout(config)
    _write_file(layout.db.artifact_path("stage", request_id))
    for role in ("logos", "organization_logos", "history_objects"):
        _write_dir(layout.spec(role).artifact_path("stage", request_id))


def _final_commit_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, outcome: str, moment: str):
    config = make_lifecycle_config(tmp_path / "case")
    write_business_db_placeholder(config)
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    clock = FakeClock()
    control = SystemRecoveryControl(config, clock=clock)
    actor = _actor(snapshot.generation)
    victim_id = "1" * 32
    _quiescent(control, actor, victim_id)
    victim_artifact = control.register_protection_intent(victim_id)
    control.transition_request(victim_id, to_phase="aborted_before_switch")
    for rid in ("3" * 32, "4" * 32, "5" * 32):
        _accept(control, actor, request_id=rid)
        control.record_retained_pair(rid)
        control.transition_request(rid, to_phase="aborted_before_switch")
    assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
    assert control.replaced_pair("full_set", "2" * 32) == victim_artifact.pair_id
    request_id = "2" * 32
    _quiescent(control, actor, request_id, contract=recovery_contract_digest(victim_artifact.pair_id))
    own = control.register_protection_intent(request_id)
    control.complete_protection(
        request_id,
        protection_id=own.protection_id,
        manifest_sha256="9" * 64,
        database_bytes=1024,
        file_count=2,
        total_bytes=4096,
        stored_bytes=4608,
    )
    control.transition_request(request_id, to_phase="staged_verified")
    control.record_activation_plan(request_id, _plan("target", "c" * 24 + request_id[:8]))
    control.record_activation_plan(request_id, _plan("rollback", "d" * 24 + request_id[:8]))
    before = control.read_artifact_metadata().snapshot
    fenced = _fence(config, clock, request_id)
    control.activate_retained_pair(
        own.pair_id, protection_id=own.protection_id, old_generation_id=before.generation[:32]
    )
    _write_protection_files(config, victim_artifact.protection_id)
    _write_old_files(config, victim_id)
    _write_protection_files(config, own.protection_id)
    layout = build_layout(config)
    if outcome == "completed":
        for phase in ("switching", "verifying"):
            control.transition_request(request_id, to_phase=phase)
        if moment == "after_commit":
            _write_file(layout.db.artifact_path("old", request_id))
            step = _step_id(request_id, "db-main-park", 0)
            intent = control.record_switch_intent(
                request_id,
                resource_kind="database",
                action="park_old",
                expected_identity_sha256="a" * 64,
                step_id=step,
            )
            control.complete_switch_intent(
                request_id, intent.intent_seq, actual_identity_sha256="a" * 64, verified=True
            )
        else:
            _write_stage_files(config, request_id)
    else:
        _write_stage_files(config, request_id)
        control.begin_rollback_attempt(request_id)
    return SimpleNamespace(
        config=config,
        control=control,
        clock=clock,
        request_id=request_id,
        victim_id=victim_id,
        victim_pair_id=victim_artifact.pair_id,
        victim_protection_id=victim_artifact.protection_id,
        own_protection_id=own.protection_id,
        snapshot=fenced,
        outcome=outcome,
    )


def _pair_and_artifact_rows(config: AppConfig) -> tuple[list[tuple], list[tuple]]:
    connection = direct_control_connect(config)
    try:
        pairs = [
            tuple(row) for row in connection.execute("SELECT * FROM recovery_retained_pair ORDER BY pair_id").fetchall()
        ]
        artifacts = [
            tuple(row)
            for row in connection.execute(
                "SELECT * FROM recovery_protection_artifact ORDER BY protection_id"
            ).fetchall()
        ]
        return pairs, artifacts
    finally:
        connection.close()


def _finish_final_transaction(case: SimpleNamespace, outcome: str) -> None:
    if outcome == "completed":
        case.control.transition_request(case.request_id, to_phase="completed")
    else:
        case.control.complete_rollback_attempt(case.request_id, 1)


def _assert_final_transaction_kept_bookkeeping(
    case: SimpleNamespace,
    outcome: str,
    pairs_before: list[tuple],
    artifacts_before: list[tuple],
) -> None:
    assert case.control.get_request(case.request_id).phase == outcome
    assert case.control.count_retained_pairs() == MAX_STORED_PAIRS
    assert _pair_and_artifact_rows(case.config) == (pairs_before, artifacts_before)
    connection = direct_control_connect(case.config)
    try:
        assert connection.execute("SELECT COUNT(*) FROM owner WHERE kind = 'restore'").fetchone()[0] == 0
    finally:
        connection.close()


@pytest.mark.parametrize("outcome", ["completed", "rolled_back"])
def test_should_commit_final_phase_when_removal_row_conflicts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str, caplog: pytest.LogCaptureFixture
) -> None:
    case = _final_commit_case(tmp_path, monkeypatch, outcome=outcome, moment="before_commit")
    try:
        connection = direct_control_connect(case.config)
        try:
            connection.execute(recovery_control._PAIR_REMOVAL_SQL)
            connection.execute(
                "INSERT INTO recovery_pair_removal(pair_id,request_id,protection_id,created_at,"
                "requested_at,removed_at) VALUES(?,?,?,?,?,NULL)",
                ("f" * 32, case.victim_id, None, NOW, NOW),
            )
        finally:
            connection.close()
        pairs_before, artifacts_before = _pair_and_artifact_rows(case.config)
        with caplog.at_level(logging.WARNING, logger="src.services.system_recovery_control"):
            _finish_final_transaction(case, outcome)
        _assert_final_transaction_kept_bookkeeping(case, outcome, pairs_before, artifacts_before)
        assert [row.pair_id for row in case.control.list_pair_removals()] == ["f" * 32]
        warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
        assert len(warnings) == 1 and "sqlite_error" in warnings[0]
        assert case.victim_id not in warnings[0] and str(tmp_path) not in warnings[0]
    finally:
        case.control.close()


@pytest.mark.parametrize("outcome", ["completed", "rolled_back"])
def test_should_rollback_partial_removal_when_pair_delete_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str, caplog: pytest.LogCaptureFixture
) -> None:
    case = _final_commit_case(tmp_path, monkeypatch, outcome=outcome, moment="before_commit")
    try:
        connection = direct_control_connect(case.config)
        try:
            connection.execute(
                "CREATE TRIGGER fail_pair_delete BEFORE DELETE ON recovery_retained_pair "
                f"WHEN OLD.pair_id = '{case.victim_pair_id}' "
                "BEGIN SELECT RAISE(ABORT, 'fail pair delete'); END"
            )
        finally:
            connection.close()
        pairs_before, artifacts_before = _pair_and_artifact_rows(case.config)
        with caplog.at_level(logging.WARNING, logger="src.services.system_recovery_control"):
            _finish_final_transaction(case, outcome)
        _assert_final_transaction_kept_bookkeeping(case, outcome, pairs_before, artifacts_before)
        assert case.control.list_pair_removals() == ()
        assert not _table_present(case.config)
        warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
        assert len(warnings) == 1 and "sqlite_error" in warnings[0]
        assert case.victim_id not in warnings[0] and str(tmp_path) not in warnings[0]
    finally:
        case.control.close()


@pytest.mark.parametrize("outcome", ["completed", "rolled_back"])
@pytest.mark.parametrize("moment", ["before_commit", "after_commit"])
def test_should_restart_after_killed_process_before_or_after_final_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str, moment: str
) -> None:
    case = _final_commit_case(tmp_path, monkeypatch, outcome=outcome, moment=moment)

    def run_child() -> None:
        real_commit = recovery_control._commit
        if moment == "before_commit":

            def dying_commit(connection: sqlite3.Connection) -> None:
                try:
                    row = connection.execute("SELECT 1 FROM recovery_pair_removal LIMIT 1").fetchone()
                except sqlite3.Error:
                    row = None
                if row is not None:
                    os._exit(9)
                real_commit(connection)

            recovery_control._commit = dying_commit
        else:
            real_move = recovery_control.SystemRecoveryControl._move_pair_row_in
            state = {"moved": False}

            def spy_move(self, connection, pair_row, requested_at):
                result = real_move(self, connection, pair_row, requested_at)
                state["moved"] = True
                return result

            def dying_commit(connection: sqlite3.Connection) -> None:
                real_commit(connection)
                if state["moved"]:
                    os._exit(9)

            recovery_control.SystemRecoveryControl._move_pair_row_in = spy_move
            recovery_control._commit = dying_commit
        if outcome == "completed":
            case.control.transition_request(case.request_id, to_phase="completed")
        else:
            case.control.complete_rollback_attempt(case.request_id, 1)

    try:
        assert _child(run_child) == 9
    finally:
        case.control.close()
    control = SystemRecoveryControl(case.config, clock=case.clock)
    try:
        expected_final_phase = outcome if moment == "after_commit" else "rolled_back"
        if moment == "before_commit":
            expected_phase = "verifying" if outcome == "completed" else "rolling_back"
            assert control.get_request(case.request_id).phase == expected_phase
            assert control.count_retained_pairs() == MAX_STORED_PAIRS
            assert control.list_pair_removals() == ()
            assert _artifact_path(case.config, "database", "protection", case.victim_protection_id).exists()
            if outcome == "completed":
                control.begin_rollback_attempt(case.request_id)
            control.complete_rollback_attempt(case.request_id, 1)
        else:
            assert control.get_request(case.request_id).phase == outcome
            assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
            removals = control.list_pair_removals()
            assert len(removals) == 1
            assert (removals[0].pair_id, removals[0].request_id) == (case.victim_pair_id, case.victim_id)
            assert removals[0].removed_at is None
        assert control.get_request(case.request_id).phase == expected_final_phase
        assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
    finally:
        control.close()
    retention = _retention_module()
    assert retention.leftovers_recognised(case.config, case.snapshot) is True
    inspection = generation.inspect_startup(case.config)
    assert inspection.state == "initialized"
    provider = generation.SystemRecoveryGenerationProvider(case.config)
    try:
        assert provider.load() == case.snapshot
    finally:
        provider.close()
    session = run_application(case.config)
    try:
        assert session.mode == "normal", (session.mode, session.reason_code)
        assert session.snapshot == case.snapshot
    finally:
        session.shutdown()
    assert _artifact_path(case.config, "database", "protection", case.victim_protection_id).exists()
    assert _artifact_path(case.config, "database", "old", case.victim_id).exists()


from tests.recovery_pair_removal_file_helpers import non_decreasing_control_clock

pytestmark = pytest.mark.usefixtures(non_decreasing_control_clock.__name__)
