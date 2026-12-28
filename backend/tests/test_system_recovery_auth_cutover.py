"""C8 D2 central JWT generation cutover contract tests over real B runtime bindings."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import jwt
import pytest
from fastapi import HTTPException, Response
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from agent_access_helpers import reset_agent_limiter
from main import app
from src import dependencies
from src.agent_dependencies import get_agent_engine
from src.config import AppConfig, AuthConfig
from src.database import get_session
from src.models.agent_access import AgentAuditEvent, AgentCredential
from src.models.project import Project
from src.models.user import User
from src.rate_limit import AUTH_LOGIN_RULE, limiter
from src.routers import agent_access as agent_access_router
from src.routers import auth as auth_router
from src.services import auth_service
from src.services import design_revision_service as revisions
from src.services import project_profile_service as profile_service
from src.services import system_recovery_auth as recovery_auth
from tests.recovery_lifecycle_helpers import run_application
from tests.test_system_recovery_auth_helpers import (
    close_session,
    make_development_session,
    make_legacy_unavailable_session,
    make_real_session,
)

AUTH_CONFIG = AppConfig(auth=AuthConfig(secret_key="cutover-test-secret", access_token_expire_minutes=30))
UNAVAILABLE = "认证服务暂时不可用"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


@pytest.fixture
def cutover_config(monkeypatch: pytest.MonkeyPatch) -> AppConfig:
    monkeypatch.setattr(auth_service, "get_config", lambda: AUTH_CONFIG)
    return AUTH_CONFIG


def _decode_signed(token: str) -> dict[str, Any]:
    return jwt.decode(token, AUTH_CONFIG.auth.secret_key, algorithms=[AUTH_CONFIG.auth.algorithm])


def _sign(payload: dict[str, Any]) -> str:
    return jwt.encode(payload, AUTH_CONFIG.auth.secret_key, algorithm=AUTH_CONFIG.auth.algorithm)


def _claims(generation: str | None = None, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "sub": "1",
        "username": "alice",
        "ver": 0,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=30),
    }
    if generation is not None:
        payload[recovery_auth.RECOVERY_GENERATION_CLAIM] = generation
    payload.update(overrides)
    return payload


def _seed_user(
    engine: Any,
    *,
    username: str = "alice",
    is_admin: bool = False,
    password: str = "alice-pass-123",
    auth_version: int = 0,
) -> int:
    with Session(engine) as session:
        user = User(
            username=username,
            is_admin=is_admin,
            auth_version=auth_version,
            hashed_password=auth_service.hash_password(password),
        )
        session.add(user)
        session.commit()
        return user.id


def _seed_project(engine: Any, owner_id: int, *, name: str = "cutover-project") -> int:
    with Session(engine) as session:
        project = Project(name=name, version="1", owner_id=owner_id)
        session.add(project)
        session.commit()
        return project.id


def _register(session: Any) -> Any:
    return recovery_auth.register_recovery_auth_binding(
        session,
        validate_lifecycle=session.lock.verify,
        close_admission=session.controller.mark_blocked,
    )


def _assert_unbound() -> None:
    with pytest.raises(recovery_auth.RecoveryAuthError) as exc:
        recovery_auth.current_recovery_auth_context()
    assert exc.value.code == recovery_auth.RECOVERY_AUTH_UNBOUND


@contextmanager
def _development_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str) -> Iterator[Any]:
    config, session, snapshot = make_development_session(tmp_path, monkeypatch, name=name)
    try:
        yield SimpleNamespace(config=config, session=session, snapshot=snapshot)
    finally:
        close_session(session)


@contextmanager
def _session_override(engine: Any) -> Iterator[None]:
    def _override() -> Iterator[Session]:
        with Session(engine) as session:
            with session.begin():
                yield session

    previous = app.dependency_overrides.get(get_session)
    app.dependency_overrides[get_session] = _override
    try:
        yield
    finally:
        if previous is None:
            app.dependency_overrides.pop(get_session, None)
        else:
            app.dependency_overrides[get_session] = previous


@contextmanager
def _engine_override(dependency: Any, engine: Any) -> Iterator[None]:
    previous = app.dependency_overrides.get(dependency)
    app.dependency_overrides[dependency] = lambda: engine
    try:
        yield
    finally:
        if previous is None:
            app.dependency_overrides.pop(dependency, None)
        else:
            app.dependency_overrides[dependency] = previous


class _NoDbSession:
    def get(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("invalid token must be rejected before any database lookup")


@pytest.mark.integration
def test_should_mint_strict_generation_claim_under_real_initialized_development_counter_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cutover_config: AppConfig
) -> None:
    _assert_unbound()
    with _development_session(tmp_path, monkeypatch, "cutover_dev_counter0") as harness:
        assert harness.snapshot.counter == 0
        assert harness.session.capability.available is False
        binding = _register(harness.session)
        try:
            context = recovery_auth.current_recovery_auth_context()
            assert context.mode == recovery_auth.MODE_GENERATION
            assert context.snapshot == harness.snapshot
            assert context.pid == os.getpid()

            issued_before = datetime.now(timezone.utc)
            token = auth_service.create_access_token(user_id=7, username="admin", auth_version=3)
            issued_after = datetime.now(timezone.utc)

            raw = _decode_signed(token)
            assert raw["sub"] == "7"
            assert raw["username"] == "admin"
            assert raw["ver"] == 3
            assert raw[recovery_auth.RECOVERY_GENERATION_CLAIM] == harness.snapshot.generation
            expected_min = int((issued_before + timedelta(minutes=30)).timestamp()) - 1
            expected_max = int((issued_after + timedelta(minutes=30)).timestamp()) + 1
            assert expected_min <= raw["exp"] <= expected_max

            identity = auth_service.decode_token(token)
            assert identity.user_id == 7
            assert identity.username == "admin"
            assert identity.auth_version == 3
            assert identity == auth_service.TokenIdentity(7, "admin", 3)
            assert identity.recovery_context == context
        finally:
            binding.close()


@pytest.mark.integration
def test_should_reject_missing_wrong_type_and_old_claims_before_database_lookup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cutover_config: AppConfig
) -> None:
    with _development_session(tmp_path, monkeypatch, "cutover_claim_rejections") as harness:
        binding = _register(harness.session)
        try:
            generation = harness.snapshot.generation
            invalid_payloads = [
                _claims(),
                _claims(generation=123),
                _claims(generation="f" * 64),
            ]
            for payload in invalid_payloads:
                token = _sign(payload)
                with pytest.raises(jwt.InvalidTokenError):
                    auth_service.decode_token(token)
                response = Response()
                with pytest.raises(HTTPException) as caught:
                    dependencies.get_current_user(token=token, session=_NoDbSession(), response=response)
                assert caught.value.status_code == 401
                assert caught.value.detail == "未授权"
                assert "x-refreshed-token" not in response.headers

            valid = _sign(_claims(generation=generation))
            assert auth_service.decode_token(valid).recovery_context == recovery_auth.current_recovery_auth_context()
        finally:
            binding.close()


@pytest.mark.integration
def test_should_keep_signature_expiry_username_and_version_rejections_as_401(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cutover_config: AppConfig, engine: Any
) -> None:
    user_id = _seed_user(engine, username="alice", auth_version=0)
    assert user_id == 1
    with _development_session(tmp_path, monkeypatch, "cutover_identity_rejections") as harness:
        binding = _register(harness.session)
        try:
            generation = harness.snapshot.generation
            wrong_signature = jwt.encode(_claims(generation=generation), "synthetic-other-secret", algorithm="HS256")
            expired = _sign(
                _claims(
                    generation=generation,
                    exp=datetime.now(timezone.utc) - timedelta(minutes=1),
                )
            )
            wrong_username = _sign(_claims(generation=generation, username="bob"))
            wrong_version = _sign(_claims(generation=generation, ver=5))

            with pytest.raises(jwt.PyJWTError):
                auth_service.decode_token(wrong_signature)
            with pytest.raises(jwt.PyJWTError):
                auth_service.decode_token(expired)

            for token in (wrong_signature, expired):
                response = Response()
                with pytest.raises(HTTPException) as caught:
                    dependencies.get_current_user(token=token, session=_NoDbSession(), response=response)
                assert caught.value.status_code == 401
                assert caught.value.detail == "未授权"
                assert "x-refreshed-token" not in response.headers

            with Session(engine) as session:
                for token in (wrong_username, wrong_version):
                    response = Response()
                    with pytest.raises(HTTPException) as caught:
                        dependencies.get_current_user(token=token, session=session, response=response)
                    assert caught.value.status_code == 401
                    assert caught.value.detail == "未授权"
                    assert "x-refreshed-token" not in response.headers
                    session.rollback()
        finally:
            binding.close()


@pytest.mark.integration
def test_should_report_runtime_binding_loss_as_503_without_refresh_and_no_legacy_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cutover_config: AppConfig, engine: Any
) -> None:
    user_id = _seed_user(engine, username="alice")
    exp = datetime.now(timezone.utc) + timedelta(minutes=30)

    _assert_unbound()
    unbound_token = _sign(_claims(generation="a" * 64, exp=exp))
    with pytest.raises(recovery_auth.RecoveryAuthError) as unbound_create:
        auth_service.create_access_token(user_id, "alice", 0)
    assert unbound_create.value.code == recovery_auth.RECOVERY_AUTH_UNBOUND
    with pytest.raises(recovery_auth.RecoveryAuthError) as unbound_decode:
        auth_service.decode_token(unbound_token)
    assert unbound_decode.value.code == recovery_auth.RECOVERY_AUTH_UNBOUND
    unbound_response = Response()
    with pytest.raises(HTTPException) as unbound_http:
        dependencies.get_current_user(token=unbound_token, session=_NoDbSession(), response=unbound_response)
    assert unbound_http.value.status_code == 503
    assert unbound_http.value.detail == UNAVAILABLE
    assert unbound_http.value.headers == {"Cache-Control": "no-store"}
    assert "x-refreshed-token" not in unbound_response.headers

    with _development_session(tmp_path, monkeypatch, "cutover_closed") as harness:
        binding = _register(harness.session)
        token = auth_service.create_access_token(user_id, "alice", 0)
        binding.close()
        response = Response()
        with pytest.raises(HTTPException) as caught:
            dependencies.get_current_user(token=token, session=Session(engine), response=response)
        assert caught.value.status_code == 503
        assert caught.value.detail == UNAVAILABLE
        assert caught.value.headers == {"Cache-Control": "no-store"}
        assert "x-refreshed-token" not in response.headers
        with pytest.raises(recovery_auth.RecoveryAuthError) as closed_decode:
            auth_service.decode_token(token)
        assert closed_decode.value.code == recovery_auth.RECOVERY_AUTH_UNBOUND

    with _development_session(tmp_path, monkeypatch, "cutover_lifecycle") as harness:
        fail = {"value": False}

        def validate() -> None:
            if fail["value"]:
                raise RuntimeError("synthetic lifecycle loss")
            harness.session.lock.verify()

        binding = recovery_auth.register_recovery_auth_binding(
            harness.session, validate_lifecycle=validate, close_admission=harness.session.controller.mark_blocked
        )
        try:
            token = auth_service.create_access_token(user_id, "alice", 0)
            fail["value"] = True
            response = Response()
            with pytest.raises(HTTPException) as caught:
                dependencies.get_current_user(token=token, session=Session(engine), response=response)
            assert caught.value.status_code == 503
            assert caught.value.detail == UNAVAILABLE
            assert caught.value.headers == {"Cache-Control": "no-store"}
            assert "x-refreshed-token" not in response.headers
            with pytest.raises(recovery_auth.RecoveryAuthError) as lost_decode:
                auth_service.decode_token(token)
            assert lost_decode.value.code == recovery_auth.RECOVERY_AUTH_LIFECYCLE_LOST
        finally:
            binding.close()

    with _development_session(tmp_path, monkeypatch, "cutover_pid") as harness:
        binding = _register(harness.session)
        try:
            token = auth_service.create_access_token(user_id, "alice", 0)
            binding._pid = os.getpid() + 4242
            response = Response()
            with pytest.raises(HTTPException) as caught:
                dependencies.get_current_user(token=token, session=Session(engine), response=response)
            assert caught.value.status_code == 503
            assert caught.value.detail == UNAVAILABLE
            assert caught.value.headers == {"Cache-Control": "no-store"}
            assert "x-refreshed-token" not in response.headers
            with pytest.raises(recovery_auth.RecoveryAuthError) as pid_decode:
                auth_service.decode_token(token)
            assert pid_decode.value.code == recovery_auth.RECOVERY_AUTH_PROCESS_CHANGED
        finally:
            binding.close()


@pytest.mark.integration
def test_should_fail_closed_on_fence_then_reject_old_tokens_401_under_fresh_binding_and_allow_fresh_login(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cutover_config: AppConfig, engine: Any
) -> None:
    user_id = _seed_user(engine, username="admin", is_admin=True, password="admin-pass-123")
    assert user_id == 1
    limiter.reset()
    config, session, _snapshot = make_real_session(tmp_path, monkeypatch, name="cutover_fence")
    close_calls: list[str] = []
    binding_a = None
    second = None
    binding_b = None
    try:
        binding_a = recovery_auth.register_recovery_auth_binding(
            session,
            validate_lifecycle=session.lock.verify,
            close_admission=lambda: (close_calls.append("closed"), session.controller.mark_blocked()),
        )
        with _session_override(engine):
            client = TestClient(app, raise_server_exceptions=False)
            first = client.post("/api/auth/login", json={"username": "admin", "password": "admin-pass-123"})
            assert first.status_code == 200, first.text
            token_current = first.json()["access_token"]
            raw_current = _decode_signed(token_current)
            assert raw_current[recovery_auth.RECOVERY_GENERATION_CLAIM] == session.snapshot.generation
            token_backup = _sign(
                _claims(
                    sub="1",
                    username="admin",
                    ver=0,
                    generation=session.snapshot.generation,
                )
            )

            new_snapshot = session.provider.fence()
            assert new_snapshot.generation != session.snapshot.generation
            assert new_snapshot.counter == session.snapshot.counter + 1
            for token in (token_current, token_backup):
                response = Response()
                with pytest.raises(HTTPException) as caught:
                    dependencies.get_current_user(token=token, session=Session(engine), response=response)
                assert caught.value.status_code == 503
                assert caught.value.detail == UNAVAILABLE
                assert caught.value.headers == {"Cache-Control": "no-store"}
                assert "x-refreshed-token" not in response.headers
            assert close_calls == ["closed"]
            binding_a.close()
            assert session.shutdown().closed is True

            second = run_application(config)
            assert second.mode == "normal"
            assert second.snapshot == new_snapshot
            binding_b = recovery_auth.register_recovery_auth_binding(
                second,
                validate_lifecycle=second.lock.verify,
                close_admission=second.controller.mark_blocked,
            )
            context_b = recovery_auth.current_recovery_auth_context()
            assert context_b.snapshot == new_snapshot
            assert context_b.binding_id != binding_a.binding_id
            with Session(engine) as session_view:
                account = session_view.get(User, 1)
                assert (account.id, account.username, account.auth_version) == (1, "admin", 0)

            for token in (token_current, token_backup):
                response = Response()
                with pytest.raises(HTTPException) as caught:
                    dependencies.get_current_user(token=token, session=Session(engine), response=response)
                assert caught.value.status_code == 401
                assert caught.value.detail == "未授权"
                assert "x-refreshed-token" not in response.headers

            fresh = client.post("/api/auth/login", json={"username": "admin", "password": "admin-pass-123"})
            assert fresh.status_code == 200, fresh.text
            token_fresh = fresh.json()["access_token"]
            raw_fresh = _decode_signed(token_fresh)
            assert raw_fresh[recovery_auth.RECOVERY_GENERATION_CLAIM] == new_snapshot.generation
            assert (raw_fresh["sub"], raw_fresh["username"], raw_fresh["ver"]) == ("1", "admin", 0)
            response = Response()
            user = dependencies.get_current_user(token=token_fresh, session=Session(engine), response=response)
            assert (user.id, user.username) == (1, "admin")
            refreshed = response.headers.get("x-refreshed-token")
            assert refreshed
            raw_refreshed = _decode_signed(refreshed)
            assert raw_refreshed[recovery_auth.RECOVERY_GENERATION_CLAIM] == new_snapshot.generation
            assert auth_service.decode_token(refreshed).recovery_context == context_b
    finally:
        limiter.reset()
        if binding_b is not None:
            binding_b.close()
        if second is not None:
            close_session(second)
        if binding_a is not None and not binding_a.closed:
            binding_a.close()
        close_session(session)


@pytest.mark.integration
def test_should_keep_password_utilities_working_without_runtime_binding() -> None:
    _assert_unbound()
    hashed = auth_service.hash_password("correct-pass-123")
    assert hashed != "correct-pass-123"
    assert auth_service.verify_password("correct-pass-123", hashed) is True
    assert auth_service.verify_password("wrong-pass-123", hashed) is False
    assert auth_service.has_usable_password_hash(hashed) is True
    with pytest.raises(ValueError):
        auth_service.validate_password_policy("short")
    user = User(id=1, username="alice", hashed_password=hashed, auth_version=0)
    auth_service.change_own_password(user, "correct-pass-123", "changed-pass-456")
    assert user.auth_version == 1
    assert auth_service.verify_password("changed-pass-456", user.hashed_password)
    _assert_unbound()


@pytest.mark.integration
def test_should_allow_legacy_claimless_tokens_only_for_verified_fresh_unsupported_binding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cutover_config: AppConfig, engine: Any
) -> None:
    user_id = _seed_user(engine, username="alice")
    config, session = make_legacy_unavailable_session(tmp_path, monkeypatch, name="cutover_legacy")
    binding = recovery_auth.register_recovery_auth_binding(
        session,
        validate_lifecycle=lambda: None,
        close_admission=lambda: None,
    )
    try:
        assert session.mode == "normal_unavailable"
        context = recovery_auth.current_recovery_auth_context()
        assert context.mode == recovery_auth.MODE_LEGACY_UNAVAILABLE
        assert context.snapshot is None

        token = auth_service.create_access_token(user_id, "alice", 0)
        raw = _decode_signed(token)
        assert recovery_auth.RECOVERY_GENERATION_CLAIM not in raw
        identity = auth_service.decode_token(token)
        assert identity == auth_service.TokenIdentity(user_id, "alice", 0)
        assert identity.recovery_context == context
        response = Response()
        user = dependencies.get_current_user(token=token, session=Session(engine), response=response)
        assert (user.id, user.username) == (user_id, "alice")
        refreshed = response.headers.get("x-refreshed-token")
        assert refreshed
        assert recovery_auth.RECOVERY_GENERATION_CLAIM not in _decode_signed(refreshed)
        assert auth_service.decode_token(refreshed).recovery_context == context

        claimed = _sign(_claims(sub=str(user_id), username="alice", generation="a" * 64))
        with pytest.raises(jwt.InvalidTokenError):
            auth_service.decode_token(claimed)
        claimed_response = Response()
        with pytest.raises(HTTPException) as caught:
            dependencies.get_current_user(token=claimed, session=Session(engine), response=claimed_response)
        assert caught.value.status_code == 401
        assert caught.value.detail == "未授权"
        assert "x-refreshed-token" not in claimed_response.headers
    finally:
        binding.close()
        close_session(session)


@pytest.mark.integration
def test_should_refresh_with_the_same_validated_context_and_share_account_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cutover_config: AppConfig, engine: Any
) -> None:
    user_id = _seed_user(engine, username="alice")
    with _development_session(tmp_path, monkeypatch, "cutover_refresh_ok") as harness:
        binding = _register(harness.session)
        try:
            context = recovery_auth.current_recovery_auth_context()
            token = auth_service.create_access_token(user_id, "alice", 0)
            response = Response()
            with Session(engine) as session:
                user = dependencies.get_current_user(token=token, session=session, response=response)
            assert (user.id, user.username) == (user_id, "alice")
            refreshed = response.headers.get("x-refreshed-token")
            assert refreshed
            raw = _decode_signed(refreshed)
            assert raw["sub"] == str(user_id)
            assert raw["username"] == "alice"
            assert raw["ver"] == 0
            assert raw[recovery_auth.RECOVERY_GENERATION_CLAIM] == harness.snapshot.generation
            assert auth_service.decode_token(refreshed).recovery_context == context
        finally:
            binding.close()


@pytest.mark.integration
def test_should_refuse_refresh_with_none_non_context_or_replaced_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cutover_config: AppConfig
) -> None:
    with _development_session(tmp_path, monkeypatch, "cutover_refresh_replace") as harness:
        binding_a = _register(harness.session)
        bindings = [binding_a]
        try:
            context_a = recovery_auth.current_recovery_auth_context()
            token = auth_service.create_access_token(1, "alice", 0)
            identity = auth_service.decode_token(token)
            assert identity.recovery_context == context_a

            for bad_context in (None, object()):
                with pytest.raises(recovery_auth.RecoveryAuthError) as bad_exc:
                    auth_service.refresh_access_token(1, "alice", 0, context=bad_context)
                assert bad_exc.value.code == recovery_auth.RECOVERY_AUTH_INVALID_CONTEXT

            binding_a.close()
            binding_b = _register(harness.session)
            bindings.append(binding_b)
            context_b = recovery_auth.current_recovery_auth_context()
            assert context_b.binding_id != context_a.binding_id
            assert context_b.snapshot == context_a.snapshot
            with pytest.raises(recovery_auth.RecoveryAuthError) as replaced_exc:
                auth_service.refresh_access_token(1, "alice", 0, context=identity.recovery_context)
            assert replaced_exc.value.code == recovery_auth.RECOVERY_AUTH_INVALID_CONTEXT
        finally:
            for binding in bindings:
                if not binding.closed:
                    binding.close()


@pytest.mark.integration
def test_should_return_503_without_refreshing_when_general_context_is_replaced_after_decode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cutover_config: AppConfig, engine: Any
) -> None:
    user_id = _seed_user(engine, username="alice")
    with _development_session(tmp_path, monkeypatch, "cutover_general_swap") as harness:
        binding_a = _register(harness.session)
        bindings = [binding_a]
        try:
            token = auth_service.create_access_token(user_id, "alice", 0)
            swapped = {"done": False}

            class _SwappingSession:
                def __init__(self, inner: Session) -> None:
                    self._inner = inner

                def get(self, *args: Any, **kwargs: Any) -> Any:
                    user = self._inner.get(*args, **kwargs)
                    if not swapped["done"]:
                        swapped["done"] = True
                        binding_a.close()
                        bindings.append(_register(harness.session))
                    return user

            response = Response()
            with Session(engine) as inner:
                with pytest.raises(HTTPException) as caught:
                    dependencies.get_current_user(token=token, session=_SwappingSession(inner), response=response)
            assert swapped["done"] is True
            assert caught.value.status_code == 503
            assert caught.value.detail == UNAVAILABLE
            assert caught.value.headers == {"Cache-Control": "no-store"}
            assert "x-refreshed-token" not in response.headers
        finally:
            for binding in bindings:
                if not binding.closed:
                    binding.close()


@pytest.mark.integration
def test_should_refuse_owner_read_without_minting_when_binding_is_replaced_mid_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cutover_config: AppConfig, engine: Any
) -> None:
    owner_id = _seed_user(engine, username="owner")
    project_id = _seed_project(engine, owner_id)
    with _development_session(tmp_path, monkeypatch, "cutover_owner_read") as harness:
        binding_a = _register(harness.session)
        bindings = [binding_a]
        try:
            token = auth_service.create_access_token(owner_id, "owner", 0)
            real_list = agent_access_router.list_credentials

            def list_then_replace(session: Session, project: Project) -> Any:
                result = real_list(session, project)
                binding_a.close()
                bindings.append(_register(harness.session))
                return result

            monkeypatch.setattr(agent_access_router, "list_credentials", list_then_replace)
            with _engine_override(get_agent_engine, engine):
                client = TestClient(app, raise_server_exceptions=False)
                response = client.get(
                    f"/api/projects/{project_id}/agent-access/credentials",
                    headers={"Authorization": f"Bearer {token}"},
                )
            assert response.status_code == 503, response.text
            assert response.json() == {"detail": UNAVAILABLE, "code": "INTERNAL"}
            assert response.headers["Cache-Control"] == "no-store"
            assert "x-refreshed-token" not in response.headers
            assert len(bindings) == 2
            assert bindings[1].binding_id != binding_a.binding_id
        finally:
            for binding in bindings:
                if not binding.closed:
                    binding.close()


@pytest.mark.integration
def test_should_rollback_owner_write_without_minting_when_binding_is_replaced_mid_request(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    cutover_config: AppConfig,
    engine: Any,
    reset_agent_limiter: Any,
) -> None:
    owner_id = _seed_user(engine, username="owner")
    project_id = _seed_project(engine, owner_id)
    with _development_session(tmp_path, monkeypatch, "cutover_owner_write") as harness:
        binding_a = _register(harness.session)
        bindings = [binding_a]
        try:
            token = auth_service.create_access_token(owner_id, "owner", 0)
            real_issue = agent_access_router.issue_credential

            def issue_then_replace(*args: Any, **kwargs: Any) -> Any:
                result = real_issue(*args, **kwargs)
                if not binding_a.closed:
                    binding_a.close()
                    bindings.append(_register(harness.session))
                return result

            monkeypatch.setattr(agent_access_router, "issue_credential", issue_then_replace)
            with _engine_override(get_agent_engine, engine):
                client = TestClient(app, raise_server_exceptions=False)
                response = client.post(
                    f"/api/projects/{project_id}/agent-access/credentials",
                    json={"name": "cutover-agent", "permission": "read", "expires_hours": 1},
                    headers={"Authorization": f"Bearer {token}"},
                )
            assert response.status_code == 503, response.text
            assert response.json() == {"detail": UNAVAILABLE, "code": "INTERNAL"}
            assert response.headers["Cache-Control"] == "no-store"
            assert "x-refreshed-token" not in response.headers
            assert len(bindings) == 2
            with Session(engine) as observer:
                assert observer.scalars(select(AgentCredential)).all() == []
                assert observer.scalars(select(AgentAuditEvent)).all() == []
                project = observer.get(Project, project_id)
                assert (project.owner_id, project.name, project.version) == (owner_id, "cutover-project", "1")
                owner = observer.get(User, owner_id)
                assert owner.auth_version == 0
        finally:
            for binding in bindings:
                if not binding.closed:
                    binding.close()


@pytest.mark.integration
def test_should_keep_owner_503_envelope_generic_while_bad_tokens_stay_401(
    engine: Any, cutover_config: AppConfig
) -> None:
    _assert_unbound()
    token = _sign(_claims(generation="a" * 64))
    with _engine_override(get_agent_engine, engine):
        client = TestClient(app, raise_server_exceptions=False)
        runtime = client.get(
            "/api/projects/1/agent-access/credentials",
            headers={"Authorization": f"Bearer {token}"},
        )
        malformed = client.get(
            "/api/projects/1/agent-access/credentials",
            headers={"Authorization": "Bearer not-a-real-token"},
        )
    assert runtime.status_code == 503, runtime.text
    assert runtime.json() == {"detail": UNAVAILABLE, "code": "INTERNAL"}
    assert runtime.headers["Cache-Control"] == "no-store"
    assert "x-refreshed-token" not in runtime.headers
    assert malformed.status_code == 401
    assert malformed.json()["code"] == "GRANT_DENIED"
    assert malformed.headers["Cache-Control"] == "no-store"


@pytest.mark.integration
def test_should_return_generic_503_for_general_http_dependency_runtime_failure(
    engine: Any, cutover_config: AppConfig
) -> None:
    _assert_unbound()
    token = _sign(_claims(generation="a" * 64))
    with _session_override(engine):
        client = TestClient(app, raise_server_exceptions=False)
        response = client.get("/api/projects", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 503, response.text
    assert response.json() == {"detail": UNAVAILABLE}
    assert response.headers["Cache-Control"] == "no-store"
    assert "x-refreshed-token" not in response.headers


@pytest.mark.integration
def test_should_return_profile_refresh_header_minted_under_the_same_validated_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cutover_config: AppConfig, engine: Any
) -> None:
    owner_id = _seed_user(engine, username="alice")
    project_id = _seed_project(engine, owner_id, name="原名")
    revisions.initialize_design_state(engine)
    with Session(engine) as session:
        expected = revisions.read_design_revision(session, project_id)
    with _development_session(tmp_path, monkeypatch, "cutover_profile_ok") as harness:
        binding = _register(harness.session)
        try:
            context = recovery_auth.current_recovery_auth_context()
            token = auth_service.create_access_token(owner_id, "alice", 0)
            with Session(engine) as session:
                result = profile_service.update_project_profile(
                    project_id,
                    token,
                    expected,
                    json.dumps({"name": "新名称", "version": "2"}),
                    "keep",
                    None,
                    None,
                    session,
                )
            assert json.loads(result.body)["name"] == "新名称"
            raw = _decode_signed(result.refreshed_token)
            assert raw[recovery_auth.RECOVERY_GENERATION_CLAIM] == harness.snapshot.generation
            assert (raw["sub"], raw["username"], raw["ver"]) == (str(owner_id), "alice", 0)
            identity = auth_service.decode_token(result.refreshed_token)
            assert identity == auth_service.TokenIdentity(owner_id, "alice", 0)
            assert identity.recovery_context == context
            with Session(engine) as observer:
                assert observer.get(Project, project_id).name == "新名称"
        finally:
            binding.close()


@pytest.mark.integration
def test_should_rollback_profile_transaction_and_prepared_logo_when_context_is_replaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cutover_config: AppConfig, engine: Any
) -> None:
    owner_id = _seed_user(engine, username="alice")
    project_id = _seed_project(engine, owner_id, name="原名")
    revisions.initialize_design_state(engine)
    with Session(engine) as session:
        expected = revisions.read_design_revision(session, project_id)
    monkeypatch.setattr(
        profile_service.storage,
        "get_config",
        lambda: SimpleNamespace(upload_path=str(tmp_path)),
    )
    old_logo = profile_service.storage.prepare_new_file(profile_service.storage.PROJECT_NAMESPACE, PNG, "png")
    with Session(engine) as session:
        project = session.get(Project, project_id)
        project.company_logo_path = old_logo
        session.commit()
    assert (tmp_path / "logos" / old_logo).exists()

    with _development_session(tmp_path, monkeypatch, "cutover_profile_rollback") as harness:
        binding_a = _register(harness.session)
        bindings = [binding_a]
        try:
            token = auth_service.create_access_token(owner_id, "alice", 0)
            real_decode = dependencies.decode_token
            calls = {"decode": 0}

            def decode_and_replace(raw_token: str) -> Any:
                identity = real_decode(raw_token)
                calls["decode"] += 1
                if calls["decode"] == 3:
                    binding_a.close()
                    bindings.append(_register(harness.session))
                return identity

            monkeypatch.setattr(dependencies, "decode_token", decode_and_replace)
            upload = SimpleNamespace(file=BytesIO(PNG), filename="logo.png")
            with Session(engine) as session:
                with pytest.raises(HTTPException) as caught:
                    profile_service.update_project_profile(
                        project_id,
                        token,
                        expected,
                        json.dumps({"name": "失败名称", "version": "2"}),
                        "upload",
                        None,
                        upload,
                        session,
                    )
            assert calls["decode"] == 3
            assert caught.value.status_code == 503
            assert caught.value.detail == UNAVAILABLE
            assert caught.value.headers == {"Cache-Control": "no-store"}
            assert len(bindings) == 2
            assert bindings[1].binding_id != binding_a.binding_id
            with Session(engine) as observer:
                project = observer.get(Project, project_id)
                assert (project.name, project.version, project.company_logo_path) == ("原名", "1", old_logo)
            assert sorted(path.name for path in (tmp_path / "logos").iterdir()) == [old_logo]
        finally:
            for binding in bindings:
                if not binding.closed:
                    binding.close()


@pytest.mark.integration
def test_should_issue_generation_claim_on_login_and_preserve_trim_and_error_semantics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cutover_config: AppConfig, engine: Any
) -> None:
    user_id = _seed_user(engine, username="alice", password="alice-pass-123")
    with _development_session(tmp_path, monkeypatch, "cutover_login_claim") as harness:
        binding = _register(harness.session)
        try:
            with _session_override(engine):
                client = TestClient(app, raise_server_exceptions=False)
                response = client.post("/api/auth/login", json={"username": "  alice  ", "password": "alice-pass-123"})
                wrong = client.post("/api/auth/login", json={"username": "alice", "password": "wrong-pass-123"})
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["token_type"] == "bearer"
            raw = _decode_signed(body["access_token"])
            assert (raw["sub"], raw["username"], raw["ver"]) == (str(user_id), "alice", 0)
            assert raw[recovery_auth.RECOVERY_GENERATION_CLAIM] == harness.snapshot.generation
            assert wrong.status_code == 401
            assert wrong.json()["detail"] == "用户名或密码错误"
            assert "access_token" not in wrong.json()
        finally:
            binding.close()


@pytest.mark.integration
def test_should_check_login_rate_limit_before_context_capture_and_lookup(
    monkeypatch: pytest.MonkeyPatch, cutover_config: AppConfig
) -> None:
    _assert_unbound()
    monkeypatch.setenv("CRF_ENV", "production")
    limiter.reset()

    class _SpySession:
        def scalar(self, *args: Any, **kwargs: Any) -> Any:
            raise AssertionError("login lookup must not run while rate limited")

    def _override() -> Iterator[_SpySession]:
        yield _SpySession()

    previous = app.dependency_overrides.get(get_session)
    app.dependency_overrides[get_session] = _override
    try:
        for _ in range(AUTH_LOGIN_RULE.limit):
            limiter.check("auth-login:alice:testclient", AUTH_LOGIN_RULE)
        client = TestClient(app, raise_server_exceptions=False)
        response = client.post("/api/auth/login", json={"username": "alice", "password": "alice-pass-123"})
    finally:
        limiter.reset()
        if previous is None:
            app.dependency_overrides.pop(get_session, None)
        else:
            app.dependency_overrides[get_session] = previous
    assert response.status_code == 429
    assert response.json()["detail"] == AUTH_LOGIN_RULE.retry_message
    assert "retry-after" in response.headers
    assert "access_token" not in response.json()


@pytest.mark.integration
def test_should_capture_login_context_before_lookup_and_password_check(
    monkeypatch: pytest.MonkeyPatch, cutover_config: AppConfig
) -> None:
    _assert_unbound()
    monkeypatch.delenv("CRF_ENV", raising=False)

    class _SpySession:
        def scalar(self, *args: Any, **kwargs: Any) -> Any:
            raise AssertionError("login lookup must not run when runtime is unavailable")

    def _override() -> Iterator[_SpySession]:
        yield _SpySession()

    def _fail_verify(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("password verification must not run when runtime is unavailable")

    monkeypatch.setattr(auth_router, "verify_password", _fail_verify)
    previous = app.dependency_overrides.get(get_session)
    app.dependency_overrides[get_session] = _override
    try:
        client = TestClient(app, raise_server_exceptions=False)
        response = client.post("/api/auth/login", json={"username": "alice", "password": "alice-pass-123"})
    finally:
        if previous is None:
            app.dependency_overrides.pop(get_session, None)
        else:
            app.dependency_overrides[get_session] = previous
    assert response.status_code == 503, response.text
    assert response.json() == {"detail": UNAVAILABLE}
    assert response.headers["Cache-Control"] == "no-store"
    assert "x-refreshed-token" not in response.headers
    assert "access_token" not in response.json()


@pytest.mark.integration
def test_should_refuse_login_mint_when_binding_changes_after_context_capture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cutover_config: AppConfig, engine: Any
) -> None:
    user_id = _seed_user(engine, username="alice", password="alice-pass-123")
    monkeypatch.delenv("CRF_ENV", raising=False)
    with _development_session(tmp_path, monkeypatch, "cutover_login_swap") as harness:
        binding_a = _register(harness.session)
        bindings = [binding_a]
        try:
            real_verify = auth_router.verify_password
            calls = {"verify": 0}

            def verify_then_replace(password: str, hashed: Any) -> bool:
                ok = real_verify(password, hashed)
                calls["verify"] += 1
                if ok and not binding_a.closed:
                    binding_a.close()
                    bindings.append(_register(harness.session))
                return ok

            monkeypatch.setattr(auth_router, "verify_password", verify_then_replace)
            with _session_override(engine):
                client = TestClient(app, raise_server_exceptions=False)
                response = client.post("/api/auth/login", json={"username": "alice", "password": "alice-pass-123"})
            assert calls["verify"] == 1
            assert user_id == 1
            assert response.status_code == 503, response.text
            assert response.json() == {"detail": UNAVAILABLE}
            assert response.headers["Cache-Control"] == "no-store"
            assert "x-refreshed-token" not in response.headers
            assert len(bindings) == 2
        finally:
            for binding in bindings:
                if not binding.closed:
                    binding.close()
