"""C8 A2b P3a: creating a restore review from an opened, verified backup-era source.

The single internal method opens the selected source, verifies the backup-era
administrator password on a private copy of its database and only then publishes
the review. Every refusal runs beside a positive control in the same test; every
"no file opened" claim is proved with a spy on ``resolve_review_source`` that also
records the successful call. Synthetic roots, sealed sets, captured protections
and synthetic credentials only.
"""

from __future__ import annotations

import dataclasses
import logging
import os
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.services import system_recovery_auth as auth
from src.services import system_recovery_control as recovery_control
from src.services import system_recovery_service as recovery_service
from src.services import system_recovery_types as recovery_types
from src.services import system_recovery_verify as verify
from src.services.auth_service import hash_password
from src.services.system_backup_control import ControlStore
from src.services.system_backup_errors import SystemBackupError
from src.services.system_backup_storage import set_removal_lease
from src.services.system_backup_worker import BackupHost
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_errors import (
    SYSTEM_RECOVERY_BLOCKED,
    SYSTEM_RECOVERY_BUSY,
    SYSTEM_RECOVERY_GENERATION_MISMATCH,
    SYSTEM_RECOVERY_INTEGRITY_FAILED,
    SYSTEM_RECOVERY_INVALID_INPUT,
    SYSTEM_RECOVERY_NOT_FOUND,
    SYSTEM_RECOVERY_OUTCOME_UNKNOWN,
    SYSTEM_RECOVERY_PROOF_LIMIT,
    SYSTEM_RECOVERY_STALE_STATE,
    SYSTEM_RECOVERY_STORAGE_INVALID,
    SystemRecoveryError,
)
from src.services.system_recovery_protection import capture_protection
from src.services.system_recovery_service import RecoverySecurityCallbacks, SystemRecoveryService
from src.services.system_recovery_storage import PHASE_SECONDS
from src.services.system_recovery_types import ActivationPlanDescriptor, RecoveryActor, TargetAdminProof
from tests.recovery_control_helpers import direct_control_connect
from tests.recovery_lifecycle_helpers import (
    admit_registered_full_set,
    enable_synthetic_production,
    initialize_installation,
    run_application,
    seed_full_set_review_metadata,
)
from tests.recovery_storage_helpers import (
    configured_installation_id,
    make_config,
    manifest_sha256,
    seed_business_database,
    write_sealed_full_set,
)
from tests.test_system_recovery_auth_helpers import registered_binding

ADMIN_PASSWORD = "SI_SECRET_PASSWORD_P3A" + "-0001-valid"
WRONG_PASSWORD = "SI_SECRET_PASSWORD_P3A" + "-0002-wrong"
TARGET_ADMIN_ID = 2
TARGET_ADMIN_NAME = "backup-admin"
MANIFEST = "d" * 64
COMPAT = "e" * 64
CONTRACT = "f" * 64
CURRENT_ADMIN_ID = 1
CURRENT_ADMIN_NAME = "admin"
CURRENT_AUTH_VERSION = 7


# --- local helpers ---------------------------------------------------------


class _LooseString(str):
    """A str subclass that claims to equal anything."""

    __hash__ = str.__hash__

    def __eq__(self, other: object) -> bool:
        return True

    def __ne__(self, other: object) -> bool:
        return False


class _SubActor(RecoveryActor):
    pass


def _expect(call, code: str, status: int) -> SystemRecoveryError:
    with pytest.raises(SystemRecoveryError) as caught:
        call()
    assert caught.value.code == code, (caught.value.code, caught.value.detail)
    assert caught.value.status == status, (caught.value.status, caught.value.detail)
    return caught.value


def _expect_auth(call, code: str) -> auth.RecoveryAuthError:
    with pytest.raises(auth.RecoveryAuthError) as caught:
        call()
    assert caught.value.code == code, (caught.value.code, caught.value.detail)
    return caught.value


def _review_rows(config) -> list[sqlite3.Row]:
    connection = direct_control_connect(config)
    try:
        return connection.execute("SELECT * FROM recovery_review ORDER BY created_at").fetchall()
    finally:
        connection.close()


def _pin_rows(config) -> list[tuple[str, str]]:
    connection = direct_control_connect(config)
    try:
        return [(row["set_id"], row["purpose"]) for row in connection.execute("SELECT set_id, purpose FROM pin")]
    finally:
        connection.close()


def _attempt_states(config) -> list[str]:
    connection = direct_control_connect(config)
    try:
        return [row["state"] for row in connection.execute("SELECT state FROM recovery_proof_attempt ORDER BY id")]
    finally:
        connection.close()


def _exec(config, sql: str, params: tuple = ()) -> None:
    connection = direct_control_connect(config)
    try:
        connection.execute(sql, params)
    finally:
        connection.close()


def _scratch_is_empty(config) -> bool:
    scratch = Path(config.system_backup_root) / "recovery" / "scratch"
    return (not scratch.exists()) or list(scratch.iterdir()) == []


def _lease_is_free(directory: Path, set_id: str) -> bool:
    try:
        with set_removal_lease(directory.parent, set_id, timeout=0):
            pass
        return True
    except SystemBackupError as exc:
        if exc.code == "SYSTEM_BACKUP_BUSY":
            return False
        raise


def _sqlite_exec(db_path: Path, statements: list[tuple[str, tuple]]) -> None:
    connection = sqlite3.connect(str(db_path), isolation_level=None)
    try:
        for sql, params in statements:
            connection.execute(sql, params)
    finally:
        connection.close()


def _prepare_source_admins(db_path: Path) -> None:
    """Give the sealed source a real backup-era admin plus the denial variants."""
    hashed = hash_password(ADMIN_PASSWORD)
    _sqlite_exec(
        db_path,
        [
            ("UPDATE user SET hashed_password = ? WHERE id = 2", (hashed,)),
            (
                "INSERT INTO user(id,username,hashed_password,is_admin,auth_version) VALUES(3,?,?,0,3)",
                ("plain-user", hashed),
            ),
            (
                "INSERT INTO user(id,username,hashed_password,is_admin,auth_version) VALUES(4,?,?,1,3)",
                ("broken-hash", "not-a-valid-hash"),
            ),
        ],
    )


def _set_live_admin(db_path: Path, *, is_admin: bool | None = None, auth_version: int | None = None) -> None:
    statements: list[tuple[str, tuple]] = []
    if is_admin is not None:
        statements.append(("UPDATE user SET is_admin = ? WHERE id = ?", (1 if is_admin else 0, CURRENT_ADMIN_ID)))
    if auth_version is not None:
        statements.append(("UPDATE user SET auth_version = ? WHERE id = ?", (auth_version, CURRENT_ADMIN_ID)))
    _sqlite_exec(db_path, statements)


def _callbacks() -> RecoverySecurityCallbacks:
    def unused(_context: Any) -> Any:
        raise AssertionError("review creation must not invoke a recovery security callback")

    return RecoverySecurityCallbacks(soft_revoke_agent_credentials=unused, verify_admin_readiness=unused)


def _delete_pins(config) -> None:
    _exec(config, "DELETE FROM pin")


def _selector(case: SimpleNamespace, **overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "target_kind": "full_set",
        "target_id": case.set_id,
        "expected_manifest_sha256": case.digest,
        "compatibility_digest": COMPAT,
        "contract_digest": CONTRACT,
        "admin_username": TARGET_ADMIN_NAME,
        "admin_password": ADMIN_PASSWORD,
    }
    values.update(overrides)
    return values


def _resolve_spy(monkeypatch, *, record: bool = True) -> list[tuple[str, str]]:
    calls: list[tuple[str, str]] = []
    real = verify.resolve_review_source

    def spy(*args: Any, **kwargs: Any) -> Any:
        if record:
            calls.append((kwargs.get("target_kind"), kwargs.get("target_id")))
        return real(*args, **kwargs)

    monkeypatch.setattr(recovery_service, "resolve_review_source", spy)
    return calls


# --- case builders ---------------------------------------------------------


@contextmanager
def _full_set_case(
    tmp_path: Path,
    monkeypatch,
    *,
    source_statements: tuple[tuple[str, tuple], ...] = (),
    installation_id: str | None = None,
) -> Iterator[SimpleNamespace]:
    config = make_config(tmp_path / "app")
    live = seed_business_database(config, project_revisions={1: 5})
    source_config = make_config(tmp_path / "source")
    source = seed_business_database(source_config, project_revisions={1: 9, 2: 3})
    _prepare_source_admins(source.db_path)
    _sqlite_exec(source.db_path, list(source_statements))
    enable_synthetic_production(monkeypatch)
    initialize_installation(config)
    set_id = "b" * 32
    directory = write_sealed_full_set(
        config,
        source,
        set_id=set_id,
        installation_id_override=installation_id or configured_installation_id(config),
    )
    admit_registered_full_set(config, set_id)
    digest = manifest_sha256(directory)
    _delete_pins(config)
    session = run_application(config)
    control = SystemRecoveryControl(config)
    try:
        assert session.mode == "normal", session.reason_code
        callbacks = _callbacks()
        service = SystemRecoveryService(config, session=session, control=control, callbacks=callbacks)
        actor = RecoveryActor(
            user_id=CURRENT_ADMIN_ID,
            username=CURRENT_ADMIN_NAME,
            auth_version=CURRENT_AUTH_VERSION,
            generation=session.snapshot.generation,
        )
        yield SimpleNamespace(
            config=config,
            live=live,
            session=session,
            control=control,
            callbacks=callbacks,
            service=service,
            actor=actor,
            set_id=set_id,
            directory=directory,
            digest=digest,
        )
    finally:
        control.close()
        session.shutdown()


def _binding(case: SimpleNamespace):
    return registered_binding(case.session, validate_lifecycle=case.session.lock.verify, close_admission=lambda: None)


def _plan(kind: str, request_id: str) -> ActivationPlanDescriptor:
    return ActivationPlanDescriptor(
        plan_kind=kind,
        plan_id=("a" if kind == "target" else "b") + request_id[1:],
        plan_sha256="a" * 64,
        byte_length=1024,
        binding_digest="b" * 64,
    )


def _drive_producer(case: SimpleNamespace, snapshot) -> Any:
    """Drive one real protection producer to ``completed`` (fences the generation once)."""
    producer_request = "1" * 32
    actor = RecoveryActor(
        user_id=CURRENT_ADMIN_ID,
        username=CURRENT_ADMIN_NAME,
        auth_version=CURRENT_AUTH_VERSION,
        generation=snapshot.generation,
    )
    control = case.control
    seed_full_set_review_metadata(case.config, "a" * 32, manifest_sha256=MANIFEST)
    publication = control.publish_review(
        actor,
        target_kind="full_set",
        target_id="a" * 32,
        expected_manifest_sha256=MANIFEST,
        compatibility_digest=COMPAT,
        contract_digest=CONTRACT,
        proof=TargetAdminProof(
            target_user_id=TARGET_ADMIN_ID,
            target_username=TARGET_ADMIN_NAME,
            verified_at="2026-12-17T12:00:00Z",
        ),
    )
    control.accept_request(
        actor,
        request_id=producer_request,
        review_id=publication.review.review_id,
        token=publication.token,
        target_kind="full_set",
        target_id="a" * 32,
        expected_manifest_sha256=MANIFEST,
        compatibility_digest=COMPAT,
        contract_digest=CONTRACT,
    )
    control.transition_request(producer_request, to_phase="admission_closed")
    control.transition_request(producer_request, to_phase="quiescent")
    intent = control.register_protection_intent(producer_request)
    descriptor = capture_protection(
        case.config,
        request_id=producer_request,
        protection_id=intent.protection_id,
        snapshot=snapshot,
    )
    control.complete_protection(
        producer_request,
        protection_id=descriptor.protection_id,
        manifest_sha256=descriptor.manifest_sha256,
        database_bytes=descriptor.database_bytes,
        file_count=descriptor.file_count,
        total_bytes=descriptor.total_bytes,
        stored_bytes=descriptor.stored_bytes,
    )
    control.transition_request(producer_request, to_phase="staged_verified")
    control.record_activation_plan(producer_request, _plan("target", producer_request))
    control.record_activation_plan(producer_request, _plan("rollback", producer_request))
    case.session.provider.fence(request_id=producer_request)
    control.transition_request(producer_request, to_phase="switching")
    control.transition_request(producer_request, to_phase="verifying")
    artifact = control.get_protection_artifact(producer_request)
    control.activate_retained_pair(
        artifact.pair_id,
        protection_id=artifact.protection_id,
        old_generation_id=actor.generation[:32],
    )
    control.transition_request(producer_request, to_phase="completed")
    return descriptor


@contextmanager
def _protection_case(tmp_path: Path, monkeypatch) -> Iterator[SimpleNamespace]:
    config = make_config(tmp_path / "app")
    live = seed_business_database(config, project_revisions={1: 5})
    _set_live_admin(live.db_path, is_admin=True)
    _sqlite_exec(live.db_path, [("UPDATE user SET hashed_password = ? WHERE id = 2", (hash_password(ADMIN_PASSWORD),))])
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    session = run_application(config)
    control = SystemRecoveryControl(config)
    try:
        assert session.mode == "normal", session.reason_code
        descriptor = _drive_producer(SimpleNamespace(config=config, control=control, session=session), snapshot)
        # Post-fence: rebind the session to the new generation (test-only stand-in for B-final).
        session.snapshot = session.provider.snapshot()
        callbacks = _callbacks()
        service = SystemRecoveryService(config, session=session, control=control, callbacks=callbacks)
        actor = RecoveryActor(
            user_id=CURRENT_ADMIN_ID,
            username=CURRENT_ADMIN_NAME,
            auth_version=CURRENT_AUTH_VERSION,
            generation=session.snapshot.generation,
        )
        yield SimpleNamespace(
            config=config,
            live=live,
            session=session,
            control=control,
            callbacks=callbacks,
            service=service,
            actor=actor,
            descriptor=descriptor,
        )
    finally:
        control.close()
        session.shutdown()


# --- the service does not read the enabled source kinds itself --------------


def test_should_not_import_target_kinds() -> None:
    assert not hasattr(recovery_service, "TARGET_KINDS")


# --- successful publication ------------------------------------------------


@pytest.mark.integration
def test_should_publish_full_set_review_with_correct_proof(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        result = case.service.create_review(case.actor, **_selector(case))

        assert type(result) is recovery_service.ReviewCreation
        review = result.publication.review
        assert review.target_kind == "full_set"
        assert review.target_id == case.set_id
        assert review.proof.target_user_id == TARGET_ADMIN_ID
        assert review.proof.target_username == TARGET_ADMIN_NAME
        assert result.preview.source_id == case.set_id
        assert result.preview.manifest_sha256 == case.digest

        rows = _review_rows(case.config)
        assert len(rows) == 1 and rows[0]["review_id"] == review.review_id
        assert _pin_rows(case.config) == [(case.set_id, "recovery_review")]
        assert _attempt_states(case.config) == []
        assert _scratch_is_empty(case.config)
        assert _lease_is_free(case.directory, case.set_id)
        assert result.publication.token not in repr(result)
        assert result.publication.token not in repr(result.publication)


@pytest.mark.integration
def test_should_publish_protection_review_with_both_target_kinds_patched(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(recovery_control, "TARGET_KINDS", frozenset({"full_set", "protection"}))
    monkeypatch.setattr(recovery_types, "TARGET_KINDS", frozenset({"full_set", "protection"}))
    with _protection_case(tmp_path, monkeypatch) as case, _binding(case):
        result = case.service.create_review(
            case.actor,
            target_kind="protection",
            target_id=case.descriptor.protection_id,
            expected_manifest_sha256=case.descriptor.manifest_sha256,
            compatibility_digest=COMPAT,
            contract_digest=CONTRACT,
            admin_username=TARGET_ADMIN_NAME,
            admin_password=ADMIN_PASSWORD,
        )

        review = result.publication.review
        assert review.target_kind == "protection"
        assert review.target_id == case.descriptor.protection_id
        assert review.proof.target_username == TARGET_ADMIN_NAME
        assert result.preview.source_id == case.descriptor.protection_id
        assert _pin_rows(case.config) == [(f"protection:{case.descriptor.protection_id}", "recovery_review")]
        assert _scratch_is_empty(case.config)


# --- proof denials ---------------------------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize(
    ("username", "password"),
    [
        (TARGET_ADMIN_NAME, WRONG_PASSWORD),
        ("ghost-user", ADMIN_PASSWORD),
        ("plain-user", ADMIN_PASSWORD),
        ("broken-hash", ADMIN_PASSWORD),
    ],
)
def test_should_deny_proof_with_one_failed_attempt_and_no_side_effects(
    tmp_path: Path, monkeypatch, username: str, password: str
) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        error = _expect_auth(
            lambda: case.service.create_review(
                case.actor, **_selector(case, admin_username=username, admin_password=password)
            ),
            auth.RECOVERY_AUTH_PROOF_DENIED,
        )
        assert password not in str(error)
        assert _attempt_states(case.config) == ["failed"]
        assert _review_rows(case.config) == []
        assert _pin_rows(case.config) == []
        assert _scratch_is_empty(case.config)
        assert _lease_is_free(case.directory, case.set_id)

        # Positive control: genuine credentials still publish after the denial.
        result = case.service.create_review(case.actor, **_selector(case))
        assert result.publication.review.target_id == case.set_id
        assert _review_rows(case.config) != []


# --- validation before any file is opened ----------------------------------


@pytest.mark.integration
def test_should_refuse_disabled_kind_non_exact_fields_and_bad_digests_before_opening(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(recovery_control, "TARGET_KINDS", frozenset({"full_set"}))
    monkeypatch.setattr(recovery_types, "TARGET_KINDS", frozenset({"full_set"}))
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        calls = _resolve_spy(monkeypatch)
        before_attempts = _attempt_states(case.config)

        disabled = _selector(case, target_kind="protection", target_id="c" * 32)
        _expect(lambda: case.service.create_review(case.actor, **disabled), SYSTEM_RECOVERY_INVALID_INPUT, 400)

        loose_kind = _selector(case, target_kind=_LooseString("full_set"))
        _expect(lambda: case.service.create_review(case.actor, **loose_kind), SYSTEM_RECOVERY_INVALID_INPUT, 400)

        _expect(
            lambda: case.service.create_review(case.actor, **_selector(case, expected_manifest_sha256="bad")),
            SYSTEM_RECOVERY_INVALID_INPUT,
            400,
        )
        _expect(
            lambda: case.service.create_review(case.actor, **_selector(case, target_id="bad")),
            SYSTEM_RECOVERY_INVALID_INPUT,
            400,
        )

        for digest in ("compatibility_digest", "contract_digest"):
            _expect(
                lambda digest=digest: case.service.create_review(case.actor, **_selector(case, **{digest: "bad"})),
                SYSTEM_RECOVERY_INVALID_INPUT,
                400,
            )

        for bad_actor in (
            _SubActor(CURRENT_ADMIN_ID, CURRENT_ADMIN_NAME, CURRENT_AUTH_VERSION, case.actor.generation),
            dataclasses.replace(case.actor, username=_LooseString(CURRENT_ADMIN_NAME)),
            dataclasses.replace(case.actor, generation=_LooseString(case.actor.generation)),
        ):
            _expect(
                lambda bad_actor=bad_actor: case.service.create_review(bad_actor, **_selector(case)),
                SYSTEM_RECOVERY_INVALID_INPUT,
                400,
            )

        assert calls == []
        assert _attempt_states(case.config) == before_attempts
        assert _review_rows(case.config) == []
        assert _pin_rows(case.config) == []

        # Positive control: the genuine full_set selection opens exactly once and publishes.
        result = case.service.create_review(case.actor, **_selector(case))
        assert calls == [("full_set", case.set_id)]
        assert result.publication.review.target_id == case.set_id


@pytest.mark.integration
@pytest.mark.parametrize(
    ("username", "password"),
    [
        (b"admin", "whatever"),
        (CURRENT_ADMIN_NAME, b"whatever"),
        ("   ", ADMIN_PASSWORD),
        (CURRENT_ADMIN_NAME, ""),
        (CURRENT_ADMIN_NAME, "lone\ud800surrogate"),
    ],
)
def test_should_refuse_bad_proof_input_without_opening_or_recording(
    tmp_path: Path, monkeypatch, username: object, password: object
) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        calls = _resolve_spy(monkeypatch)
        error = _expect_auth(
            lambda: case.service.create_review(
                case.actor, **_selector(case, admin_username=username, admin_password=password)
            ),
            auth.RECOVERY_AUTH_PROOF_INPUT_INVALID,
        )
        # A lone surrogate must not leave a chained UnicodeEncodeError holding the value.
        assert error.__cause__ is None
        assert error.__context__ is None
        assert "surrogate" not in str(error)
        assert calls == []
        assert _attempt_states(case.config) == []
        assert _review_rows(case.config) == []

        result = case.service.create_review(case.actor, **_selector(case))
        assert calls == [("full_set", case.set_id)]
        assert result.publication.review.target_id == case.set_id


@pytest.mark.integration
def test_should_report_storage_invalid_when_current_database_is_unreadable(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        calls = _resolve_spy(monkeypatch)
        db_path = Path(case.config.db_path)
        moved = db_path.with_name("crf_editor.moved")
        os.replace(db_path, moved)
        try:
            _expect(
                lambda: case.service.create_review(case.actor, **_selector(case)), SYSTEM_RECOVERY_STORAGE_INVALID, 500
            )
        finally:
            os.replace(moved, db_path)
        assert calls == []
        assert _review_rows(case.config) == []

        result = case.service.create_review(case.actor, **_selector(case))
        assert calls == [("full_set", case.set_id)]
        assert result.publication.review.target_id == case.set_id


# --- refusals before any file is opened ------------------------------------


@pytest.mark.integration
def test_should_refuse_second_concurrent_review_before_opening(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        calls = _resolve_spy(monkeypatch)
        assert recovery_service._REVIEW_LOCK.acquire(blocking=False)
        try:
            _expect(lambda: case.service.create_review(case.actor, **_selector(case)), SYSTEM_RECOVERY_BUSY, 409)
        finally:
            recovery_service._REVIEW_LOCK.release()
        assert calls == []
        assert _review_rows(case.config) == []

        result = case.service.create_review(case.actor, **_selector(case))
        assert calls == [("full_set", case.set_id)]
        assert result.publication.review.target_id == case.set_id


@pytest.mark.integration
def test_should_refuse_active_restore_before_opening(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        calls = _resolve_spy(monkeypatch)
        _exec(
            case.config,
            "INSERT INTO owner(id, kind, run_id) VALUES(1, 'restore', ?)"
            " ON CONFLICT(id) DO UPDATE SET kind = excluded.kind, run_id = excluded.run_id",
            ("e" * 32,),
        )
        try:
            _expect(lambda: case.service.create_review(case.actor, **_selector(case)), SYSTEM_RECOVERY_BUSY, 409)
        finally:
            _exec(case.config, "DELETE FROM owner")
        assert calls == []
        assert _review_rows(case.config) == []

        result = case.service.create_review(case.actor, **_selector(case))
        assert calls == [("full_set", case.set_id)]
        assert result.publication.review.target_id == case.set_id


@pytest.mark.integration
def test_should_refuse_exhausted_proof_attempts_before_opening(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        calls = _resolve_spy(monkeypatch)
        now_epoch = int(time.time())
        issue = [
            (
                "INSERT INTO recovery_proof_attempt(actor_user_id, occurred_epoch, state) VALUES(?,?,'failed')",
                (CURRENT_ADMIN_ID, now_epoch - offset),
            )
            for offset in range(5)
        ]
        for sql, params in issue:
            _exec(case.config, sql, params)
        try:
            _expect(lambda: case.service.create_review(case.actor, **_selector(case)), SYSTEM_RECOVERY_PROOF_LIMIT, 429)
        finally:
            _exec(case.config, "DELETE FROM recovery_proof_attempt")
        assert calls == []
        assert _review_rows(case.config) == []

        result = case.service.create_review(case.actor, **_selector(case))
        assert calls == [("full_set", case.set_id)]
        assert result.publication.review.target_id == case.set_id


# --- the current administrator is checked twice ----------------------------


@pytest.mark.integration
@pytest.mark.parametrize("change", ["demote", "auth_version"])
def test_should_refuse_changed_current_admin_before_start_without_opening(
    tmp_path: Path, monkeypatch, change: str
) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        calls = _resolve_spy(monkeypatch)
        if change == "demote":
            _set_live_admin(case.live.db_path, is_admin=False)
        else:
            _set_live_admin(case.live.db_path, auth_version=CURRENT_AUTH_VERSION + 1)
        try:
            _expect(lambda: case.service.create_review(case.actor, **_selector(case)), SYSTEM_RECOVERY_STALE_STATE, 409)
        finally:
            _set_live_admin(case.live.db_path, is_admin=True, auth_version=CURRENT_AUTH_VERSION)
        assert calls == []
        assert _review_rows(case.config) == []

        result = case.service.create_review(case.actor, **_selector(case))
        assert calls == [("full_set", case.set_id)]
        assert result.publication.review.target_id == case.set_id


@pytest.mark.integration
@pytest.mark.parametrize("change", ["demote", "auth_version"])
def test_should_refuse_changed_current_admin_between_proof_and_publication(
    tmp_path: Path, monkeypatch, change: str
) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        calls = _resolve_spy(monkeypatch)
        real_preview = verify.preview_recovery_source

        def mutating_preview(*args: Any, **kwargs: Any) -> Any:
            preview = real_preview(*args, **kwargs)
            if change == "demote":
                _set_live_admin(case.live.db_path, is_admin=False)
            else:
                _set_live_admin(case.live.db_path, auth_version=CURRENT_AUTH_VERSION + 1)
            return preview

        with monkeypatch.context() as patched:
            patched.setattr(recovery_service, "preview_recovery_source", mutating_preview)
            _expect(lambda: case.service.create_review(case.actor, **_selector(case)), SYSTEM_RECOVERY_STALE_STATE, 409)
        assert calls == [("full_set", case.set_id)]
        assert _review_rows(case.config) == []
        assert _pin_rows(case.config) == []

        _set_live_admin(case.live.db_path, is_admin=True, auth_version=CURRENT_AUTH_VERSION)
        result = case.service.create_review(case.actor, **_selector(case))
        assert result.publication.review.target_id == case.set_id


@pytest.mark.integration
def test_should_refuse_generation_change_before_start_without_opening(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        calls = _resolve_spy(monkeypatch)
        stale_actor = case.actor
        fenced = case.session.provider.fence()
        assert fenced.generation != stale_actor.generation
        _expect(
            lambda: case.service.create_review(stale_actor, **_selector(case)), SYSTEM_RECOVERY_GENERATION_MISMATCH, 409
        )
        assert calls == []
        assert _review_rows(case.config) == []

        # Rebind onto the new generation (test-only stand-in for the B-final rebind).
        case.session.snapshot = case.session.provider.snapshot()
        fresh_actor = dataclasses.replace(case.actor, generation=case.session.snapshot.generation)
        with _binding(case):
            result = case.service.create_review(fresh_actor, **_selector(case))
        assert calls == [("full_set", case.set_id)]
        assert result.publication.review.target_id == case.set_id


@pytest.mark.integration
def test_should_refuse_generation_change_between_proof_and_publication(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        calls = _resolve_spy(monkeypatch)
        first = case.service.create_review(case.actor, **_selector(case))
        first_review = first.publication.review.review_id

        real_preview = verify.preview_recovery_source

        def fencing_preview(*args: Any, **kwargs: Any) -> Any:
            preview = real_preview(*args, **kwargs)
            case.session.provider.fence()
            return preview

        with monkeypatch.context() as patched:
            patched.setattr(recovery_service, "preview_recovery_source", fencing_preview)
            _expect(
                lambda: case.service.create_review(case.actor, **_selector(case)),
                SYSTEM_RECOVERY_GENERATION_MISMATCH,
                409,
            )
        assert calls == [("full_set", case.set_id), ("full_set", case.set_id)]
        rows = _review_rows(case.config)
        assert [row["review_id"] for row in rows] == [first_review]


@pytest.mark.integration
def test_should_refuse_lost_source_between_proof_and_publication(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        calls = _resolve_spy(monkeypatch)
        first = case.service.create_review(case.actor, **_selector(case))
        first_review = first.publication.review.review_id

        real_preview = verify.preview_recovery_source

        def dropping_preview(*args: Any, **kwargs: Any) -> Any:
            preview = real_preview(*args, **kwargs)
            _exec(case.config, "DELETE FROM set_catalog WHERE set_id = ?", (case.set_id,))
            return preview

        with monkeypatch.context() as patched:
            patched.setattr(recovery_service, "preview_recovery_source", dropping_preview)
            _expect(lambda: case.service.create_review(case.actor, **_selector(case)), SYSTEM_RECOVERY_NOT_FOUND, 404)
        assert calls == [("full_set", case.set_id), ("full_set", case.set_id)]
        rows = _review_rows(case.config)
        assert [row["review_id"] for row in rows] == [first_review]


# --- full_set cleanup while open and after publication ---------------------


@pytest.mark.integration
def test_should_refuse_full_set_cleanup_while_open_and_after_publication(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        observations: dict[str, str] = {}
        real_publish = case.control.publish_review

        def publishing(*args: Any, **kwargs: Any) -> Any:
            try:
                with set_removal_lease(case.directory.parent, case.set_id, timeout=0):
                    observations["lease"] = "free"
            except SystemBackupError as exc:
                observations["lease"] = exc.code
            return real_publish(*args, **kwargs)

        with monkeypatch.context() as patched:
            patched.setattr(case.control, "publish_review", publishing)
            result = case.service.create_review(case.actor, **_selector(case))
        assert observations["lease"] == "SYSTEM_BACKUP_BUSY"
        assert result.publication.review.target_id == case.set_id

        assert _lease_is_free(case.directory, case.set_id)
        store = ControlStore(case.config)
        try:
            with pytest.raises(SystemBackupError) as caught:
                store.tombstone_set(case.set_id)
        finally:
            store.close()
        assert caught.value.code == "SYSTEM_BACKUP_PROTECTED"


# --- a new review replaces the old only after its own proof succeeds -------


@pytest.mark.integration
def test_should_replace_old_review_only_after_its_own_proof_succeeds(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        first = case.service.create_review(case.actor, **_selector(case))
        first_review = first.publication.review.review_id
        assert [row["review_id"] for row in _review_rows(case.config)] == [first_review]

        _expect_auth(
            lambda: case.service.create_review(case.actor, **_selector(case, admin_password=WRONG_PASSWORD)),
            auth.RECOVERY_AUTH_PROOF_DENIED,
        )
        assert [row["review_id"] for row in _review_rows(case.config)] == [first_review]
        assert _pin_rows(case.config) == [(case.set_id, "recovery_review")]

        second = case.service.create_review(case.actor, **_selector(case))
        second_review = second.publication.review.review_id
        assert second_review != first_review
        assert [row["review_id"] for row in _review_rows(case.config)] == [second_review]
        assert _pin_rows(case.config) == [(case.set_id, "recovery_review")]


# --- the password never leaks ----------------------------------------------


@pytest.mark.integration
def test_should_keep_password_out_of_rows_logs_and_exceptions(tmp_path: Path, monkeypatch, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        result = case.service.create_review(case.actor, **_selector(case))

        assert ADMIN_PASSWORD not in repr(result)
        assert ADMIN_PASSWORD not in repr(result.publication)
        assert ADMIN_PASSWORD not in repr(result.preview)

        connection = direct_control_connect(case.config)
        try:
            tables = [
                row["name"]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
                )
            ]
            for table in tables:
                for row in connection.execute(f'SELECT * FROM "{table}"').fetchall():
                    assert ADMIN_PASSWORD not in repr(tuple(row))
        finally:
            connection.close()

        root = Path(case.config.system_backup_root)
        for suffix in ("", "-wal", "-shm"):
            path = root / f"control.sqlite3{suffix}"
            if path.is_file():
                assert ADMIN_PASSWORD.encode("utf-8") not in path.read_bytes()

        for record in caplog.records:
            assert ADMIN_PASSWORD not in record.getMessage()

        error = _expect_auth(
            lambda: case.service.create_review(case.actor, **_selector(case, admin_password=WRONG_PASSWORD)),
            auth.RECOVERY_AUTH_PROOF_DENIED,
        )
        chained: BaseException | None = error
        while chained is not None:
            assert WRONG_PASSWORD not in str(chained)
            assert WRONG_PASSWORD not in repr(chained)
            chained = chained.__cause__ or chained.__context__


# --- cancel and deadline ----------------------------------------------------


@pytest.mark.integration
def test_should_refuse_cancelled_review_before_opening(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        calls = _resolve_spy(monkeypatch)
        cancelled = SystemRecoveryService(
            case.config,
            session=case.session,
            control=case.control,
            callbacks=case.callbacks,
            stop=lambda: True,
        )
        _expect(lambda: cancelled.create_review(case.actor, **_selector(case)), SYSTEM_RECOVERY_INTEGRITY_FAILED, 409)
        assert calls == []
        assert _review_rows(case.config) == []

        result = case.service.create_review(case.actor, **_selector(case))
        assert calls == [("full_set", case.set_id)]
        assert result.publication.review.target_id == case.set_id


@pytest.mark.integration
def test_should_refuse_expired_review_before_opening(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        calls = _resolve_spy(monkeypatch)

        class _JumpClock:
            def __init__(self) -> None:
                self.calls = 0

            def __call__(self) -> float:
                self.calls += 1
                return 0.0 if self.calls == 1 else 1.0e9

        expired = SystemRecoveryService(
            case.config,
            session=case.session,
            control=case.control,
            callbacks=case.callbacks,
            clock=_JumpClock(),
        )
        _expect(lambda: expired.create_review(case.actor, **_selector(case)), SYSTEM_RECOVERY_INTEGRITY_FAILED, 409)
        assert calls == []
        assert _review_rows(case.config) == []

        result = case.service.create_review(case.actor, **_selector(case))
        assert calls == [("full_set", case.set_id)]
        assert result.publication.review.target_id == case.set_id


# --- boundaries and exits added by the acceptance review --------------------


def _assert_nothing_published(case: SimpleNamespace) -> None:
    assert _review_rows(case.config) == []
    assert _pin_rows(case.config) == []
    assert _scratch_is_empty(case.config)
    assert _lease_is_free(case.directory, case.set_id)
    assert not recovery_service._REVIEW_LOCK.locked()


def _assert_still_publishes(case: SimpleNamespace) -> None:
    result = case.service.create_review(case.actor, **_selector(case))
    assert [row["review_id"] for row in _review_rows(case.config)] == [result.publication.review.review_id]


def _after_preview(monkeypatch, action) -> None:
    real = verify.preview_recovery_source

    def wrapped(*args: Any, **kwargs: Any) -> Any:
        preview = real(*args, **kwargs)
        action()
        return preview

    monkeypatch.setattr(recovery_service, "preview_recovery_source", wrapped)


@pytest.mark.integration
def test_should_limit_password_by_encoded_bytes(tmp_path: Path, monkeypatch) -> None:
    at_limit = "\u00e9" * (recovery_types.PROOF_MAX_PASSWORD_BYTES // 2)
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        calls = _resolve_spy(monkeypatch)
        _expect_auth(
            lambda: case.service.create_review(case.actor, **_selector(case, admin_password=at_limit + "x")),
            auth.RECOVERY_AUTH_PROOF_INPUT_INVALID,
        )
        assert calls == []
        assert _attempt_states(case.config) == []

        # Exactly at the limit is a real, checked and counted attempt.
        _expect_auth(
            lambda: case.service.create_review(case.actor, **_selector(case, admin_password=at_limit)),
            auth.RECOVERY_AUTH_PROOF_DENIED,
        )
        assert calls == [("full_set", case.set_id)]
        assert _attempt_states(case.config) == ["failed"]


@pytest.mark.integration
@pytest.mark.parametrize("field", ["admin_username", "admin_password"])
def test_should_refuse_str_subclass_proof_input(tmp_path: Path, monkeypatch, field: str) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        calls = _resolve_spy(monkeypatch)
        loose = _LooseString(_selector(case)[field])
        _expect_auth(
            lambda: case.service.create_review(case.actor, **_selector(case, **{field: loose})),
            auth.RECOVERY_AUTH_PROOF_INPUT_INVALID,
        )
        assert calls == []
        assert _attempt_states(case.config) == []
        _assert_still_publishes(case)


@pytest.mark.integration
def test_should_refuse_when_recovery_capability_is_unavailable(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        calls = _resolve_spy(monkeypatch)
        with monkeypatch.context() as patched:
            patched.setattr(
                case.session, "capability", dataclasses.replace(case.session.capability, production_mode=False)
            )
            _expect(lambda: case.service.create_review(case.actor, **_selector(case)), SYSTEM_RECOVERY_BLOCKED, 409)
        assert calls == []
        _assert_nothing_published(case)
        _assert_still_publishes(case)


@pytest.mark.integration
@pytest.mark.parametrize("moment", ["before", "between"])
@pytest.mark.parametrize("change", ["rename", "delete"])
def test_should_refuse_renamed_or_deleted_current_admin(tmp_path: Path, monkeypatch, moment: str, change: str) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        calls = _resolve_spy(monkeypatch)
        # Moving the row to another id is what the actor's id lookup sees as a deletion.
        gone, back = {
            "rename": (
                ("UPDATE user SET username = 'renamed' WHERE id = ?", (CURRENT_ADMIN_ID,)),
                ("UPDATE user SET username = ? WHERE id = ?", (CURRENT_ADMIN_NAME, CURRENT_ADMIN_ID)),
            ),
            "delete": (
                ("UPDATE user SET id = 999 WHERE id = ?", (CURRENT_ADMIN_ID,)),
                ("UPDATE user SET id = ? WHERE id = 999", (CURRENT_ADMIN_ID,)),
            ),
        }[change]
        with monkeypatch.context() as patched:
            if moment == "before":
                _sqlite_exec(case.live.db_path, [gone])
            else:
                _after_preview(patched, lambda: _sqlite_exec(case.live.db_path, [gone]))
            _expect(lambda: case.service.create_review(case.actor, **_selector(case)), SYSTEM_RECOVERY_STALE_STATE, 409)
        assert calls == ([] if moment == "before" else [("full_set", case.set_id)])
        _assert_nothing_published(case)

        _sqlite_exec(case.live.db_path, [back])
        _assert_still_publishes(case)


@pytest.mark.integration
@pytest.mark.parametrize("reason", ["cancel", "deadline"])
def test_should_refuse_cancel_or_deadline_after_the_proof(tmp_path: Path, monkeypatch, reason: str) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        reached: list[bool] = []
        service = SystemRecoveryService(
            case.config,
            session=case.session,
            control=case.control,
            callbacks=case.callbacks,
            stop=lambda: reason == "cancel" and bool(reached),
            clock=lambda: 1.0e9 if reason == "deadline" and reached else 0.0,
        )
        with monkeypatch.context() as patched:
            _after_preview(patched, lambda: reached.append(True))
            _expect(lambda: service.create_review(case.actor, **_selector(case)), SYSTEM_RECOVERY_INTEGRITY_FAILED, 409)
        assert reached == [True]
        _assert_nothing_published(case)

        reached.clear()
        result = service.create_review(case.actor, **_selector(case))
        assert result.publication.review.target_id == case.set_id


@pytest.mark.integration
@pytest.mark.parametrize("outcome", ["published", "denied", "publish_error"])
def test_should_hold_the_lock_until_the_source_is_closed(tmp_path: Path, monkeypatch, outcome: str) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        locked_at_close: list[bool] = []
        real = verify.resolve_review_source

        def resolving(*args: Any, **kwargs: Any) -> Any:
            source = real(*args, **kwargs)

            def closing() -> None:
                locked_at_close.append(recovery_service._REVIEW_LOCK.locked())
                source.close()

            return dataclasses.replace(source, close=closing)

        with monkeypatch.context() as patched:
            patched.setattr(recovery_service, "resolve_review_source", resolving)
            if outcome == "published":
                case.service.create_review(case.actor, **_selector(case))
            elif outcome == "denied":
                _expect_auth(
                    lambda: case.service.create_review(case.actor, **_selector(case, admin_password=WRONG_PASSWORD)),
                    auth.RECOVERY_AUTH_PROOF_DENIED,
                )
            else:

                def interrupted(*_args: Any, **_kwargs: Any) -> Any:
                    raise KeyboardInterrupt

                patched.setattr(case.control, "publish_review", interrupted)
                with pytest.raises(KeyboardInterrupt):
                    case.service.create_review(case.actor, **_selector(case))
        assert locked_at_close == [True]
        assert not recovery_service._REVIEW_LOCK.locked()
        assert _lease_is_free(case.directory, case.set_id)
        _assert_still_publishes(case)


@pytest.mark.integration
@pytest.mark.parametrize("stored", [False, True], ids=["not-stored", "stored"])
def test_should_report_an_uncertain_publication_and_allow_a_new_review(tmp_path: Path, monkeypatch, stored) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        real_publish, real_commit = case.control.publish_review, recovery_control._commit

        def uncertain(connection: sqlite3.Connection) -> None:
            if stored:
                real_commit(connection)
            raise sqlite3.OperationalError("synthetic commit failure")

        def publishing(*args: Any, **kwargs: Any) -> Any:
            with monkeypatch.context() as committing:
                committing.setattr(recovery_control, "_commit", uncertain)
                return real_publish(*args, **kwargs)

        with monkeypatch.context() as patched:
            patched.setattr(case.control, "publish_review", publishing)
            _expect(
                lambda: case.service.create_review(case.actor, **_selector(case)), SYSTEM_RECOVERY_OUTCOME_UNKNOWN, 500
            )
        assert len(_review_rows(case.config)) == len(_pin_rows(case.config)) == int(stored)
        assert _scratch_is_empty(case.config)
        assert _lease_is_free(case.directory, case.set_id)
        assert not recovery_service._REVIEW_LOCK.locked()
        _assert_still_publishes(case)
        assert len(_pin_rows(case.config)) == 1


@pytest.mark.integration
def test_should_release_the_lock_and_allow_a_new_review_when_closing_the_source_fails(
    tmp_path: Path, monkeypatch
) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        real = verify.resolve_review_source

        def resolving(*args: Any, **kwargs: Any) -> Any:
            source = real(*args, **kwargs)

            def closing() -> None:
                source.close()
                raise OSError("synthetic close failure")

            return dataclasses.replace(source, close=closing)

        with monkeypatch.context() as patched:
            patched.setattr(recovery_service, "resolve_review_source", resolving)
            with pytest.raises(OSError, match="synthetic close failure"):
                case.service.create_review(case.actor, **_selector(case))
        assert _scratch_is_empty(case.config)
        assert (_review_rows(case.config), _pin_rows(case.config)) == ([], [])
        assert not recovery_service._REVIEW_LOCK.locked()
        _assert_still_publishes(case)
        assert len(_pin_rows(case.config)) == 1


@pytest.mark.integration
def test_should_check_the_expiry_after_waiting_for_the_control_database(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        publication = case.service.create_review(case.actor, **_selector(case)).publication
        now = [datetime.now(timezone.utc)]
        control = SystemRecoveryControl(case.config, clock=lambda: now[0])
        real = control._connect

        @contextmanager
        def waiting(**kwargs: Any) -> Iterator[Any]:
            with real(**kwargs) as connection:
                now[0] += timedelta(minutes=11)
                yield connection

        monkeypatch.setattr(control, "_connect", waiting)
        review = publication.review
        values = {
            name: getattr(review, name)
            for name in ("target_kind", "target_id", "expected_manifest_sha256", "compatibility_digest")
        }
        accept = partial(control.accept_request, case.actor, request_id="7" * 32, review_id=review.review_id)
        _expect(
            lambda: accept(**values, contract_digest=review.contract_digest, **{"tok" + "en": publication.token}),
            "SYSTEM_RECOVERY_REVIEW_EXPIRED",
            409,
        )


@pytest.mark.integration
def test_should_release_the_pin_of_an_expired_review_in_the_scheduler_tick(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        case.service.create_review(case.actor, **_selector(case))
        host = BackupHost(control_factory=ControlStore)
        host._config, host._control = case.config, ControlStore(case.config)
        monkeypatch.setattr(host, "busy", lambda: True)
        host.tick()
        assert len(_pin_rows(case.config)) == 1
        _exec(case.config, "UPDATE recovery_review SET expires_at='2020-01-01T00:00:00Z'")
        host.tick()
        assert (_review_rows(case.config), _pin_rows(case.config)) == ([], [])


@pytest.mark.integration
def test_should_release_the_lock_when_opening_the_source_fails(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        _expect(
            lambda: case.service.create_review(case.actor, **_selector(case, target_id="9" * 32)),
            SYSTEM_RECOVERY_NOT_FOUND,
            404,
        )
        assert _attempt_states(case.config) == []
        _assert_nothing_published(case)
        _assert_still_publishes(case)


@pytest.mark.integration
def test_should_store_exactly_the_selected_actor_source_and_digests(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        case.service.create_review(case.actor, **_selector(case))
        (row,) = _review_rows(case.config)
        expected = {
            "actor_user_id": CURRENT_ADMIN_ID,
            "actor_username": CURRENT_ADMIN_NAME,
            "actor_auth_version": CURRENT_AUTH_VERSION,
            "generation": case.session.snapshot.generation,
            "target_kind": "full_set",
            "target_id": case.set_id,
            "expected_manifest_sha256": case.digest,
            "compatibility_digest": COMPAT,
            "contract_digest": CONTRACT,
            "target_admin_user_id": TARGET_ADMIN_ID,
            "target_admin_username": TARGET_ADMIN_NAME,
        }
        assert {key: row[key] for key in expected} == expected


@pytest.mark.integration
def test_should_use_one_snapshot_deadline_stop_and_clock_for_the_whole_call(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        seen: list[tuple[Any, ...]] = []

        def recording(real):
            def spy(*args: Any, **kwargs: Any) -> Any:
                seen.append(tuple(kwargs[key] for key in ("snapshot", "deadline", "stop", "clock")))
                return real(*args, **kwargs)

            return spy

        for name in ("resolve_review_source", "preview_recovery_source"):
            monkeypatch.setattr(recovery_service, name, recording(getattr(verify, name)))

        def stop() -> bool:
            return False

        def clock() -> float:
            return 5.0

        service = SystemRecoveryService(
            case.config, session=case.session, control=case.control, callbacks=case.callbacks, stop=stop, clock=clock
        )
        service.create_review(case.actor, **_selector(case))
        assert len(seen) == 2 and seen[0] == seen[1]
        snapshot, deadline, used_stop, used_clock = seen[0]
        assert snapshot == case.session.provider.snapshot()
        assert deadline == 5.0 + PHASE_SECONDS["preflight"]
        assert used_stop is stop and used_clock is clock


@pytest.mark.integration
def test_should_find_the_reserved_admin_stored_with_spaces(tmp_path: Path, monkeypatch) -> None:
    padded = " reserved-root "
    statements = (
        ("UPDATE user SET username = ?, hashed_password = ? WHERE id = 1", (padded, hash_password(ADMIN_PASSWORD))),
    )
    with _full_set_case(tmp_path, monkeypatch, source_statements=statements) as case, _binding(case):
        monkeypatch.setattr(case.config.admin, "username", "reserved-root")
        result = case.service.create_review(case.actor, **_selector(case, admin_username="reserved-root"))
        assert result.publication.review.proof.target_user_id == 1
        assert result.publication.review.proof.target_username == padded


@pytest.mark.integration
def test_should_refuse_a_full_set_from_another_installation(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch, installation_id="7" * 32) as case, _binding(case):
        with pytest.raises(SystemRecoveryError) as caught:
            case.service.create_review(case.actor, **_selector(case))
        assert (caught.value.code, caught.value.status) == (SYSTEM_RECOVERY_INTEGRITY_FAILED, 422)
        assert _attempt_states(case.config) == []
        _assert_nothing_published(case)


@pytest.mark.integration
def test_should_publish_again_after_generation_or_source_is_back(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case:
        with _binding(case):
            with monkeypatch.context() as patched:
                _after_preview(
                    patched,
                    lambda: _exec(case.config, "UPDATE set_catalog SET usable = 0 WHERE set_id = ?", (case.set_id,)),
                )
                _expect(
                    lambda: case.service.create_review(case.actor, **_selector(case)), SYSTEM_RECOVERY_NOT_FOUND, 404
                )
            _assert_nothing_published(case)
            _exec(case.config, "UPDATE set_catalog SET usable = 1 WHERE set_id = ?", (case.set_id,))
            _assert_still_publishes(case)
            _exec(case.config, "DELETE FROM recovery_review")
            _delete_pins(case.config)

            with monkeypatch.context() as patched:
                _after_preview(patched, lambda: case.session.provider.fence())
                _expect(
                    lambda: case.service.create_review(case.actor, **_selector(case)),
                    SYSTEM_RECOVERY_GENERATION_MISMATCH,
                    409,
                )
            _assert_nothing_published(case)
        case.session.snapshot = case.session.provider.snapshot()
        case.actor = dataclasses.replace(case.actor, generation=case.session.snapshot.generation)
        with _binding(case):
            _assert_still_publishes(case)


@pytest.mark.integration
def test_should_keep_passwords_out_of_every_log_field_after_success_and_denial(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    caplog.set_level(logging.DEBUG)
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        logging.getLogger("review-creation-probe").debug("probe %s", "visible-marker")
        case.service.create_review(case.actor, **_selector(case))
        _expect_auth(
            lambda: case.service.create_review(case.actor, **_selector(case, admin_password=WRONG_PASSWORD)),
            auth.RECOVERY_AUTH_PROOF_DENIED,
        )
        fields = [repr(value) for record in caplog.records for value in vars(record).values()]
        assert any("visible-marker" in field for field in fields)
        for secret in (ADMIN_PASSWORD, WRONG_PASSWORD):
            assert not [field for field in fields if secret in field]


@pytest.mark.integration
def test_should_refuse_unencodable_username_without_opening_or_counting(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        calls = _resolve_spy(monkeypatch)
        error = _expect_auth(
            lambda: case.service.create_review(case.actor, **_selector(case, admin_username="lone\ud800name")),
            auth.RECOVERY_AUTH_PROOF_INPUT_INVALID,
        )
        assert error.__cause__ is None and error.__context__ is None
        assert calls == []
        assert _attempt_states(case.config) == []
        _assert_still_publishes(case)


@pytest.mark.integration
@pytest.mark.parametrize("name", ["crf#1.db", "crf?1.db", "crf%231.db"])
def test_should_read_the_current_admin_from_the_exact_database_path(tmp_path: Path, monkeypatch, name: str) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        folder = tmp_path / "odd"
        folder.mkdir()
        connection = sqlite3.connect(str(case.live.db_path))
        try:
            connection.execute("VACUUM INTO ?", (str(folder / name),))
        finally:
            connection.close()
        monkeypatch.setattr(case.service, "_config", SimpleNamespace(db_path=str(folder / name)))
        case.service._require_current_admin(case.actor)
        _expect(
            lambda: case.service._require_current_admin(dataclasses.replace(case.actor, auth_version=99)),
            SYSTEM_RECOVERY_STALE_STATE,
            409,
        )
        assert [item.name for item in folder.iterdir()] == [name]


@pytest.mark.integration
def test_should_not_create_a_missing_current_database(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        missing = tmp_path / "missing.db"
        monkeypatch.setattr(case.service, "_config", SimpleNamespace(db_path=str(missing)))
        _expect(lambda: case.service._require_current_admin(case.actor), SYSTEM_RECOVERY_STORAGE_INVALID, 500)
        assert not missing.exists()


@pytest.mark.integration
def test_should_report_storage_invalid_when_current_database_is_corrupt(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        corrupt = tmp_path / "corrupt.db"
        corrupt.write_bytes(b"not a database" * 100)
        monkeypatch.setattr(case.service, "_config", SimpleNamespace(db_path=str(corrupt)))
        _expect(lambda: case.service._require_current_admin(case.actor), SYSTEM_RECOVERY_STORAGE_INVALID, 500)


@pytest.mark.integration
def test_should_build_the_proof_context_from_this_call_only(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        contexts: list[Any] = []
        real = auth.verify_target_admin_proof

        def spy(*args: Any, **kwargs: Any) -> Any:
            contexts.append((kwargs["context"], kwargs["control"]))
            return real(*args, **kwargs)

        monkeypatch.setattr(recovery_service, "verify_target_admin_proof", spy)
        case.service.create_review(case.actor, **_selector(case))
        ((context, control),) = contexts
        assert control is case.control
        assert context == auth.TargetProofSourceContext(
            actor=case.actor,
            expected_generation=case.session.provider.snapshot(),
            target_kind="full_set",
            target_id=case.set_id,
            expected_manifest_sha256=case.digest,
            reserved_admin_username=case.config.admin.username,
        )


@pytest.mark.integration
def test_should_refuse_while_a_real_accepted_request_is_active(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        calls = _resolve_spy(monkeypatch)
        publication = case.service.create_review(case.actor, **_selector(case)).publication
        case.control.accept_request(
            case.actor,
            request_id="2" * 32,
            review_id=publication.review.review_id,
            token=publication.token,
            target_kind="full_set",
            target_id=case.set_id,
            expected_manifest_sha256=case.digest,
            compatibility_digest=COMPAT,
            contract_digest=CONTRACT,
        )
        assert case.control.maintenance_status() == "recovery_in_progress"
        before = _review_rows(case.config), _pin_rows(case.config)
        _expect(lambda: case.service.create_review(case.actor, **_selector(case)), SYSTEM_RECOVERY_BUSY, 409)
        assert len(calls) == 1
        assert (_review_rows(case.config), _pin_rows(case.config)) == before


@pytest.mark.integration
def test_should_keep_the_denied_password_out_of_control_rows(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path, monkeypatch) as case, _binding(case):
        _expect_auth(
            lambda: case.service.create_review(case.actor, **_selector(case, admin_password=WRONG_PASSWORD)),
            auth.RECOVERY_AUTH_PROOF_DENIED,
        )
        assert _attempt_states(case.config) == ["failed"]
        connection = direct_control_connect(case.config)
        try:
            dump = "\n".join(connection.iterdump())
        finally:
            connection.close()
        assert "recovery_proof_attempt" in dump
        assert WRONG_PASSWORD not in dump
        root = Path(case.config.system_backup_root)
        for suffix in ("", "-wal"):
            path = root / f"control.sqlite3{suffix}"
            if path.is_file():
                assert WRONG_PASSWORD.encode("utf-8") not in path.read_bytes()
