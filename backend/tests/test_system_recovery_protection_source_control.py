"""C8 P1: an eligible retained protection may be the source of a later restore (control only).

Every refusal below runs beside a positive control in the same test: an eligible
source succeeds, one stored fact is changed and the exact code/status is refused
with all control rows unchanged, then the fact is restored and the action
succeeds again. All product lookups happen inside tests so that a missing API
fails individual cases instead of collapsing collection. Synthetic roots only.
"""

from __future__ import annotations

import dataclasses
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from src.services import system_recovery_control as recovery_control
from src.services import system_recovery_generation as generation
from src.services import system_recovery_types as recovery_types
from src.services.system_backup_control import ControlStore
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
from tests.recovery_lifecycle_helpers import seed_full_set_review_metadata

INVALID_INPUT = "SYSTEM_RECOVERY_INVALID_INPUT"
NOT_FOUND = "SYSTEM_RECOVERY_NOT_FOUND"
STALE_STATE = "SYSTEM_RECOVERY_STALE_STATE"
REVIEW_MISMATCH = "SYSTEM_RECOVERY_REVIEW_MISMATCH"
UNSUPPORTED = "SYSTEM_RECOVERY_UNSUPPORTED"
STORAGE_INVALID = "SYSTEM_RECOVERY_STORAGE_INVALID"
HISTORY_UNAVAILABLE = "SYSTEM_RECOVERY_HISTORY_UNAVAILABLE"

MANIFEST = "d" * 64
COMPAT = "e" * 64
CONTRACT = "f" * 64


# --- local helpers ---------------------------------------------------------


def _api(obj, name):
    value = getattr(obj, name, None)
    assert value is not None, f"P1 API missing: {name}"
    return value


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


def _plan(kind: str, request_id: str) -> ActivationPlanDescriptor:
    # kind_char + request_id[1:] keeps plan ids globally unique per request/kind
    # and valid 32-char lowercase hex even when request ids share a long prefix.
    return ActivationPlanDescriptor(
        plan_kind=kind,
        plan_id=("a" if kind == "target" else "b") + request_id[1:],
        plan_sha256="a" * 64,
        byte_length=1024,
        binding_digest="b" * 64,
    )


def _metadata(protection_id: str, *, manifest: str = MANIFEST) -> dict:
    return {
        "protection_id": protection_id,
        "manifest_sha256": manifest,
        "database_bytes": 1024,
        "file_count": 2,
        "total_bytes": 4096,
        "stored_bytes": 4608,
    }


def _active_generation(control: SystemRecoveryControl) -> str:
    _install, record = control.read_install_and_generation()
    return record.active_generation


def _fence(config, clock, request_id: str):
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    try:
        provider.load()
        return provider.fence(request_id=request_id)
    finally:
        provider.close()


def _unbound_fence(config, clock):
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    try:
        provider.load()
        return provider.fence()
    finally:
        provider.close()


def _expect(call, code: str, status: int) -> SystemRecoveryError:
    with pytest.raises(SystemRecoveryError) as caught:
        call()
    assert caught.value.code == code, (caught.value.code, caught.value.detail)
    assert caught.value.status == status, (caught.value.status, caught.value.detail)
    return caught.value


def _full_set_request(control: SystemRecoveryControl, config, actor: RecoveryActor, request_id: str) -> None:
    """Accept a full_set request for ``request_id`` and leave it at ``quiescent``."""
    seed_full_set_review_metadata(config, request_id, manifest_sha256=MANIFEST)
    publication = control.publish_review(
        actor,
        target_kind="full_set",
        target_id=request_id,
        expected_manifest_sha256=MANIFEST,
        compatibility_digest=COMPAT,
        contract_digest=CONTRACT,
        proof=_proof(),
    )
    control.accept_request(
        actor,
        request_id=request_id,
        review_id=publication.review.review_id,
        token=publication.token,
        target_kind="full_set",
        target_id=request_id,
        expected_manifest_sha256=MANIFEST,
        compatibility_digest=COMPAT,
        contract_digest=CONTRACT,
    )
    for phase in ("admission_closed", "quiescent"):
        control.transition_request(request_id, to_phase=phase)


def _build_producer(
    control: SystemRecoveryControl,
    config,
    clock,
    request_id: str,
    *,
    outcome: str = "completed",
):
    """Drive one full restore request through control calls to a terminal outcome.

    ``auth_fenced`` or ``switching`` stops there instead, with its pair already active.
    """
    actor = _actor(_active_generation(control))
    _full_set_request(control, config, actor, request_id)
    intent = control.register_protection_intent(request_id)
    control.complete_protection(request_id, **_metadata(intent.protection_id))
    control.transition_request(request_id, to_phase="staged_verified")
    control.record_activation_plan(request_id, _plan("target", request_id))
    control.record_activation_plan(request_id, _plan("rollback", request_id))
    _fence(config, clock, request_id)
    unfinished = outcome in {"auth_fenced", "switching"}
    if outcome != "auth_fenced":
        control.transition_request(request_id, to_phase="switching")
    if not unfinished:
        control.transition_request(request_id, to_phase="verifying")
    artifact = control.get_protection_artifact(request_id)
    assert artifact is not None
    control.activate_retained_pair(
        artifact.pair_id,
        protection_id=artifact.protection_id,
        old_generation_id=actor.generation[:32],
    )
    if unfinished:
        return artifact
    if outcome == "completed":
        control.transition_request(request_id, to_phase="completed")
    else:
        assert outcome == "rolled_back"
        attempt = control.begin_rollback_attempt(request_id)
        control.complete_rollback_attempt(request_id, attempt.attempt_no)
    return artifact


def _consumer_request(control: SystemRecoveryControl, protection_id: str, request_id: str, *, stop_phase: str):
    """Publish + accept a protection-sourced request and advance to ``stop_phase``."""
    actor = _actor(_active_generation(control))
    publication = control.publish_review(
        actor,
        target_kind="protection",
        target_id=protection_id,
        expected_manifest_sha256=MANIFEST,
        compatibility_digest=COMPAT,
        contract_digest=CONTRACT,
        proof=_proof(),
    )
    control.accept_request(
        actor,
        request_id=request_id,
        review_id=publication.review.review_id,
        token=publication.token,
        target_kind="protection",
        target_id=protection_id,
        expected_manifest_sha256=MANIFEST,
        compatibility_digest=COMPAT,
        contract_digest=CONTRACT,
    )
    for phase in ("admission_closed", "quiescent", "protection_verified"):
        control.transition_request(request_id, to_phase=phase)
        if phase == stop_phase:
            break
    return publication


def _control_rows(config) -> dict[str, list[str]]:
    with _raw(config) as raw:
        tables = [
            row[0]
            for row in raw.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        snapshot = {}
        for table in tables:
            rows = raw.execute(f'SELECT * FROM "{table}"').fetchall()
            snapshot[table] = sorted(repr(tuple(row)) for row in rows)
        return snapshot


def _count_table(config, table: str) -> int:
    with _raw(config) as raw:
        return raw.execute(f'SELECT COUNT(*) AS n FROM "{table}"').fetchone()["n"]


def _exec(config, sql: str, params: tuple = ()) -> None:
    with _raw(config) as raw:
        raw.execute(sql, params)


def _row(config, table: str, key_column: str, key) -> dict | None:
    with _raw(config) as raw:
        row = raw.execute(f'SELECT * FROM "{table}" WHERE "{key_column}" = ?', (key,)).fetchone()
        return None if row is None else dict(row)


def _artifact_row(config, protection_id: str) -> dict:
    row = _row(config, "recovery_protection_artifact", "protection_id", protection_id)
    assert row is not None
    return row


def _pair_row(config, pair_id: str) -> dict:
    row = _row(config, "recovery_retained_pair", "pair_id", pair_id)
    assert row is not None
    return row


def _restore_artifact(config, row: dict) -> None:
    columns = ",".join(row.keys())
    placeholders = ",".join("?" for _ in row)
    _exec(config, f"INSERT INTO recovery_protection_artifact({columns}) VALUES({placeholders})", tuple(row.values()))


def _restore_pin_rows(config, rows) -> None:
    for row in rows:
        _exec(
            config,
            "INSERT INTO pin(pin_id, set_id, purpose, created_at) VALUES(?,?,?,?)",
            (row["pin_id"], row["set_id"], row["purpose"], row["created_at"]),
        )


def _pins(config) -> list[dict]:
    with _raw(config) as raw:
        return [dict(row) for row in raw.execute("SELECT * FROM pin ORDER BY pin_id").fetchall()]


def _protection(control: SystemRecoveryControl, protection_id: str, expected_manifest_sha256: str = MANIFEST):
    """Positive-control publish for one protection id (patched TARGET_KINDS applies)."""
    actor = _actor(_active_generation(control))
    return control.publish_review(
        actor,
        target_kind="protection",
        target_id=protection_id,
        expected_manifest_sha256=expected_manifest_sha256,
        compatibility_digest=COMPAT,
        contract_digest=CONTRACT,
        proof=_proof(),
    )


def _patch_kinds(monkeypatch) -> None:
    monkeypatch.setattr(recovery_control, "TARGET_KINDS", frozenset({"full_set", "protection"}))


# --- publish / accept / read / stage for both outcomes ---------------------


@pytest.mark.parametrize("outcome", ["completed", "rolled_back"])
def test_should_publish_accept_read_and_stage_protection_source_for_both_outcomes(
    tmp_path: Path, monkeypatch, outcome: str
) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "1" * 32, outcome=outcome)
    run_before = _count_table(config, "run")
    catalog_before = _count_table(config, "set_catalog")

    request_id = "2" * 32
    publication = _protection(control, producer.protection_id)
    assert publication.review.target_kind == "protection"
    pin = _row(config, "pin", "pin_id", publication.review.pin_id)
    assert pin is not None and pin["set_id"] == "protection:" + producer.protection_id
    assert pin["purpose"] == "recovery_review"

    actor = _actor(_active_generation(control))
    accepted = control.accept_request(
        actor,
        request_id=request_id,
        review_id=publication.review.review_id,
        token=publication.token,
        target_kind="protection",
        target_id=producer.protection_id,
        expected_manifest_sha256=MANIFEST,
        compatibility_digest=COMPAT,
        contract_digest=CONTRACT,
    )
    assert accepted.request.phase == "accepted"
    request_pin = _row(config, "pin", "pin_id", _request_pin_id(control, request_id))
    assert request_pin is not None and request_pin["set_id"] == "protection:" + producer.protection_id
    assert request_pin["purpose"] == "recovery_request"

    for phase in ("admission_closed", "quiescent", "protection_verified"):
        control.transition_request(request_id, to_phase=phase)

    binding_cls = _api(recovery_types, "ProtectionSourceBinding")
    authority = control.read_request_source_authority(request_id)
    assert authority.target_kind == "protection"
    assert authority.target_id == producer.protection_id
    assert type(authority.protection_binding) is binding_cls
    binding = authority.protection_binding
    assert binding.producer_request_id == "1" * 32
    assert binding.pair_id == producer.pair_id
    assert binding.pre_counter == 0
    assert binding.pre_generation == _snapshot_generation(control, producer)

    staged = control.publish_staged_verified(authority)
    assert staged.phase == "staged_verified"

    # The protection flow never touches C7 run/set_catalog rows.
    assert _count_table(config, "run") == run_before
    assert _count_table(config, "set_catalog") == catalog_before
    control.close()


def _request_pin_id(control: SystemRecoveryControl, request_id: str) -> int:
    with control._connect(write=False) as connection:
        return connection.execute(
            "SELECT source_pin_id FROM recovery_request WHERE request_id = ?", (request_id,)
        ).fetchone()[0]


def _snapshot_generation(control: SystemRecoveryControl, producer) -> str:
    with control._connect(write=False) as connection:
        return connection.execute(
            "SELECT generation FROM recovery_request WHERE request_id = ?", (producer.request_id,)
        ).fetchone()[0]


# --- each eligibility rule, with a positive control ------------------------


def test_should_refuse_missing_registry_row_then_succeed_after_restore(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "3" * 32)
    _protection(control, producer.protection_id)  # positive control

    original = _artifact_row(config, producer.protection_id)
    _exec(config, "DELETE FROM recovery_protection_artifact WHERE protection_id = ?", (producer.protection_id,))
    before = _control_rows(config)
    _expect(lambda: _protection(control, producer.protection_id), NOT_FOUND, 404)
    assert _control_rows(config) == before
    _restore_artifact(config, original)
    assert _protection(control, producer.protection_id).review.target_id == producer.protection_id
    control.close()


def test_should_refuse_unverified_artifact_then_succeed_after_restore(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "4" * 32)
    _protection(control, producer.protection_id)

    _exec(
        config,
        "UPDATE recovery_protection_artifact SET state = 'intent', manifest_sha256 = NULL,"
        " database_bytes = NULL, file_count = NULL, total_bytes = NULL, stored_bytes = NULL,"
        " verified_at = NULL WHERE protection_id = ?",
        (producer.protection_id,),
    )
    before = _control_rows(config)
    _expect(lambda: _protection(control, producer.protection_id), NOT_FOUND, 404)
    assert _control_rows(config) == before
    _exec(
        config,
        "UPDATE recovery_protection_artifact SET state = 'verified', manifest_sha256 = ?,"
        " database_bytes = 1024, file_count = 2, total_bytes = 4096, stored_bytes = 4608,"
        " verified_at = ? WHERE protection_id = ?",
        (MANIFEST, "2026-12-17T12:00:00Z", producer.protection_id),
    )
    assert _protection(control, producer.protection_id).review.target_id == producer.protection_id
    control.close()


def test_should_refuse_manifest_hash_mismatch_then_succeed_after_restore(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "5" * 32)
    _protection(control, producer.protection_id)

    _exec(
        config,
        "UPDATE recovery_protection_artifact SET manifest_sha256 = ? WHERE protection_id = ?",
        ("e" * 64, producer.protection_id),
    )
    before = _control_rows(config)
    _expect(lambda: _protection(control, producer.protection_id), NOT_FOUND, 404)
    assert _control_rows(config) == before
    _exec(
        config,
        "UPDATE recovery_protection_artifact SET manifest_sha256 = ? WHERE protection_id = ?",
        (MANIFEST, producer.protection_id),
    )
    assert _protection(control, producer.protection_id).review.target_id == producer.protection_id
    control.close()


def test_should_refuse_inactive_pair_then_succeed_after_restore(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "6" * 32)
    _protection(control, producer.protection_id)

    pair = _pair_row(config, producer.pair_id)
    _exec(
        config,
        "UPDATE recovery_retained_pair SET state = 'incomplete', protection_id = NULL,"
        " old_generation_id = NULL, activated_at = NULL WHERE pair_id = ?",
        (producer.pair_id,),
    )
    before = _control_rows(config)
    _expect(lambda: _protection(control, producer.protection_id), NOT_FOUND, 404)
    assert _control_rows(config) == before
    _exec(
        config,
        "UPDATE recovery_retained_pair SET state = 'active', protection_id = ?,"
        " old_generation_id = ?, activated_at = ? WHERE pair_id = ?",
        (pair["protection_id"], pair["old_generation_id"], pair["activated_at"], producer.pair_id),
    )
    assert _protection(control, producer.protection_id).review.target_id == producer.protection_id
    control.close()


@pytest.mark.parametrize(
    "phase,outcome",
    [
        ("verifying", None),
        ("rolling_back", "rollback_pending_restart"),
        ("blocked", "blocked"),
    ],
)
def test_should_refuse_non_terminal_producer_phase_with_active_pair(
    tmp_path: Path, monkeypatch, phase: str, outcome
) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "7" * 32)
    _protection(control, producer.protection_id)

    _exec(
        config,
        "UPDATE recovery_request SET phase = ?, outcome = ? WHERE request_id = ?",
        (phase, outcome, producer.request_id),
    )
    before = _control_rows(config)
    _expect(lambda: _protection(control, producer.protection_id), NOT_FOUND, 404)
    assert _control_rows(config) == before
    _exec(
        config,
        "UPDATE recovery_request SET phase = 'completed', outcome = 'completed' WHERE request_id = ?",
        (producer.request_id,),
    )
    assert _protection(control, producer.protection_id).review.target_id == producer.protection_id
    control.close()


def test_should_refuse_pending_generation_change_as_stale(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "8" * 32)
    _protection(control, producer.protection_id)

    control.prepare_generation_fence()
    before = _control_rows(config)
    _expect(lambda: _protection(control, producer.protection_id), STALE_STATE, 409)
    assert _control_rows(config) == before
    control.abort_generation_fence()
    assert _protection(control, producer.protection_id).review.target_id == producer.protection_id
    control.close()


def test_should_refuse_pre_counter_contradiction_after_unbound_fence(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "9" * 32)
    _protection(control, producer.protection_id)
    original = _row(config, "recovery_request_fence", "request_id", producer.request_id)
    assert original is not None

    unbound = _unbound_fence(config, clock)
    assert unbound.counter == 2
    _exec(
        config,
        "UPDATE recovery_request_fence SET pre_counter = 1, post_counter = 2, post_generation = ? WHERE request_id = ?",
        (unbound.generation, producer.request_id),
    )
    before = _control_rows(config)
    _expect(lambda: _protection(control, producer.protection_id), STORAGE_INVALID, 500)
    assert _control_rows(config) == before
    _exec(
        config,
        "UPDATE recovery_request_fence SET pre_counter = ?, post_counter = ?, post_generation = ? WHERE request_id = ?",
        (original["pre_counter"], original["post_counter"], original["post_generation"], producer.request_id),
    )
    assert _protection(control, producer.protection_id).review.target_id == producer.protection_id
    control.close()


def test_should_refuse_old_generation_contradiction_then_succeed_after_restore(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "a" * 31 + "1")
    _protection(control, producer.protection_id)
    pair = _pair_row(config, producer.pair_id)

    _exec(
        config,
        "UPDATE recovery_retained_pair SET old_generation_id = ? WHERE pair_id = ?",
        ("c" * 32, producer.pair_id),
    )
    before = _control_rows(config)
    _expect(lambda: _protection(control, producer.protection_id), STORAGE_INVALID, 500)
    assert _control_rows(config) == before
    _exec(
        config,
        "UPDATE recovery_retained_pair SET old_generation_id = ? WHERE pair_id = ?",
        (pair["old_generation_id"], producer.pair_id),
    )
    assert _protection(control, producer.protection_id).review.target_id == producer.protection_id
    control.close()


# --- eligibility lost before accept and before staged publication -----------


def test_should_refuse_protection_accept_after_eligibility_lost_then_succeed(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "b" * 31 + "1")
    publication = _protection(control, producer.protection_id)
    actor = _actor(_active_generation(control))
    accept_kwargs = {
        "request_id": "b" * 31 + "2",
        "review_id": publication.review.review_id,
        "token": publication.token,
        "target_kind": "protection",
        "target_id": producer.protection_id,
        "expected_manifest_sha256": MANIFEST,
        "compatibility_digest": COMPAT,
        "contract_digest": CONTRACT,
    }

    pair = _pair_row(config, producer.pair_id)
    _exec(
        config,
        "UPDATE recovery_retained_pair SET state = 'incomplete', protection_id = NULL,"
        " old_generation_id = NULL, activated_at = NULL WHERE pair_id = ?",
        (producer.pair_id,),
    )
    before = _control_rows(config)
    _expect(lambda: control.accept_request(actor, **accept_kwargs), REVIEW_MISMATCH, 409)
    assert _control_rows(config) == before
    _exec(
        config,
        "UPDATE recovery_retained_pair SET state = 'active', protection_id = ?,"
        " old_generation_id = ?, activated_at = ? WHERE pair_id = ?",
        (pair["protection_id"], pair["old_generation_id"], pair["activated_at"], producer.pair_id),
    )
    assert control.accept_request(actor, **accept_kwargs).request.phase == "accepted"
    control.close()


def test_should_refuse_staged_publication_after_eligibility_lost_then_succeed(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "b" * 31 + "3")
    request_id = "b" * 31 + "4"
    _consumer_request(control, producer.protection_id, request_id, stop_phase="protection_verified")
    authority = control.read_request_source_authority(request_id)

    pair = _pair_row(config, producer.pair_id)
    _exec(
        config,
        "UPDATE recovery_retained_pair SET state = 'incomplete', protection_id = NULL,"
        " old_generation_id = NULL, activated_at = NULL WHERE pair_id = ?",
        (producer.pair_id,),
    )
    before = _control_rows(config)
    _expect(lambda: control.publish_staged_verified(authority), UNSUPPORTED, 422)
    assert _control_rows(config) == before
    _exec(
        config,
        "UPDATE recovery_retained_pair SET state = 'active', protection_id = ?,"
        " old_generation_id = ?, activated_at = ? WHERE pair_id = ?",
        (pair["protection_id"], pair["old_generation_id"], pair["activated_at"], producer.pair_id),
    )
    restored = control.read_request_source_authority(request_id)
    assert control.publish_staged_verified(restored).phase == "staged_verified"
    control.close()


def test_should_refuse_pending_and_contradictory_state_at_accept_then_succeed(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "b" * 31 + "5")
    publication = _protection(control, producer.protection_id)
    actor = _actor(_active_generation(control))
    review = publication.review
    accept_kwargs = {
        "request_id": "b" * 31 + "6",
        "review_id": review.review_id,
        "token": publication.token,
        "target_kind": "protection",
        "target_id": producer.protection_id,
        "expected_manifest_sha256": MANIFEST,
        "compatibility_digest": COMPAT,
        "contract_digest": CONTRACT,
    }

    control.prepare_generation_fence()
    before = _control_rows(config)
    _expect(lambda: control.accept_request(actor, **accept_kwargs), STALE_STATE, 409)
    assert _control_rows(config) == before
    control.abort_generation_fence()

    pair = _pair_row(config, producer.pair_id)
    change = "UPDATE recovery_retained_pair SET old_generation_id = ? WHERE pair_id = ?"
    _exec(config, change, ("c" * 32, producer.pair_id))
    before = _control_rows(config)
    _expect(lambda: control.accept_request(actor, **accept_kwargs), STORAGE_INVALID, 500)
    assert _control_rows(config) == before
    _exec(config, change, (pair["old_generation_id"], producer.pair_id))
    assert control.accept_request(actor, **accept_kwargs).request.phase == "accepted"
    control.close()


@pytest.mark.parametrize("stored", [None, "blocked", "rolled_back"])
def test_should_raise_when_producer_outcome_contradicts_phase(tmp_path: Path, monkeypatch, stored) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "b" * 31 + "7")
    change = "UPDATE recovery_request SET outcome = ? WHERE request_id = ?"
    _exec(config, change, (stored, producer.request_id))
    before = _control_rows(config)
    _expect(lambda: _protection(control, producer.protection_id), STORAGE_INVALID, 500)
    _expect(control.list_protection_sources, STORAGE_INVALID, 500)
    assert _control_rows(config) == before
    _exec(config, change, ("completed", producer.request_id))
    assert [item.producer_outcome for item in control.list_protection_sources()] == ["completed"]
    assert _protection(control, producer.protection_id).review.target_id == producer.protection_id
    control.close()


# --- check order, history evidence and exact replay ------------------------


_DEACTIVATE_PAIR = (
    "UPDATE recovery_retained_pair SET state = 'incomplete', protection_id = NULL,"
    " old_generation_id = NULL, activated_at = NULL WHERE pair_id = ?"
)
_SET_PIN_KEY = "UPDATE pin SET set_id = ? WHERE pin_id = ?"


def _selector(target_kind: str, target_id: str) -> dict:
    return {
        "target_kind": target_kind,
        "target_id": target_id,
        "expected_manifest_sha256": MANIFEST,
        "compatibility_digest": COMPAT,
        "contract_digest": CONTRACT,
    }


def _accept(control: SystemRecoveryControl, publication, target_kind: str, target_id: str, request_id: str):
    return control.accept_request(
        _actor(_active_generation(control)),
        request_id=request_id,
        review_id=publication.review.review_id,
        token=publication.token,
        **_selector(target_kind, target_id),
    )


def test_should_refuse_unknown_id_while_another_protection_is_eligible(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "1" * 31 + "5")
    before = _control_rows(config)
    _expect(lambda: _protection(control, "0" * 32), NOT_FOUND, 404)
    assert _control_rows(config) == before

    # A pending generation change is reported ahead of an unknown id.
    control.prepare_generation_fence()
    _expect(lambda: _protection(control, "0" * 32), STALE_STATE, 409)
    control.abort_generation_fence()
    assert _protection(control, producer.protection_id).review.target_id == producer.protection_id
    control.close()


@pytest.mark.parametrize("stop_phase", ["auth_fenced", "switching"])
def test_should_refuse_genuinely_unfinished_producer_until_it_completes(
    tmp_path: Path, monkeypatch, stop_phase: str
) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "1" * 31 + "6", outcome=stop_phase)
    assert _pair_row(config, producer.pair_id)["state"] == "active"
    before = _control_rows(config)
    _expect(lambda: _protection(control, producer.protection_id), NOT_FOUND, 404)
    assert control.list_protection_sources() == ()
    assert _control_rows(config) == before

    remaining = ("switching", "verifying", "completed") if stop_phase == "auth_fenced" else ("verifying", "completed")
    for phase in remaining:
        control.transition_request(producer.request_id, to_phase=phase)
    assert _protection(control, producer.protection_id).review.target_id == producer.protection_id
    control.close()


def test_should_raise_history_unavailable_when_producer_fence_evidence_is_missing(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "1" * 31 + "7")
    fence = _row(config, "recovery_request_fence", "request_id", producer.request_id)
    assert fence is not None
    _exec(config, "DELETE FROM recovery_request_fence WHERE request_id = ?", (producer.request_id,))
    before = _control_rows(config)
    _expect(lambda: _protection(control, producer.protection_id), HISTORY_UNAVAILABLE, 500)
    _expect(control.list_protection_sources, HISTORY_UNAVAILABLE, 500)
    assert _control_rows(config) == before
    columns, marks = ",".join(fence), ",".join("?" for _ in fence)
    _exec(config, f"INSERT INTO recovery_request_fence({columns}) VALUES({marks})", tuple(fence.values()))
    assert _protection(control, producer.protection_id).review.target_id == producer.protection_id
    control.close()


def test_should_report_wrong_protection_pin_before_pending_change_at_accept(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "1" * 31 + "8")
    publication = _protection(control, producer.protection_id)
    pin_id, target = publication.review.pin_id, producer.protection_id
    _exec(config, _SET_PIN_KEY, (target, pin_id))
    control.prepare_generation_fence()
    before = _control_rows(config)
    _expect(lambda: _accept(control, publication, "protection", target, "2" * 31 + "8"), REVIEW_MISMATCH, 409)
    assert _control_rows(config) == before
    control.abort_generation_fence()
    _exec(config, _SET_PIN_KEY, ("protection:" + target, pin_id))
    assert _accept(control, publication, "protection", target, "2" * 31 + "8").request.phase == "accepted"
    control.close()


def test_should_keep_full_set_admission_before_pin_at_accept(tmp_path: Path) -> None:
    config, _clock, _snapshot, control = _initialized(tmp_path)
    target, request_id = "5" * 32, "2" * 31 + "9"
    seed_full_set_review_metadata(config, target, manifest_sha256=MANIFEST)
    actor = _actor(_active_generation(control))
    publication = control.publish_review(actor, **_selector("full_set", target), proof=_proof())
    corrupt = "UPDATE set_catalog SET manifest_sha256 = ? WHERE set_id = ?"
    _exec(config, _SET_PIN_KEY, ("other", publication.review.pin_id))
    _exec(config, corrupt, ("bad", target))
    before = _control_rows(config)
    _expect(lambda: _accept(control, publication, "full_set", target, request_id), STORAGE_INVALID, 500)
    assert _control_rows(config) == before
    _exec(config, corrupt, (MANIFEST, target))
    _expect(lambda: _accept(control, publication, "full_set", target, request_id), REVIEW_MISMATCH, 409)
    _exec(config, _SET_PIN_KEY, (target, publication.review.pin_id))
    assert _accept(control, publication, "full_set", target, request_id).request.phase == "accepted"
    control.close()


def test_should_keep_full_set_admission_before_pin_at_staging(tmp_path: Path) -> None:
    config, _clock, _snapshot, control = _initialized(tmp_path)
    request_id = "5" * 31 + "6"
    _full_set_request(control, config, _actor(_active_generation(control)), request_id)
    control.transition_request(request_id, to_phase="protection_verified")
    authority = control.read_request_source_authority(request_id)
    usable = "UPDATE set_catalog SET usable = ? WHERE set_id = ?"
    _exec(config, _SET_PIN_KEY, ("other", authority.source_pin_id))
    _exec(config, usable, (0, request_id))
    before = _control_rows(config)
    _expect(lambda: control.publish_staged_verified(authority), UNSUPPORTED, 422)
    assert _control_rows(config) == before
    _exec(config, usable, (1, request_id))
    _expect(lambda: control.publish_staged_verified(authority), STORAGE_INVALID, 500)
    _exec(config, _SET_PIN_KEY, (request_id, authority.source_pin_id))
    assert control.publish_staged_verified(authority).phase == "staged_verified"
    control.close()


def test_should_replay_exact_protection_accept_before_source_checks(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "1" * 31 + "9")
    publication = _protection(control, producer.protection_id)
    accept = (control, publication, "protection", producer.protection_id, "2" * 31 + "a")
    assert _accept(*accept).replayed is False
    _exec(config, _DEACTIVATE_PAIR, (producer.pair_id,))
    before = _control_rows(config)
    assert _accept(*accept).replayed is True
    assert _control_rows(config) == before
    control.close()


def test_should_refuse_stored_protection_request_while_kind_is_disabled(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "1" * 31 + "a")
    request_id = "2" * 31 + "b"
    _consumer_request(control, producer.protection_id, request_id, stop_phase="protection_verified")
    authority = control.read_request_source_authority(request_id)
    monkeypatch.setattr(recovery_control, "TARGET_KINDS", frozenset({"full_set"}))
    before = _control_rows(config)
    _expect(lambda: control.read_request_source_authority(request_id), STORAGE_INVALID, 500)
    # The receipt itself is well formed: the stored kind is what refuses, not its validation.
    _expect(lambda: control.read_request_source_authority(request_id, expected=authority), STORAGE_INVALID, 500)
    _expect(lambda: control.publish_staged_verified(authority), STORAGE_INVALID, 500)
    assert _control_rows(config) == before
    _patch_kinds(monkeypatch)
    assert control.publish_staged_verified(authority).phase == "staged_verified"
    control.close()


# --- wrong-kind pins refused both ways ------------------------------------


def test_should_refuse_full_set_pin_key_used_for_protection(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "c" * 31 + "1")
    # A real registered full_set whose id equals the protection id, so full_set admission would pass.
    seed_full_set_review_metadata(config, producer.protection_id, manifest_sha256=MANIFEST)
    actor = _actor(_active_generation(control))
    full_publication = control.publish_review(
        actor,
        target_kind="full_set",
        target_id=producer.protection_id,
        expected_manifest_sha256=MANIFEST,
        compatibility_digest=COMPAT,
        contract_digest=CONTRACT,
        proof=_proof(),
    )
    raw_pin = _row(config, "pin", "pin_id", full_publication.review.pin_id)
    assert raw_pin is not None and raw_pin["set_id"] == producer.protection_id

    _exec(
        config,
        "UPDATE recovery_review SET target_kind = 'protection' WHERE review_id = ?",
        (full_publication.review.review_id,),
    )
    accept_kwargs = {
        "request_id": "c" * 31 + "2",
        "review_id": full_publication.review.review_id,
        "token": full_publication.token,
        "target_kind": "protection",
        "target_id": producer.protection_id,
        "expected_manifest_sha256": MANIFEST,
        "compatibility_digest": COMPAT,
        "contract_digest": CONTRACT,
    }
    before = _control_rows(config)
    error = _expect(lambda: control.accept_request(actor, **accept_kwargs), REVIEW_MISMATCH, 409)
    assert error.detail == "恢复确认来源保护已失效"
    assert _control_rows(config) == before
    _exec(
        config,
        "UPDATE recovery_review SET target_kind = 'full_set' WHERE review_id = ?",
        (full_publication.review.review_id,),
    )
    restored_kwargs = {**accept_kwargs, "target_kind": "full_set"}
    assert control.accept_request(actor, **restored_kwargs).request.phase == "accepted"
    control.close()


def test_should_refuse_protection_pin_key_used_for_full_set(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "c" * 31 + "3")
    seed_full_set_review_metadata(config, producer.protection_id, manifest_sha256=MANIFEST)
    actor = _actor(_active_generation(control))
    protection_publication = _protection(control, producer.protection_id)
    keyed_pin = _row(config, "pin", "pin_id", protection_publication.review.pin_id)
    assert keyed_pin is not None and keyed_pin["set_id"] == "protection:" + producer.protection_id

    _exec(
        config,
        "UPDATE recovery_review SET target_kind = 'full_set' WHERE review_id = ?",
        (protection_publication.review.review_id,),
    )
    accept_kwargs = {
        "request_id": "c" * 31 + "4",
        "review_id": protection_publication.review.review_id,
        "token": protection_publication.token,
        "target_kind": "full_set",
        "target_id": producer.protection_id,
        "expected_manifest_sha256": MANIFEST,
        "compatibility_digest": COMPAT,
        "contract_digest": CONTRACT,
    }
    before = _control_rows(config)
    _expect(lambda: control.accept_request(actor, **accept_kwargs), REVIEW_MISMATCH, 409)
    assert _control_rows(config) == before
    _exec(
        config,
        "UPDATE recovery_review SET target_kind = 'protection' WHERE review_id = ?",
        (protection_publication.review.review_id,),
    )
    restored_kwargs = {**accept_kwargs, "target_kind": "protection"}
    assert control.accept_request(actor, **restored_kwargs).request.phase == "accepted"
    control.close()


@pytest.mark.parametrize("kind", ["protection", "full_set"])
def test_should_refuse_wrong_kind_pin_key_at_staging_then_succeed(tmp_path: Path, monkeypatch, kind: str) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "c" * 31 + "5")
    request_id = "c" * 31 + "6"
    if kind == "protection":
        _consumer_request(control, producer.protection_id, request_id, stop_phase="protection_verified")
        right, wrong = "protection:" + producer.protection_id, producer.protection_id
    else:
        _full_set_request(control, config, _actor(_active_generation(control)), request_id)
        control.transition_request(request_id, to_phase="protection_verified")
        right, wrong = request_id, "protection:" + request_id
    authority = control.read_request_source_authority(request_id)
    pin_id = authority.source_pin_id
    assert _row(config, "pin", "pin_id", pin_id)["set_id"] == right

    _exec(config, "UPDATE pin SET set_id = ? WHERE pin_id = ?", (wrong, pin_id))
    before = _control_rows(config)
    _expect(lambda: control.read_request_source_authority(request_id), STORAGE_INVALID, 500)
    _expect(lambda: control.publish_staged_verified(authority), STORAGE_INVALID, 500)
    assert _control_rows(config) == before
    if kind == "protection":
        # Wrong pin and lost source together: the pin is checked first.
        manifest = "UPDATE recovery_protection_artifact SET manifest_sha256 = ? WHERE protection_id = ?"
        _exec(config, manifest, ("0" * 64, producer.protection_id))
        before = _control_rows(config)
        _expect(lambda: control.publish_staged_verified(authority), STORAGE_INVALID, 500)
        assert _control_rows(config) == before
        _exec(config, "UPDATE pin SET set_id = ? WHERE pin_id = ?", (right, pin_id))
        _expect(lambda: control.publish_staged_verified(authority), UNSUPPORTED, 422)
        _exec(config, manifest, (MANIFEST, producer.protection_id))
    _exec(config, "UPDATE pin SET set_id = ? WHERE pin_id = ?", (right, pin_id))
    assert control.publish_staged_verified(authority).phase == "staged_verified"
    control.close()


# --- receipt binding validation -------------------------------------------


class _LooseString(str):
    """A str subclass that claims to equal anything."""

    __hash__ = str.__hash__

    def __eq__(self, other):
        return True

    def __ne__(self, other):
        return False


@pytest.mark.parametrize("field", ["producer_request_id", "pair_id", "pre_generation"])
def test_should_refuse_non_exact_string_binding_fields_then_accept_genuine(
    tmp_path: Path, monkeypatch, field: str
) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "d" * 31 + "3")
    request_id = "d" * 31 + "4"
    _consumer_request(control, producer.protection_id, request_id, stop_phase="protection_verified")
    authority = control.read_request_source_authority(request_id)
    wrong = _LooseString("0" * len(getattr(authority.protection_binding, field)))
    forged = dataclasses.replace(
        authority, protection_binding=dataclasses.replace(authority.protection_binding, **{field: wrong})
    )
    before = _control_rows(config)
    _expect(lambda: control.read_request_source_authority(request_id, expected=forged), INVALID_INPUT, 400)
    _expect(lambda: control.publish_staged_verified(forged), INVALID_INPUT, 400)
    assert _control_rows(config) == before
    assert control.publish_staged_verified(authority).phase == "staged_verified"
    control.close()


def test_should_refuse_non_exact_target_kind_then_accept_genuine(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "d" * 31 + "5")

    def publish(kind: str):
        return control.publish_review(
            _actor(_active_generation(control)),
            target_kind=kind,
            target_id=producer.protection_id,
            expected_manifest_sha256=MANIFEST,
            compatibility_digest=COMPAT,
            contract_digest=CONTRACT,
            proof=_proof(),
        )

    before = _control_rows(config)
    _expect(lambda: publish(_LooseString("protection")), INVALID_INPUT, 400)
    assert _control_rows(config) == before
    assert publish("protection").review.target_kind == "protection"
    control.close()


@pytest.mark.parametrize("field", ["target_id", "expected_manifest_sha256", "compatibility_digest", "contract_digest"])
def test_should_refuse_non_exact_selector_strings_then_accept_genuine(tmp_path: Path, monkeypatch, field: str) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "d" * 31 + "6")
    actor = _actor(_active_generation(control))
    selector = {
        "target_kind": "protection",
        "target_id": producer.protection_id,
        "expected_manifest_sha256": MANIFEST,
        "compatibility_digest": COMPAT,
        "contract_digest": CONTRACT,
    }
    forged = {**selector, field: _LooseString("0" * len(selector[field]))}
    before = _control_rows(config)
    _expect(lambda: control.publish_review(actor, **forged, proof=_proof()), INVALID_INPUT, 400)
    assert _control_rows(config) == before

    publication = control.publish_review(actor, **selector, proof=_proof())
    request = {
        "request_id": "d" * 31 + "7",
        "review_id": publication.review.review_id,
        "token": publication.token,
    }
    before = _control_rows(config)
    _expect(lambda: control.accept_request(actor, **request, **forged), INVALID_INPUT, 400)
    assert _control_rows(config) == before
    assert control.accept_request(actor, **request, **selector).request.phase == "accepted"
    control.close()


def test_should_refuse_missing_extra_or_malformed_protection_binding(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "d" * 31 + "1")
    request_id = "d" * 31 + "2"
    _consumer_request(control, producer.protection_id, request_id, stop_phase="protection_verified")
    authority = control.read_request_source_authority(request_id)
    binding_cls = _api(recovery_types, "ProtectionSourceBinding")
    read = control.read_request_source_authority

    # Missing binding, extra binding on full_set, wrong class, wrong field types.
    malformed = [
        dataclasses.replace(authority, protection_binding=None),
        dataclasses.replace(
            authority,
            protection_binding=dataclasses.replace(authority.protection_binding, pre_counter=False),
        ),
        dataclasses.replace(
            authority,
            protection_binding=dataclasses.replace(authority.protection_binding, producer_request_id="bad"),
        ),
        dataclasses.replace(
            authority,
            protection_binding=dataclasses.replace(authority.protection_binding, pair_id="bad"),
        ),
        dataclasses.replace(
            authority,
            protection_binding=dataclasses.replace(authority.protection_binding, pre_generation="bad"),
        ),
        dataclasses.replace(
            authority,
            protection_binding=dataclasses.replace(authority.protection_binding, pre_counter=-1),
        ),
        dataclasses.replace(
            authority,
            protection_binding=dataclasses.replace(authority.protection_binding, pre_counter=1),
        ),
    ]

    class _SubBinding(binding_cls):
        pass

    genuine = authority.protection_binding
    subclass = _SubBinding(
        producer_request_id=genuine.producer_request_id,
        pair_id=genuine.pair_id,
        pre_counter=genuine.pre_counter,
        pre_generation=genuine.pre_generation,
    )
    malformed.append(dataclasses.replace(authority, protection_binding=subclass))

    for item in malformed:
        _expect(lambda item=item: read(request_id, expected=item), INVALID_INPUT, 400)

    # Well-formed but altered: passes the shape check, then disagrees with control.
    for field, length in (("producer_request_id", 32), ("pair_id", 32), ("pre_generation", 64)):
        altered = dataclasses.replace(
            authority, protection_binding=dataclasses.replace(authority.protection_binding, **{field: "9" * length})
        )
        _expect(lambda altered=altered: read(request_id, expected=altered), STALE_STATE, 409)
        _expect(lambda altered=altered: control.publish_staged_verified(altered), STALE_STATE, 409)

    # A full_set receipt must reject any non-None binding. Receipt-shape validation
    # runs before any request lookup, so a forged full_set shape is rejected even
    # though no full_set request exists in this state.
    forged_full_set = dataclasses.replace(authority, target_kind="full_set")
    _expect(lambda: read(request_id, expected=forged_full_set), INVALID_INPUT, 400)
    # The genuine receipt still agrees.
    assert read(request_id, expected=authority) == authority
    control.close()


# --- pin lifecycle ---------------------------------------------------------


def test_should_release_only_own_pin_on_cancel_expiry_and_request_end(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "e" * 31 + "1")
    actor = _actor(_active_generation(control))
    store = ControlStore(config)
    try:
        assert store.is_pinned(producer.protection_id) is False

        first = _protection(control, producer.protection_id)
        # A second actor's full_set review must keep its own raw-id pin, so cancelling
        # or accepting only the protection-family review proves the owner-only release.
        other_actor = _actor(_active_generation(control), user_id=2, username="admin-b")
        seed_full_set_review_metadata(config, "e" * 31 + "9", manifest_sha256=MANIFEST)
        control.publish_review(
            other_actor,
            target_kind="full_set",
            target_id="e" * 31 + "9",
            expected_manifest_sha256=MANIFEST,
            compatibility_digest=COMPAT,
            contract_digest=CONTRACT,
            proof=_proof(),
        )
        assert store.is_pinned(producer.protection_id) is False
        assert store.is_pinned("e" * 31 + "9") is True

        assert control.cancel_review(first.review.review_id, actor) is True
        pins_after_cancel = {(pin["set_id"], pin["purpose"]) for pin in _pins(config)}
        assert ("protection:" + producer.protection_id, "recovery_review") not in pins_after_cancel
        assert ("e" * 31 + "9", "recovery_review") in pins_after_cancel
        assert store.is_pinned(producer.protection_id) is False

        expired = _protection(control, producer.protection_id)
        clock.advance(400)
        # Published later, so it is still valid when the protection review expires.
        control.publish_review(
            other_actor,
            target_kind="full_set",
            target_id="e" * 31 + "9",
            expected_manifest_sha256=MANIFEST,
            compatibility_digest=COMPAT,
            contract_digest=CONTRACT,
            proof=_proof(),
        )
        clock.advance(301)
        assert control.sweep_expired_reviews() >= 1
        pins_after_expiry = {(pin["set_id"], pin["purpose"]) for pin in _pins(config)}
        assert ("protection:" + producer.protection_id, "recovery_review") not in pins_after_expiry
        assert store.is_pinned(producer.protection_id) is False
        assert _row(config, "recovery_review", "review_id", expired.review.review_id) is None
        assert ("e" * 31 + "9", "recovery_review") in pins_after_expiry

        ended = _protection(control, producer.protection_id)
        accepted = control.accept_request(
            actor,
            request_id="e" * 31 + "2",
            review_id=ended.review.review_id,
            token=ended.token,
            target_kind="protection",
            target_id=producer.protection_id,
            expected_manifest_sha256=MANIFEST,
            compatibility_digest=COMPAT,
            contract_digest=CONTRACT,
        )
        assert accepted.request.phase == "accepted"
        assert ("protection:" + producer.protection_id, "recovery_request") in {
            (pin["set_id"], pin["purpose"]) for pin in _pins(config)
        }
        assert store.is_pinned(producer.protection_id) is False
        control.transition_request("e" * 31 + "2", to_phase="aborted_before_switch")
        pins_after_end = {(pin["set_id"], pin["purpose"]) for pin in _pins(config)}
        assert ("protection:" + producer.protection_id, "recovery_request") not in pins_after_end
        assert ("e" * 31 + "9", "recovery_review") in pins_after_end
        assert store.is_pinned(producer.protection_id) is False
    finally:
        store.close()
    control.close()


def test_should_keep_other_admins_pin_on_the_same_protection(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    producer = _build_producer(control, config, clock, "e" * 31 + "3")
    target = producer.protection_id
    other_actor = _actor(_active_generation(control), user_id=2, username="admin-b")

    def pin_ids() -> set[int]:
        return {pin["pin_id"] for pin in _pins(config) if pin["set_id"] == "protection:" + target}

    other = control.publish_review(other_actor, **_selector("protection", target), proof=_proof()).review.pin_id
    cancelled = _protection(control, target).review
    assert pin_ids() == {other, cancelled.pin_id}
    assert control.cancel_review(cancelled.review_id, _actor(_active_generation(control))) is True
    assert pin_ids() == {other}

    ended = _protection(control, target)
    request_id = "e" * 31 + "4"
    _accept(control, ended, "protection", target, request_id)
    assert pin_ids() == {other, ended.review.pin_id}
    control.transition_request(request_id, to_phase="aborted_before_switch")
    assert pin_ids() == {other}
    control.close()


# --- read-only list --------------------------------------------------------


def test_should_list_protection_sources_for_empty_eligible_and_ineligible(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    list_sources = _api(control, "list_protection_sources")
    source_cls = _api(recovery_types, "ProtectionSource")

    # Empty (registry absent) -> empty tuple, and nothing to publish.
    assert list_sources() == ()
    _expect(lambda: _protection(control, "0" * 32), NOT_FOUND, 404)
    # Without a registry no copy exists, so a pending change does not matter.
    control.prepare_generation_fence()
    assert list_sources() == ()
    control.abort_generation_fence()

    completed = _build_producer(control, config, clock, "f" * 31 + "1", outcome="completed")
    rolled = _build_producer(control, config, clock, "f" * 31 + "2", outcome="rolled_back")
    sources = list_sources()
    assert all(type(item) is source_cls for item in sources)
    by_id = {item.protection_id: item for item in sources}
    assert len(sources) == 2
    for artifact, outcome in ((completed, "completed"), (rolled, "rolled_back")):
        row = _artifact_row(config, artifact.protection_id)
        assert row["created_at"] and row["verified_at"]
        assert dataclasses.asdict(by_id[artifact.protection_id]) == {
            "protection_id": artifact.protection_id,
            "manifest_sha256": MANIFEST,
            "producer_request_id": artifact.request_id,
            "producer_outcome": outcome,
            "created_at": row["created_at"],
            "verified_at": row["verified_at"],
            "total_bytes": 4096,
            "stored_bytes": 4608,
        }

    # Only the ineligible row is skipped, whichever position it has in the listing.
    for ineligible, eligible in ((completed, rolled), (rolled, completed)):
        pair = _pair_row(config, ineligible.pair_id)
        _exec(config, _DEACTIVATE_PAIR, (ineligible.pair_id,))
        assert [item.protection_id for item in list_sources()] == [eligible.protection_id]
        _exec(
            config,
            "UPDATE recovery_retained_pair SET state = 'active', protection_id = ?,"
            " old_generation_id = ?, activated_at = ? WHERE pair_id = ?",
            (pair["protection_id"], pair["old_generation_id"], pair["activated_at"], ineligible.pair_id),
        )
    assert list_sources() == sources
    control.close()


def test_should_raise_on_pending_and_corrupt_state_from_list(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    _patch_kinds(monkeypatch)
    list_sources = _api(control, "list_protection_sources")
    producer = _build_producer(control, config, clock, "f" * 31 + "3")

    control.prepare_generation_fence()
    _expect(list_sources, STALE_STATE, 409)
    control.abort_generation_fence()
    assert producer.protection_id in {item.protection_id for item in list_sources()}

    # An existing registry reports a pending change even when it holds no rows.
    artifact_row = _artifact_row(config, producer.protection_id)
    _exec(config, "DELETE FROM recovery_protection_artifact")
    control.prepare_generation_fence()
    _expect(list_sources, STALE_STATE, 409)
    control.abort_generation_fence()
    _restore_artifact(config, artifact_row)

    # A contradiction found while checking one row is raised, never skipped.
    pair = _pair_row(config, producer.pair_id)
    change = "UPDATE recovery_retained_pair SET old_generation_id = ? WHERE pair_id = ?"
    _exec(config, change, ("c" * 32, producer.pair_id))
    _expect(list_sources, STORAGE_INVALID, 500)
    _exec(config, change, (pair["old_generation_id"], producer.pair_id))

    _exec(
        config,
        "UPDATE recovery_retained_pair SET protection_id = ? WHERE pair_id = ?",
        ("9" * 32, producer.pair_id),
    )
    before = _control_rows(config)
    _expect(list_sources, STORAGE_INVALID, 500)
    assert _control_rows(config) == before
    _exec(
        config,
        "UPDATE recovery_retained_pair SET protection_id = ? WHERE pair_id = ?",
        (pair["protection_id"], producer.pair_id),
    )
    assert producer.protection_id in {item.protection_id for item in list_sources()}
    control.close()


def test_should_refuse_protection_while_kind_is_disabled(tmp_path: Path, monkeypatch) -> None:
    config, clock, _snapshot, control = _initialized(tmp_path)
    monkeypatch.setattr(recovery_control, "TARGET_KINDS", frozenset({"full_set"}))
    producer = _build_producer(control, config, clock, "f" * 31 + "4")
    actor = _actor(_active_generation(control))
    before = _control_rows(config)
    _expect(
        lambda: control.publish_review(
            actor,
            target_kind="protection",
            target_id=producer.protection_id,
            expected_manifest_sha256=MANIFEST,
            compatibility_digest=COMPAT,
            contract_digest=CONTRACT,
            proof=_proof(),
        ),
        INVALID_INPUT,
        400,
    )
    assert _control_rows(config) == before
    _patch_kinds(monkeypatch)
    assert _protection(control, producer.protection_id).review.target_id == producer.protection_id
    control.close()
