"""C8 A2a: immutable request-bound fence evidence and pinned validation accessors."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pytest

from src.services import system_recovery_control as recovery_control
from src.services import system_recovery_generation as generation
from src.services import system_recovery_types as recovery_types
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_errors import SystemRecoveryError
from src.services.system_recovery_types import (
    ActivationPlanDescriptor,
    RecoveryActor,
    TargetAdminProof,
)
from tests.recovery_control_helpers import (
    FakeClock,
    direct_control_connect,
    make_config,
    write_sentinel_db,
)

HISTORY_UNAVAILABLE = "SYSTEM_RECOVERY_HISTORY_UNAVAILABLE"


@contextmanager
def _raw(config) -> Iterator[sqlite3.Connection]:
    connection = direct_control_connect(config)
    try:
        yield connection
    finally:
        connection.close()


def _initialized(tmp_path: Path):
    clock = FakeClock()
    config = make_config(tmp_path)
    write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    snapshot = provider.initialize()
    provider.close()
    control = SystemRecoveryControl(config, clock=clock)
    return config, clock, snapshot, control


def _actor(
    generation_id: str,
    *,
    user_id: int = 1,
    username: str = "admin",
    auth_version: int = 3,
) -> RecoveryActor:
    return RecoveryActor(
        user_id=user_id,
        username=username,
        auth_version=auth_version,
        generation=generation_id,
    )


def _proof(**overrides) -> TargetAdminProof:
    values = {
        "target_user_id": 7,
        "target_username": "backup-admin",
        "verified_at": "2026-12-17T12:00:00Z",
    }
    values.update(overrides)
    return TargetAdminProof(**values)


def _plan(kind: str, plan_id: str) -> ActivationPlanDescriptor:
    return ActivationPlanDescriptor(
        plan_kind=kind,
        plan_id=plan_id,
        plan_sha256="a" * 64,
        byte_length=1024,
        binding_digest="b" * 64,
    )


def _publish(control: SystemRecoveryControl, actor: RecoveryActor, *, target_id: str):
    from tests.recovery_lifecycle_helpers import seed_full_set_review_metadata

    seed_full_set_review_metadata(control._config, target_id)
    return control.publish_review(
        actor,
        target_kind="full_set",
        target_id=target_id,
        expected_manifest_sha256="d" * 64,
        compatibility_digest="e" * 64,
        contract_digest="f" * 64,
        proof=_proof(),
    )


def _accept_kwargs(publication, *, request_id: str, target_id: str) -> dict:
    return {
        "request_id": request_id,
        "review_id": publication.review.review_id,
        "token": publication.token,
        "target_kind": "full_set",
        "target_id": target_id,
        "expected_manifest_sha256": "d" * 64,
        "compatibility_digest": "e" * 64,
        "contract_digest": "f" * 64,
    }


def _stage_request(control: SystemRecoveryControl, actor: RecoveryActor, request_id: str):
    publication = _publish(control, actor, target_id=request_id)
    accepted = control.accept_request(
        actor,
        **_accept_kwargs(publication, request_id=request_id, target_id=request_id),
    )
    for phase in ("admission_closed", "quiescent", "protection_verified", "staged_verified"):
        control.transition_request(request_id, to_phase=phase)
    control.record_activation_plan(request_id, _plan("target", "a" * 24 + request_id[:8]))
    control.record_activation_plan(request_id, _plan("rollback", "b" * 24 + request_id[:8]))
    return accepted


def _fence_with_provider(config, clock, request_id: str):
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    try:
        provider.load()
        return provider.fence(request_id=request_id)
    finally:
        provider.close()


def _journal_codes(control: SystemRecoveryControl, request_id: str) -> list[str]:
    return [entry.event_code for entry in control.list_journal(request_id, limit=100).items]


def _journal_entries(control: SystemRecoveryControl, request_id: str) -> list[tuple[str, str]]:
    return [(entry.event_code, entry.occurred_at) for entry in control.list_journal(request_id, limit=100).items]


def _complete_request(control: SystemRecoveryControl, request_id: str) -> None:
    for phase in ("switching", "verifying", "completed"):
        control.transition_request(request_id, to_phase=phase)


def _evidence_rows(config) -> list[tuple]:
    with _raw(config) as raw:
        rows = raw.execute(
            "SELECT request_id, installation_id, control_id, pre_counter, pre_generation,"
            " post_counter, post_generation, committed_at FROM recovery_request_fence ORDER BY post_counter"
        ).fetchall()
    return [tuple(row) for row in rows]


def _schema_rows(config) -> list[tuple]:
    with _raw(config) as raw:
        rows = raw.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name").fetchall()
    return [tuple(row) for row in rows]


def _request_and_journal_rows(config, request_id: str) -> tuple[tuple, list[tuple]]:
    with _raw(config) as raw:
        request = raw.execute("SELECT * FROM recovery_request WHERE request_id = ?", (request_id,)).fetchone()
        journal = raw.execute(
            "SELECT seq, event_code, occurred_at FROM recovery_journal WHERE request_id = ? ORDER BY seq",
            (request_id,),
        ).fetchall()
    assert request is not None
    return tuple(request), [tuple(row) for row in journal]


# --- records / atomicity ---------------------------------------------------


@pytest.mark.integration
def test_should_record_exact_historical_fence_evidence_across_requests_and_unbound_fences(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_a = "1" * 32
    _stage_request(control, _actor(snapshot.generation), request_a)
    fenced_a = _fence_with_provider(config, clock, request_a)
    _complete_request(control, request_a)

    evidence_a = control.get_request_fence(request_a)
    assert isinstance(evidence_a, recovery_types.RequestFenceEvidence)
    assert evidence_a.request_id == request_a
    assert evidence_a.installation_id == snapshot.installation_id
    assert evidence_a.control_id == snapshot.control_id
    assert evidence_a.pre_counter == 0
    assert evidence_a.pre_generation == snapshot.generation
    assert evidence_a.post_counter == 1
    assert evidence_a.post_generation == fenced_a.generation
    assert evidence_a.committed_at == "2026-12-17T12:00:00Z"

    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    try:
        provider.load()
        unbound = provider.fence()
    finally:
        provider.close()
    assert unbound.counter == 2 and unbound.generation != fenced_a.generation

    request_b = "2" * 32
    _stage_request(control, _actor(unbound.generation, user_id=2, username="admin-b"), request_b)
    fenced_b = _fence_with_provider(config, clock, request_b)
    assert fenced_b.counter == 3

    assert control.get_request_fence(request_a) == evidence_a
    evidence_b = control.get_request_fence(request_b)
    assert evidence_b is not None
    assert evidence_b.pre_counter == 2
    assert evidence_b.pre_generation == unbound.generation
    assert evidence_b.post_counter == 3
    assert evidence_b.post_generation == fenced_b.generation
    rows = _evidence_rows(config)
    assert [(row[0], row[3], row[5]) for row in rows] == [(request_a, 0, 1), (request_b, 2, 3)]
    assert all(row[0] in {request_a, request_b} for row in rows)
    control.close()


@pytest.mark.integration
def test_should_commit_evidence_with_same_time_as_journal_and_keep_inspection_valid(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    with _raw(config) as raw:
        assert (
            raw.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recovery_request_fence'").fetchone()
            is not None
        )
        assert raw.execute("SELECT COUNT(*) AS n FROM recovery_request_fence").fetchone()["n"] == 0
        columns = [row["name"] for row in raw.execute("PRAGMA table_info(recovery_request_fence)")]
    assert columns == [
        "request_id",
        "installation_id",
        "control_id",
        "pre_counter",
        "pre_generation",
        "post_counter",
        "post_generation",
        "committed_at",
    ]
    request_id = "3" * 32
    _stage_request(control, _actor(snapshot.generation), request_id)
    fenced = _fence_with_provider(config, clock, request_id)
    evidence = control.get_request_fence(request_id)
    assert evidence is not None
    entries = _journal_entries(control, request_id)
    assert [code for code, _ in entries][-2:] == ["fence_committed", "auth_fenced"]
    commit_entries = [entry for entry in entries if entry[0] in {"fence_committed", "auth_fenced"}]
    assert len(commit_entries) == 2
    assert [occurred for _, occurred in commit_entries] == [evidence.committed_at, evidence.committed_at]
    _install, generation_record = control.read_install_and_generation()
    assert generation_record.active_counter == evidence.post_counter == 1
    assert generation_record.active_generation == evidence.post_generation == fenced.generation
    assert generation_record.prepared_generation is None
    inspection = generation.inspect_installation(config)
    assert inspection.state == "initialized" and inspection.pending_fence is None
    assert inspection.snapshot is not None and inspection.snapshot.generation == fenced.generation
    control.close()


@pytest.mark.integration
def test_should_roll_back_evidence_and_keep_prepared_state_on_evidence_insert_failure(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "4" * 32
    _stage_request(control, _actor(snapshot.generation), request_id)
    with _raw(config) as raw:
        raw.execute(
            "CREATE TRIGGER fail_evidence BEFORE INSERT ON recovery_request_fence"
            " BEGIN SELECT RAISE(ABORT, 'synthetic'); END"
        )
    with pytest.raises(SystemRecoveryError) as failure:
        _fence_with_provider(config, clock, request_id)
    assert failure.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    assert generation.inspect_installation(config).pending_fence == "marker_advanced"
    _install, pending = control.read_install_and_generation()
    assert pending.active_counter == 0 and pending.prepared_counter == 1
    assert pending.prepared_request_id == request_id
    assert control.get_request(request_id).phase == "staged_verified"
    assert _evidence_rows(config) == []
    codes = _journal_codes(control, request_id)
    assert "fence_prepared" in codes and "fence_committed" not in codes and "auth_fenced" not in codes
    with pytest.raises(SystemRecoveryError) as pending_unknown:
        control.get_request_fence(request_id)
    assert pending_unknown.value.code == "SYSTEM_RECOVERY_OUTCOME_UNKNOWN"
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    try:
        with pytest.raises(SystemRecoveryError) as repeated:
            provider.load()
        assert repeated.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    finally:
        provider.close()
    assert generation.inspect_installation(config).pending_fence == "marker_advanced"
    assert _evidence_rows(config) == []
    with _raw(config) as raw:
        raw.execute("DROP TRIGGER fail_evidence")
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    try:
        resolved = provider.load()
    finally:
        provider.close()
    assert resolved.counter == 1 and resolved.generation == pending.prepared_generation
    evidence = control.get_request_fence(request_id)
    assert evidence is not None
    assert evidence.post_generation == resolved.generation and evidence.pre_generation == snapshot.generation
    assert control.get_request(request_id).phase == "auth_fenced"
    rows = _evidence_rows(config)
    assert len(rows) == 1
    codes = _journal_codes(control, request_id)
    assert codes.count("fence_committed") == 1 and codes.count("auth_fenced") == 1
    control.close()


@pytest.mark.integration
@pytest.mark.parametrize("event_code", ["fence_committed", "auth_fenced"])
def test_should_roll_back_evidence_when_commit_journal_write_fails(tmp_path: Path, event_code: str) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "5" * 32
    _stage_request(control, _actor(snapshot.generation), request_id)
    with _raw(config) as raw:
        raw.execute(
            "CREATE TRIGGER fail_journal BEFORE INSERT ON recovery_journal"
            f" WHEN NEW.event_code = '{event_code}'"
            " BEGIN SELECT RAISE(ABORT, 'synthetic'); END"
        )
    with pytest.raises(SystemRecoveryError) as failure:
        _fence_with_provider(config, clock, request_id)
    assert failure.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    assert generation.inspect_installation(config).pending_fence == "marker_advanced"
    _install, pending = control.read_install_and_generation()
    assert pending.active_counter == 0 and pending.prepared_request_id == request_id
    assert control.get_request(request_id).phase == "staged_verified"
    assert _evidence_rows(config) == []
    codes = _journal_codes(control, request_id)
    assert "fence_prepared" in codes and "fence_committed" not in codes and "auth_fenced" not in codes
    with _raw(config) as raw:
        raw.execute("DROP TRIGGER fail_journal")
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    try:
        resolved = provider.load()
    finally:
        provider.close()
    evidence = control.get_request_fence(request_id)
    assert evidence is not None and evidence.post_generation == resolved.generation
    assert len(_evidence_rows(config)) == 1
    control.close()


@pytest.mark.integration
def test_should_report_unknown_commit_outcome_without_fabricating_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "6" * 32
    _stage_request(control, _actor(snapshot.generation), request_id)
    original_complete = SystemRecoveryControl.complete_generation_fence

    def fail_complete(self, *args, **kwargs):
        raise SystemRecoveryError("SYSTEM_RECOVERY_OUTCOME_UNKNOWN", "恢复结果未确认", 500)

    monkeypatch.setattr(SystemRecoveryControl, "complete_generation_fence", fail_complete)
    with pytest.raises(SystemRecoveryError):
        _fence_with_provider(config, clock, request_id)
    monkeypatch.setattr(SystemRecoveryControl, "complete_generation_fence", original_complete)
    assert generation.inspect_installation(config).pending_fence == "marker_advanced"
    _install, pending = control.read_install_and_generation()
    prepared_generation = pending.prepared_generation
    assert pending.active_counter == 0 and pending.prepared_request_id == request_id
    assert _evidence_rows(config) == []
    real_commit = recovery_control._commit

    def fail_commit(connection: sqlite3.Connection) -> None:
        raise sqlite3.OperationalError("synthetic commit failure")

    monkeypatch.setattr(recovery_control, "_commit", fail_commit)
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    try:
        with pytest.raises(SystemRecoveryError) as unknown:
            provider.load()
        assert unknown.value.code == "SYSTEM_RECOVERY_OUTCOME_UNKNOWN"
        with pytest.raises(SystemRecoveryError):
            provider.snapshot()
    finally:
        provider.close()
    monkeypatch.setattr(recovery_control, "_commit", real_commit)
    assert _evidence_rows(config) == []
    assert generation.inspect_installation(config).pending_fence == "marker_advanced"
    assert control.get_request(request_id).phase == "staged_verified"
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    try:
        resolved = provider.load()
    finally:
        provider.close()
    assert resolved.generation == prepared_generation
    evidence = control.get_request_fence(request_id)
    assert evidence is not None and evidence.post_generation == prepared_generation
    assert len(_evidence_rows(config)) == 1
    control.close()


# --- pre/post phases, legacy absence, lazy creation -----------------------


@pytest.mark.integration
def test_should_return_none_for_positive_pre_fence_phases_and_unknown_for_pending_prepare(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = "7" * 32
    publication = _publish(control, actor, target_id=request_id)
    control.accept_request(actor, **_accept_kwargs(publication, request_id=request_id, target_id=request_id))
    assert control.get_request_fence(request_id) is None
    for phase in ("admission_closed", "quiescent", "protection_verified", "staged_verified"):
        control.transition_request(request_id, to_phase=phase)
        assert control.get_request_fence(request_id) is None
    control.record_activation_plan(request_id, _plan("target", "c" * 24 + request_id[:8]))
    control.record_activation_plan(request_id, _plan("rollback", "d" * 24 + request_id[:8]))
    prepared = control.prepare_generation_fence(request_id=request_id)
    with pytest.raises(SystemRecoveryError) as pending:
        control.get_request_fence(request_id)
    assert pending.value.code == "SYSTEM_RECOVERY_OUTCOME_UNKNOWN"
    aborted_snapshot = control.abort_generation_fence()
    assert aborted_snapshot.counter == 0
    assert prepared.counter == 1
    assert control.get_request_fence(request_id) is None
    control.transition_request(request_id, to_phase="aborted_before_switch")
    assert control.get_request_fence(request_id) is None
    second_id = "8" * 32
    second_pub = _publish(control, actor, target_id=second_id)
    control.accept_request(actor, **_accept_kwargs(second_pub, request_id=second_id, target_id=second_id))
    assert control.get_request_fence(second_id) is None
    control.transition_request(second_id, to_phase="aborted_before_switch")
    assert control.get_request_fence(second_id) is None
    control.close()


@pytest.mark.integration
def test_should_refuse_legacy_or_deleted_post_fence_history_and_lazily_record_new_request(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_a = "9" * 32
    _stage_request(control, actor, request_a)
    fenced_a = _fence_with_provider(config, clock, request_a)
    assert control.get_request_fence(request_a) is not None
    with _raw(config) as raw:
        raw.execute("DELETE FROM recovery_request_fence WHERE request_id = ?", (request_a,))
    with pytest.raises(SystemRecoveryError) as missing_row:
        control.get_request_fence(request_a)
    assert missing_row.value.code == HISTORY_UNAVAILABLE
    assert _evidence_rows(config) == []
    with _raw(config) as raw:
        raw.execute("DROP TABLE recovery_request_fence")
    with pytest.raises(SystemRecoveryError) as missing_table:
        control.get_request_fence(request_a)
    assert missing_table.value.code == HISTORY_UNAVAILABLE
    with _raw(config) as raw:
        assert raw.execute("SELECT 1 FROM sqlite_master WHERE name = 'recovery_request_fence'").fetchone() is None
    _install, active = control.read_install_and_generation()
    assert active.active_generation == fenced_a.generation and active.active_counter == 1
    _complete_request(control, request_a)
    request_b = "a" * 32
    _stage_request(control, _actor(fenced_a.generation, user_id=2, username="admin-b"), request_b)
    assert control.get_request_fence(request_b) is None
    with _raw(config) as raw:
        assert raw.execute("SELECT 1 FROM sqlite_master WHERE name = 'recovery_request_fence'").fetchone() is None
    before = generation.inspect_installation(config)
    assert before.state == "initialized" and before.pending_fence is None
    fenced_b = _fence_with_provider(config, clock, request_b)
    rows = _evidence_rows(config)
    assert [(row[0], row[3], row[5]) for row in rows] == [(request_b, 1, 2)]
    with pytest.raises(SystemRecoveryError) as old_history:
        control.get_request_fence(request_a)
    assert old_history.value.code == HISTORY_UNAVAILABLE
    evidence_b = control.get_request_fence(request_b)
    assert evidence_b is not None
    assert evidence_b.pre_generation == fenced_a.generation
    assert evidence_b.post_generation == fenced_b.generation
    after = generation.inspect_installation(config)
    assert after.state == "initialized" and after.pending_fence is None
    assert after.snapshot is not None and after.snapshot.generation == fenced_b.generation
    control.close()


@pytest.mark.integration
def test_should_lazily_create_fence_table_on_marker_advanced_completion_for_legacy_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    with _raw(config) as raw:
        raw.execute("DROP TABLE recovery_request_fence")
    request_id = "b" * 32
    _stage_request(control, _actor(snapshot.generation), request_id)
    original_complete = SystemRecoveryControl.complete_generation_fence

    def fail_complete(self, *args, **kwargs):
        raise SystemRecoveryError("SYSTEM_RECOVERY_OUTCOME_UNKNOWN", "恢复结果未确认", 500)

    monkeypatch.setattr(SystemRecoveryControl, "complete_generation_fence", fail_complete)
    with pytest.raises(SystemRecoveryError):
        _fence_with_provider(config, clock, request_id)
    monkeypatch.setattr(SystemRecoveryControl, "complete_generation_fence", original_complete)
    assert generation.inspect_installation(config).pending_fence == "marker_advanced"
    with _raw(config) as raw:
        assert raw.execute("SELECT 1 FROM sqlite_master WHERE name = 'recovery_request_fence'").fetchone() is None
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    try:
        resolved = provider.load()
    finally:
        provider.close()
    evidence = control.get_request_fence(request_id)
    assert evidence is not None
    assert evidence.pre_generation == snapshot.generation
    assert evidence.post_generation == resolved.generation
    assert len(_evidence_rows(config)) == 1
    inspection = generation.inspect_installation(config)
    assert inspection.state == "initialized" and inspection.pending_fence is None
    assert inspection.snapshot == resolved
    control.close()


@pytest.mark.integration
def test_should_require_evidence_for_every_post_fence_phase_including_rollback_and_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_a = "c" * 32
    _stage_request(control, _actor(snapshot.generation), request_a)
    fenced_a = _fence_with_provider(config, clock, request_a)
    evidence_a = control.get_request_fence(request_a)
    assert evidence_a is not None
    control.transition_request(request_a, to_phase="switching")
    assert control.get_request_fence(request_a) == evidence_a
    control.transition_request(request_a, to_phase="verifying")
    assert control.get_request_fence(request_a) == evidence_a
    control.transition_request(request_a, to_phase="completed")
    assert control.get_request_fence(request_a) == evidence_a

    request_b = "d" * 32
    _stage_request(control, _actor(fenced_a.generation, user_id=2, username="admin-b"), request_b)
    fenced_b = _fence_with_provider(config, clock, request_b)
    evidence_b = control.get_request_fence(request_b)
    assert evidence_b is not None
    monkeypatch.setattr(recovery_control, "current_process_instance_id", lambda: "1" * 32)
    control.begin_rollback_attempt(request_b, process_instance_id="1" * 32)
    assert control.get_request(request_b).phase == "rolling_back"
    assert control.get_request_fence(request_b) == evidence_b
    control.fail_rollback_attempt(request_b, 1, detail_code="rollback_failed")
    assert control.get_request_fence(request_b) == evidence_b
    monkeypatch.setattr(recovery_control, "current_process_instance_id", lambda: "2" * 32)
    control.begin_rollback_attempt(request_b, process_instance_id="2" * 32)
    assert control.get_request_fence(request_b) == evidence_b
    control.complete_rollback_attempt(request_b, 2)
    assert control.get_request(request_b).phase == "rolled_back"
    assert control.get_request_fence(request_b) == evidence_b

    request_c = "e" * 32
    _stage_request(control, _actor(fenced_b.generation, user_id=3, username="admin-c"), request_c)
    _fence_with_provider(config, clock, request_c)
    evidence_c = control.get_request_fence(request_c)
    assert evidence_c is not None
    monkeypatch.setattr(recovery_control, "current_process_instance_id", lambda: "3" * 32)
    control.begin_rollback_attempt(request_c, process_instance_id="3" * 32)
    control.fail_rollback_attempt(request_c, 1, detail_code="rollback_failed")
    assert control.get_request_fence(request_c) == evidence_c
    monkeypatch.setattr(recovery_control, "current_process_instance_id", lambda: "4" * 32)
    control.begin_rollback_attempt(request_c, process_instance_id="4" * 32)
    control.fail_rollback_attempt(request_c, 2, detail_code="rollback_failed")
    assert control.get_request(request_c).phase == "blocked"
    assert control.get_request_fence(request_c) == evidence_c
    control.close()


@pytest.mark.integration
def test_should_refuse_unknown_phase_and_inconsistent_pre_fence_journals(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "f" * 32
    publication = _publish(control, _actor(snapshot.generation), target_id=request_id)
    control.accept_request(
        _actor(snapshot.generation),
        **_accept_kwargs(publication, request_id=request_id, target_id=request_id),
    )
    with _raw(config) as raw:
        raw.execute("UPDATE recovery_request SET phase = 'future_phase' WHERE request_id = ?", (request_id,))
    with pytest.raises(SystemRecoveryError) as unknown_phase:
        control.get_request_fence(request_id)
    assert unknown_phase.value.code == HISTORY_UNAVAILABLE
    with _raw(config) as raw:
        raw.execute("UPDATE recovery_request SET phase = 'accepted' WHERE request_id = ?", (request_id,))
        raw.execute(
            "INSERT INTO recovery_journal(request_id, seq, event_code, occurred_at)"
            " VALUES(?, ?, 'switching', '2026-12-17T12:00:00Z')",
            (request_id, 99),
        )
    with pytest.raises(SystemRecoveryError) as post_event:
        control.get_request_fence(request_id)
    assert post_event.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    with _raw(config) as raw:
        raw.execute("DELETE FROM recovery_journal WHERE request_id = ? AND seq = 99", (request_id,))
        raw.execute(
            "INSERT INTO recovery_journal(request_id, seq, event_code, occurred_at)"
            " VALUES(?, ?, 'fence_committed', '2026-12-17T12:00:00Z')",
            (request_id, 100),
        )
    with pytest.raises(SystemRecoveryError) as committed_journal:
        control.get_request_fence(request_id)
    assert committed_journal.value.code == HISTORY_UNAVAILABLE
    with _raw(config) as raw:
        raw.execute("DELETE FROM recovery_journal WHERE request_id = ?", (request_id,))
    with pytest.raises(SystemRecoveryError) as empty_journal:
        control.get_request_fence(request_id)
    assert empty_journal.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    control.close()


@pytest.mark.integration
def test_should_refuse_journal_phase_and_time_contradictions_for_stored_evidence(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "1a" + "0" * 30
    _stage_request(control, _actor(snapshot.generation), request_id)
    _fence_with_provider(config, clock, request_id)
    with _raw(config) as raw:
        raw.execute(
            "UPDATE recovery_request_fence SET committed_at = '2026-12-18T00:00:00Z' WHERE request_id = ?",
            (request_id,),
        )
    with pytest.raises(SystemRecoveryError) as time_mismatch:
        control.get_request_fence(request_id)
    assert time_mismatch.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    with _raw(config) as raw:
        raw.execute(
            "UPDATE recovery_request_fence SET committed_at = 'not-a-time' WHERE request_id = ?",
            (request_id,),
        )
    with pytest.raises(SystemRecoveryError):
        control.get_request_fence(request_id)
    with _raw(config) as raw:
        raw.execute(
            "UPDATE recovery_request_fence SET committed_at = '2026-12-17T12:00:00Z' WHERE request_id = ?",
            (request_id,),
        )
        raw.execute(
            "INSERT INTO recovery_journal(request_id, seq, event_code, occurred_at)"
            " VALUES(?, ?, 'completed', '2026-12-17T12:00:00Z')",
            (request_id, 99),
        )
    with pytest.raises(SystemRecoveryError) as future_event:
        control.get_request_fence(request_id)
    assert future_event.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    with _raw(config) as raw:
        raw.execute("DELETE FROM recovery_journal WHERE request_id = ? AND seq = 99", (request_id,))
        raw.execute(
            "UPDATE recovery_journal SET event_code = 'unknown_event' WHERE request_id = ? AND event_code = 'accepted'",
            (request_id,),
        )
    with pytest.raises(SystemRecoveryError) as unknown_event:
        control.get_request_fence(request_id)
    assert unknown_event.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    control.close()


# --- storage validation / bindings ----------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize(
    "mutation",
    [
        "UPDATE recovery_request_fence SET installation_id = ? WHERE request_id = ?",
        "UPDATE recovery_request_fence SET control_id = ? WHERE request_id = ?",
    ],
)
def test_should_reject_evidence_with_wrong_install_or_control_binding(tmp_path: Path, mutation: str) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "2a" + "0" * 30
    _stage_request(control, _actor(snapshot.generation), request_id)
    _fence_with_provider(config, clock, request_id)
    with _raw(config) as raw:
        raw.execute(mutation, ("9" * 32, request_id))
    with pytest.raises(SystemRecoveryError) as invalid:
        control.get_request_fence(request_id)
    assert invalid.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    assert "9" * 32 not in invalid.value.detail
    control.close()


@pytest.mark.integration
def test_should_reject_invalid_stored_evidence_fields_relations_and_active_generation(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "3a" + "0" * 30
    _stage_request(control, _actor(snapshot.generation), request_id)
    fenced = _fence_with_provider(config, clock, request_id)
    with _raw(config) as raw:
        raw.execute("PRAGMA ignore_check_constraints = ON")
        raw.execute(
            "UPDATE recovery_request_fence SET pre_generation = ? WHERE request_id = ?",
            ("1" * 64, request_id),
        )
    with pytest.raises(SystemRecoveryError):
        control.get_request_fence(request_id)
    with _raw(config) as raw:
        raw.execute(
            "UPDATE recovery_request_fence SET pre_generation = ?, pre_counter = 0, post_counter = 1"
            " WHERE request_id = ?",
            (snapshot.generation, request_id),
        )
        raw.execute("PRAGMA ignore_check_constraints = ON")
        raw.execute(
            "UPDATE recovery_request_fence SET post_counter = 2, post_generation = ? WHERE request_id = ?",
            ("2" * 64, request_id),
        )
    with pytest.raises(SystemRecoveryError) as relation:
        control.get_request_fence(request_id)
    assert relation.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    with _raw(config) as raw:
        raw.execute(
            "UPDATE recovery_request_fence SET pre_counter = 0, post_counter = 1, post_generation = ?"
            " WHERE request_id = ?",
            (fenced.generation, request_id),
        )
        raw.execute("UPDATE recovery_generation SET active_counter = 0 WHERE id = 1")
    with pytest.raises(SystemRecoveryError) as behind:
        control.get_request_fence(request_id)
    assert behind.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    with _raw(config) as raw:
        raw.execute(
            "UPDATE recovery_generation SET active_counter = 1, active_generation = ? WHERE id = 1", ("8" * 64,)
        )
    with pytest.raises(SystemRecoveryError) as wrong_active:
        control.get_request_fence(request_id)
    assert wrong_active.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    with _raw(config) as raw:
        raw.execute(
            "UPDATE recovery_generation SET active_counter = 5, active_generation = ? WHERE id = 1", ("7" * 64,)
        )
    evidence = control.get_request_fence(request_id)
    assert evidence is not None and evidence.post_generation == fenced.generation
    with _raw(config) as raw:
        raw.execute(
            "UPDATE recovery_generation SET active_counter = 1, active_generation = ? WHERE id = 1",
            (fenced.generation,),
        )
        raw.execute("PRAGMA ignore_check_constraints = ON")
        raw.execute(
            "UPDATE recovery_request_fence SET post_generation = pre_generation WHERE request_id = ?",
            (request_id,),
        )
    with pytest.raises(SystemRecoveryError):
        control.get_request_fence(request_id)
    control.close()


@pytest.mark.integration
def test_should_reject_evidence_row_with_pre_phase_same_pending_or_orphan_request(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "4a" + "0" * 30
    _stage_request(control, _actor(snapshot.generation), request_id)
    _fence_with_provider(config, clock, request_id)
    with _raw(config) as raw:
        raw.execute("UPDATE recovery_request SET phase = 'staged_verified' WHERE request_id = ?", (request_id,))
    with pytest.raises(SystemRecoveryError) as pre_phase:
        control.get_request_fence(request_id)
    assert pre_phase.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    with _raw(config) as raw:
        raw.execute("UPDATE recovery_request SET phase = 'auth_fenced' WHERE request_id = ?", (request_id,))
        raw.execute(
            "UPDATE recovery_generation SET prepared_generation = ?, prepared_counter = 2,"
            " prepared_at = '2026-12-17T12:00:00Z', prepared_request_id = ? WHERE id = 1",
            ("6" * 64, request_id),
        )
    with pytest.raises(SystemRecoveryError) as same_pending:
        control.get_request_fence(request_id)
    assert same_pending.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    with _raw(config) as raw:
        raw.execute(
            "UPDATE recovery_generation SET prepared_generation = NULL, prepared_counter = NULL,"
            " prepared_at = NULL, prepared_request_id = NULL WHERE id = 1"
        )
        raw.execute("DELETE FROM recovery_request WHERE request_id = ?", (request_id,))
    with pytest.raises(SystemRecoveryError) as orphan:
        control.get_request_fence(request_id)
    assert orphan.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    with pytest.raises(SystemRecoveryError) as missing:
        control.get_request_fence("5" * 32)
    assert missing.value.code == "SYSTEM_RECOVERY_NOT_FOUND"
    control.close()


@pytest.mark.integration
def test_should_not_invalidate_older_evidence_for_other_request_pending_prepare(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_a = "6a" + "0" * 30
    _stage_request(control, _actor(snapshot.generation), request_a)
    fenced_a = _fence_with_provider(config, clock, request_a)
    evidence_a = control.get_request_fence(request_a)
    _complete_request(control, request_a)
    request_b = "7a" + "0" * 30
    _stage_request(control, _actor(fenced_a.generation, user_id=2, username="admin-b"), request_b)
    control.prepare_generation_fence(request_id=request_b)
    with pytest.raises(SystemRecoveryError) as pending_b:
        control.get_request_fence(request_b)
    assert pending_b.value.code == "SYSTEM_RECOVERY_OUTCOME_UNKNOWN"
    assert control.get_request_fence(request_a) == evidence_a
    control.close()


@pytest.mark.integration
def test_should_refuse_wrong_request_fence_table_or_index_shape_without_healing(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "8a" + "0" * 30
    _stage_request(control, _actor(snapshot.generation), request_id)
    with _raw(config) as raw:
        raw.execute("DROP TABLE recovery_request_fence")
        raw.execute("CREATE TABLE recovery_request_fence (request_id TEXT PRIMARY KEY)")
    with pytest.raises(SystemRecoveryError) as wrong_table:
        control.get_request_fence(request_id)
    assert wrong_table.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    with _raw(config) as raw:
        sql = raw.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'recovery_request_fence'"
        ).fetchone()["sql"]
        assert sql == "CREATE TABLE recovery_request_fence (request_id TEXT PRIMARY KEY)"
        raw.execute("DROP TABLE recovery_request_fence")
        raw.execute("CREATE INDEX recovery_request_fence ON recovery_request(phase)")
    with pytest.raises(SystemRecoveryError) as wrong_index:
        control.get_request_fence(request_id)
    assert wrong_index.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    with _raw(config) as raw:
        assert (
            raw.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'recovery_request_fence'"
            ).fetchone()
            is None
        )
    with pytest.raises(SystemRecoveryError) as fence_write:
        _fence_with_provider(config, clock, request_id)
    assert fence_write.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    _install, pending = control.read_install_and_generation()
    assert pending.active_counter == 0 and pending.prepared_request_id == request_id
    assert generation.inspect_installation(config).pending_fence == "marker_advanced"
    control.close()


@pytest.mark.integration
def test_should_refuse_extra_index_on_canonical_request_fence_table(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "9a" + "0" * 30
    _stage_request(control, _actor(snapshot.generation), request_id)
    _fence_with_provider(config, clock, request_id)
    evidence = control.get_request_fence(request_id)
    assert evidence is not None
    with _raw(config) as raw:
        raw.execute("CREATE INDEX extra_fence_idx ON recovery_request_fence(pre_counter)")
    with pytest.raises(SystemRecoveryError) as extra_index:
        control.get_request_fence(request_id)
    assert extra_index.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    with _raw(config) as raw:
        raw.execute("DROP INDEX extra_fence_idx")
    assert control.get_request_fence(request_id) == evidence
    control.close()


@pytest.mark.integration
def test_should_refuse_rewound_post_counter_and_keep_prepared_marker_state(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_a = "aa" + "0" * 30
    _stage_request(control, _actor(snapshot.generation), request_a)
    fenced_a = _fence_with_provider(config, clock, request_a)
    _complete_request(control, request_a)
    evidence_a = control.get_request_fence(request_a)
    request_b = "bb" + "0" * 30
    _stage_request(control, _actor(fenced_a.generation, user_id=2, username="admin-b"), request_b)
    with _raw(config) as raw:
        raw.execute("UPDATE recovery_generation SET active_counter = 0 WHERE id = 1")
    prepared = control.prepare_generation_fence(request_id=request_b)
    assert prepared.counter == 1
    assert generation.inspect_installation(config).pending_fence == "marker_advanced"
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    try:
        with pytest.raises(SystemRecoveryError) as conflict:
            provider.load()
        assert conflict.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
        with pytest.raises(SystemRecoveryError) as repeated:
            provider.load()
        assert repeated.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    finally:
        provider.close()
    assert generation.inspect_installation(config).pending_fence == "marker_advanced"
    _install, pending = control.read_install_and_generation()
    assert pending.active_counter == 0 and pending.prepared_counter == 1
    assert pending.prepared_request_id == request_b
    assert control.get_request(request_b).phase == "staged_verified"
    assert _evidence_rows(config) == [
        (
            request_a,
            snapshot.installation_id,
            snapshot.control_id,
            0,
            snapshot.generation,
            1,
            fenced_a.generation,
            evidence_a.committed_at,
        )
    ]
    with pytest.raises(SystemRecoveryError) as behind:
        control.get_request_fence(request_a)
    assert behind.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    with pytest.raises(SystemRecoveryError) as pending_unknown:
        control.get_request_fence(request_b)
    assert pending_unknown.value.code == "SYSTEM_RECOVERY_OUTCOME_UNKNOWN"
    control.close()


@pytest.mark.integration
def test_should_complete_request_fence_exactly_once_across_two_connections(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "cc" + "0" * 30
    _stage_request(control, _actor(snapshot.generation), request_id)
    prepared = control.prepare_generation_fence(request_id=request_id)
    barrier = threading.Barrier(2)
    results: list[object] = []
    errors: list[str] = []

    def complete() -> None:
        attempt = SystemRecoveryControl(config, clock=clock)
        try:
            barrier.wait()
            results.append(
                attempt.complete_generation_fence(
                    expected_counter=prepared.counter,
                    expected_generation=prepared.generation,
                )
            )
        except SystemRecoveryError as exc:
            errors.append(exc.code)
        finally:
            attempt.close()

    threads = [threading.Thread(target=complete) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) == 1, errors
    assert len(errors) == 1 and errors[0] == "SYSTEM_RECOVERY_STALE_STATE"
    assert len(_evidence_rows(config)) == 1
    codes = _journal_codes(control, request_id)
    assert codes.count("fence_committed") == 1 and codes.count("auth_fenced") == 1
    assert control.get_request(request_id).phase == "auth_fenced"
    evidence = control.get_request_fence(request_id)
    assert evidence is not None and evidence.post_generation == prepared.generation
    control.close()


@pytest.mark.integration
def test_should_enforce_request_fence_schema_constraints_and_restrict_request_deletes(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_a = "dd" + "0" * 30
    _stage_request(control, _actor(snapshot.generation), request_a)
    fenced_a = _fence_with_provider(config, clock, request_a)
    _complete_request(control, request_a)
    request_b = "ee" + "0" * 30
    _stage_request(control, _actor(fenced_a.generation, user_id=2, username="admin-b"), request_b)
    valid_b = (
        request_b,
        snapshot.installation_id,
        snapshot.control_id,
        1,
        fenced_a.generation,
        2,
        "2" * 64,
        "2026-12-17T12:00:00Z",
    )
    with _raw(config) as raw:
        raw.execute("PRAGMA foreign_keys = ON")
        insert = (
            "INSERT INTO recovery_request_fence(request_id,installation_id,control_id,"
            "pre_counter,pre_generation,post_counter,post_generation,committed_at)"
            " VALUES(?,?,?,?,?,?,?,?)"
        )
        for bad in (
            (request_a, *valid_b[1:]),  # duplicate request id
            (request_b, "A" * 32, *valid_b[2:]),  # uppercase install id
            (request_b, *valid_b[1:5], 3, valid_b[6], valid_b[7]),  # post != pre + 1
            (request_b, *valid_b[1:3], -1, valid_b[4], 0, valid_b[6], valid_b[7]),  # zero post
            (request_b, *valid_b[1:6], valid_b[4], valid_b[7]),  # same pre/post generation
            (request_b, *valid_b[1:4], "z" * 64, *valid_b[5:]),  # non-hex generation
            (request_b, *valid_b[1:7], ""),  # empty committed_at
            (request_b, *valid_b[1:7], "x" * 65),  # oversized committed_at
            (request_b, *valid_b[1:3], "not-int", *valid_b[4:]),  # text counter
            (None, *valid_b[1:]),  # null request id
        ):
            with pytest.raises(sqlite3.IntegrityError):
                raw.execute(insert, bad)
        raw.execute(insert, valid_b)
        raw.execute("DELETE FROM recovery_request_fence WHERE request_id = ?", (request_b,))
        with pytest.raises(sqlite3.IntegrityError):
            raw.execute(
                insert,
                (valid_b[0], valid_b[1], valid_b[2], 0, snapshot.generation, 1, "3" * 64, valid_b[7]),
            )
        with pytest.raises(sqlite3.IntegrityError):
            raw.execute(
                insert,
                (valid_b[0], valid_b[1], valid_b[2], 1, snapshot.generation, 2, fenced_a.generation, valid_b[7]),
            )
        with pytest.raises(sqlite3.IntegrityError):
            raw.execute(
                insert,
                ("f" * 32, valid_b[1], valid_b[2], 2, fenced_a.generation, 3, "5" * 64, valid_b[7]),
            )
        with pytest.raises(sqlite3.IntegrityError):
            raw.execute("DELETE FROM recovery_request WHERE request_id = ?", (request_a,))
        assert (
            raw.execute(
                "SELECT COUNT(*) AS n FROM recovery_request_fence WHERE request_id = ?", (request_a,)
            ).fetchone()["n"]
            == 1
        )
    control.close()


# --- target proof accessor / read purity ----------------------------------


@pytest.mark.integration
def test_should_return_exact_stored_target_proof_metadata_without_widening_request_views(tmp_path: Path) -> None:
    _config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "fa" + "0" * 30
    publication = _publish(control, _actor(snapshot.generation), target_id=request_id)
    control.accept_request(
        _actor(snapshot.generation),
        **_accept_kwargs(publication, request_id=request_id, target_id=request_id),
    )
    proof = control.get_request_target_proof(request_id)
    assert isinstance(proof, TargetAdminProof)
    assert proof == _proof()
    view = control.get_request(request_id)
    assert not hasattr(view, "target_admin_user_id")
    assert not hasattr(view, "proof")
    page = control.list_requests(limit=10)
    assert page.total == 1 and not hasattr(page.items[0], "proof")
    with pytest.raises(SystemRecoveryError) as missing:
        control.get_request_target_proof("1" * 32)
    assert missing.value.code == "SYSTEM_RECOVERY_NOT_FOUND"
    with pytest.raises(SystemRecoveryError) as invalid_id:
        control.get_request_target_proof("not-hex")
    assert invalid_id.value.code == "SYSTEM_RECOVERY_INVALID_INPUT"
    control.close()
    with pytest.raises(SystemRecoveryError) as closed:
        control.get_request_target_proof(request_id)
    assert closed.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"


@pytest.mark.integration
@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("target_admin_user_id", 0),
        ("target_admin_user_id", "abc"),
        ("target_admin_user_id", 7.5),
        ("target_admin_username", ""),
        ("target_admin_username", "x" * 151),
        ("target_admin_username", b"bytes"),
        ("proof_verified_at", ""),
        ("proof_verified_at", "not-a-time"),
        ("proof_verified_at", 123),
    ],
)
def test_should_reject_corrupt_target_proof_fields_without_echoing_values(tmp_path: Path, column: str, value) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "fb" + "0" * 30
    publication = _publish(control, _actor(snapshot.generation), target_id=request_id)
    control.accept_request(
        _actor(snapshot.generation),
        **_accept_kwargs(publication, request_id=request_id, target_id=request_id),
    )
    with _raw(config) as raw:
        raw.execute(f"UPDATE recovery_request SET {column} = ? WHERE request_id = ?", (value, request_id))
    with pytest.raises(SystemRecoveryError) as corrupt:
        control.get_request_target_proof(request_id)
    assert corrupt.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    if isinstance(value, str) and len(value) > 3:
        assert value not in corrupt.value.detail
    control.close()


@pytest.mark.integration
def test_should_keep_fence_and_proof_reads_select_only_and_never_create_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "fc" + "0" * 30
    _stage_request(control, _actor(snapshot.generation), request_id)
    _fence_with_provider(config, clock, request_id)
    statements: list[str] = []
    real_connect = recovery_control.sqlite3.connect

    def capture(database, *args, **kwargs):
        connection = real_connect(database, *args, **kwargs)
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(recovery_control.sqlite3, "connect", capture)
    assert control.get_request_fence(request_id) is not None
    assert control.get_request_target_proof(request_id) == _proof()
    data_statements = [
        statement.strip()
        for statement in statements
        if statement.strip()
        and not statement.strip().upper().startswith(("PRAGMA", "BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT", "RELEASE"))
    ]
    assert data_statements
    assert all(statement.upper().startswith("SELECT") for statement in data_statements)
    control.close()


# --- reserved schema object type / read purity ----------------------------


@pytest.mark.integration
def test_should_reject_same_name_view_for_staged_request_and_fail_closed_without_mutating_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "1b" + "0" * 30
    _stage_request(control, _actor(snapshot.generation), request_id)
    with _raw(config) as raw:
        raw.execute("DROP TABLE recovery_request_fence")
        raw.execute("CREATE VIEW recovery_request_fence AS SELECT 1 AS synthetic")
    schema_before = _schema_rows(config)
    request_before, journal_before = _request_and_journal_rows(config, request_id)
    assert any(row[0] == "view" and row[1] == "recovery_request_fence" for row in schema_before)
    statements: list[str] = []
    real_connect = recovery_control.sqlite3.connect

    def capture(database, *args, **kwargs):
        connection = real_connect(database, *args, **kwargs)
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(recovery_control.sqlite3, "connect", capture)
    try:
        with pytest.raises(SystemRecoveryError) as staged:
            control.get_request_fence(request_id)
        assert staged.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
        with pytest.raises(SystemRecoveryError) as unknown:
            control.get_request_fence("9" * 32)
        assert unknown.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    finally:
        monkeypatch.setattr(recovery_control.sqlite3, "connect", real_connect)
    assert _schema_rows(config) == schema_before
    assert _request_and_journal_rows(config, request_id) == (request_before, journal_before)
    data_statements = [
        statement.strip()
        for statement in statements
        if statement.strip()
        and not statement.strip().upper().startswith(("PRAGMA", "BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT", "RELEASE"))
    ]
    assert data_statements
    assert all(statement.upper().startswith("SELECT") for statement in data_statements)
    assert not any("FROM RECOVERY_REQUEST_FENCE" in statement.upper() for statement in data_statements)
    with pytest.raises(SystemRecoveryError) as write_invalid:
        _fence_with_provider(config, clock, request_id)
    assert write_invalid.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    assert _schema_rows(config) == schema_before
    assert control.get_request(request_id).phase == "staged_verified"
    codes = _journal_codes(control, request_id)
    assert "fence_prepared" in codes
    assert "fence_committed" not in codes and "auth_fenced" not in codes
    control.close()


@pytest.mark.integration
def test_should_reject_same_name_view_after_commit_as_storage_invalid_not_history_unavailable(
    tmp_path: Path,
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "2b" + "0" * 30
    _stage_request(control, _actor(snapshot.generation), request_id)
    _fence_with_provider(config, clock, request_id)
    assert control.get_request(request_id).phase == "auth_fenced"
    with _raw(config) as raw:
        raw.execute("DROP TABLE recovery_request_fence")
        raw.execute("CREATE VIEW recovery_request_fence AS SELECT 1 AS synthetic")
    schema_before = _schema_rows(config)
    request_before, journal_before = _request_and_journal_rows(config, request_id)
    with pytest.raises(SystemRecoveryError) as invalid:
        control.get_request_fence(request_id)
    assert invalid.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    assert _schema_rows(config) == schema_before
    assert _request_and_journal_rows(config, request_id) == (request_before, journal_before)
    control.close()


@pytest.mark.integration
def test_should_keep_genuine_absent_legacy_fence_reads_non_mutating(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "3b" + "0" * 30
    _stage_request(control, _actor(snapshot.generation), request_id)
    assert control.get_request_fence(request_id) is None
    with _raw(config) as raw:
        raw.execute("DROP TABLE recovery_request_fence")
    schema_before = _schema_rows(config)
    assert schema_before and all(row[1] != "recovery_request_fence" for row in schema_before)
    assert control.get_request_fence(request_id) is None
    assert _schema_rows(config) == schema_before
    _fence_with_provider(config, clock, request_id)
    with _raw(config) as raw:
        raw.execute("DROP TABLE recovery_request_fence")
    schema_after_drop = _schema_rows(config)
    with pytest.raises(SystemRecoveryError) as unavailable:
        control.get_request_fence(request_id)
    assert unavailable.value.code == HISTORY_UNAVAILABLE
    assert _schema_rows(config) == schema_after_drop
    control.close()


@pytest.mark.integration
def test_should_preserve_valid_trigger_filtering_when_reading_committed_fence(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "4b" + "0" * 30
    _stage_request(control, _actor(snapshot.generation), request_id)
    _fence_with_provider(config, clock, request_id)
    evidence = control.get_request_fence(request_id)
    assert evidence is not None
    with _raw(config) as raw:
        raw.execute("CREATE TRIGGER fence_audit AFTER UPDATE ON recovery_request_fence BEGIN SELECT 1; END")
    assert control.get_request_fence(request_id) == evidence
    with _raw(config) as raw:
        assert (
            raw.execute("SELECT 1 FROM sqlite_master WHERE type = 'trigger' AND name = 'fence_audit'").fetchone()
            is not None
        )
    control.close()


# --- identifier-equivalent reserved fence object case variants -------------

_CASE_VARIANT_FENCE_NAMES = ("RECOVERY_REQUEST_FENCE", "Recovery_Request_Fence")
_FENCE_OBJECT_KINDS = ("view", "malformed_table", "wrong_table_index")


def _replace_fence_with_variant(config, object_name: str, object_kind: str) -> None:
    with _raw(config) as raw:
        raw.execute("DROP TABLE recovery_request_fence")
        if object_kind == "view":
            raw.execute(
                f"CREATE VIEW {object_name} AS SELECT"
                " '11111111111111111111111111111111' AS request_id,"
                " '22222222222222222222222222222222' AS installation_id,"
                " '33333333333333333333333333333333' AS control_id,"
                " 0 AS pre_counter,"
                " '4444444444444444444444444444444444444444444444444444444444444444' AS pre_generation,"
                " 1 AS post_counter,"
                " '5555555555555555555555555555555555555555555555555555555555555555' AS post_generation,"
                " '2026-12-17T12:00:00Z' AS committed_at"
            )
        elif object_kind == "malformed_table":
            raw.execute(f"CREATE TABLE {object_name} (request_id TEXT PRIMARY KEY)")
        else:
            raw.execute(f"CREATE INDEX {object_name} ON recovery_request(phase)")


@contextmanager
def _capture_data_statements(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    statements: list[str] = []
    real_connect = recovery_control.sqlite3.connect

    def capture(database, *args, **kwargs):
        connection = real_connect(database, *args, **kwargs)
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(recovery_control.sqlite3, "connect", capture)
    try:
        yield statements
    finally:
        monkeypatch.setattr(recovery_control.sqlite3, "connect", real_connect)


def _assert_read_purity(
    config,
    schema_before: list[tuple],
    request_id: str,
    request_before: tuple,
    journal_before: list[tuple],
    statements: list[str],
) -> None:
    assert _schema_rows(config) == schema_before
    assert _request_and_journal_rows(config, request_id) == (request_before, journal_before)
    data_statements = [
        statement.strip()
        for statement in statements
        if statement.strip()
        and not statement.strip().upper().startswith(("PRAGMA", "BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT", "RELEASE"))
    ]
    assert data_statements
    assert all(statement.upper().startswith("SELECT") for statement in data_statements)
    assert not any("FROM RECOVERY_REQUEST_FENCE" in statement.upper() for statement in data_statements)


@pytest.mark.integration
@pytest.mark.parametrize("object_name", _CASE_VARIANT_FENCE_NAMES)
@pytest.mark.parametrize("object_kind", _FENCE_OBJECT_KINDS)
def test_should_reject_case_variant_fence_object_before_fence_without_mutating_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    object_name: str,
    object_kind: str,
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "c1" + "0" * 30
    _stage_request(control, _actor(snapshot.generation), request_id)
    _replace_fence_with_variant(config, object_name, object_kind)
    schema_before = _schema_rows(config)
    request_before, journal_before = _request_and_journal_rows(config, request_id)
    with _capture_data_statements(monkeypatch) as statements:
        with pytest.raises(SystemRecoveryError) as staged:
            control.get_request_fence(request_id)
        assert staged.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
        with pytest.raises(SystemRecoveryError) as unknown:
            control.get_request_fence("9" * 32)
        assert unknown.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    _assert_read_purity(config, schema_before, request_id, request_before, journal_before, statements)
    with pytest.raises(SystemRecoveryError) as write_invalid:
        _fence_with_provider(config, clock, request_id)
    assert write_invalid.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    assert _schema_rows(config) == schema_before
    assert control.get_request(request_id).phase == "staged_verified"
    codes = _journal_codes(control, request_id)
    assert "fence_prepared" in codes
    assert "fence_committed" not in codes and "auth_fenced" not in codes
    control.close()


@pytest.mark.integration
@pytest.mark.parametrize("object_name", _CASE_VARIANT_FENCE_NAMES)
@pytest.mark.parametrize("object_kind", _FENCE_OBJECT_KINDS)
def test_should_reject_case_variant_fence_object_after_commit_as_storage_invalid(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    object_name: str,
    object_kind: str,
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "d1" + "0" * 30
    _stage_request(control, _actor(snapshot.generation), request_id)
    _fence_with_provider(config, clock, request_id)
    assert control.get_request(request_id).phase == "auth_fenced"
    _replace_fence_with_variant(config, object_name, object_kind)
    schema_before = _schema_rows(config)
    request_before, journal_before = _request_and_journal_rows(config, request_id)
    with _capture_data_statements(monkeypatch) as statements:
        with pytest.raises(SystemRecoveryError) as invalid:
            control.get_request_fence(request_id)
        assert invalid.value.code == "SYSTEM_RECOVERY_STORAGE_INVALID"
    _assert_read_purity(config, schema_before, request_id, request_before, journal_before, statements)
    control.close()


@pytest.mark.integration
def test_should_keep_canonical_fence_schema_and_ignore_other_case_variant_objects(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "e1" + "0" * 30
    _stage_request(control, _actor(snapshot.generation), request_id)
    with _raw(config) as raw:
        raw.execute("CREATE TABLE RECOVERY_REQUEST_FENCE_ARCHIVE (id TEXT)")
        raw.execute("CREATE INDEX Recovery_Request_Fence_Note ON recovery_request(phase)")
    assert control.get_request_fence(request_id) is None
    _fence_with_provider(config, clock, request_id)
    evidence = control.get_request_fence(request_id)
    assert evidence is not None
    assert evidence.request_id == request_id
    with _raw(config) as raw:
        assert raw.execute("SELECT COUNT(*) AS n FROM recovery_request_fence").fetchone()["n"] == 1
    control.close()
