"""C8 D1 backup-era target-admin proof, budget and account digest tests."""

from __future__ import annotations

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

import pytest

from src.services import system_recovery_auth as auth
from src.services import system_recovery_errors as recovery_errors
from src.services import system_recovery_types as recovery_types
from src.services.auth_service import hash_password, verify_password
from src.services.system_recovery_control import SystemRecoveryControl
from tests.test_system_recovery_auth_helpers import (
    active_session_binding,
    create_user_db,
    open_candidate,
)

ADMIN_PASSWORD = "synthetic-backup-pass-123"


def _admin_row(user_id: int = 7, username: str = "backup-admin", **overrides: Any) -> dict[str, Any]:
    row = {
        "id": user_id,
        "username": username,
        "hashed_password": hash_password(ADMIN_PASSWORD),
        "is_admin": True,
        "auth_version": 3,
    }
    row.update(overrides)
    return row


def _source_context(snapshot: recovery_types.GenerationSnapshot, **overrides: Any) -> auth.TargetProofSourceContext:
    actor = recovery_types.RecoveryActor(
        user_id=1,
        username="current-admin",
        auth_version=3,
        generation=snapshot.generation,
    )
    values: dict[str, Any] = {
        "actor": actor,
        "expected_generation": snapshot,
        "target_kind": "full_set",
        "target_id": "c" * 32,
        "expected_manifest_sha256": "d" * 64,
        "reserved_admin_username": "admin",
    }
    values.update(overrides)
    return auth.TargetProofSourceContext(**values)


@contextmanager
def _proof_env(
    tmp_path: Path, monkeypatch: Any, users: list[dict[str, Any]], *, name: str = "install"
) -> Iterator[SimpleNamespace]:
    with active_session_binding(tmp_path, monkeypatch, name=name) as env:
        control = SystemRecoveryControl(env.config)
        candidate_path = create_user_db(tmp_path / f"{name}_candidate.sqlite", users)
        connection = open_candidate(candidate_path)
        try:
            yield SimpleNamespace(
                config=env.config,
                session=env.session,
                snapshot=env.snapshot,
                binding=env.binding,
                control=control,
                candidate_path=candidate_path,
                connection=connection,
            )
        finally:
            connection.close()
            control.close()


def _attempt_states(config: Any) -> list[str]:
    root = Path(config.system_backup_root)
    connection = sqlite3.connect(root / "control.sqlite3")
    try:
        return [row[0] for row in connection.execute("SELECT state FROM recovery_proof_attempt ORDER BY id")]
    finally:
        connection.close()


@pytest.mark.integration
def test_should_verify_backup_era_admin_and_return_only_safe_proof_metadata(tmp_path: Path, monkeypatch) -> None:
    users = [_admin_row()]
    with _proof_env(tmp_path, monkeypatch, users) as env:
        raw_before = env.candidate_path.read_bytes()
        monkeypatch.setattr("src.config.get_config", lambda: (_ for _ in ()).throw(RuntimeError("no global config")))
        proof = auth.verify_target_admin_proof(
            env.connection,
            username="backup-admin",
            password=ADMIN_PASSWORD,
            context=_source_context(env.snapshot),
            control=env.control,
        )
        assert isinstance(proof, recovery_types.TargetAdminProof)
        assert proof.target_user_id == 7
        assert proof.target_username == "backup-admin"
        parsed = datetime.fromisoformat(proof.verified_at.replace("Z", "+00:00"))
        assert parsed.tzinfo is not None
        assert ADMIN_PASSWORD not in repr(proof)
        assert ADMIN_PASSWORD not in proof.verified_at
        assert env.candidate_path.read_bytes() == raw_before
        assert _attempt_states(env.config) == []

        root = Path(env.config.system_backup_root)
        connection = sqlite3.connect(root / "control.sqlite3")
        try:
            tables = [
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'recovery_%'"
                )
            ]
            for table in tables:
                rows = connection.execute(f'SELECT * FROM "{table}"').fetchall()
                for row in rows:
                    assert all(ADMIN_PASSWORD not in str(value) for value in row)
        finally:
            connection.close()


@pytest.mark.integration
def test_should_match_login_username_strip_case_and_reserved_admin_fallback_semantics(
    tmp_path: Path, monkeypatch
) -> None:
    users = [
        _admin_row(7, "backup-admin"),
        _admin_row(8, " admin ", auth_version=2),
        _admin_row(9, " backup-admin ", is_admin=True),
    ]
    with _proof_env(tmp_path, monkeypatch, users) as env:
        stripped = auth.verify_target_admin_proof(
            env.connection,
            username="  backup-admin  ",
            password=ADMIN_PASSWORD,
            context=_source_context(env.snapshot),
            control=env.control,
        )
        assert stripped.target_user_id == 7
        assert stripped.target_username == "backup-admin"

        with pytest.raises(auth.RecoveryAuthError) as case_exc:
            auth.verify_target_admin_proof(
                env.connection,
                username="Backup-Admin",
                password=ADMIN_PASSWORD,
                context=_source_context(env.snapshot),
                control=env.control,
            )
        assert case_exc.value.code == auth.RECOVERY_AUTH_PROOF_DENIED

        reserved = auth.verify_target_admin_proof(
            env.connection,
            username=" admin ",
            password=ADMIN_PASSWORD,
            context=_source_context(env.snapshot),
            control=env.control,
        )
        assert reserved.target_user_id == 8
        assert reserved.target_username == " admin "

        with pytest.raises(auth.RecoveryAuthError) as non_reserved_exc:
            auth.verify_target_admin_proof(
                env.connection,
                username="backup-admin-without-exact",
                password=ADMIN_PASSWORD,
                context=_source_context(env.snapshot),
                control=env.control,
            )
        assert non_reserved_exc.value.code == auth.RECOVERY_AUTH_PROOF_DENIED

    with _proof_env(tmp_path, monkeypatch, [_admin_row(9, " backup-admin ")], name="spaced_only") as env:
        with pytest.raises(auth.RecoveryAuthError) as spaced_non_reserved_exc:
            auth.verify_target_admin_proof(
                env.connection,
                username="backup-admin",
                password=ADMIN_PASSWORD,
                context=_source_context(env.snapshot, reserved_admin_username="someone-else"),
                control=env.control,
            )
        assert spaced_non_reserved_exc.value.code == auth.RECOVERY_AUTH_PROOF_DENIED
        reserved_spaced = auth.verify_target_admin_proof(
            env.connection,
            username="backup-admin",
            password=ADMIN_PASSWORD,
            context=_source_context(env.snapshot, reserved_admin_username="backup-admin"),
            control=env.control,
        )
        assert reserved_spaced.target_user_id == 9
        assert reserved_spaced.target_username == " backup-admin "


@pytest.mark.integration
def test_should_return_generic_denial_for_unknown_wrong_nonadmin_and_broken_hash(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("CRF_ENV", raising=False)
    users = [
        _admin_row(7, "backup-admin"),
        _admin_row(8, "normal-user", is_admin=False),
        _admin_row(9, "broken-admin", hashed_password="$pbkdf2-sha256$broken"),
        _admin_row(10, "empty-hash-admin", hashed_password=None),
    ]
    with _proof_env(tmp_path, monkeypatch, users) as env:
        context = _source_context(env.snapshot)
        attempts = [
            ("unknown-user", ADMIN_PASSWORD),
            ("backup-admin", "wrong-password-123"),
            ("normal-user", ADMIN_PASSWORD),
            ("broken-admin", ADMIN_PASSWORD),
            ("empty-hash-admin", ADMIN_PASSWORD),
        ]
        details: list[str] = []
        for username, password in attempts:
            with pytest.raises(auth.RecoveryAuthError) as exc:
                auth.verify_target_admin_proof(
                    env.connection,
                    username=username,
                    password=password,
                    context=context,
                    control=env.control,
                )
            assert exc.value.code == auth.RECOVERY_AUTH_PROOF_DENIED
            assert username not in exc.value.detail
            assert password not in exc.value.detail
            assert "联系管理员" not in exc.value.detail
            details.append(exc.value.detail)
        assert len(set(details)) == 1
        assert _attempt_states(env.config) == ["failed"] * 5

        with pytest.raises(recovery_errors.SystemRecoveryError) as limit_exc:
            auth.verify_target_admin_proof(
                env.connection,
                username="backup-admin",
                password=ADMIN_PASSWORD,
                context=context,
                control=env.control,
            )
        assert limit_exc.value.code == recovery_errors.SYSTEM_RECOVERY_PROOF_LIMIT
        assert limit_exc.value.status_code == 429


@pytest.mark.integration
def test_should_validate_password_utf8_bound_before_reserving_attempt(tmp_path: Path, monkeypatch) -> None:
    with _proof_env(tmp_path, monkeypatch, [_admin_row()]) as env:
        context = _source_context(env.snapshot)
        too_long = "é" * 513
        assert len(too_long.encode("utf-8")) == 1026
        for password in (too_long, "", None, 12345):
            with pytest.raises(auth.RecoveryAuthError) as exc:
                auth.verify_target_admin_proof(
                    env.connection,
                    username="backup-admin",
                    password=password,  # type: ignore[arg-type]
                    context=context,
                    control=env.control,
                )
            assert exc.value.code == auth.RECOVERY_AUTH_PROOF_INPUT_INVALID
            assert too_long not in exc.value.detail
        for username in ("", "   ", None, 7):
            with pytest.raises(auth.RecoveryAuthError) as exc:
                auth.verify_target_admin_proof(
                    env.connection,
                    username=username,  # type: ignore[arg-type]
                    password=ADMIN_PASSWORD,
                    context=context,
                    control=env.control,
                )
            assert exc.value.code == auth.RECOVERY_AUTH_PROOF_INPUT_INVALID
        assert _attempt_states(env.config) == []

        boundary_password = "x" * 1024
        with pytest.raises(auth.RecoveryAuthError) as boundary_exc:
            auth.verify_target_admin_proof(
                env.connection,
                username="backup-admin",
                password=boundary_password,
                context=context,
                control=env.control,
            )
        assert boundary_exc.value.code == auth.RECOVERY_AUTH_PROOF_DENIED
        assert _attempt_states(env.config) == ["failed"]


@pytest.mark.integration
def test_should_reject_stale_generation_actor_and_invalid_source_context_before_reservation(
    tmp_path: Path, monkeypatch
) -> None:
    with _proof_env(tmp_path, monkeypatch, [_admin_row()]) as env:
        context = _source_context(env.snapshot)
        other_snapshot = recovery_types.GenerationSnapshot(
            env.snapshot.installation_id,
            env.snapshot.control_id,
            env.snapshot.counter,
            "e" * 64,
        )
        cases = [
            _source_context(env.snapshot, expected_generation=other_snapshot),
            _source_context(
                env.snapshot,
                actor=recovery_types.RecoveryActor(1, "current-admin", 3, "e" * 64),
            ),
            _source_context(env.snapshot, actor=object()),
            _source_context(env.snapshot, target_kind=""),
            _source_context(env.snapshot, target_kind="Upper"),
            _source_context(env.snapshot, target_id="short"),
            _source_context(env.snapshot, expected_manifest_sha256="z" * 64),
            _source_context(env.snapshot, reserved_admin_username=123),
        ]
        for bad_context in cases:
            with pytest.raises(auth.RecoveryAuthError) as exc:
                auth.verify_target_admin_proof(
                    env.connection,
                    username="backup-admin",
                    password=ADMIN_PASSWORD,
                    context=bad_context,
                    control=env.control,
                )
            assert exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT
        with pytest.raises(auth.RecoveryAuthError) as control_exc:
            auth.verify_target_admin_proof(
                env.connection,
                username="backup-admin",
                password=ADMIN_PASSWORD,
                context=context,
                control=object(),
            )
        assert control_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT
        assert _attempt_states(env.config) == []


@pytest.mark.integration
def test_should_reject_invalid_and_attached_candidate_connection_before_reservation(
    tmp_path: Path, monkeypatch
) -> None:
    with _proof_env(tmp_path, monkeypatch, [_admin_row()]) as env:
        context = _source_context(env.snapshot)
        attached = open_candidate(env.candidate_path)
        try:
            attached.execute("ATTACH DATABASE ':memory:' AS extra")
            with pytest.raises(auth.RecoveryAuthError) as attached_exc:
                auth.verify_target_admin_proof(
                    attached,
                    username="backup-admin",
                    password=ADMIN_PASSWORD,
                    context=context,
                    control=env.control,
                )
            assert attached_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT
        finally:
            attached.close()

        closed = open_candidate(env.candidate_path)
        closed.close()
        with pytest.raises(auth.RecoveryAuthError) as closed_exc:
            auth.verify_target_admin_proof(
                closed,
                username="backup-admin",
                password=ADMIN_PASSWORD,
                context=context,
                control=env.control,
            )
        assert closed_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT

        with pytest.raises(auth.RecoveryAuthError) as type_exc:
            auth.verify_target_admin_proof(
                object(),  # type: ignore[arg-type]
                username="backup-admin",
                password=ADMIN_PASSWORD,
                context=context,
                control=env.control,
            )
        assert type_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT
        assert _attempt_states(env.config) == []


@pytest.mark.integration
def test_should_refuse_target_proof_in_legacy_or_unbound_mode(tmp_path: Path, monkeypatch) -> None:
    with _proof_env(tmp_path, monkeypatch, [_admin_row()]) as env:
        context = _source_context(env.snapshot)
        env.binding.close()
        with pytest.raises(auth.RecoveryAuthError) as unbound_exc:
            auth.verify_target_admin_proof(
                env.connection,
                username="backup-admin",
                password=ADMIN_PASSWORD,
                context=context,
                control=env.control,
            )
        assert unbound_exc.value.code == auth.RECOVERY_AUTH_UNBOUND

    from tests.test_system_recovery_auth_helpers import make_legacy_unavailable_session, registered_binding

    _config, legacy_session = make_legacy_unavailable_session(tmp_path, monkeypatch, name="legacy_proof")
    try:
        with registered_binding(legacy_session):
            snapshot = recovery_types.GenerationSnapshot("a" * 32, "b" * 32, 0, "c" * 64)
            candidate = create_user_db(tmp_path / "legacy_candidate.sqlite", [_admin_row()])
            connection = open_candidate(candidate)
            control = SystemRecoveryControl(_config)
            try:
                with pytest.raises(auth.RecoveryAuthError) as legacy_exc:
                    auth.verify_target_admin_proof(
                        connection,
                        username="backup-admin",
                        password=ADMIN_PASSWORD,
                        context=_source_context(snapshot),
                        control=control,
                    )
                assert legacy_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT
            finally:
                control.close()
                connection.close()
    finally:
        legacy_session.shutdown()


@pytest.mark.integration
def test_should_persist_actor_and_installation_proof_limits_across_control_restart(tmp_path: Path, monkeypatch) -> None:
    with _proof_env(tmp_path, monkeypatch, [_admin_row()], name="actor_limit") as env:
        context = _source_context(env.snapshot)
        for _ in range(5):
            with pytest.raises(auth.RecoveryAuthError) as denied_exc:
                auth.verify_target_admin_proof(
                    env.connection,
                    username="nobody",
                    password="wrong-password-123",
                    context=context,
                    control=env.control,
                )
            assert denied_exc.value.code == auth.RECOVERY_AUTH_PROOF_DENIED
        restarted = SystemRecoveryControl(env.config)
        try:
            with pytest.raises(recovery_errors.SystemRecoveryError) as limit_exc:
                auth.verify_target_admin_proof(
                    env.connection,
                    username="backup-admin",
                    password=ADMIN_PASSWORD,
                    context=context,
                    control=restarted,
                )
            assert limit_exc.value.code == recovery_errors.SYSTEM_RECOVERY_PROOF_LIMIT
        finally:
            restarted.close()

    with _proof_env(tmp_path, monkeypatch, [_admin_row()], name="install_limit") as env:
        connection = env.connection
        snap = env.snapshot
        for actor_id in range(10, 14):
            context = _source_context(
                snap,
                actor=recovery_types.RecoveryActor(actor_id, f"actor-{actor_id}", 1, snap.generation),
            )
            for _ in range(5):
                with pytest.raises(auth.RecoveryAuthError):
                    auth.verify_target_admin_proof(
                        connection,
                        username="nobody",
                        password="wrong-password-123",
                        context=context,
                        control=env.control,
                    )
        fifth_context = _source_context(
            snap,
            actor=recovery_types.RecoveryActor(14, "actor-14", 1, snap.generation),
        )
        with pytest.raises(recovery_errors.SystemRecoveryError) as install_limit_exc:
            auth.verify_target_admin_proof(
                connection,
                username="backup-admin",
                password=ADMIN_PASSWORD,
                context=fifth_context,
                control=env.control,
            )
        assert install_limit_exc.value.code == recovery_errors.SYSTEM_RECOVERY_PROOF_LIMIT
        assert len(_attempt_states(env.config)) == 20


@pytest.mark.integration
def test_should_enforce_concurrent_proof_admission_atomically(tmp_path: Path, monkeypatch) -> None:
    with _proof_env(tmp_path, monkeypatch, [_admin_row()]) as env:
        context = _source_context(env.snapshot)
        barrier = threading.Barrier(8)

        def attempt(index: int) -> str:
            connection = open_candidate(env.candidate_path)
            try:
                barrier.wait(timeout=5)
                try:
                    auth.verify_target_admin_proof(
                        connection,
                        username="backup-admin",
                        password=f"wrong-password-{index}",
                        context=context,
                        control=env.control,
                    )
                except auth.RecoveryAuthError as exc:
                    return exc.code
                except recovery_errors.SystemRecoveryError as exc:
                    return exc.code
                return "unexpected-success"
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(attempt, range(8)))
        assert results.count(auth.RECOVERY_AUTH_PROOF_DENIED) == 5
        assert results.count(recovery_errors.SYSTEM_RECOVERY_PROOF_LIMIT) == 3
        assert _attempt_states(env.config) == ["failed"] * 5


@pytest.mark.integration
def test_should_keep_reservation_counted_on_interruption(tmp_path: Path, monkeypatch) -> None:
    with _proof_env(tmp_path, monkeypatch, [_admin_row()]) as env:
        context = _source_context(env.snapshot)

        def exploding_verify(_password: str, _hashed: Any) -> bool:
            raise RuntimeError("synthetic verify interruption")

        monkeypatch.setattr(auth, "_verify_password", exploding_verify)
        with pytest.raises(RuntimeError):
            auth.verify_target_admin_proof(
                env.connection,
                username="backup-admin",
                password=ADMIN_PASSWORD,
                context=context,
                control=env.control,
            )
        assert _attempt_states(env.config) == ["reserved"]

        monkeypatch.setattr(auth, "_verify_password", verify_password)
        for _ in range(4):
            with pytest.raises(auth.RecoveryAuthError):
                auth.verify_target_admin_proof(
                    env.connection,
                    username="nobody",
                    password="wrong-password-123",
                    context=context,
                    control=env.control,
                )
        with pytest.raises(recovery_errors.SystemRecoveryError) as limit_exc:
            auth.verify_target_admin_proof(
                env.connection,
                username="backup-admin",
                password=ADMIN_PASSWORD,
                context=context,
                control=env.control,
            )
        assert limit_exc.value.code == recovery_errors.SYSTEM_RECOVERY_PROOF_LIMIT


@pytest.mark.integration
def test_should_not_publish_success_when_success_or_failure_recording_fails(tmp_path: Path, monkeypatch) -> None:
    with _proof_env(tmp_path, monkeypatch, [_admin_row()], name="release_fail") as env:
        context = _source_context(env.snapshot)
        original_release = env.control.release_proof_reservation

        def failing_release(*args: Any, **kwargs: Any) -> None:
            raise recovery_errors.SystemRecoveryError(
                recovery_errors.SYSTEM_RECOVERY_STORAGE_INVALID, "synthetic release failure", 500
            )

        monkeypatch.setattr(env.control, "release_proof_reservation", failing_release)
        with pytest.raises(recovery_errors.SystemRecoveryError) as release_exc:
            auth.verify_target_admin_proof(
                env.connection,
                username="backup-admin",
                password=ADMIN_PASSWORD,
                context=context,
                control=env.control,
            )
        assert release_exc.value.code == recovery_errors.SYSTEM_RECOVERY_STORAGE_INVALID
        assert _attempt_states(env.config) == ["reserved"]
        monkeypatch.setattr(env.control, "release_proof_reservation", original_release)

    with _proof_env(tmp_path, monkeypatch, [_admin_row()], name="failure_record_fail") as env:
        context = _source_context(env.snapshot)

        def failing_failure(*args: Any, **kwargs: Any) -> None:
            raise recovery_errors.SystemRecoveryError(
                recovery_errors.SYSTEM_RECOVERY_STORAGE_INVALID, "synthetic failure-record failure", 500
            )

        monkeypatch.setattr(env.control, "complete_proof_failure", failing_failure)
        with pytest.raises(recovery_errors.SystemRecoveryError) as failure_exc:
            auth.verify_target_admin_proof(
                env.connection,
                username="backup-admin",
                password="wrong-password-123",
                context=context,
                control=env.control,
            )
        assert failure_exc.value.code == recovery_errors.SYSTEM_RECOVERY_STORAGE_INVALID
        assert _attempt_states(env.config) == ["reserved"]


@pytest.mark.integration
def test_should_compute_semantic_admin_account_digest_read_only(tmp_path: Path) -> None:
    password_hash = hash_password(ADMIN_PASSWORD)
    candidate = create_user_db(
        tmp_path / "digest.sqlite",
        [
            {
                "id": 7,
                "username": "backup-admin",
                "hashed_password": password_hash,
                "is_admin": True,
                "auth_version": 4,
            }
        ],
    )
    connection = open_candidate(candidate)
    try:
        raw_before = candidate.read_bytes()
        first = auth.compute_admin_account_digest(connection, user_id=7, username="backup-admin")
        second = auth.compute_admin_account_digest(connection, user_id=7, username="backup-admin")
        assert first == second
        assert len(first) == 64 and all(ch in "0123456789abcdef" for ch in first)
        assert password_hash not in first
        assert ADMIN_PASSWORD not in first
        assert candidate.read_bytes() == raw_before

        connection.execute('UPDATE "user" SET auth_version = 5 WHERE id = 7')
        connection.commit()
        third = auth.compute_admin_account_digest(connection, user_id=7, username="backup-admin")
        assert third != first

        for user_id, username in ((7, "wrong-name"), (999, "backup-admin")):
            with pytest.raises(auth.RecoveryAuthError) as missing_exc:
                auth.compute_admin_account_digest(connection, user_id=user_id, username=username)
            assert missing_exc.value.code == auth.RECOVERY_AUTH_READINESS_FAILED

        connection.execute('UPDATE "user" SET is_admin = 0 WHERE id = 7')
        connection.commit()
        with pytest.raises(auth.RecoveryAuthError) as non_admin_exc:
            auth.compute_admin_account_digest(connection, user_id=7, username="backup-admin")
        assert non_admin_exc.value.code == auth.RECOVERY_AUTH_READINESS_FAILED

        connection.execute('UPDATE "user" SET is_admin = 1, hashed_password = ? WHERE id = 7', ("$bad",))
        connection.commit()
        with pytest.raises(auth.RecoveryAuthError) as broken_exc:
            auth.compute_admin_account_digest(connection, user_id=7, username="backup-admin")
        assert broken_exc.value.code == auth.RECOVERY_AUTH_READINESS_FAILED
    finally:
        connection.close()
