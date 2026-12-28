"""C8 external recovery control: reviews/requests/journal/plans/attempts/pairs in control.sqlite3."""

from __future__ import annotations

import hashlib
import sqlite3
import threading
from pathlib import Path

import pytest

from src.services import system_recovery_control as recovery_control
from src.services import system_recovery_generation as generation
from src.services.system_backup_control import ControlStore, OperationOwner
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_errors import SystemRecoveryError
from src.services.system_recovery_types import (
    MAINTENANCE_NORMAL,
    MAINTENANCE_RECOVERY_BLOCKED,
    MAINTENANCE_RECOVERY_IN_PROGRESS,
    MAX_PLAN_BYTES,
    MAX_RETENTION_PAIRS,
    MAX_STORED_PAIRS,
    PROOF_MAX_ACTOR_FAILURES,
    PROOF_MAX_INSTALLATION_FAILURES,
    PROOF_WINDOW_SECONDS,
    REVIEW_TTL_SECONDS,
    ActivationPlanDescriptor,
    RecoveryActor,
    TargetAdminProof,
    plan_descriptor_digest,
    recovery_contract_digest,
)
from tests.recovery_control_helpers import FakeClock, direct_control_connect, make_config, write_sentinel_db


def _initialized(tmp_path: Path):
    clock = FakeClock()
    config = make_config(tmp_path)
    write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    snapshot = provider.initialize()
    provider.close()
    control = SystemRecoveryControl(config, clock=clock)
    return config, clock, snapshot, control


def _fence_request(config, clock, request_id: str):
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    try:
        provider.load()
        return provider.fence(request_id=request_id)
    finally:
        provider.close()


def _boot(monkeypatch: pytest.MonkeyPatch, boot_id: str) -> None:
    monkeypatch.setattr(recovery_control, "current_process_instance_id", lambda: boot_id, raising=False)


def _actor(generation_id: str, *, user_id: int = 1, username: str = "admin", auth_version: int = 3) -> RecoveryActor:
    return RecoveryActor(user_id=user_id, username=username, auth_version=auth_version, generation=generation_id)


def _proof(**overrides) -> TargetAdminProof:
    values = {
        "target_user_id": 7,
        "target_username": "backup-admin",
        "verified_at": "2026-12-17T12:00:00Z",
    }
    values.update(overrides)
    return TargetAdminProof(**values)


def _publish(
    control: SystemRecoveryControl,
    actor: RecoveryActor,
    *,
    target_kind: str = "full_set",
    target_id: str = "c" * 32,
    manifest: str = "d" * 64,
    compatibility: str = "e" * 64,
    contract: str = "f" * 64,
):
    from tests.recovery_lifecycle_helpers import seed_full_set_review_metadata

    seed_full_set_review_metadata(control._config, target_id, manifest_sha256=manifest)
    return control.publish_review(
        actor,
        target_kind=target_kind,
        target_id=target_id,
        expected_manifest_sha256=manifest,
        compatibility_digest=compatibility,
        contract_digest=contract,
        proof=_proof(),
    )


def _accept_kwargs(
    publication,
    *,
    target_kind: str = "full_set",
    target_id: str = "c" * 32,
    manifest: str = "d" * 64,
    compatibility: str = "e" * 64,
    contract: str = "f" * 64,
    request_id: str = "1" * 32,
) -> dict:
    return {
        "request_id": request_id,
        "review_id": publication.review.review_id,
        "token": publication.token,
        "target_kind": target_kind,
        "target_id": target_id,
        "expected_manifest_sha256": manifest,
        "compatibility_digest": compatibility,
        "contract_digest": contract,
    }


def _plan(kind: str, plan_id: str, *, sha: str = "a" * 64, binding: str = "b" * 64, size: int = 1024):
    return ActivationPlanDescriptor(
        plan_kind=kind,
        plan_id=plan_id,
        plan_sha256=sha,
        byte_length=size,
        binding_digest=binding,
    )


def _request_ready_staged(control: SystemRecoveryControl, actor: RecoveryActor, *, request_id: str = "1" * 32):
    publication = _publish(control, actor)
    accepted = control.accept_request(actor, **_accept_kwargs(publication, request_id=request_id))
    request_id = accepted.request.request_id
    for phase in ("admission_closed", "quiescent", "protection_verified", "staged_verified"):
        control.transition_request(request_id, to_phase=phase)
    control.record_activation_plan(request_id, _plan("target", "a" * 32))
    control.record_activation_plan(request_id, _plan("rollback", "b" * 32))
    return request_id


# --- shared control DB / C7 compatibility ---------------------------------


@pytest.mark.integration
def test_should_keep_recovery_tables_in_same_control_sqlite_and_preserve_c7_state(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    c7 = ControlStore(config)
    c7.initialize()
    policy = c7.save_policy(expected_generation=0, policy=c7.get_policy().policy.with_changes(age_days=21))
    c7.close()
    sentinel = write_sentinel_db(config)
    before = sentinel.read_bytes()
    provider = generation.SystemRecoveryGenerationProvider(config)
    snapshot = provider.initialize()
    provider.close()
    control = SystemRecoveryControl(config)
    control.check_proof_allowed(1)
    with direct_control_connect(config) as raw:
        tables = {row["name"] for row in raw.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "recovery_request" in tables and "pin" in tables and "owner" in tables
        assert raw.execute("SELECT COUNT(*) AS n FROM policy WHERE id=1").fetchone()["n"] == 1
    reopened = ControlStore(config)
    assert reopened.get_policy().generation == policy.generation
    assert reopened.get_policy().policy.age_days == 21
    reopened.close()
    assert sentinel.read_bytes() == before
    assert snapshot.counter == 0
    control.close()


# --- proof failure rate gate ----------------------------------------------


@pytest.mark.integration
def test_should_limit_proof_failures_per_actor_and_installation_persisted_across_restart(tmp_path: Path) -> None:
    _config, clock, _snapshot, control = _initialized(tmp_path)
    for user_id in (1, 2):
        control.check_proof_allowed(user_id)
    for _ in range(PROOF_MAX_ACTOR_FAILURES):
        control.record_proof_failure(1)
    for _ in range(PROOF_MAX_ACTOR_FAILURES):
        control.record_proof_failure(2)
    with pytest.raises(SystemRecoveryError) as actor_limit:
        control.check_proof_allowed(1)
    assert actor_limit.value.code == "SYSTEM_RECOVERY_PROOF_LIMIT"
    assert actor_limit.value.status_code == 429
    control.check_proof_allowed(3)
    # Persists across a fresh process/control instance.
    reopened = SystemRecoveryControl(_config, clock=clock)
    with pytest.raises(SystemRecoveryError):
        reopened.check_proof_allowed(1)
    for _ in range(PROOF_MAX_INSTALLATION_FAILURES - 2 * PROOF_MAX_ACTOR_FAILURES):
        control.record_proof_failure(3)
    with pytest.raises(SystemRecoveryError):
        control.check_proof_allowed(4)
    clock.advance(PROOF_WINDOW_SECONDS + 1)
    control.check_proof_allowed(1)
    control.check_proof_allowed(4)
    control.close()
    reopened.close()


# --- reviews ---------------------------------------------------------------


@pytest.mark.integration
def test_should_publish_hashed_token_review_with_proof_metadata_and_pin(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    publication = _publish(control, actor)
    review = publication.review
    assert len(review.review_id) == 32
    assert len(publication.token) == 64
    assert review.expires_at == "2026-12-17T12:10:00Z"
    assert review.proof.target_username == "backup-admin"
    raw = direct_control_connect(config)
    try:
        row = raw.execute("SELECT * FROM recovery_review WHERE review_id=?", (review.review_id,)).fetchone()
        assert row["token_hash"] == hashlib.sha256(publication.token.encode("ascii")).hexdigest()
        assert row["pin_id"] == review.pin_id
        pin = raw.execute("SELECT set_id, purpose FROM pin WHERE pin_id=?", (review.pin_id,)).fetchone()
        assert pin["set_id"] == "c" * 32
        assert pin["purpose"] == "recovery_review"
        columns = {item[1] for item in raw.execute("PRAGMA table_info(recovery_review)")}
        assert "password" not in columns and "token" not in columns
    finally:
        raw.close()
    control.close()
    # The one-time token is never persisted in the control database bytes.
    control_bytes = (Path(config.system_backup_root) / "control.sqlite3").read_bytes()
    assert publication.token.encode("ascii") not in control_bytes
    assert b"not-a-real-password" not in control_bytes
    assert clock.now.tzinfo is not None
    assert REVIEW_TTL_SECONDS == 600


@pytest.mark.integration
def test_should_supersede_actor_review_release_old_pin_and_cap_global_reviews(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    first_actor = _actor(snapshot.generation, user_id=1, username="admin-1")
    first = _publish(control, first_actor)
    second = _publish(control, first_actor)
    raw = direct_control_connect(config)
    try:
        assert raw.execute("SELECT COUNT(*) AS n FROM recovery_review").fetchone()["n"] == 1
        assert (
            raw.execute("SELECT 1 FROM recovery_review WHERE review_id=?", (first.review.review_id,)).fetchone() is None
        )
        assert raw.execute("SELECT 1 FROM pin WHERE pin_id=?", (first.review.pin_id,)).fetchone() is None
        assert raw.execute("SELECT 1 FROM pin WHERE pin_id=?", (second.review.pin_id,)).fetchone() is not None
    finally:
        raw.close()
    for user_id in range(2, 33):
        actor = _actor(snapshot.generation, user_id=user_id, username=f"admin-{user_id}")
        _publish(control, actor, target_id=f"{user_id:032x}")
    with pytest.raises(SystemRecoveryError) as limit:
        _publish(control, _actor(snapshot.generation, user_id=99, username="admin-99"), target_id="9" * 32)
    assert limit.value.code == "SYSTEM_RECOVERY_REVIEW_LIMIT"
    # Superseding one of the live actors still keeps the global count capped.
    _publish(control, first_actor, target_id="8" * 32)
    raw = direct_control_connect(config)
    try:
        assert raw.execute("SELECT COUNT(*) AS n FROM recovery_review").fetchone()["n"] == 32
    finally:
        raw.close()
    control.close()


@pytest.mark.integration
def test_should_expire_reviews_in_bounded_sweep_releasing_only_their_pins(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    publication = _publish(control, actor)
    clock.advance(REVIEW_TTL_SECONDS + 1)
    with pytest.raises(SystemRecoveryError) as expired:
        control.accept_request(actor, **_accept_kwargs(publication))
    assert expired.value.code == "SYSTEM_RECOVERY_REVIEW_EXPIRED"
    assert control.sweep_expired_reviews() == 1
    raw = direct_control_connect(config)
    try:
        assert raw.execute("SELECT COUNT(*) AS n FROM recovery_review").fetchone()["n"] == 0
        assert raw.execute("SELECT COUNT(*) AS n FROM pin").fetchone()["n"] == 0
        assert raw.execute("SELECT COUNT(*) AS n FROM owner").fetchone()["n"] == 0
    finally:
        raw.close()
    control.close()


@pytest.mark.integration
def test_should_sweep_at_most_one_hundred_expired_reviews_per_call(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    raw = direct_control_connect(config)
    try:
        raw.execute("PRAGMA foreign_keys = ON")
        for index in range(105):
            review_id = f"{index:032x}"
            raw.execute(
                "INSERT INTO pin(set_id, purpose, created_at) VALUES(?,?,?)",
                ("c" * 32, "recovery_review", "2026-12-17T11:00:00Z"),
            )
            pin_id = raw.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]
            raw.execute(
                "INSERT INTO recovery_review(review_id,actor_user_id,actor_username,actor_auth_version,generation,"
                "target_kind,target_id,expected_manifest_sha256,compatibility_digest,contract_digest,"
                "target_admin_user_id,target_admin_username,proof_verified_at,token_hash,pin_id,created_at,expires_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    review_id,
                    1000 + index,
                    f"expired-{index}",
                    1,
                    snapshot.generation,
                    "full_set",
                    "c" * 32,
                    "d" * 64,
                    "e" * 64,
                    "f" * 64,
                    7,
                    "backup-admin",
                    "2026-12-17T11:00:00Z",
                    "0" * 64,
                    pin_id,
                    "2026-12-17T11:00:00Z",
                    "2026-12-17T11:10:00Z",
                ),
            )
    finally:
        raw.close()
    clock.advance(1200)
    assert control.sweep_expired_reviews() == 100
    raw = direct_control_connect(config)
    try:
        assert raw.execute("SELECT COUNT(*) AS n FROM recovery_review").fetchone()["n"] == 5
    finally:
        raw.close()
    assert control.sweep_expired_reviews() == 5
    assert control.sweep_expired_reviews() == 0
    control.close()


@pytest.mark.integration
def test_should_cancel_only_matching_actor_review_and_never_release_accepted_request_pin(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    publication = _publish(control, actor)
    with pytest.raises(SystemRecoveryError) as wrong_actor:
        control.cancel_review(publication.review.review_id, _actor(snapshot.generation, user_id=2, username="other"))
    assert wrong_actor.value.code == "SYSTEM_RECOVERY_REVIEW_MISMATCH"
    assert control.cancel_review(publication.review.review_id, actor) is True
    assert control.cancel_review(publication.review.review_id, actor) is False
    second = _publish(control, actor)
    control.accept_request(actor, **_accept_kwargs(second, request_id="2" * 32))
    assert control.cancel_review(second.review.review_id, actor) is False
    raw = direct_control_connect(config)
    try:
        assert raw.execute("SELECT COUNT(*) AS n FROM pin WHERE pin_id=?", (second.review.pin_id,)).fetchone()["n"] == 1
    finally:
        raw.close()
    control.close()


@pytest.mark.integration
def test_should_reject_review_when_external_generation_is_stale(tmp_path: Path) -> None:
    _config, _clock, _snapshot, control = _initialized(tmp_path)
    with pytest.raises(SystemRecoveryError) as stale:
        _publish(control, _actor("0" * 64))
    assert stale.value.code == "SYSTEM_RECOVERY_GENERATION_MISMATCH"
    raw = direct_control_connect(_config)
    try:
        assert raw.execute("SELECT COUNT(*) AS n FROM recovery_review").fetchone()["n"] == 0
        assert raw.execute("SELECT COUNT(*) AS n FROM pin").fetchone()["n"] == 0
    finally:
        raw.close()
    control.close()


# --- acceptance transaction / exactly-once --------------------------------


@pytest.mark.integration
def test_should_accept_request_atomically_with_owner_and_source_pin_transfer(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    sentinel = write_sentinel_db(config)
    before_db = sentinel.read_bytes()
    actor = _actor(snapshot.generation)
    publication = _publish(control, actor)
    accepted = control.accept_request(actor, **_accept_kwargs(publication))
    assert accepted.replayed is False
    view = accepted.request
    assert view.phase == "accepted" and view.outcome is None
    record = control.get_request_record(view.request_id)
    assert record.source_pin_id == publication.review.pin_id
    raw = direct_control_connect(config)
    try:
        owner = raw.execute("SELECT kind, run_id FROM owner WHERE id=1").fetchone()
        assert (owner["kind"], owner["run_id"]) == ("restore", view.request_id)
        pin = raw.execute("SELECT set_id, purpose FROM pin WHERE pin_id=?", (record.source_pin_id,)).fetchone()
        assert pin["set_id"] == "c" * 32
        assert pin["purpose"] == "recovery_request"
        assert raw.execute("SELECT COUNT(*) AS n FROM recovery_review").fetchone()["n"] == 0
        journal = raw.execute(
            "SELECT event_code FROM recovery_journal WHERE request_id=?", (view.request_id,)
        ).fetchall()
        assert [row["event_code"] for row in journal] == ["accepted"]
        assert raw.execute("SELECT COUNT(*) AS n FROM pin").fetchone()["n"] == 1
    finally:
        raw.close()
    assert sentinel.read_bytes() == before_db
    control.close()


@pytest.mark.integration
def test_should_replay_exact_request_and_reject_mismatched_replay_without_changes(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    publication = _publish(control, actor)
    kwargs = _accept_kwargs(publication)
    first = control.accept_request(actor, **kwargs)
    before = _state_counts(config)
    replay = control.accept_request(actor, **kwargs)
    assert replay.replayed is True
    assert replay.request.request_id == first.request.request_id
    assert _state_counts(config) == before
    mismatches = [
        ("target_id", "9" * 32),
        ("expected_manifest_sha256", "8" * 64),
        ("compatibility_digest", "7" * 64),
        ("contract_digest", "6" * 64),
        ("token", "0" * 64),
        ("review_id", "5" * 32),
    ]
    for key, value in mismatches:
        bad = dict(kwargs)
        bad[key] = value
        with pytest.raises(SystemRecoveryError) as conflict:
            control.accept_request(actor, **bad)
        assert conflict.value.code in {"SYSTEM_RECOVERY_REQUEST_CONFLICT", "SYSTEM_RECOVERY_REVIEW_MISMATCH"}
    assert _state_counts(config) == before
    control.close()


def _state_counts(config) -> tuple[int, int, int, int]:
    raw = direct_control_connect(config)
    try:
        return (
            raw.execute("SELECT COUNT(*) AS n FROM recovery_request").fetchone()["n"],
            raw.execute("SELECT COUNT(*) AS n FROM owner").fetchone()["n"],
            raw.execute("SELECT COUNT(*) AS n FROM pin").fetchone()["n"],
            raw.execute("SELECT COUNT(*) AS n FROM recovery_journal").fetchone()["n"],
        )
    finally:
        raw.close()


@pytest.mark.integration
def test_should_roll_back_acceptance_on_each_write_failure_and_retry_cleanly(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    publication = _publish(control, actor)
    kwargs = _accept_kwargs(publication)
    triggers = [
        ("fail_request", "BEFORE INSERT ON recovery_request"),
        ("fail_owner", "BEFORE INSERT ON owner"),
        ("fail_journal", "BEFORE INSERT ON recovery_journal"),
        ("fail_review_delete", "BEFORE DELETE ON recovery_review"),
        ("fail_pin_update", "BEFORE UPDATE ON pin"),
    ]
    for name, target in triggers:
        raw = direct_control_connect(config)
        try:
            raw.execute(f"CREATE TRIGGER {name} {target} BEGIN SELECT RAISE(ABORT, 'synthetic'); END")
        finally:
            raw.close()
        with pytest.raises(SystemRecoveryError):
            control.accept_request(actor, **kwargs)
        assert _state_counts(config) == (0, 0, 1, 0)
        raw = direct_control_connect(config)
        try:
            review = raw.execute("SELECT COUNT(*) AS n FROM recovery_review").fetchone()["n"]
            pin = raw.execute("SELECT purpose FROM pin").fetchone()
            assert review == 1 and pin["purpose"] == "recovery_review"
            raw.execute(f"DROP TRIGGER {name}")
        finally:
            raw.close()
    accepted = control.accept_request(actor, **kwargs)
    assert accepted.replayed is False
    assert _state_counts(config) == (1, 1, 1, 1)
    control.close()


@pytest.mark.integration
def test_should_report_unknown_outcome_and_leave_no_phantom_on_commit_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    publication = _publish(control, actor)
    kwargs = _accept_kwargs(publication)
    real_commit = recovery_control._commit

    def fail_commit(connection: sqlite3.Connection) -> None:
        raise sqlite3.OperationalError("synthetic commit failure")

    monkeypatch.setattr(recovery_control, "_commit", fail_commit)
    with pytest.raises(SystemRecoveryError) as unknown:
        control.accept_request(actor, **kwargs)
    assert unknown.value.code == "SYSTEM_RECOVERY_OUTCOME_UNKNOWN"
    monkeypatch.setattr(recovery_control, "_commit", real_commit)
    assert _state_counts(config) == (0, 0, 1, 0)
    accepted = control.accept_request(actor, **kwargs)
    assert accepted.replayed is False
    assert _state_counts(config) == (1, 1, 1, 1)
    control.close()


@pytest.mark.integration
def test_should_accept_exactly_once_under_concurrent_same_request(tmp_path: Path) -> None:
    config, _clock, snapshot, _control = _initialized(tmp_path)
    control = SystemRecoveryControl(config)
    actor = _actor(snapshot.generation)
    publication = _publish(control, actor)
    kwargs = _accept_kwargs(publication)
    barrier = threading.Barrier(2)
    outcomes: list[bool] = []
    errors: list[str] = []

    def attempt() -> None:
        barrier.wait()
        try:
            result = control.accept_request(actor, **kwargs)
            outcomes.append(result.replayed)
        except SystemRecoveryError as exc:
            errors.append(exc.code)

    threads = [threading.Thread(target=attempt) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert sorted(outcomes) == [False, True]
    assert _state_counts(config) == (1, 1, 1, 1)
    control.close()


@pytest.mark.integration
def test_should_refuse_second_concurrent_request_without_phantom_owner_or_pin(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor_a = _actor(snapshot.generation, user_id=1, username="admin-a")
    actor_b = _actor(snapshot.generation, user_id=2, username="admin-b")
    pub_a = _publish(control, actor_a, target_id="a" * 32)
    pub_b = _publish(control, actor_b, target_id="b" * 32)
    kwargs_a = _accept_kwargs(pub_a, target_id="a" * 32, request_id="1" * 32)
    kwargs_b = _accept_kwargs(pub_b, target_id="b" * 32, request_id="2" * 32)
    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def attempt(name: str, actor: RecoveryActor, kwargs: dict) -> None:
        barrier.wait()
        try:
            control.accept_request(actor, **kwargs)
            outcomes.append(name)
        except SystemRecoveryError as exc:
            outcomes.append(exc.code)

    threads = [
        threading.Thread(target=attempt, args=("a", actor_a, kwargs_a)),
        threading.Thread(target=attempt, args=("b", actor_b, kwargs_b)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert outcomes.count("SYSTEM_RECOVERY_BUSY") == 1
    assert len([item for item in outcomes if item in {"a", "b"}]) == 1
    raw = direct_control_connect(config)
    try:
        assert raw.execute("SELECT COUNT(*) AS n FROM recovery_request").fetchone()["n"] == 1
        assert raw.execute("SELECT COUNT(*) AS n FROM owner").fetchone()["n"] == 1
        assert raw.execute("SELECT COUNT(*) AS n FROM recovery_review").fetchone()["n"] == 1
        assert raw.execute("SELECT COUNT(*) AS n FROM pin").fetchone()["n"] == 2
    finally:
        raw.close()
    control.close()


@pytest.mark.integration
def test_should_refuse_acceptance_when_full_run_owns_slot_or_retained_pairs_exist(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    c7 = ControlStore(config)
    c7.initialize()
    c7.acquire_active_owner(OperationOwner(kind="full", run_id="f" * 32))
    c7.close()
    publication = _publish(control, actor)
    with pytest.raises(SystemRecoveryError) as busy:
        control.accept_request(actor, **_accept_kwargs(publication))
    assert busy.value.code == "SYSTEM_RECOVERY_BUSY"
    assert _state_counts(config) == (0, 1, 1, 0)
    raw = direct_control_connect(config)
    try:
        owner = raw.execute("SELECT kind, run_id FROM owner WHERE id=1").fetchone()
        assert (owner["kind"], owner["run_id"]) == ("full", "f" * 32)
    finally:
        raw.close()
    # Release C7 owner directly, then fill the retained cap.
    raw = direct_control_connect(config)
    try:
        raw.execute("DELETE FROM owner WHERE id=1")
    finally:
        raw.close()
    accepted = control.accept_request(actor, **_accept_kwargs(publication))
    raw = direct_control_connect(config)
    try:
        for index in range(MAX_STORED_PAIRS):
            raw.execute(
                "INSERT INTO recovery_retained_pair(pair_id,request_id,state,protection_id,"
                "old_generation_id,created_at,activated_at) VALUES(?,?,'incomplete',NULL,NULL,?,NULL)",
                (f"{index + 1:032x}", f"{index + 11:032x}", "2026-12-17T12:00:00Z"),
            )
    finally:
        raw.close()
    control.transition_request(accepted.request.request_id, to_phase="aborted_before_switch")
    next_pub = _publish(control, actor, target_id="e" * 32)
    with pytest.raises(SystemRecoveryError) as retained:
        control.accept_request(
            actor,
            **_accept_kwargs(next_pub, target_id="e" * 32, request_id="4" * 32),
        )
    assert retained.value.code == "SYSTEM_RECOVERY_RETAINED_LIMIT"
    assert _state_counts(config)[0] == 1
    assert _state_counts(config)[1] == 0
    raw = direct_control_connect(config)
    try:
        assert raw.execute("SELECT COUNT(*) AS n FROM recovery_review").fetchone()["n"] == 1
    finally:
        raw.close()
    control.close()


@pytest.mark.integration
def test_should_reject_acceptance_on_review_mismatch_expiry_actor_change_and_generation_change(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    publication = _publish(control, actor)
    wrong_actor = _actor(snapshot.generation, user_id=2, username="other")
    with pytest.raises(SystemRecoveryError) as mismatch:
        control.accept_request(wrong_actor, **_accept_kwargs(publication))
    assert mismatch.value.code == "SYSTEM_RECOVERY_REVIEW_MISMATCH"
    changed_version = _actor(snapshot.generation, auth_version=4)
    with pytest.raises(SystemRecoveryError):
        control.accept_request(changed_version, **_accept_kwargs(publication))
    wrong_token = dict(_accept_kwargs(publication), token="0" * 64)
    with pytest.raises(SystemRecoveryError) as token_mismatch:
        control.accept_request(actor, **wrong_token)
    assert token_mismatch.value.code == "SYSTEM_RECOVERY_REVIEW_MISMATCH"
    wrong_target = dict(_accept_kwargs(publication), target_id="9" * 32)
    with pytest.raises(SystemRecoveryError):
        control.accept_request(actor, **wrong_target)
    assert _state_counts(config) == (0, 0, 1, 0)
    clock.advance(REVIEW_TTL_SECONDS + 1)
    with pytest.raises(SystemRecoveryError) as expired:
        control.accept_request(actor, **_accept_kwargs(publication))
    assert expired.value.code == "SYSTEM_RECOVERY_REVIEW_EXPIRED"
    assert _state_counts(config) == (0, 0, 1, 0)
    control.close()


@pytest.mark.integration
def test_should_bind_acceptance_to_current_external_generation(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    publication = _publish(control, actor)
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    provider.load()
    provider.fence()
    provider.close()
    with pytest.raises(SystemRecoveryError) as stale:
        control.accept_request(actor, **_accept_kwargs(publication))
    assert stale.value.code in {"SYSTEM_RECOVERY_GENERATION_MISMATCH", "SYSTEM_RECOVERY_REVIEW_MISMATCH"}
    assert _state_counts(config) == (0, 0, 1, 0)
    control.close()


# --- request transitions, journal, activation plans -----------------------


@pytest.mark.integration
def test_should_enforce_closed_request_phase_transitions_and_terminal_owner_release(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = _request_ready_staged(control, actor)
    with pytest.raises(SystemRecoveryError) as skip:
        control.transition_request(request_id, to_phase="completed")
    assert skip.value.code == "SYSTEM_RECOVERY_STALE_STATE"
    with pytest.raises(SystemRecoveryError):
        control.transition_request(request_id, to_phase="admission_closed")
    with pytest.raises(SystemRecoveryError):
        control.transition_request(request_id, to_phase="auth_fenced")
    _fence_request(config, clock, request_id)
    control.transition_request(request_id, to_phase="switching")
    control.transition_request(request_id, to_phase="verifying")
    view = control.transition_request(request_id, to_phase="completed")
    assert view.phase == "completed" and view.outcome == "completed"
    with pytest.raises(SystemRecoveryError):
        control.transition_request(request_id, to_phase="blocked")
    raw = direct_control_connect(config)
    try:
        assert raw.execute("SELECT COUNT(*) AS n FROM owner").fetchone()["n"] == 0
        pin = raw.execute("SELECT COUNT(*) AS n FROM pin").fetchone()["n"]
        assert pin == 0  # owned request source pin released with the terminal transaction
        events = [
            row["event_code"]
            for row in raw.execute(
                "SELECT event_code FROM recovery_journal WHERE request_id=? ORDER BY seq", (request_id,)
            )
        ]
        assert events[:5] == ["accepted", "admission_closed", "quiescent", "protection_verified", "staged_verified"]
        assert events[-1] == "completed"
        assert "plan_recorded" in events
        assert "fence_committed" in events and "auth_fenced" in events
    finally:
        raw.close()
    control.close()


@pytest.mark.integration
def test_should_require_fixed_activation_plan_descriptors_before_fencing_and_keep_them_immutable(
    tmp_path: Path,
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    publication = _publish(control, actor)
    accepted = control.accept_request(actor, **_accept_kwargs(publication))
    request_id = accepted.request.request_id
    for phase in ("admission_closed", "quiescent", "protection_verified", "staged_verified"):
        control.transition_request(request_id, to_phase=phase)
    with pytest.raises(SystemRecoveryError) as manual:
        control.transition_request(request_id, to_phase="auth_fenced")
    assert manual.value.code == "SYSTEM_RECOVERY_STALE_STATE"
    with pytest.raises(SystemRecoveryError) as missing:
        control.activation_plans_ready(request_id)
    assert missing.value.code == "SYSTEM_RECOVERY_PLAN_REQUIRED"
    target = _plan("target", "a" * 32)
    rollback = _plan("rollback", "b" * 32)
    first = control.record_activation_plan(request_id, target)
    assert first.descriptor_sha256 == plan_descriptor_digest(target)
    assert len(first.descriptor_sha256) == 64
    assert control.record_activation_plan(request_id, target).descriptor_sha256 == first.descriptor_sha256
    with pytest.raises(SystemRecoveryError):
        control.record_activation_plan(request_id, _plan("target", "a" * 32, sha="c" * 64))
    with pytest.raises(SystemRecoveryError):
        control.record_activation_plan(request_id, _plan("rollback", "a" * 32))
    with pytest.raises(SystemRecoveryError):
        control.activation_plans_ready(request_id)
    control.record_activation_plan(request_id, rollback)
    assert control.activation_plans_ready(request_id) is True
    plans = control.list_activation_plans(request_id)
    assert [plan.plan_kind for plan in plans] == ["target", "rollback"]
    with pytest.raises(SystemRecoveryError):
        control.record_activation_plan(request_id, _plan("rollback", "d" * 32, size=MAX_PLAN_BYTES + 1))
    _fence_request(config, clock, request_id)
    assert control.get_request(request_id).phase == "auth_fenced"
    with pytest.raises(SystemRecoveryError):
        control.record_activation_plan(request_id, _plan("target", "e" * 32))
    control.close()


@pytest.mark.integration
def test_should_bound_request_and_journal_projections_without_private_fields(tmp_path: Path) -> None:
    _config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    publication = _publish(control, actor)
    accepted = control.accept_request(actor, **_accept_kwargs(publication))
    request_id = accepted.request.request_id
    control.append_journal(request_id, "protection_started")
    journal = control.list_journal(request_id, limit=100)
    assert journal.total == 2
    assert [entry.seq for entry in journal.items] == [1, 2]
    assert [entry.event_code for entry in journal.items] == ["accepted", "protection_started"]
    with pytest.raises(SystemRecoveryError):
        control.list_journal(request_id, limit=101)
    view = control.get_request(request_id)
    assert view.target_id == "c" * 32
    assert not hasattr(view, "source_pin_id")
    assert not hasattr(view, "input_hash")
    page = control.list_requests(limit=1)
    assert page.total == 1 and page.limit == 1 and len(page.items) == 1
    with pytest.raises(SystemRecoveryError):
        control.list_requests(limit=0)
    with pytest.raises(SystemRecoveryError):
        control.get_request("9" * 32)
    with pytest.raises(SystemRecoveryError):
        control.append_journal(request_id, "not_a_closed_event")
    control.close()


# --- switch intents / expected vs actual identities -----------------------


@pytest.mark.integration
def test_should_record_per_resource_switch_intents_and_expected_actual_identities(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = _request_ready_staged(control, actor)
    expected = "a" * 64
    with pytest.raises(SystemRecoveryError):
        control.record_switch_intent(
            request_id,
            resource_kind="database",
            action="park_old",
            expected_identity_sha256=expected,
        )
    _fence_request(config, clock, request_id)
    intent = control.record_switch_intent(
        request_id,
        resource_kind="database",
        action="park_old",
        expected_identity_sha256=expected,
    )
    assert intent.intent_seq == 1 and intent.result_code == "intent" and intent.actual_identity_sha256 is None
    retried = control.record_switch_intent(
        request_id,
        resource_kind="database",
        action="park_old",
        expected_identity_sha256=expected,
    )
    assert retried.intent_seq == intent.intent_seq
    verified = control.complete_switch_intent(
        request_id, intent.intent_seq, actual_identity_sha256=expected, verified=True
    )
    assert verified.result_code == "verified" and verified.matched is True
    repeated = control.complete_switch_intent(
        request_id, intent.intent_seq, actual_identity_sha256=expected, verified=True
    )
    assert repeated == verified
    with pytest.raises(SystemRecoveryError):
        control.complete_switch_intent(request_id, intent.intent_seq, actual_identity_sha256="b" * 64, verified=True)
    second = control.record_switch_intent(
        request_id,
        resource_kind="logos",
        action="activate_staged",
        expected_identity_sha256=expected,
    )
    mismatch = control.complete_switch_intent(
        request_id, second.intent_seq, actual_identity_sha256="b" * 64, verified=True
    )
    assert mismatch.result_code == "mismatch" and mismatch.matched is False
    assert mismatch.actual_identity_sha256 == "b" * 64
    with pytest.raises(SystemRecoveryError):
        control.complete_switch_intent(request_id, second.intent_seq, actual_identity_sha256="c" * 64, verified=True)
    third = control.record_switch_intent(
        request_id,
        resource_kind="history_objects",
        action="restore_old",
        expected_identity_sha256=expected,
    )
    failed = control.complete_switch_intent(
        request_id, third.intent_seq, actual_identity_sha256=expected, verified=False
    )
    assert failed.result_code == "failed" and failed.matched is False
    items = control.list_switch_intents(request_id)
    assert [item.intent_seq for item in items] == [1, 2, 3]
    for bad_kwargs in (
        {"resource_kind": "unknown", "action": "park_old", "expected_identity_sha256": expected},
        {"resource_kind": "database", "action": "unknown", "expected_identity_sha256": expected},
        {"resource_kind": "database", "action": "park_old", "expected_identity_sha256": "short"},
    ):
        with pytest.raises(SystemRecoveryError):
            control.record_switch_intent(request_id, **bad_kwargs)
    control.close()


# --- rollback attempts ----------------------------------------------------


@pytest.mark.integration
def test_should_limit_rollback_attempts_to_two_across_boots_and_one_per_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = _request_ready_staged(control, actor)
    with pytest.raises(SystemRecoveryError):
        control.begin_rollback_attempt(request_id, process_instance_id="1" * 32)
    _fence_request(config, clock, request_id)
    _boot(monkeypatch, "a" * 32)
    first = control.begin_rollback_attempt(request_id, process_instance_id="a" * 32)
    assert first.attempt_no == 1 and first.status == "in_progress"
    assert control.get_request(request_id).phase == "rolling_back"
    with pytest.raises(SystemRecoveryError) as same_process:
        control.begin_rollback_attempt(request_id, process_instance_id="a" * 32)
    assert same_process.value.code == "SYSTEM_RECOVERY_RESTART_REQUIRED"
    failed = control.fail_rollback_attempt(request_id, 1, detail_code="rollback_failed")
    assert failed.status == "failed"
    view = control.get_request(request_id)
    assert view.phase == "rolling_back" and view.outcome == "rollback_pending_restart"
    assert view.rollback_attempts_used == 1 and view.rollback_attempts_remaining == 1
    _boot(monkeypatch, "b" * 32)
    second = control.begin_rollback_attempt(request_id, process_instance_id="b" * 32)
    assert second.attempt_no == 2
    control.fail_rollback_attempt(request_id, 2, detail_code="verification_failed")
    blocked_view = control.get_request(request_id)
    assert blocked_view.phase == "blocked" and blocked_view.outcome == "blocked"
    _boot(monkeypatch, "c" * 32)
    with pytest.raises(SystemRecoveryError) as exhausted:
        control.begin_rollback_attempt(request_id, process_instance_id="c" * 32)
    assert exhausted.value.code == "SYSTEM_RECOVERY_ATTEMPT_EXHAUSTED"
    attempts = control.list_attempts(request_id)
    assert [attempt.attempt_no for attempt in attempts] == [1, 2]
    raw = direct_control_connect(config)
    try:
        assert raw.execute("SELECT COUNT(*) AS n FROM owner").fetchone()["n"] == 1
        assert raw.execute("SELECT COUNT(*) AS n FROM pin").fetchone()["n"] == 1
    finally:
        raw.close()
    assert control.maintenance_status() == MAINTENANCE_RECOVERY_BLOCKED
    control.close()


@pytest.mark.integration
def test_should_complete_verified_rollback_release_owner_and_return_to_normal_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = _request_ready_staged(control, actor)
    _fence_request(config, clock, request_id)
    _boot(monkeypatch, "a" * 32)
    attempt = control.begin_rollback_attempt(request_id, process_instance_id="a" * 32)
    assert control.maintenance_status() == MAINTENANCE_RECOVERY_IN_PROGRESS
    completed = control.complete_rollback_attempt(request_id, attempt.attempt_no)
    assert completed.status == "verified"
    view = control.get_request(request_id)
    assert view.phase == "rolled_back" and view.outcome == "rolled_back"
    assert control.maintenance_status() == MAINTENANCE_NORMAL
    raw = direct_control_connect(config)
    try:
        assert raw.execute("SELECT COUNT(*) AS n FROM owner").fetchone()["n"] == 0
        assert raw.execute("SELECT COUNT(*) AS n FROM pin").fetchone()["n"] == 0
    finally:
        raw.close()
    _boot(monkeypatch, "b" * 32)
    with pytest.raises(SystemRecoveryError):
        control.begin_rollback_attempt(request_id, process_instance_id="b" * 32)
    control.close()


@pytest.mark.integration
def test_should_treat_interrupted_in_progress_attempt_as_consumed_on_next_boot(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = _request_ready_staged(control, actor)
    _fence_request(config, clock, request_id)
    first = control.begin_rollback_attempt(request_id, process_instance_id="a" * 32)
    assert first.status == "in_progress"
    second = control.begin_rollback_attempt(request_id, process_instance_id="b" * 32)
    assert second.attempt_no == 2
    attempts = control.list_attempts(request_id)
    assert attempts[0].status == "failed"
    assert attempts[0].detail_code == "interrupted"
    assert attempts[1].status == "in_progress"
    control.close()


@pytest.mark.integration
def test_should_refuse_unknown_attempt_numbers_and_invalid_details(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = _request_ready_staged(control, actor)
    _fence_request(config, clock, request_id)
    _boot(monkeypatch, "a" * 32)
    attempt = control.begin_rollback_attempt(request_id, process_instance_id="a" * 32)
    with pytest.raises(SystemRecoveryError):
        control.fail_rollback_attempt(request_id, attempt.attempt_no, detail_code="not_closed")
    with pytest.raises(SystemRecoveryError):
        control.fail_rollback_attempt(request_id, 2, detail_code="io_error")
    with pytest.raises(SystemRecoveryError):
        control.complete_rollback_attempt(request_id, 2)
    with pytest.raises(SystemRecoveryError):
        control.begin_rollback_attempt(request_id, process_instance_id="short")
    control.close()


# --- retained pairs / maintenance status ----------------------------------


@pytest.mark.integration
def test_should_cap_retained_generation_pairs_at_four_plus_one_temporary_counting_incomplete_and_active(
    tmp_path: Path,
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    pairs = []
    for index in range(1, MAX_RETENTION_PAIRS + 1):
        publication = _publish(control, actor, target_id=f"{index:032x}")
        accepted = control.accept_request(
            actor, **_accept_kwargs(publication, target_id=f"{index:032x}", request_id=f"{index:032x}")
        )
        pair = control.record_retained_pair(accepted.request.request_id)
        retried = control.record_retained_pair(accepted.request.request_id)
        assert retried.pair_id == pair.pair_id
        pairs.append(pair)
        control.transition_request(accepted.request.request_id, to_phase="aborted_before_switch")
    digest = recovery_contract_digest(pairs[0].pair_id)
    no_pair_publication = _publish(control, actor, target_id="6" * 32, contract=digest)
    no_pair = control.accept_request(
        actor,
        **_accept_kwargs(
            no_pair_publication,
            target_id="6" * 32,
            request_id="6" * 32,
            contract=digest,
        ),
    )
    control.transition_request(no_pair.request.request_id, to_phase="aborted_before_switch")
    publication = _publish(control, actor, target_id="5" * 32, contract=digest)
    accepted = control.accept_request(
        actor,
        **_accept_kwargs(publication, target_id="5" * 32, request_id="5" * 32, contract=digest),
    )
    five_id = accepted.request.request_id
    fifth = control.record_retained_pair(five_id)
    assert fifth.pair_id not in {pair.pair_id for pair in pairs}
    assert control.count_retained_pairs() == MAX_STORED_PAIRS
    activated = control.activate_retained_pair(pairs[0].pair_id, protection_id="a" * 32, old_generation_id="b" * 32)
    assert activated.state == "active"
    assert activated.protection_id == "a" * 32
    assert (
        control.activate_retained_pair(pairs[0].pair_id, protection_id="a" * 32, old_generation_id="b" * 32).state
        == "active"
    )
    with pytest.raises(SystemRecoveryError) as limit:
        control.record_retained_pair(no_pair.request.request_id)
    assert limit.value.code == "SYSTEM_RECOVERY_RETAINED_LIMIT"
    assert control.count_retained_pairs() == MAX_STORED_PAIRS
    page = control.list_retained_pairs(limit=2)
    assert page.total == MAX_STORED_PAIRS and len(page.items) == 2
    assert not hasattr(control, "delete_retained_pair")
    control.close()


@pytest.mark.integration
def test_should_report_only_coarse_maintenance_status_codes(tmp_path: Path) -> None:
    _config, _clock, snapshot, control = _initialized(tmp_path)
    assert control.maintenance_status() == MAINTENANCE_NORMAL
    actor = _actor(snapshot.generation)
    publication = _publish(control, actor)
    accepted = control.accept_request(actor, **_accept_kwargs(publication))
    assert control.maintenance_status() == MAINTENANCE_RECOVERY_IN_PROGRESS
    control.transition_request(accepted.request.request_id, to_phase="aborted_before_switch")
    assert control.maintenance_status() == MAINTENANCE_NORMAL
    control.close()


# --- round 1 consolidated repair regressions -------------------------------


@pytest.mark.integration
def test_should_reject_manual_auth_fence_abort_after_prepare_and_release_owned_pin_only(
    tmp_path: Path,
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    publication = _publish(control, actor)
    request_id = control.accept_request(actor, **_accept_kwargs(publication)).request.request_id
    for phase in ("admission_closed", "quiescent", "protection_verified", "staged_verified"):
        control.transition_request(request_id, to_phase=phase)
    control.record_activation_plan(request_id, _plan("target", "a" * 32))
    control.record_activation_plan(request_id, _plan("rollback", "b" * 32))
    c7 = ControlStore(config)
    c7.initialize()
    unrelated_pin = c7.pin_set("9" * 32, purpose="c7_unrelated")
    c7.close()
    control.prepare_generation_fence(request_id=request_id)
    with pytest.raises(SystemRecoveryError):
        control.transition_request(request_id, to_phase="aborted_before_switch")
    raw = direct_control_connect(config)
    try:
        assert raw.execute("SELECT COUNT(*) AS n FROM owner").fetchone()["n"] == 1
        assert raw.execute("SELECT COUNT(*) AS n FROM pin WHERE purpose='recovery_request'").fetchone()["n"] == 1
    finally:
        raw.close()
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    try:
        provider.load()
    finally:
        provider.close()
    control.transition_request(request_id, to_phase="aborted_before_switch")
    raw = direct_control_connect(config)
    try:
        assert (
            raw.execute("SELECT COUNT(*) AS n FROM recovery_request WHERE request_id=?", (request_id,)).fetchone()["n"]
            == 1
        )
        old = raw.execute("SELECT phase, outcome FROM recovery_request WHERE request_id=?", (request_id,)).fetchone()
        assert old["phase"] == "aborted_before_switch"
        assert raw.execute("SELECT COUNT(*) AS n FROM owner").fetchone()["n"] == 0
        assert raw.execute("SELECT COUNT(*) AS n FROM pin WHERE purpose='recovery_request'").fetchone()["n"] == 0
        assert raw.execute("SELECT COUNT(*) AS n FROM pin WHERE pin_id=?", (unrelated_pin,)).fetchone()["n"] == 1
    finally:
        raw.close()
    control.close()


@pytest.mark.integration
def test_should_keep_request_pin_and_owner_when_rollback_blocks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = _request_ready_staged(control, actor)
    _fence_request(config, clock, request_id)
    _boot(monkeypatch, "a" * 32)
    control.begin_rollback_attempt(request_id, process_instance_id="a" * 32)
    control.fail_rollback_attempt(request_id, 1, detail_code="rollback_failed")
    _boot(monkeypatch, "b" * 32)
    control.begin_rollback_attempt(request_id, process_instance_id="b" * 32)
    control.fail_rollback_attempt(request_id, 2, detail_code="rollback_failed")
    assert control.get_request(request_id).phase == "blocked"
    raw = direct_control_connect(config)
    try:
        assert raw.execute("SELECT COUNT(*) AS n FROM owner").fetchone()["n"] == 1
        assert raw.execute("SELECT COUNT(*) AS n FROM pin WHERE purpose='recovery_request'").fetchone()["n"] == 1
    finally:
        raw.close()
    _boot(monkeypatch, "c" * 32)
    with pytest.raises(SystemRecoveryError):
        control.complete_rollback_attempt(request_id, 2)
    with pytest.raises(SystemRecoveryError):
        control.transition_request(request_id, to_phase="aborted_before_switch")
    control.close()


@pytest.mark.integration
def test_should_refuse_rollback_completion_and_failure_for_wrong_boot_attempt_or_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = _request_ready_staged(control, actor)
    _fence_request(config, clock, request_id)
    _boot(monkeypatch, "a" * 32)
    attempt = control.begin_rollback_attempt(request_id, process_instance_id="a" * 32)
    _boot(monkeypatch, "b" * 32)
    with pytest.raises(SystemRecoveryError):
        control.complete_rollback_attempt(request_id, attempt.attempt_no)
    with pytest.raises(SystemRecoveryError):
        control.fail_rollback_attempt(request_id, attempt.attempt_no, detail_code="rollback_failed")
    _boot(monkeypatch, "a" * 32)
    clock.advance(601)
    with pytest.raises(SystemRecoveryError):
        control.complete_rollback_attempt(request_id, attempt.attempt_no)
    with pytest.raises(SystemRecoveryError):
        control.fail_rollback_attempt(request_id, attempt.attempt_no, detail_code="rollback_failed")
    assert control.get_request(request_id).phase == "rolling_back"
    assert control.list_attempts(request_id)[0].status == "in_progress"
    control.close()


@pytest.mark.integration
def test_should_persist_blocked_and_interrupted_attempts_before_exhaustion_error(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = _request_ready_staged(control, actor)
    _fence_request(config, clock, request_id)
    control.begin_rollback_attempt(request_id, process_instance_id="a" * 32)
    control.begin_rollback_attempt(request_id, process_instance_id="b" * 32)
    with pytest.raises(SystemRecoveryError) as exhausted:
        control.begin_rollback_attempt(request_id, process_instance_id="c" * 32)
    assert exhausted.value.code == "SYSTEM_RECOVERY_ATTEMPT_EXHAUSTED"
    assert control.get_request(request_id).phase == "blocked"
    assert control.get_request(request_id).outcome == "blocked"
    attempts = control.list_attempts(request_id)
    assert [(item.attempt_no, item.status, item.detail_code) for item in attempts] == [
        (1, "failed", "interrupted"),
        (2, "failed", "interrupted"),
    ]
    raw = direct_control_connect(config)
    try:
        assert raw.execute("SELECT COUNT(*) AS n FROM owner").fetchone()["n"] == 1
    finally:
        raw.close()
    control.close()


@pytest.mark.integration
def test_should_refuse_rollback_begin_when_owner_missing_or_phase_pre_fence(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = _request_ready_staged(control, actor)
    with pytest.raises(SystemRecoveryError):
        control.begin_rollback_attempt(request_id, process_instance_id="a" * 32)
    _fence_request(config, clock, request_id)
    raw = direct_control_connect(config)
    try:
        raw.execute("DELETE FROM owner WHERE id=1")
    finally:
        raw.close()
    with pytest.raises(SystemRecoveryError):
        control.begin_rollback_attempt(request_id, process_instance_id="a" * 32)
    assert control.get_request(request_id).phase == "auth_fenced"
    assert control.list_attempts(request_id) == ()
    control.close()


@pytest.mark.integration
def test_should_hide_review_token_from_repr_and_preserve_token_hash_binding(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    publication = _publish(control, actor)
    assert publication.token not in repr(publication)
    assert "token=" not in repr(publication)
    raw = direct_control_connect(config)
    try:
        row = raw.execute(
            "SELECT token_hash FROM recovery_review WHERE review_id=?", (publication.review.review_id,)
        ).fetchone()
        assert row["token_hash"] == hashlib.sha256(publication.token.encode("ascii")).hexdigest()
    finally:
        raw.close()
    control.close()


@pytest.mark.integration
def test_should_keep_generic_journal_append_informational_only_and_refuse_terminal_writes(
    tmp_path: Path,
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    publication = _publish(control, actor)
    request_id = control.accept_request(actor, **_accept_kwargs(publication)).request.request_id
    for event in (
        "fence_prepared",
        "fence_committed",
        "auth_fenced",
        "staged_verified",
        "rolling_back",
        "rollback_attempt_started",
        "completed",
        "blocked",
        "rolled_back",
        "switch_intent_recorded",
    ):
        with pytest.raises(SystemRecoveryError):
            control.append_journal(request_id, event)
    control.append_journal(request_id, "protection_started")
    events = [entry.event_code for entry in control.list_journal(request_id).items]
    assert events == ["accepted", "protection_started"]
    control.transition_request(request_id, to_phase="aborted_before_switch")
    with pytest.raises(SystemRecoveryError):
        control.append_journal(request_id, "protection_started")
    control.close()


@pytest.mark.integration
def test_should_bound_switch_intents_and_bind_explicit_step_identity(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = _request_ready_staged(control, actor)
    _fence_request(config, clock, request_id)
    expected = "a" * 64
    first = control.record_switch_intent(
        request_id,
        resource_kind="database",
        action="park_old",
        expected_identity_sha256=expected,
        step_id="1" * 32,
    )
    second = control.record_switch_intent(
        request_id,
        resource_kind="database",
        action="park_old",
        expected_identity_sha256=expected,
        step_id="2" * 32,
    )
    assert first.intent_seq != second.intent_seq
    repeat = control.record_switch_intent(
        request_id,
        resource_kind="database",
        action="park_old",
        expected_identity_sha256=expected,
        step_id="1" * 32,
    )
    assert repeat.intent_seq == first.intent_seq
    with pytest.raises(SystemRecoveryError):
        control.record_switch_intent(
            request_id,
            resource_kind="logos",
            action="park_old",
            expected_identity_sha256=expected,
            step_id="1" * 32,
        )
    for index in range(3, 65):
        control.record_switch_intent(
            request_id,
            resource_kind="database",
            action="park_old",
            expected_identity_sha256=expected,
            step_id=f"{index:032x}",
        )
    with pytest.raises(SystemRecoveryError):
        control.record_switch_intent(
            request_id,
            resource_kind="database",
            action="park_old",
            expected_identity_sha256=expected,
            step_id="f" * 32,
        )
    assert len(control.list_switch_intents(request_id)) == 64
    control.close()


@pytest.mark.integration
def test_should_refuse_switch_intent_mutation_before_fence_and_after_terminal(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = _request_ready_staged(control, actor)
    expected = "a" * 64
    with pytest.raises(SystemRecoveryError):
        control.record_switch_intent(
            request_id,
            resource_kind="database",
            action="park_old",
            expected_identity_sha256=expected,
        )
    _fence_request(config, clock, request_id)
    intent = control.record_switch_intent(
        request_id,
        resource_kind="database",
        action="park_old",
        expected_identity_sha256=expected,
    )
    control.transition_request(request_id, to_phase="switching")
    control.transition_request(request_id, to_phase="verifying")
    control.complete_switch_intent(request_id, intent.intent_seq, actual_identity_sha256=expected, verified=True)
    control.transition_request(request_id, to_phase="completed")
    with pytest.raises(SystemRecoveryError):
        control.record_switch_intent(
            request_id,
            resource_kind="logos",
            action="park_old",
            expected_identity_sha256=expected,
        )
    with pytest.raises(SystemRecoveryError):
        control.complete_switch_intent(request_id, intent.intent_seq, actual_identity_sha256=expected, verified=True)
    control.close()


@pytest.mark.integration
def test_should_reserve_release_and_fail_proof_attempts_with_conservative_counts(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    reservation = control.reserve_proof_attempt(11)
    assert reservation.actor_user_id == 11 and reservation.reservation_id > 0
    assert reservation.expires_at > reservation.reserved_at
    control.check_proof_allowed(11)
    with pytest.raises(SystemRecoveryError):
        control.release_proof_reservation(reservation.reservation_id, actor_user_id=12)
    with pytest.raises(SystemRecoveryError):
        control.complete_proof_failure(reservation.reservation_id, actor_user_id=12)
    control.release_proof_reservation(reservation.reservation_id, actor_user_id=11)
    with pytest.raises(SystemRecoveryError):
        control.release_proof_reservation(reservation.reservation_id, actor_user_id=11)
    for index in range(4):
        item = control.reserve_proof_attempt(11)
        control.complete_proof_failure(item.reservation_id, actor_user_id=11)
    fifth = control.reserve_proof_attempt(11)
    with pytest.raises(SystemRecoveryError) as limit:
        control.reserve_proof_attempt(11)
    assert limit.value.code == "SYSTEM_RECOVERY_PROOF_LIMIT"
    with pytest.raises(SystemRecoveryError):
        control.check_proof_allowed(11)
    control.release_proof_reservation(fifth.reservation_id, actor_user_id=11)
    clock.advance(PROOF_WINDOW_SECONDS + 1)
    control.check_proof_allowed(11)
    control.reserve_proof_attempt(11)
    control.close()


@pytest.mark.integration
def test_should_not_oversubscribe_proof_admission_under_two_connection_barrier(tmp_path: Path) -> None:
    config, clock, _snapshot, _control = _initialized(tmp_path)
    setup = SystemRecoveryControl(config, clock=clock)
    for _ in range(4):
        reservation = setup.reserve_proof_attempt(21)
        setup.complete_proof_failure(reservation.reservation_id, actor_user_id=21)
    setup.close()
    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def attempt() -> None:
        control = SystemRecoveryControl(config, clock=clock)
        barrier.wait()
        try:
            control.reserve_proof_attempt(21)
            outcomes.append("reserved")
        except SystemRecoveryError as exc:
            outcomes.append(exc.code)
        finally:
            control.close()

    threads = [threading.Thread(target=attempt) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(outcomes) == ["SYSTEM_RECOVERY_PROOF_LIMIT", "reserved"]
    raw = direct_control_connect(config)
    try:
        assert (
            raw.execute("SELECT COUNT(*) AS n FROM recovery_proof_attempt WHERE actor_user_id=21").fetchone()["n"] == 5
        )
    finally:
        raw.close()


@pytest.mark.integration
def test_should_probe_control_with_normal_readonly_transaction_without_immutable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _clock, _snapshot, control = _initialized(tmp_path)
    control.close()
    seen: list[str] = []
    real_connect = recovery_control.sqlite3.connect

    def capture(database, *args, **kwargs):
        seen.append(str(database))
        return real_connect(database, *args, **kwargs)

    monkeypatch.setattr(recovery_control.sqlite3, "connect", capture)
    probe = recovery_control.probe_control(config)
    assert probe.present and probe.install is not None and probe.generation is not None
    assert seen and all("immutable" not in uri and "mode=ro" in uri for uri in seen)
    for uri in seen:
        assert uri.startswith("file:/proc/self/fd/")
        assert uri.endswith("/control.sqlite3?mode=ro")


@pytest.mark.integration
def test_should_not_create_missing_control_or_touch_business_db_on_probe(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    sentinel = write_sentinel_db(config)
    before = sentinel.read_bytes()
    probe = recovery_control.probe_control(config)
    assert probe.present is False
    assert not Path(config.system_backup_root).exists()
    assert sentinel.read_bytes() == before
