"""C8 A2b-A: additive protection artifact registry, idempotency and unavailability."""

from __future__ import annotations

import dataclasses
import hashlib
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pytest

from src.services import system_recovery_control as recovery_control
from src.services import system_recovery_generation as generation
from src.services import system_recovery_types as recovery_types
from src.services.system_recovery_control import SystemRecoveryControl, probe_control
from src.services.system_recovery_errors import SystemRecoveryError
from src.services.system_recovery_types import (
    MAX_PROJECTION_PAGE,
    MAX_RETENTION_PAIRS,
    MAX_STORED_PAIRS,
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

GOLDEN_ID = "ec3d36670453f53f82f742e83e93375b"
STORAGE_INVALID = "SYSTEM_RECOVERY_STORAGE_INVALID"
INVALID_INPUT = "SYSTEM_RECOVERY_INVALID_INPUT"
STALE_STATE = "SYSTEM_RECOVERY_STALE_STATE"
REQUEST_CONFLICT = "SYSTEM_RECOVERY_REQUEST_CONFLICT"
OUTCOME_UNKNOWN = "SYSTEM_RECOVERY_OUTCOME_UNKNOWN"
NOT_FOUND = "SYSTEM_RECOVERY_NOT_FOUND"
GENERATION_MISMATCH = "SYSTEM_RECOVERY_GENERATION_MISMATCH"
NOT_INITIALIZED = "SYSTEM_RECOVERY_NOT_INITIALIZED"
RETAINED_LIMIT = "SYSTEM_RECOVERY_RETAINED_LIMIT"
MAX_FENCE_COUNTER = 9223372036854775806
MAX_DB_BYTES = 8 * 1024 * 1024 * 1024
MAX_SET_BYTES = 16 * 1024 * 1024 * 1024
MAX_MANIFEST_BYTES = 16 * 1024 * 1024
MAX_FILES = 100000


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


def _actor(generation_id: str, *, user_id: int = 1, username: str = "admin") -> RecoveryActor:
    return RecoveryActor(user_id=user_id, username=username, auth_version=3, generation=generation_id)


def _proof() -> TargetAdminProof:
    return TargetAdminProof(
        target_user_id=7,
        target_username="backup-admin",
        verified_at="2026-12-17T12:00:00Z",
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


def _accept(control: SystemRecoveryControl, actor: RecoveryActor, *, request_id: str):
    publication = _publish(control, actor, target_id=request_id)
    return control.accept_request(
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


def _quiescent_request(control: SystemRecoveryControl, actor: RecoveryActor, request_id: str):
    accepted = _accept(control, actor, request_id=request_id)
    for phase in ("admission_closed", "quiescent"):
        control.transition_request(request_id, to_phase=phase)
    return accepted


def _retained_pair_request(control: SystemRecoveryControl, actor: RecoveryActor, request_id: str):
    _accept(control, actor, request_id=request_id)
    pair = control.record_retained_pair(request_id)
    control.transition_request(request_id, to_phase="aborted_before_switch")
    return pair


def _plan(kind: str, plan_id: str) -> ActivationPlanDescriptor:
    return ActivationPlanDescriptor(
        plan_kind=kind,
        plan_id=plan_id,
        plan_sha256="a" * 64,
        byte_length=1024,
        binding_digest="b" * 64,
    )


def _metadata(base_protection_id: str, **overrides) -> dict:
    values = {
        "protection_id": base_protection_id,
        "manifest_sha256": "d" * 64,
        "database_bytes": 1024,
        "file_count": 2,
        "total_bytes": 4096,
        "stored_bytes": 4608,
    }
    values.update(overrides)
    return values


def _expected_id(snapshot, request_id: str, *, counter: int | None = None) -> str:
    payload = {
        "v": 1,
        "kind": "protection",
        "request_id": request_id,
        "installation_id": snapshot.installation_id,
        "control_id": snapshot.control_id,
        "generation": snapshot.generation,
        "counter": snapshot.counter if counter is None else counter,
    }
    return hashlib.sha256(recovery_types.canonical_bytes(payload)).hexdigest()[:32]


def _schema_rows(config) -> list[tuple]:
    with _raw(config) as raw:
        rows = raw.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name").fetchall()
    return [tuple(row) for row in rows]


def _journal_rows(config, request_id: str) -> list[tuple]:
    with _raw(config) as raw:
        rows = raw.execute(
            "SELECT seq, event_code, occurred_at FROM recovery_journal WHERE request_id = ? ORDER BY seq",
            (request_id,),
        ).fetchall()
    return [tuple(row) for row in rows]


def _request_rows(config, request_id: str) -> tuple:
    with _raw(config) as raw:
        row = raw.execute("SELECT * FROM recovery_request WHERE request_id = ?", (request_id,)).fetchone()
    assert row is not None
    return tuple(row)


def _artifact_rows(config) -> list[tuple]:
    with _raw(config) as raw:
        rows = raw.execute("SELECT * FROM recovery_protection_artifact ORDER BY request_id").fetchall()
    return [tuple(row) for row in rows]


def _pair_rows(config) -> list[tuple]:
    with _raw(config) as raw:
        rows = raw.execute("SELECT * FROM recovery_retained_pair ORDER BY pair_id").fetchall()
    return [tuple(row) for row in rows]


def _artifact_table_present(config) -> bool:
    with _raw(config) as raw:
        row = raw.execute(
            "SELECT 1 FROM sqlite_master WHERE type IN ('table','index','view')"
            " AND (name COLLATE NOCASE = 'recovery_protection_artifact'"
            " OR tbl_name COLLATE NOCASE = 'recovery_protection_artifact')"
        ).fetchone()
    return row is not None


def _complete_valid(control: SystemRecoveryControl, request_id: str, protection_id: str, **overrides):
    return control.complete_protection(request_id, **_metadata(protection_id, **overrides))


def _assert_register_refused_without_writes(config, control, request_id: str, expected_code: str) -> None:
    schema_before = _schema_rows(config)
    request_before = _request_rows(config, request_id)
    journal_before = _journal_rows(config, request_id)
    pairs_before = _pair_rows(config)
    with pytest.raises(SystemRecoveryError) as failure:
        control.register_protection_intent(request_id)
    assert failure.value.code == expected_code
    assert _schema_rows(config) == schema_before
    assert _request_rows(config, request_id) == request_before
    assert _journal_rows(config, request_id) == journal_before
    assert _pair_rows(config) == pairs_before


def _assert_complete_refused_without_writes(
    config, control, request_id: str, metadata: dict, expected_code: str
) -> None:
    schema_before = _schema_rows(config)
    request_before = _request_rows(config, request_id)
    journal_before = _journal_rows(config, request_id)
    pairs_before = _pair_rows(config)
    artifacts_before = _artifact_rows(config) if _artifact_table_present(config) else None
    with pytest.raises(SystemRecoveryError) as failure:
        control.complete_protection(request_id, **metadata)
    assert failure.value.code == expected_code
    assert _schema_rows(config) == schema_before
    assert _request_rows(config, request_id) == request_before
    assert _journal_rows(config, request_id) == journal_before
    assert _pair_rows(config) == pairs_before
    if artifacts_before is not None:
        assert _artifact_rows(config) == artifacts_before


# --- pure identity / DTO ---------------------------------------------------


@pytest.mark.integration
def test_should_derive_protection_id_with_golden_vector_and_dto_contract() -> None:
    derive = getattr(recovery_types, "derive_protection_id", None)
    assert derive is not None
    assert getattr(recovery_types, "ProtectionArtifact", None) is not None
    assert getattr(recovery_types, "ProtectionArtifactPage", None) is not None
    assert getattr(recovery_types, "PROTECTION_ARTIFACT_STATES", None) == frozenset({"intent", "verified"})
    arguments = {
        "request_id": "1" * 32,
        "installation_id": "2" * 32,
        "control_id": "3" * 32,
        "generation": "a" * 64,
        "counter": 7,
    }
    assert derive(**arguments) == GOLDEN_ID
    payload = {
        "v": 1,
        "kind": "protection",
        "request_id": "1" * 32,
        "installation_id": "2" * 32,
        "control_id": "3" * 32,
        "generation": "a" * 64,
        "counter": 7,
    }
    assert derive(**arguments) == hashlib.sha256(recovery_types.canonical_bytes(payload)).hexdigest()[:32]
    assert dataclasses.is_dataclass(recovery_types.ProtectionArtifact)
    assert recovery_types.ProtectionArtifact.__dataclass_params__.frozen
    assert recovery_types.ProtectionArtifactPage.__dataclass_params__.frozen


# --- register / pair / event -----------------------------------------------


@pytest.mark.integration
def test_should_register_intent_with_pair_event_and_server_derived_identity(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "1" * 32
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    assert not _artifact_table_present(config)
    before_probe = probe_control(config)
    assert not any(name.startswith("recovery_protection_artifact") for name in [r[1] for r in _schema_rows(config)])
    artifact = control.register_protection_intent(request_id)
    assert isinstance(artifact, recovery_types.ProtectionArtifact)
    assert artifact.state == "intent"
    assert artifact.request_id == request_id
    assert artifact.protection_id == _expected_id(snapshot, request_id)
    assert artifact.installation_id == snapshot.installation_id
    assert artifact.control_id == snapshot.control_id
    assert artifact.pre_counter == 0
    assert artifact.pre_generation == snapshot.generation
    assert artifact.manifest_sha256 is None and artifact.verified_at is None
    assert artifact.database_bytes is None and artifact.file_count is None
    assert artifact.total_bytes is None and artifact.stored_bytes is None
    assert artifact.created_at == "2026-12-17T12:00:00Z"
    assert len(artifact.pair_id) == 32
    with pytest.raises(dataclasses.FrozenInstanceError):
        artifact.state = "verified"
    pairs = control.list_retained_pairs(limit=10)
    assert pairs.total == 1
    pair = pairs.items[0]
    assert pair.pair_id == artifact.pair_id and pair.request_id == request_id
    assert pair.state == "incomplete" and pair.protection_id is None
    assert pair.old_generation_id is None and pair.activated_at is None
    assert pair.created_at == artifact.created_at
    entries = control.list_journal(request_id, limit=100).items
    assert [entry.event_code for entry in entries] == [
        "accepted",
        "admission_closed",
        "quiescent",
        "protection_started",
    ]
    starts = [entry for entry in entries if entry.event_code == "protection_started"]
    assert len(starts) == 1 and starts[0].occurred_at == artifact.created_at
    assert control.get_protection_artifact(request_id) == artifact
    page = control.list_protection_artifacts(limit=10)
    assert isinstance(page, recovery_types.ProtectionArtifactPage)
    assert page.items == (artifact,) and page.total == 1 and page.limit == 10
    assert control.count_retained_pairs_for_admission(request_id) == 0
    after_probe = probe_control(config)
    assert after_probe.present and after_probe.install is not None
    assert before_probe.install == after_probe.install
    assert generation.inspect_installation(config).state == "initialized"
    table_rows = [row for row in _schema_rows(config) if row[1] == "recovery_protection_artifact"]
    assert len(table_rows) == 1 and table_rows[0][0] == "table"
    columns = []
    with _raw(config) as raw:
        columns = [row["name"] for row in raw.execute("PRAGMA table_info(recovery_protection_artifact)")]
        indexes = sorted(
            row["name"]
            for row in raw.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='recovery_protection_artifact'"
            )
        )
    assert columns == [
        "protection_id",
        "request_id",
        "pair_id",
        "state",
        "installation_id",
        "control_id",
        "pre_counter",
        "pre_generation",
        "manifest_sha256",
        "database_bytes",
        "file_count",
        "total_bytes",
        "stored_bytes",
        "created_at",
        "verified_at",
    ]
    assert indexes == [
        "sqlite_autoindex_recovery_protection_artifact_1",
        "sqlite_autoindex_recovery_protection_artifact_2",
        "sqlite_autoindex_recovery_protection_artifact_3",
    ]
    clock.advance(30)
    assert control.get_protection_artifact(request_id) == artifact
    control.close()


@pytest.mark.integration
def test_should_allow_fourth_slot_and_admit_own_reservation_without_self_refusal(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    for index in range(1, MAX_RETENTION_PAIRS):
        _retained_pair_request(control, actor, f"{index:032x}")
    assert control.count_retained_pairs() == 3
    target = "a" * 32
    _quiescent_request(control, actor, target)
    artifact = control.register_protection_intent(target)
    assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
    assert artifact.pair_id in {pair.pair_id for pair in control.list_retained_pairs(limit=10).items}
    assert control.count_retained_pairs_for_admission(target) == 3
    pages = control.list_protection_artifacts(limit=MAX_PROJECTION_PAGE)
    assert pages.total == 1 and pages.limit == MAX_PROJECTION_PAGE
    control.close()


@pytest.mark.integration
def test_should_refuse_sixth_slot_before_table_pair_or_event_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    for index in range(1, MAX_STORED_PAIRS + 1):
        _accept(control, actor, request_id=f"{index:032x}")
        control.transition_request(f"{index:032x}", to_phase="aborted_before_switch")
    target = "a" * 32
    _quiescent_request(control, actor, target)
    for index in range(1, MAX_STORED_PAIRS + 1):
        control.record_retained_pair(f"{index:032x}")
    assert control.count_retained_pairs() == MAX_STORED_PAIRS
    assert not _artifact_table_present(config)
    with _capture_connect(monkeypatch) as statements:
        _assert_register_refused_without_writes(config, control, target, RETAINED_LIMIT)
    assert not any(
        token in statement.upper()
        for statement in statements
        for token in ("CREATE", "INSERT", "UPDATE", "DELETE", "ALTER", "DROP")
    )
    assert not _artifact_table_present(config)
    assert control.get_protection_artifact(target) is None
    assert control.list_protection_artifacts(limit=10).items == ()
    assert control.count_retained_pairs_for_admission(target) == MAX_STORED_PAIRS
    control.close()


@pytest.mark.integration
def test_should_refuse_fresh_registration_for_legacy_own_pair_without_adoption(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = "b" * 32
    _quiescent_request(control, actor, request_id)
    legacy = control.record_retained_pair(request_id)
    _assert_register_refused_without_writes(config, control, request_id, REQUEST_CONFLICT)
    assert not _artifact_table_present(config)
    assert control.get_protection_artifact(request_id) is None
    assert control.count_retained_pairs_for_admission(request_id) == 1
    activated = control.activate_retained_pair(legacy.pair_id, protection_id="c" * 32, old_generation_id="d" * 32)
    assert activated.state == "active"
    _assert_register_refused_without_writes(config, control, request_id, REQUEST_CONFLICT)
    assert not _artifact_table_present(config)
    assert control.count_retained_pairs_for_admission(request_id) == 1
    control.close()


# --- register guards --------------------------------------------------------


@pytest.mark.integration
def test_should_refuse_register_for_missing_owner_wrong_phase_and_terminal(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = "c" * 32
    _quiescent_request(control, actor, request_id)
    with _raw(config) as raw:
        raw.execute("DELETE FROM owner WHERE id = 1")
    _assert_register_refused_without_writes(config, control, request_id, STALE_STATE)
    assert not _artifact_table_present(config)

    second = "d" * 32
    _accept(control, actor, request_id=second)
    _assert_register_refused_without_writes(config, control, second, STALE_STATE)
    assert not _artifact_table_present(config)
    control.transition_request(second, to_phase="aborted_before_switch")

    third = "e" * 32
    _quiescent_request(control, actor, third)
    with _raw(config) as raw:
        raw.execute("UPDATE recovery_request SET phase = 'blocked', outcome = 'blocked' WHERE request_id = ?", (third,))
    _assert_register_refused_without_writes(config, control, third, STALE_STATE)
    assert not _artifact_table_present(config)
    control.close()


@pytest.mark.integration
def test_should_refuse_register_when_install_not_initialized_or_generation_mismatches(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = "f" * 32
    _quiescent_request(control, actor, request_id)
    schema_before = _schema_rows(config)
    journal_before = _journal_rows(config, request_id)
    with _raw(config) as raw:
        raw.execute("UPDATE recovery_generation SET active_generation = ? WHERE id = 1", ("9" * 64,))
    with pytest.raises(SystemRecoveryError) as mismatch:
        control.register_protection_intent(request_id)
    assert mismatch.value.code == GENERATION_MISMATCH
    assert _schema_rows(config) == schema_before
    assert _journal_rows(config, request_id) == journal_before
    assert not _artifact_table_present(config)
    with _raw(config) as raw:
        raw.execute("DELETE FROM recovery_install WHERE id = 1")
    with pytest.raises(SystemRecoveryError) as missing:
        control.register_protection_intent(request_id)
    assert missing.value.code == NOT_INITIALIZED
    assert not _artifact_table_present(config)
    control.close()


@pytest.mark.integration
def test_should_refuse_register_on_unbound_and_bound_pending_prepared_fields(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = "1" * 31 + "2"
    _quiescent_request(control, actor, request_id)
    control.prepare_generation_fence()
    _assert_register_refused_without_writes(config, control, request_id, STALE_STATE)
    assert not _artifact_table_present(config)
    control.abort_generation_fence()
    with _raw(config) as raw:
        raw.execute(
            "UPDATE recovery_generation SET prepared_generation = ?, prepared_counter = active_counter + 1,"
            " prepared_at = ?, prepared_request_id = ? WHERE id = 1",
            ("8" * 64, "2026-12-17T12:00:00Z", request_id),
        )
    _assert_register_refused_without_writes(config, control, request_id, STALE_STATE)
    assert not _artifact_table_present(config)
    control.close()


@pytest.mark.integration
def test_should_refuse_register_on_attempt_and_committed_fence_evidence(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = "1" * 31 + "3"
    _quiescent_request(control, actor, request_id)
    with _raw(config) as raw:
        raw.execute(
            "INSERT INTO recovery_attempt(request_id,attempt_no,process_instance_id,status,detail_code,"
            "started_at,deadline_at,finished_at) VALUES(?,?,?,'in_progress',NULL,?,?,NULL)",
            (request_id, 1, "a" * 32, "2026-12-17T12:00:00Z", "2026-12-17T12:10:00Z"),
        )
    _assert_register_refused_without_writes(config, control, request_id, STALE_STATE)
    with _raw(config) as raw:
        raw.execute("DELETE FROM recovery_attempt WHERE request_id = ?", (request_id,))
    control.transition_request(request_id, to_phase="aborted_before_switch")

    first = "1" * 31 + "4"
    _quiescent_request(control, actor, first)
    for phase in ("protection_verified", "staged_verified"):
        control.transition_request(first, to_phase=phase)
    control.record_activation_plan(first, _plan("target", "1" * 32))
    control.record_activation_plan(first, _plan("rollback", "2" * 32))
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    try:
        provider.load()
        provider.fence(request_id=first)
    finally:
        provider.close()
    for phase in ("switching", "verifying", "completed"):
        control.transition_request(first, to_phase=phase)
    current = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    try:
        current.load()
        after = current.snapshot()
    finally:
        current.close()
    second = "1" * 31 + "5"
    _quiescent_request(control, _actor(after.generation), second)
    with _raw(config) as raw:
        raw.execute(
            "INSERT INTO recovery_request_fence(request_id,installation_id,control_id,pre_counter,"
            "pre_generation,post_counter,post_generation,committed_at) VALUES(?,?,?,?,?,?,?,?)",
            (
                second,
                after.installation_id,
                after.control_id,
                after.counter,
                after.generation,
                after.counter + 1,
                "7" * 64,
                "2026-12-17T12:00:00Z",
            ),
        )
    _assert_register_refused_without_writes(config, control, second, STORAGE_INVALID)
    assert not _artifact_table_present(config)
    control.close()


@pytest.mark.integration
def test_should_refuse_register_when_request_generation_is_invalid(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "4" * 31 + "1"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    with _raw(config) as raw:
        raw.execute("UPDATE recovery_request SET generation = ? WHERE request_id = ?", ("X" * 64, request_id))
    _assert_register_refused_without_writes(config, control, request_id, STORAGE_INVALID)
    assert not _artifact_table_present(config)
    control.close()


@pytest.mark.integration
@pytest.mark.parametrize("event_code", ["fence_committed", "auth_fenced"])
def test_should_refuse_register_when_journal_has_committed_fence_evidence(tmp_path: Path, event_code: str) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "4" * 31 + "2"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    with _raw(config) as raw:
        raw.execute(
            "INSERT INTO recovery_journal(request_id,seq,event_code,occurred_at)"
            " VALUES(?, (SELECT MAX(seq) + 1 FROM recovery_journal WHERE request_id = ?), ?, ?)",
            (request_id, request_id, event_code, "2026-12-17T12:00:00Z"),
        )
    _assert_register_refused_without_writes(config, control, request_id, STORAGE_INVALID)
    assert not _artifact_table_present(config)
    control.close()


@pytest.mark.integration
def test_should_refuse_verified_retries_after_request_left_retry_phases(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "4" * 31 + "3"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    intent = control.register_protection_intent(request_id)
    verified = _complete_valid(control, request_id, intent.protection_id)
    with _raw(config) as raw:
        raw.execute(
            "UPDATE recovery_request SET phase = 'completed', outcome = 'completed' WHERE request_id = ?",
            (request_id,),
        )
    _assert_complete_refused_without_writes(config, control, request_id, _metadata(intent.protection_id), STALE_STATE)
    with pytest.raises(SystemRecoveryError) as retry:
        control.register_protection_intent(request_id)
    assert retry.value.code == STALE_STATE
    assert control.get_protection_artifact(request_id) == verified
    control.close()


@pytest.mark.integration
def test_should_refuse_admission_when_own_pair_binding_is_invalid(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "4" * 31 + "4"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    pair = control.record_retained_pair(request_id)
    with _raw(config) as raw:
        raw.execute(
            "UPDATE recovery_retained_pair SET state = 'active', protection_id = NULL,"
            " old_generation_id = NULL, activated_at = NULL WHERE pair_id = ?",
            (pair.pair_id,),
        )
    with pytest.raises(SystemRecoveryError) as failure:
        control.count_retained_pairs_for_admission(request_id)
    assert failure.value.code == STORAGE_INVALID
    assert not _artifact_table_present(config)
    control.close()


@pytest.mark.integration
def test_should_refuse_register_without_counter_headroom_and_accept_boundary(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = "1" * 31 + "6"
    _quiescent_request(control, actor, request_id)
    with _raw(config) as raw:
        raw.execute("UPDATE recovery_generation SET active_counter = ? WHERE id = 1", (MAX_FENCE_COUNTER,))
    _assert_register_refused_without_writes(config, control, request_id, STORAGE_INVALID)
    assert not _artifact_table_present(config)
    with _raw(config) as raw:
        raw.execute("UPDATE recovery_generation SET active_counter = ? WHERE id = 1", (MAX_FENCE_COUNTER - 1,))
    artifact = control.register_protection_intent(request_id)
    assert artifact.pre_counter == MAX_FENCE_COUNTER - 1
    assert artifact.protection_id == _expected_id(snapshot, request_id, counter=MAX_FENCE_COUNTER - 1)
    control.close()


# --- complete / idempotency ------------------------------------------------


@pytest.mark.integration
def test_should_complete_protection_atomically_with_verified_metadata_and_event(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "1" * 31 + "7"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    intent = control.register_protection_intent(request_id)
    clock.advance(5)
    verified = _complete_valid(control, request_id, intent.protection_id)
    assert isinstance(verified, recovery_types.ProtectionArtifact)
    assert verified.state == "verified"
    assert verified.protection_id == intent.protection_id
    assert verified.request_id == request_id and verified.pair_id == intent.pair_id
    assert verified.installation_id == intent.installation_id and verified.control_id == intent.control_id
    assert verified.pre_counter == intent.pre_counter and verified.pre_generation == intent.pre_generation
    assert verified.manifest_sha256 == "d" * 64
    assert verified.database_bytes == 1024 and verified.file_count == 2
    assert verified.total_bytes == 4096 and verified.stored_bytes == 4608
    assert verified.created_at == intent.created_at == "2026-12-17T12:00:00Z"
    assert verified.verified_at == "2026-12-17T12:00:05Z"
    assert control.get_request(request_id).phase == "protection_verified"
    entries = control.list_journal(request_id, limit=100).items
    assert [entry.event_code for entry in entries][-1] == "protection_verified"
    assert entries[-1].occurred_at == verified.verified_at
    assert [entry.event_code for entry in entries].count("protection_verified") == 1
    assert control.get_protection_artifact(request_id) == verified
    assert control.list_protection_artifacts(limit=10).items == (verified,)
    assert control.count_retained_pairs_for_admission(request_id) == 0
    clock.advance(10)
    retried = _complete_valid(control, request_id, intent.protection_id)
    assert retried == verified
    assert control.list_journal(request_id, limit=100).total == len(entries)
    intent_retry = control.register_protection_intent(request_id)
    assert intent_retry == verified
    assert len(_pair_rows(config)) == 1
    control.transition_request(request_id, to_phase="staged_verified")
    entries_after_stage = control.list_journal(request_id, limit=100)
    assert entries_after_stage.total == len(entries) + 1
    clock.advance(10)
    assert _complete_valid(control, request_id, intent.protection_id) == verified
    assert control.register_protection_intent(request_id) == verified
    assert control.get_request(request_id).phase == "staged_verified"
    assert control.list_journal(request_id, limit=100).total == entries_after_stage.total
    control.close()


@pytest.mark.integration
def test_should_validate_descriptor_bounds_and_zero_file_equality(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "1" * 31 + "8"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    intent = control.register_protection_intent(request_id)
    invalid_cases = [
        {"protection_id": "A" * 32},
        {"protection_id": "short"},
        {"manifest_sha256": "D" * 64},
        {"manifest_sha256": "d" * 63},
        {"database_bytes": 0},
        {"database_bytes": -1},
        {"database_bytes": MAX_DB_BYTES + 1},
        {"database_bytes": True},
        {"file_count": -1},
        {"file_count": MAX_FILES + 1},
        {"file_count": True},
        {"total_bytes": 1023},
        {"total_bytes": MAX_SET_BYTES + 1},
        {"stored_bytes": 4096},
        {"stored_bytes": 4096 + MAX_MANIFEST_BYTES + 1},
        {"file_count": 0},
        {"total_bytes": "4096"},
    ]
    for overrides in invalid_cases:
        metadata = _metadata(intent.protection_id, **overrides)
        with pytest.raises(SystemRecoveryError) as failure:
            control.complete_protection(request_id, **metadata)
        assert failure.value.code == INVALID_INPUT
        assert control.get_protection_artifact(request_id).state == "intent"
        assert control.get_request(request_id).phase == "quiescent"
    zero_file = _metadata(
        intent.protection_id,
        file_count=0,
        database_bytes=2048,
        total_bytes=2048,
        stored_bytes=2048 + 99,
    )
    completed = control.complete_protection(request_id, **zero_file)
    assert completed.state == "verified" and completed.file_count == 0
    assert completed.total_bytes == completed.database_bytes == 2048
    assert completed.stored_bytes == 2147
    control.close()


@pytest.mark.integration
def test_should_require_existing_intent_and_refuse_old_transition_intent_only_phase(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "1" * 31 + "9"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    schema_before = _schema_rows(config)
    journal_before = _journal_rows(config, request_id)
    with pytest.raises(SystemRecoveryError) as missing:
        _complete_valid(control, request_id, "2" * 32)
    assert missing.value.code in {STALE_STATE, NOT_FOUND}
    assert _schema_rows(config) == schema_before and not _artifact_table_present(config)
    assert _journal_rows(config, request_id) == journal_before
    intent = control.register_protection_intent(request_id)
    control.transition_request(request_id, to_phase="protection_verified")
    assert control.get_protection_artifact(request_id) == intent
    entries_before = control.list_journal(request_id, limit=100).items
    request_before = _request_rows(config, request_id)
    _assert_complete_refused_without_writes(config, control, request_id, _metadata(intent.protection_id), STALE_STATE)
    artifact = control.get_protection_artifact(request_id)
    assert artifact.state == "intent" and artifact.verified_at is None
    assert artifact.manifest_sha256 is None and artifact.database_bytes is None
    assert control.get_request(request_id).phase == "protection_verified"
    assert control.list_journal(request_id, limit=100).items == entries_before
    assert [entry.event_code for entry in entries_before].count("protection_verified") == 1
    schema_before = _schema_rows(config)
    with pytest.raises(SystemRecoveryError) as retry:
        control.register_protection_intent(request_id)
    assert retry.value.code == STALE_STATE
    assert _request_rows(config, request_id) == request_before
    assert _schema_rows(config) == schema_before
    control.close()


@pytest.mark.integration
def test_should_refuse_mismatched_metadata_on_intent_and_verified_retry(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "1" * 31 + "a"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    intent = control.register_protection_intent(request_id)
    wrong_id = _metadata("3" * 32)
    _assert_complete_refused_without_writes(config, control, request_id, wrong_id, REQUEST_CONFLICT)
    verified = _complete_valid(control, request_id, intent.protection_id)
    _assert_complete_refused_without_writes(
        config, control, request_id, _metadata(intent.protection_id, manifest_sha256="e" * 64), REQUEST_CONFLICT
    )
    _assert_complete_refused_without_writes(
        config, control, request_id, _metadata(intent.protection_id, database_bytes=2048), REQUEST_CONFLICT
    )
    assert control.get_protection_artifact(request_id) == verified
    assert control.get_request(request_id).phase == "protection_verified"
    control.close()


@pytest.mark.integration
def test_should_refuse_verified_retry_after_fence_prepare_history_and_pending(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "1" * 31 + "b"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    intent = control.register_protection_intent(request_id)
    verified = _complete_valid(control, request_id, intent.protection_id)
    control.transition_request(request_id, to_phase="staged_verified")
    control.record_activation_plan(request_id, _plan("target", "1" * 32))
    control.record_activation_plan(request_id, _plan("rollback", "2" * 32))
    pending = control.prepare_generation_fence(request_id=request_id)
    assert pending.counter == 1
    journal_before = _journal_rows(config, request_id)
    with pytest.raises(SystemRecoveryError) as pending_retry:
        control.register_protection_intent(request_id)
    assert pending_retry.value.code == STALE_STATE
    with pytest.raises(SystemRecoveryError) as pending_complete:
        _complete_valid(control, request_id, intent.protection_id)
    assert pending_complete.value.code == STALE_STATE
    assert _journal_rows(config, request_id) == journal_before
    _install, gen_record = control.read_install_and_generation()
    assert gen_record.prepared_generation == pending.generation
    control.abort_generation_fence()
    assert _journal_rows(config, request_id) == journal_before
    with pytest.raises(SystemRecoveryError) as history_retry:
        control.register_protection_intent(request_id)
    assert history_retry.value.code == STALE_STATE
    with pytest.raises(SystemRecoveryError) as history_complete:
        _complete_valid(control, request_id, intent.protection_id)
    assert history_complete.value.code == STALE_STATE
    assert _journal_rows(config, request_id) == journal_before
    assert control.get_protection_artifact(request_id) == verified
    assert control.get_request(request_id).phase == "staged_verified"
    control.close()


@pytest.mark.integration
def test_should_refuse_complete_on_pending_fields_and_wrong_owner_phase(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = "1" * 31 + "c"
    _quiescent_request(control, actor, request_id)
    intent = control.register_protection_intent(request_id)
    metadata = _metadata(intent.protection_id)
    control.prepare_generation_fence()
    _assert_complete_refused_without_writes(config, control, request_id, metadata, STALE_STATE)
    control.abort_generation_fence()
    with _raw(config) as raw:
        raw.execute(
            "UPDATE recovery_generation SET prepared_generation = ?, prepared_counter = active_counter + 1,"
            " prepared_at = ?, prepared_request_id = ? WHERE id = 1",
            ("8" * 64, "2026-12-17T12:00:00Z", request_id),
        )
    _assert_complete_refused_without_writes(config, control, request_id, metadata, STALE_STATE)
    with _raw(config) as raw:
        raw.execute(
            "UPDATE recovery_generation SET prepared_generation = NULL, prepared_counter = NULL,"
            " prepared_at = NULL, prepared_request_id = NULL WHERE id = 1"
        )
    with _raw(config) as raw:
        raw.execute("DELETE FROM owner WHERE id = 1")
    _assert_complete_refused_without_writes(config, control, request_id, metadata, STALE_STATE)
    control.close()


# --- rollback / uncertain commits / lazy DDL -------------------------------


@pytest.mark.integration
def test_should_roll_back_lazy_table_and_register_writes_on_event_failure(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "1" * 31 + "d"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    assert not _artifact_table_present(config)
    with _raw(config) as raw:
        raw.execute(
            "CREATE TRIGGER fail_start BEFORE INSERT ON recovery_journal"
            " WHEN NEW.event_code = 'protection_started' BEGIN SELECT RAISE(ABORT, 'synthetic'); END"
        )
    schema_before = _schema_rows(config)
    journal_before = _journal_rows(config, request_id)
    with pytest.raises(SystemRecoveryError) as failure:
        control.register_protection_intent(request_id)
    assert failure.value.code == STORAGE_INVALID
    assert not _artifact_table_present(config)
    assert _schema_rows(config) == schema_before
    assert _journal_rows(config, request_id) == journal_before
    assert _pair_rows(config) == []
    with _raw(config) as raw:
        raw.execute("DROP TRIGGER fail_start")
    artifact = control.register_protection_intent(request_id)
    assert artifact.state == "intent"
    assert len(_pair_rows(config)) == 1
    assert [entry.event_code for entry in control.list_journal(request_id, limit=100).items].count(
        "protection_started"
    ) == 1
    control.close()


@pytest.mark.integration
@pytest.mark.parametrize("fail_target", ["journal", "request"])
def test_should_roll_back_complete_row_phase_and_journal_together(tmp_path: Path, fail_target: str) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "1" * 31 + "e"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    intent = control.register_protection_intent(request_id)
    if fail_target == "journal":
        trigger = (
            "CREATE TRIGGER fail_complete BEFORE INSERT ON recovery_journal"
            " WHEN NEW.event_code = 'protection_verified' BEGIN SELECT RAISE(ABORT, 'synthetic'); END"
        )
    else:
        trigger = (
            "CREATE TRIGGER fail_complete BEFORE UPDATE ON recovery_request"
            " WHEN NEW.phase = 'protection_verified' BEGIN SELECT RAISE(ABORT, 'synthetic'); END"
        )
    with _raw(config) as raw:
        raw.execute(trigger)
    schema_before = _schema_rows(config)
    journal_before = _journal_rows(config, request_id)
    request_before = _request_rows(config, request_id)
    with pytest.raises(SystemRecoveryError) as failure:
        _complete_valid(control, request_id, intent.protection_id)
    assert failure.value.code == STORAGE_INVALID
    assert _schema_rows(config) == schema_before
    assert _request_rows(config, request_id) == request_before
    assert _journal_rows(config, request_id) == journal_before
    assert control.get_protection_artifact(request_id) == intent
    assert control.get_request(request_id).phase == "quiescent"
    with _raw(config) as raw:
        raw.execute("DROP TRIGGER fail_complete")
    completed = _complete_valid(control, request_id, intent.protection_id)
    assert completed.state == "verified"
    assert control.get_request(request_id).phase == "protection_verified"
    control.close()


@pytest.mark.integration
def test_should_preserve_persisted_facts_for_register_commit_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "1" * 31 + "f"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    real_commit = recovery_control._commit

    def fail_commit(_connection):
        raise sqlite3.OperationalError("synthetic pre-commit failure")

    monkeypatch.setattr(recovery_control, "_commit", fail_commit)
    with pytest.raises(SystemRecoveryError) as pre_commit:
        control.register_protection_intent(request_id)
    assert pre_commit.value.code == OUTCOME_UNKNOWN
    monkeypatch.setattr(recovery_control, "_commit", real_commit)
    assert not _artifact_table_present(config)
    assert control.get_protection_artifact(request_id) is None
    assert control.list_protection_artifacts(limit=10).items == ()
    assert _pair_rows(config) == []
    assert "protection_started" not in [row[1] for row in _journal_rows(config, request_id)]
    fresh = control.register_protection_intent(request_id)
    assert fresh.state == "intent"
    control.close()


@pytest.mark.integration
def test_should_expose_persisted_fresh_registration_after_lost_commit_ack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "3" * 31 + "1"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    real_commit = recovery_control._commit

    def lost_ack_commit(connection):
        real_commit(connection)
        raise sqlite3.OperationalError("synthetic lost acknowledgement")

    monkeypatch.setattr(recovery_control, "_commit", lost_ack_commit)
    with pytest.raises(SystemRecoveryError) as lost:
        control.register_protection_intent(request_id)
    assert lost.value.code == OUTCOME_UNKNOWN
    monkeypatch.setattr(recovery_control, "_commit", real_commit)
    persisted = control.get_protection_artifact(request_id)
    assert persisted is not None and persisted.state == "intent"
    assert control.list_protection_artifacts(limit=10).items == (persisted,)
    assert control.register_protection_intent(request_id) == persisted
    assert len(_pair_rows(config)) == 1
    assert [row[1] for row in _journal_rows(config, request_id)].count("protection_started") == 1
    control.close()


@pytest.mark.integration
def test_should_preserve_persisted_facts_for_complete_commit_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "2" * 31 + "1"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    intent = control.register_protection_intent(request_id)
    real_commit = recovery_control._commit

    def fail_commit(_connection):
        raise sqlite3.OperationalError("synthetic pre-commit failure")

    monkeypatch.setattr(recovery_control, "_commit", fail_commit)
    with pytest.raises(SystemRecoveryError) as pre_commit:
        _complete_valid(control, request_id, intent.protection_id)
    assert pre_commit.value.code == OUTCOME_UNKNOWN
    monkeypatch.setattr(recovery_control, "_commit", real_commit)
    assert control.get_protection_artifact(request_id) == intent
    assert control.get_request(request_id).phase == "quiescent"
    assert "protection_verified" not in [row[1] for row in _journal_rows(config, request_id)]
    clock.advance(3)
    verified = _complete_valid(control, request_id, intent.protection_id)
    assert verified.state == "verified"
    control.close()


@pytest.mark.integration
def test_should_expose_persisted_fresh_completion_after_lost_commit_ack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    request_id = "3" * 31 + "2"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    intent = control.register_protection_intent(request_id)
    real_commit = recovery_control._commit

    def lost_ack_commit(connection):
        real_commit(connection)
        raise sqlite3.OperationalError("synthetic lost acknowledgement")

    monkeypatch.setattr(recovery_control, "_commit", lost_ack_commit)
    with pytest.raises(SystemRecoveryError) as lost:
        _complete_valid(control, request_id, intent.protection_id)
    assert lost.value.code == OUTCOME_UNKNOWN
    monkeypatch.setattr(recovery_control, "_commit", real_commit)
    clock.advance(7)
    persisted = control.get_protection_artifact(request_id)
    assert persisted is not None and persisted.state == "verified"
    assert _complete_valid(control, request_id, intent.protection_id) == persisted
    assert control.register_protection_intent(request_id) == persisted
    assert control.get_request(request_id).phase == "protection_verified"
    assert [row[1] for row in _journal_rows(config, request_id)].count("protection_verified") == 1
    control.close()


# --- read purity / legacy absence ------------------------------------------


@contextmanager
def _capture_connect(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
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


def _data_statements(statements: list[str]) -> list[str]:
    return [
        statement.strip()
        for statement in statements
        if statement.strip()
        and not statement.strip().upper().startswith(("PRAGMA", "BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT", "RELEASE"))
    ]


@pytest.mark.integration
def test_should_keep_read_apis_select_only_on_absent_and_present_registry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "2" * 31 + "2"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    assert not _artifact_table_present(config)
    schema_before = _schema_rows(config)
    journal_before = _journal_rows(config, request_id)
    with _capture_connect(monkeypatch) as statements:
        assert control.get_protection_artifact(request_id) is None
        page = control.list_protection_artifacts(limit=10)
        assert page.items == () and page.total == 0 and page.limit == 10
        assert control.count_retained_pairs_for_admission(request_id) == 0
    data = _data_statements(statements)
    assert data and all(statement.upper().startswith("SELECT") for statement in data)
    assert _schema_rows(config) == schema_before
    assert _journal_rows(config, request_id) == journal_before
    assert not _artifact_table_present(config)
    with pytest.raises(SystemRecoveryError) as bad_limit:
        control.list_protection_artifacts(limit=0)
    assert bad_limit.value.code == INVALID_INPUT
    with pytest.raises(SystemRecoveryError) as too_large:
        control.list_protection_artifacts(limit=MAX_PROJECTION_PAGE + 1)
    assert too_large.value.code == INVALID_INPUT
    with pytest.raises(SystemRecoveryError) as unknown:
        control.get_protection_artifact("9" * 32)
    assert unknown.value.code == NOT_FOUND

    artifact = control.register_protection_intent(request_id)
    schema_present = _schema_rows(config)
    journal_present = _journal_rows(config, request_id)
    with _capture_connect(monkeypatch) as present_statements:
        assert control.get_protection_artifact(request_id) == artifact
        assert control.list_protection_artifacts(limit=1).items == (artifact,)
        assert control.count_retained_pairs_for_admission(request_id) == 0
    present_data = _data_statements(present_statements)
    assert present_data and all(statement.upper().startswith("SELECT") for statement in present_data)
    assert _schema_rows(config) == schema_present
    assert _journal_rows(config, request_id) == journal_present
    with pytest.raises(SystemRecoveryError) as missing_request:
        control.get_protection_artifact("9" * 32)
    assert missing_request.value.code == NOT_FOUND
    control.close()


@pytest.mark.integration
def test_should_treat_dropped_registry_as_legacy_absence_without_healing(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "2" * 31 + "3"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    artifact = control.register_protection_intent(request_id)
    with _raw(config) as raw:
        raw.execute("DROP TABLE recovery_protection_artifact")
    schema_before = _schema_rows(config)
    assert control.get_protection_artifact(request_id) is None
    page = control.list_protection_artifacts(limit=10)
    assert page.items == () and page.total == 0
    assert control.count_retained_pairs_for_admission(request_id) == 1
    assert _schema_rows(config) == schema_before and not _artifact_table_present(config)
    _assert_complete_refused_without_writes(config, control, request_id, _metadata(artifact.protection_id), STALE_STATE)
    assert not _artifact_table_present(config)
    _assert_register_refused_without_writes(config, control, request_id, REQUEST_CONFLICT)
    assert not _artifact_table_present(config)
    control.close()


# --- strict schema / row corruption ----------------------------------------


_CORRUPT_SCHEMA_KINDS = (
    "view",
    "uppercase_table",
    "uppercase_view",
    "sql_drift",
    "wrong_table_index",
    "extra_index",
)


def _corrupt_schema(config, kind: str) -> None:
    with _raw(config) as raw:
        if kind == "extra_index":
            raw.execute("CREATE INDEX artifact_extra ON recovery_protection_artifact(request_id)")
            return
        raw.execute("DROP TABLE recovery_protection_artifact")
        if kind in {"view", "uppercase_view"}:
            name = "RECOVERY_PROTECTION_ARTIFACT" if kind == "uppercase_view" else "recovery_protection_artifact"
            raw.execute(
                f"CREATE VIEW {name} AS SELECT"
                " '11111111111111111111111111111111' AS protection_id,"
                " '22222222222222222222222222222222' AS request_id,"
                " '33333333333333333333333333333333' AS pair_id"
            )
        elif kind == "uppercase_table":
            raw.execute(
                "CREATE TABLE RECOVERY_PROTECTION_ARTIFACT ("
                " protection_id TEXT PRIMARY KEY NOT NULL,"
                " request_id TEXT NOT NULL UNIQUE,"
                " pair_id TEXT NOT NULL UNIQUE)"
            )
        elif kind == "sql_drift":
            raw.execute(
                "CREATE TABLE recovery_protection_artifact ("
                " protection_id TEXT PRIMARY KEY NOT NULL,"
                " request_id TEXT NOT NULL UNIQUE,"
                " pair_id TEXT NOT NULL UNIQUE)"
            )
        else:
            raw.execute("CREATE INDEX recovery_protection_artifact ON recovery_request(phase)")


@pytest.mark.integration
@pytest.mark.parametrize("kind", _CORRUPT_SCHEMA_KINDS)
def test_should_reject_corrupt_registry_schema_as_storage_invalid_without_healing(tmp_path: Path, kind: str) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "2" * 31 + "4"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    artifact = control.register_protection_intent(request_id)
    _corrupt_schema(config, kind)
    schema_before = _schema_rows(config)
    journal_before = _journal_rows(config, request_id)
    request_before = _request_rows(config, request_id)
    with pytest.raises(SystemRecoveryError) as get_failure:
        control.get_protection_artifact(request_id)
    assert get_failure.value.code == STORAGE_INVALID
    with pytest.raises(SystemRecoveryError) as list_failure:
        control.list_protection_artifacts(limit=10)
    assert list_failure.value.code == STORAGE_INVALID
    with pytest.raises(SystemRecoveryError) as count_failure:
        control.count_retained_pairs_for_admission(request_id)
    assert count_failure.value.code == STORAGE_INVALID
    with pytest.raises(SystemRecoveryError) as register_failure:
        control.register_protection_intent(request_id)
    assert register_failure.value.code == STORAGE_INVALID
    with pytest.raises(SystemRecoveryError) as complete_failure:
        _complete_valid(control, request_id, artifact.protection_id)
    assert complete_failure.value.code == STORAGE_INVALID
    assert _schema_rows(config) == schema_before
    assert _journal_rows(config, request_id) == journal_before
    assert _request_rows(config, request_id) == request_before
    control.close()


@pytest.mark.integration
def test_should_reject_row_tampering_bounds_state_or_provenance_as_storage_invalid(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "2" * 31 + "5"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    intent = control.register_protection_intent(request_id)
    _complete_valid(control, request_id, intent.protection_id)
    with _raw(config) as raw:
        baseline = raw.execute(
            "SELECT protection_id,request_id,pair_id,state,installation_id,control_id,pre_counter,"
            "pre_generation,manifest_sha256,database_bytes,file_count,total_bytes,stored_bytes,"
            "created_at,verified_at FROM recovery_protection_artifact WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        baseline = dict(baseline)
    assert baseline is not None
    tamper_statements = [
        (
            "uppercase_digest",
            "UPDATE recovery_protection_artifact SET manifest_sha256 = ? WHERE request_id = ?",
            ("D" * 64, request_id),
        ),
        (
            "null_digest",
            "UPDATE recovery_protection_artifact SET manifest_sha256 = NULL WHERE request_id = ?",
            (request_id,),
        ),
        ("zero_db", "UPDATE recovery_protection_artifact SET database_bytes = 0 WHERE request_id = ?", (request_id,)),
        (
            "large_db",
            "UPDATE recovery_protection_artifact SET database_bytes = ? WHERE request_id = ?",
            (MAX_DB_BYTES + 1, request_id),
        ),
        ("text_db", "UPDATE recovery_protection_artifact SET database_bytes = 'x' WHERE request_id = ?", (request_id,)),
        (
            "negative_files",
            "UPDATE recovery_protection_artifact SET file_count = -1 WHERE request_id = ?",
            (request_id,),
        ),
        (
            "large_files",
            "UPDATE recovery_protection_artifact SET file_count = ? WHERE request_id = ?",
            (MAX_FILES + 1, request_id),
        ),
        (
            "total_lt_db",
            "UPDATE recovery_protection_artifact SET total_bytes = 1023 WHERE request_id = ?",
            (request_id,),
        ),
        (
            "total_gt_set",
            "UPDATE recovery_protection_artifact SET total_bytes = ?, stored_bytes = ? WHERE request_id = ?",
            (MAX_SET_BYTES + 1, MAX_SET_BYTES + 2, request_id),
        ),
        (
            "stored_equal_total",
            "UPDATE recovery_protection_artifact SET stored_bytes = 4096 WHERE request_id = ?",
            (request_id,),
        ),
        (
            "stored_manifest_overflow",
            "UPDATE recovery_protection_artifact SET stored_bytes = ? WHERE request_id = ?",
            (4096 + MAX_MANIFEST_BYTES + 1, request_id),
        ),
        (
            "zero_files_total_mismatch",
            "UPDATE recovery_protection_artifact SET file_count = 0, total_bytes = 4097, stored_bytes = 4098"
            " WHERE request_id = ?",
            (request_id,),
        ),
        (
            "intent_with_verified",
            "UPDATE recovery_protection_artifact SET state = 'intent' WHERE request_id = ?",
            (request_id,),
        ),
        (
            "verified_missing_verified_at",
            "UPDATE recovery_protection_artifact SET verified_at = NULL WHERE request_id = ?",
            (request_id,),
        ),
        (
            "bad_created_at",
            "UPDATE recovery_protection_artifact SET created_at = 'not-a-time' WHERE request_id = ?",
            (request_id,),
        ),
        (
            "bad_verified_at",
            "UPDATE recovery_protection_artifact SET verified_at = 'not-a-time' WHERE request_id = ?",
            (request_id,),
        ),
        (
            "wrong_protection_id",
            "UPDATE recovery_protection_artifact SET protection_id = ? WHERE request_id = ?",
            ("f" * 32, request_id),
        ),
        (
            "wrong_installation_id",
            "UPDATE recovery_protection_artifact SET installation_id = ? WHERE request_id = ?",
            ("f" * 32, request_id),
        ),
        (
            "wrong_control_id",
            "UPDATE recovery_protection_artifact SET control_id = ? WHERE request_id = ?",
            ("f" * 32, request_id),
        ),
        (
            "wrong_pre_counter",
            "UPDATE recovery_protection_artifact SET pre_counter = ? WHERE request_id = ?",
            (MAX_FENCE_COUNTER, request_id),
        ),
        (
            "wrong_pre_generation",
            "UPDATE recovery_protection_artifact SET pre_generation = ? WHERE request_id = ?",
            ("f" * 64, request_id),
        ),
        (
            "orphan_missing_pair",
            "UPDATE recovery_protection_artifact SET pair_id = ? WHERE request_id = ?",
            ("e" * 32, request_id),
        ),
    ]
    with _raw(config) as raw:
        raw.execute("PRAGMA ignore_check_constraints = ON")
        for label, statement, params in tamper_statements:
            raw.execute(statement, params)
            for reader in (
                lambda: control.get_protection_artifact(request_id),
                lambda: control.list_protection_artifacts(limit=10),
                lambda: control.count_retained_pairs_for_admission(request_id),
            ):
                with pytest.raises(SystemRecoveryError) as failure:
                    reader()
                assert failure.value.code == STORAGE_INVALID, label
            raw.execute(
                "UPDATE recovery_protection_artifact SET protection_id=?,request_id=?,pair_id=?,state=?,"
                "installation_id=?,control_id=?,pre_counter=?,pre_generation=?,manifest_sha256=?,"
                "database_bytes=?,file_count=?,total_bytes=?,stored_bytes=?,created_at=?,verified_at=?"
                " WHERE request_id = ?",
                (
                    baseline["protection_id"],
                    baseline["request_id"],
                    baseline["pair_id"],
                    baseline["state"],
                    baseline["installation_id"],
                    baseline["control_id"],
                    baseline["pre_counter"],
                    baseline["pre_generation"],
                    baseline["manifest_sha256"],
                    baseline["database_bytes"],
                    baseline["file_count"],
                    baseline["total_bytes"],
                    baseline["stored_bytes"],
                    baseline["created_at"],
                    baseline["verified_at"],
                    request_id,
                ),
            )
        raw.execute("PRAGMA ignore_check_constraints = OFF")
    restored = control.get_protection_artifact(request_id)
    assert restored.state == "verified" and restored.protection_id == intent.protection_id
    control.close()


@pytest.mark.integration
def test_should_reject_orphan_artifact_and_orphan_pair_bindings(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "2" * 31 + "6"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    intent = control.register_protection_intent(request_id)
    _complete_valid(control, request_id, intent.protection_id)
    with _raw(config) as raw:
        pair = dict(raw.execute("SELECT * FROM recovery_retained_pair WHERE request_id = ?", (request_id,)).fetchone())
        raw.execute("DELETE FROM recovery_retained_pair WHERE request_id = ?", (request_id,))
    for reader in (
        lambda: control.get_protection_artifact(request_id),
        lambda: control.list_protection_artifacts(limit=10),
        lambda: control.count_retained_pairs_for_admission(request_id),
    ):
        with pytest.raises(SystemRecoveryError) as failure:
            reader()
        assert failure.value.code == STORAGE_INVALID
    with _raw(config) as raw:
        raw.execute(
            "INSERT INTO recovery_retained_pair(pair_id,request_id,state,protection_id,"
            "old_generation_id,created_at,activated_at) VALUES(?,?,?,?,?,?,?)",
            (
                pair["pair_id"],
                pair["request_id"],
                pair["state"],
                pair["protection_id"],
                pair["old_generation_id"],
                pair["created_at"],
                pair["activated_at"],
            ),
        )
    assert control.get_protection_artifact(request_id).state == "verified"
    with _raw(config) as raw:
        raw.execute("DELETE FROM recovery_request WHERE request_id = ?", (request_id,))
    with pytest.raises(SystemRecoveryError) as missing_request:
        control.get_protection_artifact(request_id)
    assert missing_request.value.code == STORAGE_INVALID
    with pytest.raises(SystemRecoveryError) as missing_list:
        control.list_protection_artifacts(limit=10)
    assert missing_list.value.code == STORAGE_INVALID
    control.close()


# --- admission count edge cases --------------------------------------------


@pytest.mark.integration
def test_should_exclude_only_bound_incomplete_own_pair_and_fail_closed_over_cap(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    for index in range(1, 4):
        _retained_pair_request(control, actor, f"{index:032x}")
    target = "3" * 31 + "1"
    _quiescent_request(control, actor, target)
    intent = control.register_protection_intent(target)
    assert control.count_retained_pairs_for_admission(target) == 3
    verified = _complete_valid(control, target, intent.protection_id)
    assert verified.state == "verified"
    assert control.count_retained_pairs_for_admission(target) == 3
    control.activate_retained_pair(intent.pair_id, protection_id=intent.protection_id, old_generation_id="b" * 32)
    assert control.count_retained_pairs_for_admission(target) == 4
    with _raw(config) as raw:
        raw.execute(
            "INSERT INTO recovery_retained_pair(pair_id,request_id,state,protection_id,"
            "old_generation_id,created_at,activated_at) VALUES(?,?,'incomplete',NULL,NULL,?,NULL)",
            ("f" * 32, "f" * 31 + "2", "2026-12-17T12:00:00Z"),
        )
    assert control.count_retained_pairs_for_admission(target) == MAX_STORED_PAIRS
    with _raw(config) as raw:
        raw.execute(
            "INSERT INTO recovery_retained_pair(pair_id,request_id,state,protection_id,"
            "old_generation_id,created_at,activated_at) VALUES(?,?,'incomplete',NULL,NULL,?,NULL)",
            ("f" * 31 + "1", "f" * 31 + "3", "2026-12-17T12:00:00Z"),
        )
    with pytest.raises(SystemRecoveryError) as over_cap:
        control.count_retained_pairs_for_admission(target)
    assert over_cap.value.code == STORAGE_INVALID
    with pytest.raises(SystemRecoveryError) as overflow:
        control.list_protection_artifacts(limit=10)
    assert overflow.value.code == STORAGE_INVALID
    control.close()


@pytest.mark.integration
def test_should_not_exclude_legacy_unbound_own_pair_and_validate_request_owner(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    other = "4" * 31 + "1"
    _retained_pair_request(control, actor, other)
    request_id = "4" * 31 + "2"
    _quiescent_request(control, actor, request_id)
    control.record_retained_pair(request_id)
    assert control.count_retained_pairs_for_admission(request_id) == 2
    with pytest.raises(SystemRecoveryError) as unknown:
        control.count_retained_pairs_for_admission("9" * 32)
    assert unknown.value.code == NOT_FOUND
    with _raw(config) as raw:
        raw.execute("DELETE FROM owner WHERE id = 1")
    with pytest.raises(SystemRecoveryError) as unowned:
        control.count_retained_pairs_for_admission(request_id)
    assert unowned.value.code == STALE_STATE
    control.close()


@pytest.mark.integration
def test_should_leave_existing_fence_schema_and_old_pair_apis_working_unchanged(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = "5" * 31 + "1"
    _quiescent_request(control, actor, request_id)
    pair = control.record_retained_pair(request_id)
    assert control.record_retained_pair(request_id) == pair
    assert control.count_retained_pairs() == 1
    assert control.list_retained_pairs(limit=10).items == (pair,)
    assert not _artifact_table_present(config)
    assert control.get_protection_artifact(request_id) is None
    assert control.list_protection_artifacts(limit=10).items == ()
    assert control.count_retained_pairs_for_admission(request_id) == 1
    assert not _artifact_table_present(config)
    assert control.get_request_fence(request_id) is None
    with _raw(config) as raw:
        assert (
            raw.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='recovery_request_fence'").fetchone()
            is not None
        )
        assert raw.execute("SELECT 1 FROM sqlite_master WHERE name='recovery_protection_artifact'").fetchone() is None
    control.close()


# --- A2b-A R1: legacy start conflict and active protection identity -------


def _store_state(config) -> tuple:
    with _raw(config) as raw:
        schema = tuple(
            tuple(row) for row in raw.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name")
        )
        present = (
            raw.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'recovery_protection_artifact'"
            ).fetchone()
            is not None
        )
        requests = tuple(tuple(row) for row in raw.execute("SELECT * FROM recovery_request ORDER BY request_id"))
        pairs = tuple(tuple(row) for row in raw.execute("SELECT * FROM recovery_retained_pair ORDER BY pair_id"))
        journal = tuple(tuple(row) for row in raw.execute("SELECT * FROM recovery_journal ORDER BY request_id, seq"))
        artifacts = (
            tuple(
                tuple(row) for row in raw.execute("SELECT * FROM recovery_protection_artifact ORDER BY protection_id")
            )
            if present
            else ()
        )
    return schema, requests, pairs, journal, artifacts


def _assert_no_dml(statements: list[str]) -> None:
    assert not any(
        token in statement.upper()
        for statement in statements
        for token in ("CREATE", "INSERT", "UPDATE", "DELETE", "ALTER", "DROP")
    )


@pytest.mark.integration
def test_should_refuse_registration_after_legacy_protection_started_without_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "6" * 31 + "1"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    control.append_journal(request_id, "protection_started")
    before = _store_state(config)
    assert not _artifact_table_present(config)
    assert [row[1] for row in _journal_rows(config, request_id)].count("protection_started") == 1
    with _capture_connect(monkeypatch) as statements:
        with pytest.raises(SystemRecoveryError) as failure:
            control.register_protection_intent(request_id)
        assert failure.value.code == REQUEST_CONFLICT
        assert failure.value.status_code == 409
        assert failure.value.detail == "恢复请求已存在未登记的保护集启动记录，拒绝重新登记保护集"
    _assert_no_dml(statements)
    assert not _artifact_table_present(config)
    assert _store_state(config) == before
    assert [row[1] for row in _journal_rows(config, request_id)].count("protection_started") == 1
    assert _pair_rows(config) == []
    assert control.get_request(request_id).phase == "quiescent"
    with _capture_connect(monkeypatch) as read_statements:
        assert control.get_protection_artifact(request_id) is None
        page = control.list_protection_artifacts(limit=10)
        assert page.items == () and page.total == 0 and page.limit == 10
        assert control.count_retained_pairs_for_admission(request_id) == 0
    data = _data_statements(read_statements)
    assert data and all(statement.upper().startswith("SELECT") for statement in data)
    assert not _artifact_table_present(config)
    assert _store_state(config) == before
    control.close()


@pytest.mark.integration
def test_should_refuse_legacy_started_registration_while_preserving_present_registry(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    first_id = "6" * 31 + "2"
    _quiescent_request(control, actor, first_id)
    intent = control.register_protection_intent(first_id)
    first = _complete_valid(control, first_id, intent.protection_id)
    control.transition_request(first_id, to_phase="aborted_before_switch")
    second_id = "6" * 31 + "3"
    _quiescent_request(control, actor, second_id)
    control.append_journal(second_id, "protection_started")
    before = _store_state(config)
    _assert_register_refused_without_writes(config, control, second_id, REQUEST_CONFLICT)
    assert _store_state(config) == before
    assert _artifact_table_present(config)
    assert control.get_protection_artifact(first_id) == first
    assert control.list_protection_artifacts(limit=10).items == (first,)
    assert control.get_protection_artifact(second_id) is None
    assert all(row[1] != second_id for row in _artifact_rows(config))
    assert all(row[1] != second_id for row in _pair_rows(config))
    assert [row[1] for row in _journal_rows(config, second_id)].count("protection_started") == 1
    control.close()


@pytest.mark.integration
def test_should_keep_existing_pair_conflict_before_legacy_start_guard(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "6" * 31 + "4"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    control.record_retained_pair(request_id)
    control.append_journal(request_id, "protection_started")
    before = _store_state(config)
    with pytest.raises(SystemRecoveryError) as failure:
        control.register_protection_intent(request_id)
    assert failure.value.code == REQUEST_CONFLICT
    assert failure.value.detail == "恢复请求已存在保留代际记录，拒绝重新登记保护集"
    assert _store_state(config) == before
    assert not _artifact_table_present(config)
    control.close()


@pytest.mark.integration
def test_should_keep_wrong_phase_refusal_before_legacy_start_guard(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "6" * 31 + "5"
    _accept(control, _actor(snapshot.generation), request_id=request_id)
    assert control.get_request(request_id).phase == "accepted"
    control.append_journal(request_id, "protection_started")
    before = _store_state(config)
    with pytest.raises(SystemRecoveryError) as failure:
        control.register_protection_intent(request_id)
    assert failure.value.code == STALE_STATE
    assert failure.value.detail == "只有已静默的恢复请求可以登记保护集意图"
    assert _store_state(config) == before
    assert not _artifact_table_present(config)
    control.close()


@pytest.mark.integration
def test_should_refuse_legacy_start_before_retained_capacity_and_ddl(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    for index in range(1, MAX_RETENTION_PAIRS + 1):
        _accept(control, actor, request_id=f"{index:032x}")
        control.transition_request(f"{index:032x}", to_phase="aborted_before_switch")
    request_id = "6" * 31 + "6"
    _quiescent_request(control, actor, request_id)
    for index in range(1, MAX_RETENTION_PAIRS + 1):
        control.record_retained_pair(f"{index:032x}")
    assert control.count_retained_pairs() == MAX_RETENTION_PAIRS
    control.append_journal(request_id, "protection_started")
    before = _store_state(config)
    with _capture_connect(monkeypatch) as statements:
        with pytest.raises(SystemRecoveryError) as failure:
            control.register_protection_intent(request_id)
        assert failure.value.code == REQUEST_CONFLICT
        assert failure.value.detail == "恢复请求已存在未登记的保护集启动记录，拒绝重新登记保护集"
    _assert_no_dml(statements)
    assert _store_state(config) == before
    assert not _artifact_table_present(config)
    assert control.get_protection_artifact(request_id) is None
    assert control.list_protection_artifacts(limit=10).items == ()
    assert control.count_retained_pairs_for_admission(request_id) == MAX_RETENTION_PAIRS
    control.close()


@pytest.mark.integration
def test_should_accept_fresh_registration_with_only_plan_recorded_history(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "6" * 31 + "7"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    plan = control.record_activation_plan(request_id, _plan("target", "1" * 32))
    assert plan.plan_kind == "target"
    codes_before = [row[1] for row in _journal_rows(config, request_id)]
    assert "plan_recorded" in codes_before and "protection_started" not in codes_before
    artifact = control.register_protection_intent(request_id)
    assert artifact.state == "intent"
    codes_after = [row[1] for row in _journal_rows(config, request_id)]
    assert codes_after == [*codes_before, "protection_started"]
    assert codes_after.count("protection_started") == 1
    assert len(_pair_rows(config)) == 1
    assert control.get_protection_artifact(request_id) == artifact
    control.close()


@pytest.mark.integration
def test_should_preserve_exact_retries_and_lost_ack_after_legacy_start_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    first_id = "6" * 31 + "8"
    _quiescent_request(control, actor, first_id)
    intent = control.register_protection_intent(first_id)
    started_state = _store_state(config)
    assert control.register_protection_intent(first_id) == intent
    assert _store_state(config) == started_state
    verified = _complete_valid(control, first_id, intent.protection_id)
    completed_state = _store_state(config)
    assert control.complete_protection(first_id, **_metadata(intent.protection_id)) == verified
    assert control.register_protection_intent(first_id) == verified
    assert _store_state(config) == completed_state
    control.transition_request(first_id, to_phase="staged_verified")
    staged_state = _store_state(config)
    assert control.complete_protection(first_id, **_metadata(intent.protection_id)) == verified
    assert control.register_protection_intent(first_id) == verified
    assert _store_state(config) == staged_state
    control.transition_request(first_id, to_phase="aborted_before_switch")
    second_id = "6" * 31 + "9"
    _quiescent_request(control, actor, second_id)
    real_commit = recovery_control._commit

    def lost_ack_commit(connection):
        real_commit(connection)
        raise sqlite3.OperationalError("synthetic lost acknowledgement")

    monkeypatch.setattr(recovery_control, "_commit", lost_ack_commit)
    with pytest.raises(SystemRecoveryError) as lost_register:
        control.register_protection_intent(second_id)
    assert lost_register.value.code == OUTCOME_UNKNOWN
    monkeypatch.setattr(recovery_control, "_commit", real_commit)
    persisted_intent = control.get_protection_artifact(second_id)
    assert persisted_intent is not None and persisted_intent.state == "intent"
    assert control.register_protection_intent(second_id) == persisted_intent
    assert [row[1] for row in _journal_rows(config, second_id)].count("protection_started") == 1
    assert len([row for row in _pair_rows(config) if row[1] == second_id]) == 1
    monkeypatch.setattr(recovery_control, "_commit", lost_ack_commit)
    with pytest.raises(SystemRecoveryError) as lost_complete:
        _complete_valid(control, second_id, persisted_intent.protection_id)
    assert lost_complete.value.code == OUTCOME_UNKNOWN
    monkeypatch.setattr(recovery_control, "_commit", real_commit)
    persisted_verified = control.get_protection_artifact(second_id)
    assert persisted_verified is not None and persisted_verified.state == "verified"
    assert _complete_valid(control, second_id, persisted_intent.protection_id) == persisted_verified
    assert control.register_protection_intent(second_id) == persisted_verified
    assert [row[1] for row in _journal_rows(config, second_id)].count("protection_verified") == 1
    control.close()


@pytest.mark.integration
def test_should_reject_foreign_active_protection_binding_across_registry_consumers(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    other_id = "7" * 31 + "1"
    _quiescent_request(control, actor, other_id)
    control.transition_request(other_id, to_phase="aborted_before_switch")
    request_id = "7" * 31 + "2"
    _quiescent_request(control, actor, request_id)
    intent = control.register_protection_intent(request_id)
    _complete_valid(control, request_id, intent.protection_id)
    foreign_id = "c" * 32
    activated = control.activate_retained_pair(
        intent.pair_id,
        protection_id=foreign_id,
        old_generation_id=snapshot.generation[:32],
    )
    assert activated.state == "active" and activated.protection_id == foreign_id
    before = _store_state(config)
    consumers = (
        lambda: control.get_protection_artifact(request_id),
        lambda: control.get_protection_artifact(other_id),
        lambda: control.list_protection_artifacts(limit=10),
        lambda: control.count_retained_pairs_for_admission(request_id),
        lambda: control.complete_protection(request_id, **_metadata(intent.protection_id)),
        lambda: control.register_protection_intent(request_id),
    )
    for consumer in consumers:
        with pytest.raises(SystemRecoveryError) as failure:
            consumer()
        assert failure.value.code == STORAGE_INVALID
    assert _store_state(config) == before
    assert control.count_retained_pairs() == 1
    page = control.list_retained_pairs(limit=10)
    assert page.total == 1 and page.items == (activated,)
    assert control.record_retained_pair(request_id) == activated
    assert (
        control.activate_retained_pair(
            intent.pair_id, protection_id=foreign_id, old_generation_id=snapshot.generation[:32]
        )
        == activated
    )
    assert _store_state(config) == before
    control.close()


@pytest.mark.integration
def test_should_keep_matching_active_protection_binding_accepted_by_registry_and_raw_pair_apis(
    tmp_path: Path,
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    request_id = "7" * 31 + "3"
    _quiescent_request(control, _actor(snapshot.generation), request_id)
    intent = control.register_protection_intent(request_id)
    verified = _complete_valid(control, request_id, intent.protection_id)
    activated = control.activate_retained_pair(
        intent.pair_id,
        protection_id=intent.protection_id,
        old_generation_id=snapshot.generation[:32],
    )
    assert activated.state == "active" and activated.protection_id == intent.protection_id
    assert control.get_protection_artifact(request_id) == verified
    page = control.list_protection_artifacts(limit=10)
    assert page.items == (verified,) and page.total == 1 and page.limit == 10
    assert control.count_retained_pairs_for_admission(request_id) == 1
    assert control.register_protection_intent(request_id) == verified
    assert control.complete_protection(request_id, **_metadata(intent.protection_id)) == verified
    assert control.count_retained_pairs() == 1
    assert control.list_retained_pairs(limit=10).items == (activated,)
    assert control.record_retained_pair(request_id) == activated
    assert (
        control.activate_retained_pair(
            intent.pair_id,
            protection_id=intent.protection_id,
            old_generation_id=snapshot.generation[:32],
        )
        == activated
    )
    with pytest.raises(SystemRecoveryError) as conflict:
        control.activate_retained_pair(
            intent.pair_id,
            protection_id="d" * 32,
            old_generation_id=snapshot.generation[:32],
        )
    assert conflict.value.code == REQUEST_CONFLICT
    assert [row[1] for row in _journal_rows(config, request_id)].count("protection_started") == 1
    control.close()
