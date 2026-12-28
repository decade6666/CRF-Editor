"""C8 D1 activated-direction admin principal readiness tests."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from src.services import system_recovery_auth as auth
from src.services import system_recovery_types as recovery_types
from src.services.auth_service import hash_password
from tests.test_system_recovery_auth_helpers import create_user_db, open_candidate

PASSWORD = "synthetic-admin-pass-123"
GENERATION = recovery_types.GenerationSnapshot("a" * 32, "b" * 32, 1, "c" * 64)


def _create_malformed_version_db(path: Path, auth_version: Any) -> Path:
    connection = sqlite3.connect(str(path))
    try:
        connection.execute(
            'CREATE TABLE "user" (id INTEGER PRIMARY KEY, username VARCHAR(100) NOT NULL UNIQUE, '
            "hashed_password VARCHAR(255), is_admin BOOLEAN NOT NULL DEFAULT 0, "
            "auth_version, created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP)"
        )
        connection.execute(
            'INSERT INTO "user"(id, username, hashed_password, is_admin, auth_version, created_at) '
            "VALUES (7, ?, ?, 1, ?, ?)",
            ("backup-admin", hash_password(PASSWORD), auth_version, "2026-01-01 00:00:00"),
        )
        connection.commit()
    finally:
        connection.close()
    return path


def _row(user_id: int, username: str, *, is_admin: bool = True, hashed_password: str | None = None) -> dict:
    return {
        "id": user_id,
        "username": username,
        "hashed_password": hash_password(PASSWORD) if hashed_password is None else hashed_password,
        "is_admin": is_admin,
        "auth_version": 2,
    }


def _expectation(
    direction: str,
    user_id: int,
    username: str,
    digest: str,
    *,
    target_proof: recovery_types.TargetAdminProof | None = None,
    **overrides,
) -> auth.ActivatedAdminExpectation:
    values = {
        "direction": direction,
        "request_id": "1" * 32,
        "plan_id": "2" * 32,
        "plan_sha256": "d" * 64,
        "binding_digest": "e" * 64,
        "principal_user_id": user_id,
        "principal_username": username,
        "account_digest": digest,
        "target_proof": target_proof,
    }
    values.update(overrides)
    return auth.ActivatedAdminExpectation(**values)


def _proof(user_id: int, username: str) -> recovery_types.TargetAdminProof:
    return recovery_types.TargetAdminProof(
        target_user_id=user_id,
        target_username=username,
        verified_at="2026-12-17T12:00:00Z",
    )


def test_should_verify_target_direction_admin_readiness_without_config_healing_or_writes(
    tmp_path: Path, monkeypatch
) -> None:
    path = create_user_db(tmp_path / "target.sqlite", [_row(7, "backup-admin")])
    connection = open_candidate(path)
    try:
        digest = auth.compute_admin_account_digest(connection, user_id=7, username="backup-admin")
        raw_before = path.read_bytes()
        calls: list[str] = []

        def validate() -> None:
            calls.append("validate")

        monkeypatch.setattr("src.config.get_config", lambda: (_ for _ in ()).throw(RuntimeError("no config")))
        readiness = auth.verify_activated_admin_readiness(
            connection,
            _expectation("target", 7, "backup-admin", digest, target_proof=_proof(7, "backup-admin")),
            verified_generation=GENERATION,
            validate_lifecycle=validate,
        )
        assert readiness.direction == "target"
        assert readiness.principal_user_id == 7
        assert readiness.principal_username == "backup-admin"
        assert readiness.account_digest == digest
        assert readiness.request_id == "1" * 32
        assert readiness.plan_id == "2" * 32
        assert readiness.plan_sha256 == "d" * 64
        assert readiness.binding_digest == "e" * 64
        assert readiness.generation == GENERATION.generation
        assert readiness.counter == GENERATION.counter
        assert calls == ["validate", "validate"]
        assert PASSWORD not in repr(readiness)
        assert path.read_bytes() == raw_before
    finally:
        connection.close()


def test_should_distinguish_rollback_previous_state_admin_from_target_proof(
    tmp_path: Path,
) -> None:
    path = create_user_db(
        tmp_path / "rollback.sqlite",
        [_row(7, "backup-admin"), _row(9, "prev-admin")],
    )
    connection = open_candidate(path)
    try:
        prev_digest = auth.compute_admin_account_digest(connection, user_id=9, username="prev-admin")
        target_digest = auth.compute_admin_account_digest(connection, user_id=7, username="backup-admin")

        readiness = auth.verify_activated_admin_readiness(
            connection,
            _expectation("rollback", 9, "prev-admin", prev_digest, target_proof=None),
            verified_generation=GENERATION,
        )
        assert readiness.direction == "rollback"
        assert readiness.principal_user_id == 9
        assert readiness.principal_username == "prev-admin"

        with pytest.raises(auth.RecoveryAuthError) as target_on_rollback_exc:
            auth.verify_activated_admin_readiness(
                connection,
                _expectation("rollback", 9, "prev-admin", prev_digest, target_proof=_proof(7, "backup-admin")),
                verified_generation=GENERATION,
            )
        assert target_on_rollback_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT

        with pytest.raises(auth.RecoveryAuthError) as missing_target_proof_exc:
            auth.verify_activated_admin_readiness(
                connection,
                _expectation("target", 7, "backup-admin", target_digest, target_proof=None),
                verified_generation=GENERATION,
            )
        assert missing_target_proof_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT

        with pytest.raises(auth.RecoveryAuthError) as proof_principal_exc:
            auth.verify_activated_admin_readiness(
                connection,
                _expectation("target", 9, "prev-admin", prev_digest, target_proof=_proof(7, "backup-admin")),
                verified_generation=GENERATION,
            )
        assert proof_principal_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT

        with pytest.raises(auth.RecoveryAuthError) as mismatch_username_proof_exc:
            auth.verify_activated_admin_readiness(
                connection,
                _expectation("target", 7, "backup-admin", target_digest, target_proof=_proof(7, "other-admin")),
                verified_generation=GENERATION,
            )
        assert mismatch_username_proof_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT

        connection.execute(
            'UPDATE "user" SET hashed_password = ? WHERE id = 9',
            (hash_password("changed-password-123"),),
        )
        connection.commit()
        with pytest.raises(auth.RecoveryAuthError) as hash_change_exc:
            auth.verify_activated_admin_readiness(
                connection,
                _expectation("rollback", 9, "prev-admin", prev_digest, target_proof=None),
                verified_generation=GENERATION,
            )
        assert hash_change_exc.value.code == auth.RECOVERY_AUTH_READINESS_FAILED
    finally:
        connection.close()


def test_should_fail_closed_for_missing_principal_bad_hash_nonadmin_and_invalid_bindings(
    tmp_path: Path,
) -> None:
    path = create_user_db(
        tmp_path / "failures.sqlite",
        [
            _row(7, "backup-admin"),
            _row(8, "nonadmin", is_admin=False),
            _row(9, "broken", hashed_password="$pbkdf2-sha256$broken"),
            _row(10, "empty", hashed_password=""),
        ],
    )
    connection = open_candidate(path)
    try:
        digest = auth.compute_admin_account_digest(connection, user_id=7, username="backup-admin")
        raw_before = path.read_bytes()
        base_target = _expectation("target", 7, "backup-admin", digest, target_proof=_proof(7, "backup-admin"))
        principal_failures = [
            _expectation("target", 7, "backup-admin", "0" * 64, target_proof=_proof(7, "backup-admin")),
            _expectation("target", 7, "wrong-name", digest, target_proof=_proof(7, "wrong-name")),
            _expectation("target", 999, "missing", "0" * 64, target_proof=_proof(999, "missing")),
            _expectation("target", 8, "nonadmin", "0" * 64, target_proof=_proof(8, "nonadmin")),
            _expectation("target", 9, "broken", "0" * 64, target_proof=_proof(9, "broken")),
            _expectation("target", 10, "empty", "0" * 64, target_proof=_proof(10, "empty")),
        ]
        for expectation in principal_failures:
            with pytest.raises(auth.RecoveryAuthError) as exc:
                auth.verify_activated_admin_readiness(connection, expectation, verified_generation=GENERATION)
            assert exc.value.code == auth.RECOVERY_AUTH_READINESS_FAILED
            assert PASSWORD not in exc.value.detail

        context_failures = [
            _expectation("other", 7, "backup-admin", digest, target_proof=_proof(7, "backup-admin")),
            _expectation("target", 7, "backup-admin", digest, target_proof=_proof(7, "backup-admin"), request_id="x"),
            _expectation("target", 7, "backup-admin", digest, target_proof=_proof(7, "backup-admin"), plan_id="x"),
            _expectation("target", 7, "backup-admin", digest, target_proof=_proof(7, "backup-admin"), plan_sha256="x"),
            _expectation(
                "target", 7, "backup-admin", digest, target_proof=_proof(7, "backup-admin"), binding_digest="x"
            ),
            _expectation(
                "target", 7, "backup-admin", digest, target_proof=_proof(7, "backup-admin"), account_digest="x"
            ),
            _expectation("target", 0, "backup-admin", digest, target_proof=_proof(0, "backup-admin")),
            _expectation("target", 7, "", digest, target_proof=_proof(7, "")),
            _expectation("target", 7, "backup-admin", digest, target_proof=object()),
        ]
        for expectation in context_failures:
            with pytest.raises(auth.RecoveryAuthError) as exc:
                auth.verify_activated_admin_readiness(connection, expectation, verified_generation=GENERATION)
            assert exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT

        with pytest.raises(auth.RecoveryAuthError) as expectation_type_exc:
            auth.verify_activated_admin_readiness(
                connection,
                object(),
                verified_generation=GENERATION,  # type: ignore[arg-type]
            )
        assert expectation_type_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT

        for bad_generation in (None, object(), recovery_types.GenerationSnapshot("a" * 32, "b" * 32, 0, "z")):
            with pytest.raises(auth.RecoveryAuthError) as generation_exc:
                auth.verify_activated_admin_readiness(
                    connection,
                    base_target,
                    verified_generation=bad_generation,  # type: ignore[arg-type]
                )
            assert generation_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT

        with pytest.raises(auth.RecoveryAuthError) as callback_type_exc:
            auth.verify_activated_admin_readiness(
                connection,
                base_target,
                verified_generation=GENERATION,
                validate_lifecycle=object(),  # type: ignore[arg-type]
            )
        assert callback_type_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT

        with pytest.raises(auth.RecoveryAuthError) as lifecycle_exc:
            auth.verify_activated_admin_readiness(
                connection,
                base_target,
                verified_generation=GENERATION,
                validate_lifecycle=lambda: (_ for _ in ()).throw(RuntimeError("lost")),
            )
        assert lifecycle_exc.value.code == auth.RECOVERY_AUTH_LIFECYCLE_LOST

        assert path.read_bytes() == raw_before
    finally:
        connection.close()


def test_should_validate_lifecycle_before_and_after_reading_and_bind_sqlite_failures(
    tmp_path: Path,
) -> None:
    path = create_user_db(tmp_path / "lifecycle.sqlite", [_row(7, "backup-admin")])
    connection = open_candidate(path)
    try:
        digest = auth.compute_admin_account_digest(connection, user_id=7, username="backup-admin")
        expectation = _expectation("target", 7, "backup-admin", digest, target_proof=_proof(7, "backup-admin"))
        calls: list[int] = []

        def fail_second() -> None:
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("lost after read")

        with pytest.raises(auth.RecoveryAuthError) as second_exc:
            auth.verify_activated_admin_readiness(
                connection,
                expectation,
                verified_generation=GENERATION,
                validate_lifecycle=fail_second,
            )
        assert second_exc.value.code == auth.RECOVERY_AUTH_LIFECYCLE_LOST
        assert len(calls) == 2

        attached = open_candidate(path)
        try:
            attached.execute("ATTACH DATABASE ':memory:' AS extra")
            with pytest.raises(auth.RecoveryAuthError) as attached_exc:
                auth.verify_activated_admin_readiness(attached, expectation, verified_generation=GENERATION)
            assert attached_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT
        finally:
            attached.close()

        closed = open_candidate(path)
        closed.close()
        with pytest.raises(auth.RecoveryAuthError) as closed_exc:
            auth.verify_activated_admin_readiness(closed, expectation, verified_generation=GENERATION)
        assert closed_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT

        with pytest.raises(auth.RecoveryAuthError) as type_exc:
            auth.verify_activated_admin_readiness(object(), expectation, verified_generation=GENERATION)
        assert type_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT
    finally:
        connection.close()

    empty = tmp_path / "no_user_table.sqlite"
    sqlite3.connect(str(empty)).close()
    empty_connection = open_candidate(empty)
    try:
        with pytest.raises(auth.RecoveryAuthError) as missing_table_exc:
            auth.verify_activated_admin_readiness(
                empty_connection,
                _expectation("target", 7, "backup-admin", "0" * 64, target_proof=_proof(7, "backup-admin")),
                verified_generation=GENERATION,
            )
        assert missing_table_exc.value.code == auth.RECOVERY_AUTH_READINESS_FAILED
    finally:
        empty_connection.close()


def test_should_fail_closed_without_bootstrap_config_when_reserved_admin_missing(tmp_path: Path, monkeypatch) -> None:
    path = create_user_db(tmp_path / "no_reserved.sqlite", [_row(7, "backup-admin")])
    connection = open_candidate(path)
    try:
        digest = auth.compute_admin_account_digest(connection, user_id=7, username="backup-admin")
        raw_before = path.read_bytes()
        monkeypatch.setattr("src.config.get_config", lambda: (_ for _ in ()).throw(RuntimeError("no config")))
        monkeypatch.setattr(
            "src.services.admin_bootstrap_service.heal_reserved_admin_account",
            lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("no healing")),
        )
        with pytest.raises(auth.RecoveryAuthError) as exc:
            auth.verify_activated_admin_readiness(
                connection,
                _expectation("target", 999, "missing", digest, target_proof=_proof(999, "missing")),
                verified_generation=GENERATION,
            )
        assert exc.value.code == auth.RECOVERY_AUTH_READINESS_FAILED
        assert path.read_bytes() == raw_before
        rows = connection.execute('SELECT COUNT(*) FROM "user"').fetchone()[0]
        assert rows == 1
    finally:
        connection.close()


@pytest.mark.parametrize(
    "bad_version",
    [
        pytest.param(None, id="null"),
        pytest.param("abc", id="text"),
        pytest.param("2", id="numeric-text"),
        pytest.param(2.5, id="float"),
        pytest.param(-1, id="negative"),
    ],
)
def test_should_refuse_malformed_candidate_auth_version_with_generic_readiness_error(
    tmp_path: Path, bad_version: Any
) -> None:
    path = _create_malformed_version_db(tmp_path / "bad-version.sqlite", bad_version)
    connection = open_candidate(path)
    try:
        raw_before = path.read_bytes()
        with pytest.raises(auth.RecoveryAuthError) as digest_exc:
            auth.compute_admin_account_digest(connection, user_id=7, username="backup-admin")
        assert digest_exc.value.code == auth.RECOVERY_AUTH_READINESS_FAILED
        assert str(bad_version) not in digest_exc.value.detail
        assert connection.in_transaction is False

        expectation = _expectation("rollback", 7, "backup-admin", "0" * 64)
        with pytest.raises(auth.RecoveryAuthError) as readiness_exc:
            auth.verify_activated_admin_readiness(connection, expectation, verified_generation=GENERATION)
        assert readiness_exc.value.code == auth.RECOVERY_AUTH_READINESS_FAILED
        assert str(bad_version) not in readiness_exc.value.detail
        assert path.read_bytes() == raw_before
        assert connection.in_transaction is False
    finally:
        connection.close()
