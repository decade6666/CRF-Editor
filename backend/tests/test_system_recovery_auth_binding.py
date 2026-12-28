"""C8 D1 runtime generation binding and token claim contract tests."""

from __future__ import annotations

import dataclasses
import os
from pathlib import Path

import pytest

from src.services import system_recovery_auth as auth
from src.services import system_recovery_types as recovery_types
from tests.recovery_lifecycle_helpers import run_application
from tests.test_system_recovery_auth_helpers import (
    close_session,
    make_blocked_unsupported_session,
    make_development_session,
    make_legacy_unavailable_session,
    make_production_reload_session,
    make_real_session,
    registered_binding,
)


def _payload() -> dict[str, object]:
    return {"sub": "7", "username": "admin", "ver": 3}


def test_should_fail_closed_when_runtime_is_unbound() -> None:
    with pytest.raises(auth.RecoveryAuthError) as current_exc:
        auth.current_recovery_auth_context()
    assert current_exc.value.code == auth.RECOVERY_AUTH_UNBOUND

    with pytest.raises(auth.RecoveryAuthError) as attach_exc:
        auth.attach_recovery_generation_claim(_payload())
    assert attach_exc.value.code == auth.RECOVERY_AUTH_UNBOUND

    with pytest.raises(auth.RecoveryAuthError) as verify_exc:
        auth.verify_recovery_generation_claim(_payload())
    assert verify_exc.value.code == auth.RECOVERY_AUTH_UNBOUND


def test_should_refuse_invalid_blocked_and_non_real_registration(tmp_path: Path, monkeypatch) -> None:
    with pytest.raises(auth.RecoveryAuthError) as fake_exc:
        auth.register_recovery_auth_binding(object(), validate_lifecycle=lambda: None, close_admission=lambda: None)
    assert fake_exc.value.code == auth.RECOVERY_AUTH_INVALID_REGISTRATION

    _config, blocked = make_blocked_unsupported_session(tmp_path, monkeypatch)
    try:
        with pytest.raises(auth.RecoveryAuthError) as non_callable_exc:
            auth.register_recovery_auth_binding(blocked, validate_lifecycle=None, close_admission=lambda: None)
        assert non_callable_exc.value.code == auth.RECOVERY_AUTH_INVALID_REGISTRATION

        with pytest.raises(auth.RecoveryAuthError) as blocked_exc:
            auth.register_recovery_auth_binding(blocked, validate_lifecycle=lambda: None, close_admission=lambda: None)
        assert blocked_exc.value.code == auth.RECOVERY_AUTH_BLOCKED
        with pytest.raises(auth.RecoveryAuthError) as unbound_exc:
            auth.current_recovery_auth_context()
        assert unbound_exc.value.code == auth.RECOVERY_AUTH_UNBOUND
    finally:
        close_session(blocked)


@pytest.mark.integration
def test_should_bind_real_provider_and_enforce_strict_generation_claim(tmp_path: Path, monkeypatch) -> None:
    config, session, snapshot = make_real_session(tmp_path, monkeypatch)
    assert snapshot.counter == 0
    try:
        with registered_binding(session) as binding:
            context = auth.current_recovery_auth_context()
            assert context.mode == auth.MODE_GENERATION
            assert context.snapshot == snapshot
            assert context.pid == os.getpid()
            assert binding.closed is False

            original = _payload()
            attached = auth.attach_recovery_generation_claim(original)
            assert auth.RECOVERY_GENERATION_CLAIM not in original
            assert attached[auth.RECOVERY_GENERATION_CLAIM] == snapshot.generation
            assert attached["sub"] == "7"

            verified = auth.verify_recovery_generation_claim(attached)
            assert verified == context
            assert auth.require_recovery_auth_context(context) == context

            with pytest.raises(auth.RecoveryAuthError) as missing_exc:
                auth.verify_recovery_generation_claim(_payload())
            assert missing_exc.value.code == auth.RECOVERY_AUTH_TOKEN_CLAIM_MISSING

            old_payload = {**_payload(), auth.RECOVERY_GENERATION_CLAIM: "f" * 64}
            with pytest.raises(auth.RecoveryAuthError) as mismatch_exc:
                auth.verify_recovery_generation_claim(old_payload)
            assert mismatch_exc.value.code == auth.RECOVERY_AUTH_TOKEN_CLAIM_MISMATCH

            non_string = {**_payload(), auth.RECOVERY_GENERATION_CLAIM: 123}
            with pytest.raises(auth.RecoveryAuthError) as non_string_exc:
                auth.verify_recovery_generation_claim(non_string)
            assert non_string_exc.value.code == auth.RECOVERY_AUTH_TOKEN_CLAIM_MISMATCH

            with pytest.raises(auth.RecoveryAuthError) as preexisting_exc:
                auth.attach_recovery_generation_claim(attached)
            assert preexisting_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT

            with pytest.raises(auth.RecoveryAuthError) as non_mapping_exc:
                auth.attach_recovery_generation_claim(["not", "a", "mapping"])  # type: ignore[arg-type]
            assert non_mapping_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT

            with pytest.raises(auth.RecoveryAuthError) as bad_context_exc:
                auth.require_recovery_auth_context(object())  # type: ignore[arg-type]
            assert bad_context_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT
        assert binding.closed is True
    finally:
        close_session(session)


@pytest.mark.integration
def test_should_invalidate_on_fence_and_old_principal_cannot_mint_new_generation_token(
    tmp_path: Path, monkeypatch
) -> None:
    config, session, snapshot = make_real_session(tmp_path, monkeypatch)
    close_calls: list[str] = []
    binding = auth.register_recovery_auth_binding(
        session,
        validate_lifecycle=session.lock.verify,
        close_admission=lambda: (close_calls.append("closed"), session.controller.mark_blocked()),
    )
    try:
        old_context = auth.current_recovery_auth_context()
        old_token_payload = auth.attach_recovery_generation_claim(_payload())
        assert old_token_payload[auth.RECOVERY_GENERATION_CLAIM] == snapshot.generation

        new_snapshot = session.provider.fence()
        assert new_snapshot.generation != snapshot.generation
        assert new_snapshot.counter == snapshot.counter + 1

        with pytest.raises(auth.RecoveryAuthError) as changed_exc:
            auth.current_recovery_auth_context()
        assert changed_exc.value.code == auth.RECOVERY_AUTH_GENERATION_CHANGED
        assert close_calls == ["closed"]

        with pytest.raises(auth.RecoveryAuthError) as again_exc:
            auth.current_recovery_auth_context()
        assert again_exc.value.code == auth.RECOVERY_AUTH_GENERATION_CHANGED
        assert close_calls == ["closed"]

        with pytest.raises(auth.RecoveryAuthError):
            auth.attach_recovery_generation_claim(_payload())
    finally:
        binding.close()
        close_session(session)

    second = run_application(config)
    assert second.mode == "normal"
    assert second.snapshot == new_snapshot
    try:
        with registered_binding(second) as new_binding:
            with pytest.raises(auth.RecoveryAuthError) as old_claim_exc:
                auth.verify_recovery_generation_claim(old_token_payload)
            assert old_claim_exc.value.code == auth.RECOVERY_AUTH_TOKEN_CLAIM_MISMATCH

            with pytest.raises(auth.RecoveryAuthError) as missing_exc:
                auth.verify_recovery_generation_claim(_payload())
            assert missing_exc.value.code == auth.RECOVERY_AUTH_TOKEN_CLAIM_MISSING

            with pytest.raises(auth.RecoveryAuthError) as old_context_exc:
                auth.require_recovery_auth_context(old_context)
            assert old_context_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT

            with pytest.raises(auth.RecoveryAuthError) as old_refresh_exc:
                auth.attach_recovery_generation_claim(_payload(), expected_context=old_context)
            assert old_refresh_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT

            fresh_payload = auth.attach_recovery_generation_claim(_payload())
            assert fresh_payload[auth.RECOVERY_GENERATION_CLAIM] == new_snapshot.generation
            verified = auth.verify_recovery_generation_claim(fresh_payload)
            assert verified.binding_id == new_binding.binding_id
            assert verified.snapshot == new_snapshot
    finally:
        close_session(second)


@pytest.mark.integration
def test_should_invalidate_on_lifecycle_or_provider_loss_and_on_registration_failure(
    tmp_path: Path, monkeypatch
) -> None:
    config, session, snapshot = make_real_session(tmp_path, monkeypatch)
    try:
        events: list[str] = []
        fail_validator = False

        def validate() -> None:
            events.append("validate")
            if fail_validator:
                raise RuntimeError("synthetic lifecycle loss")

        def close_admission() -> None:
            events.append("close")

        with auth.register_recovery_auth_binding(
            session, validate_lifecycle=validate, close_admission=close_admission
        ) as binding:
            assert auth.current_recovery_auth_context().snapshot == snapshot
            fail_validator = True
            with pytest.raises(auth.RecoveryAuthError) as lost_exc:
                auth.current_recovery_auth_context()
            assert lost_exc.value.code == auth.RECOVERY_AUTH_LIFECYCLE_LOST
            assert events.count("close") == 1
            with pytest.raises(auth.RecoveryAuthError) as cached_exc:
                auth.current_recovery_auth_context()
            assert cached_exc.value.code == auth.RECOVERY_AUTH_LIFECYCLE_LOST
            assert events.count("close") == 1
        binding.close()
        binding.close()
    finally:
        close_session(session)

    config2, session2, snapshot2 = make_real_session(tmp_path, monkeypatch, name="install2")
    try:
        events2: list[str] = []
        with auth.register_recovery_auth_binding(
            session2,
            validate_lifecycle=session2.lock.verify,
            close_admission=lambda: events2.append("close"),
        ):
            session2.provider.invalidate()
            with pytest.raises(auth.RecoveryAuthError) as provider_exc:
                auth.current_recovery_auth_context()
            assert provider_exc.value.code == auth.RECOVERY_AUTH_LIFECYCLE_LOST
            assert events2 == ["close"]
    finally:
        close_session(session2)

    config3, session3, _snapshot3 = make_real_session(tmp_path, monkeypatch, name="install3")
    try:
        with pytest.raises(auth.RecoveryAuthError) as register_exc:
            auth.register_recovery_auth_binding(
                session3,
                validate_lifecycle=lambda: (_ for _ in ()).throw(RuntimeError("lost")),
                close_admission=lambda: None,
            )
        assert register_exc.value.code == auth.RECOVERY_AUTH_LIFECYCLE_LOST
        with pytest.raises(auth.RecoveryAuthError) as unbound_exc:
            auth.current_recovery_auth_context()
        assert unbound_exc.value.code == auth.RECOVERY_AUTH_UNBOUND
    finally:
        close_session(session3)

    config4, session4, _snapshot4 = make_real_session(tmp_path, monkeypatch, name="install4")
    try:
        session4.provider.close()
        with pytest.raises(auth.RecoveryAuthError) as closed_provider_exc:
            auth.register_recovery_auth_binding(
                session4,
                validate_lifecycle=lambda: None,
                close_admission=lambda: None,
            )
        assert closed_provider_exc.value.code == auth.RECOVERY_AUTH_INVALID_REGISTRATION
        with pytest.raises(auth.RecoveryAuthError) as unbound_exc2:
            auth.current_recovery_auth_context()
        assert unbound_exc2.value.code == auth.RECOVERY_AUTH_UNBOUND
    finally:
        session4.provider = None
        close_session(session4)

    config5, session5, snapshot5 = make_real_session(tmp_path, monkeypatch, name="install5")
    try:
        session5.snapshot = recovery_types.GenerationSnapshot(
            installation_id=snapshot5.installation_id,
            control_id=snapshot5.control_id,
            counter=snapshot5.counter + 9,
            generation="a" * 64,
        )
        with pytest.raises(auth.RecoveryAuthError) as mismatch_exc:
            auth.register_recovery_auth_binding(
                session5,
                validate_lifecycle=lambda: None,
                close_admission=lambda: None,
            )
        assert mismatch_exc.value.code == auth.RECOVERY_AUTH_INVALID_REGISTRATION
    finally:
        close_session(session5)


@pytest.mark.integration
def test_should_invalidate_inherited_binding_in_forked_child(tmp_path: Path, monkeypatch) -> None:
    config, session, snapshot = make_real_session(tmp_path, monkeypatch)
    close_calls: list[str] = []
    binding = auth.register_recovery_auth_binding(
        session,
        validate_lifecycle=session.lock.verify,
        close_admission=lambda: close_calls.append("closed"),
    )
    try:
        assert auth.current_recovery_auth_context().snapshot == snapshot
        read_fd, write_fd = os.pipe()
        pid = os.fork()
        if pid == 0:
            os.close(read_fd)
            try:
                try:
                    auth.current_recovery_auth_context()
                except auth.RecoveryAuthError as exc:
                    status = exc.code.encode("ascii")
                else:
                    status = b"allowed"
                os.write(write_fd, status)
            finally:
                os._exit(0)
        os.close(write_fd)
        try:
            data = os.read(read_fd, 128)
        finally:
            os.close(read_fd)
            os.waitpid(pid, 0)
        assert data == auth.RECOVERY_AUTH_PROCESS_CHANGED.encode("ascii")
        assert auth.current_recovery_auth_context().snapshot == snapshot
        assert close_calls == []
    finally:
        binding.close()
        close_session(session)


@pytest.mark.integration
def test_should_handle_overlapping_bindings_without_resurrecting_closed_or_invalid_context(
    tmp_path: Path, monkeypatch
) -> None:
    _config_a, session_a, snapshot_a = make_real_session(tmp_path, monkeypatch, name="install_a")
    _config_b, session_b, snapshot_b = make_real_session(tmp_path, monkeypatch, name="install_b")
    binding_a = None
    binding_b = None
    try:
        binding_a = auth.register_recovery_auth_binding(
            session_a, validate_lifecycle=session_a.lock.verify, close_admission=session_a.controller.mark_blocked
        )
        binding_b = auth.register_recovery_auth_binding(
            session_b, validate_lifecycle=session_b.lock.verify, close_admission=session_b.controller.mark_blocked
        )
        assert auth.current_recovery_auth_context().binding_id == binding_b.binding_id
        binding_a.close()
        assert auth.current_recovery_auth_context().binding_id == binding_b.binding_id

        session_b.provider.invalidate()
        with pytest.raises(auth.RecoveryAuthError) as invalid_top_exc:
            auth.current_recovery_auth_context()
        assert invalid_top_exc.value.code == auth.RECOVERY_AUTH_LIFECYCLE_LOST
        binding_b.close()
        with pytest.raises(auth.RecoveryAuthError) as unbound_exc:
            auth.current_recovery_auth_context()
        assert unbound_exc.value.code == auth.RECOVERY_AUTH_UNBOUND
        binding_b = None
        binding_a = None

        assert session_b.provider.load() == snapshot_b
        binding_a = auth.register_recovery_auth_binding(
            session_a, validate_lifecycle=session_a.lock.verify, close_admission=session_a.controller.mark_blocked
        )
        binding_b = auth.register_recovery_auth_binding(
            session_b, validate_lifecycle=session_b.lock.verify, close_admission=session_b.controller.mark_blocked
        )
        assert auth.current_recovery_auth_context().snapshot == snapshot_b
        binding_b.close()
        binding_b = None
        resumed = auth.current_recovery_auth_context()
        assert resumed.binding_id == binding_a.binding_id
        assert resumed.snapshot == snapshot_a
    finally:
        if binding_b is not None:
            binding_b.close()
        if binding_a is not None:
            binding_a.close()
        close_session(session_b)
        close_session(session_a)


@pytest.mark.integration
def test_should_bind_verified_legacy_normal_unavailable_and_reject_claim_tokens(tmp_path: Path, monkeypatch) -> None:
    config, session = make_legacy_unavailable_session(tmp_path, monkeypatch)
    try:
        assert session.provider is None
        assert session.lock is None
        assert session.controller is None
        assert session.state == "unavailable"
        with registered_binding(session) as binding:
            assert binding.closed is False
            context = auth.current_recovery_auth_context()
            assert context.mode == auth.MODE_LEGACY_UNAVAILABLE
            assert context.snapshot is None

            payload = auth.attach_recovery_generation_claim(_payload())
            assert auth.RECOVERY_GENERATION_CLAIM not in payload
            assert auth.verify_recovery_generation_claim(payload) == context

            with pytest.raises(auth.RecoveryAuthError) as claim_exc:
                auth.verify_recovery_generation_claim({**_payload(), auth.RECOVERY_GENERATION_CLAIM: "a" * 64})
            assert claim_exc.value.code == auth.RECOVERY_AUTH_TOKEN_CLAIM_MISMATCH

            with pytest.raises(auth.RecoveryAuthError) as attach_exc:
                auth.attach_recovery_generation_claim({**_payload(), auth.RECOVERY_GENERATION_CLAIM: "a" * 64})
            assert attach_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT
            assert auth.require_recovery_auth_context(context) == context
        with pytest.raises(auth.RecoveryAuthError) as unbound_exc:
            auth.current_recovery_auth_context()
        assert unbound_exc.value.code == auth.RECOVERY_AUTH_UNBOUND
    finally:
        close_session(session)


@pytest.mark.integration
def test_should_reject_legacy_binding_for_blocked_or_inconsistent_session(tmp_path: Path, monkeypatch) -> None:
    fresh = make_legacy_unavailable_session(tmp_path, monkeypatch, name="fresh_unsupported_fs")
    _fresh_config, session = fresh
    try:
        assert session.reason_code in {"unsupported_platform", "unsupported_filesystem"}
        session.snapshot = recovery_types.GenerationSnapshot("a" * 32, "b" * 32, 0, "c" * 64)
        with pytest.raises(auth.RecoveryAuthError) as inconsistent_exc:
            auth.register_recovery_auth_binding(session, validate_lifecycle=lambda: None, close_admission=lambda: None)
        assert inconsistent_exc.value.code == auth.RECOVERY_AUTH_INVALID_REGISTRATION
    finally:
        session.snapshot = None
        close_session(session)


@pytest.mark.integration
def test_should_reject_generation_binding_without_session_lock_or_provider(tmp_path: Path, monkeypatch) -> None:
    config, session, snapshot = make_real_session(tmp_path, monkeypatch, name="nolock")
    try:
        session.lock = None
        with pytest.raises(auth.RecoveryAuthError) as lock_exc:
            auth.register_recovery_auth_binding(session, validate_lifecycle=lambda: None, close_admission=lambda: None)
        assert lock_exc.value.code == auth.RECOVERY_AUTH_INVALID_REGISTRATION
    finally:
        session.lock = None
        close_session(session)


@pytest.mark.integration
def test_should_bind_initialized_development_session_with_strict_claims_without_restore_capability(
    tmp_path: Path, monkeypatch
) -> None:
    config, session, snapshot = make_development_session(tmp_path, monkeypatch)
    try:
        with registered_binding(session) as binding:
            context = auth.current_recovery_auth_context()
            assert context.mode == auth.MODE_GENERATION
            assert context.snapshot == snapshot
            assert context.pid == os.getpid()
            assert binding.closed is False

            attached = auth.attach_recovery_generation_claim(_payload())
            assert attached[auth.RECOVERY_GENERATION_CLAIM] == snapshot.generation
            assert auth.verify_recovery_generation_claim(attached) == context
            assert auth.require_recovery_auth_context(context) == context

            with pytest.raises(auth.RecoveryAuthError) as missing_exc:
                auth.verify_recovery_generation_claim(_payload())
            assert missing_exc.value.code == auth.RECOVERY_AUTH_TOKEN_CLAIM_MISSING

            old_payload = {**_payload(), auth.RECOVERY_GENERATION_CLAIM: "f" * 64}
            with pytest.raises(auth.RecoveryAuthError) as old_exc:
                auth.verify_recovery_generation_claim(old_payload)
            assert old_exc.value.code == auth.RECOVERY_AUTH_TOKEN_CLAIM_MISMATCH

            with pytest.raises(auth.RecoveryAuthError) as old_context_exc:
                auth.verify_recovery_generation_claim(attached, expected_context=object())  # type: ignore[arg-type]
            assert old_context_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT
        with pytest.raises(auth.RecoveryAuthError) as unbound_exc:
            auth.current_recovery_auth_context()
        assert unbound_exc.value.code == auth.RECOVERY_AUTH_UNBOUND
    finally:
        close_session(session)


@pytest.mark.integration
def test_should_bind_initialized_reload_session_when_restore_capability_unavailable(
    tmp_path: Path, monkeypatch
) -> None:
    config, session, snapshot = make_production_reload_session(tmp_path, monkeypatch)
    try:
        with registered_binding(session) as binding:
            context = auth.current_recovery_auth_context()
            assert context.mode == auth.MODE_GENERATION
            assert context.snapshot == snapshot
            assert binding.closed is False
            attached = auth.attach_recovery_generation_claim(_payload())
            assert attached[auth.RECOVERY_GENERATION_CLAIM] == snapshot.generation
            assert auth.verify_recovery_generation_claim(attached) == context
    finally:
        close_session(session)


@pytest.mark.integration
def test_should_reject_inconsistent_structural_capability_for_generation_binding(tmp_path: Path, monkeypatch) -> None:
    config, session, _snapshot = make_development_session(tmp_path, monkeypatch, name="dev_spoof")
    original_capability = session.capability
    try:
        for field in ("supported_platform", "supported_filesystems", "single_process_lock"):
            session.capability = dataclasses.replace(original_capability, **{field: False})
            with pytest.raises(auth.RecoveryAuthError) as exc:
                auth.register_recovery_auth_binding(
                    session, validate_lifecycle=lambda: None, close_admission=lambda: None
                )
            assert exc.value.code == auth.RECOVERY_AUTH_INVALID_REGISTRATION
            with pytest.raises(auth.RecoveryAuthError) as unbound_exc:
                auth.current_recovery_auth_context()
            assert unbound_exc.value.code == auth.RECOVERY_AUTH_UNBOUND
    finally:
        session.capability = original_capability
        close_session(session)


@pytest.mark.integration
def test_should_use_single_validated_expected_context_during_registry_transition(tmp_path: Path, monkeypatch) -> None:
    _config_a, session_a, snapshot_a = make_real_session(tmp_path, monkeypatch, name="expected_a")
    _config_b, session_b, snapshot_b = make_real_session(tmp_path, monkeypatch, name="expected_b")
    binding_a = None
    binding_a2 = None
    binding_b = None
    try:
        assert snapshot_a.generation != snapshot_b.generation
        binding_b = auth.register_recovery_auth_binding(
            session_b,
            validate_lifecycle=session_b.lock.verify,
            close_admission=session_b.controller.mark_blocked,
        )
        binding_a = auth.register_recovery_auth_binding(
            session_a,
            validate_lifecycle=session_a.lock.verify,
            close_admission=session_a.controller.mark_blocked,
        )
        context_a = auth.current_recovery_auth_context()
        assert context_a.binding_id == binding_a.binding_id
        assert context_a.snapshot == snapshot_a

        original_require = auth.require_recovery_auth_context
        transition: dict[str, object] = {"target": binding_a}

        def switching_require(context):
            result = original_require(context)
            target = transition["target"]
            if target is not None:
                transition["target"] = None
                target.close()
            return result

        monkeypatch.setattr(auth, "require_recovery_auth_context", switching_require)
        attached = auth.attach_recovery_generation_claim(_payload(), expected_context=context_a)
        assert attached[auth.RECOVERY_GENERATION_CLAIM] == snapshot_a.generation
        assert attached[auth.RECOVERY_GENERATION_CLAIM] != snapshot_b.generation
        assert auth.current_recovery_auth_context().snapshot == snapshot_b

        binding_a2 = auth.register_recovery_auth_binding(
            session_a,
            validate_lifecycle=session_a.lock.verify,
            close_admission=session_a.controller.mark_blocked,
        )
        context_a2 = auth.current_recovery_auth_context()
        assert context_a2.binding_id == binding_a2.binding_id
        assert context_a2.snapshot == snapshot_a
        transition["target"] = binding_a2
        verified = auth.verify_recovery_generation_claim(attached, expected_context=context_a2)
        assert verified == context_a2
        assert auth.current_recovery_auth_context().snapshot == snapshot_b
    finally:
        if binding_a2 is not None:
            binding_a2.close()
        if binding_a is not None:
            binding_a.close()
        if binding_b is not None:
            binding_b.close()
        close_session(session_b)
        close_session(session_a)
