"""B/main recovery auth bridge lifecycle integration tests."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest
from fastapi.testclient import TestClient

from src.services import system_recovery_auth as recovery_auth
from src.services import system_recovery_bootstrap as bootstrap
from src.services import system_maintenance as maintenance
from src.services.docx_screenshot_service import DocxScreenshotService
from tests.recovery_lifecycle_helpers import (
    StagedCallbacks,
    create_accepted_request,
    enable_synthetic_production,
    make_lifecycle_config,
    replace_lifecycle_lock,
    write_business_db_placeholder,
)
from tests.test_system_recovery_auth_helpers import (
    close_session,
    make_blocked_unsupported_session,
    make_development_session,
    make_legacy_unavailable_session,
    make_real_session,
)


def _initialize(config: Any) -> Any:
    write_business_db_placeholder(config)
    return bootstrap.initialize_hermetic_installation(config)


def _install_main_stubs(
    monkeypatch: pytest.MonkeyPatch,
    config: Any,
    events: list[str],
    hooks: dict[str, Callable[[], None]] | None = None,
) -> None:
    import main
    from src import background_jobs

    callbacks = hooks or {}

    def record(name: str) -> None:
        events.append(name)
        hook = callbacks.get(name)
        if hook is not None:
            hook()

    monkeypatch.setattr(main, "config_module", SimpleNamespace(get_config=lambda: config))
    monkeypatch.setattr(main, "get_config", lambda: config)
    monkeypatch.setattr(main, "_setup_app_logging", lambda: None)
    monkeypatch.setattr(main, "init_db", lambda: record("init_db"))
    monkeypatch.setattr(
        DocxScreenshotService,
        "log_render_backend_status",
        classmethod(lambda cls: record("status")),
    )
    monkeypatch.setattr(
        DocxScreenshotService,
        "cleanup_old_caches",
        classmethod(lambda cls, days=0: record("cleanup") or {"deleted_count": 0, "freed_bytes": 0}),
    )
    monkeypatch.setattr(background_jobs, "start_background_jobs", lambda app: record("start_jobs"))

    async def fake_stop(app: Any) -> None:
        record("stop_jobs")

    monkeypatch.setattr(background_jobs, "stop_background_jobs", fake_stop)


def _spy_auth_registration(
    monkeypatch: pytest.MonkeyPatch,
    events: list[str] | None = None,
    *,
    failure: Exception | None = None,
) -> tuple[list[Any], list[Any]]:
    original = recovery_auth.register_recovery_auth_binding
    calls: list[Any] = []
    bindings: list[Any] = []

    def register(session: Any, *, validate_lifecycle: Any, close_admission: Any) -> Any:
        if events is not None:
            events.append("bind")
        calls.append(session)
        if failure is not None:
            raise failure
        binding = original(session, validate_lifecycle=validate_lifecycle, close_admission=close_admission)
        bindings.append(binding)
        return binding

    monkeypatch.setattr(recovery_auth, "register_recovery_auth_binding", register)
    return calls, bindings


def _assert_unbound() -> None:
    with pytest.raises(recovery_auth.RecoveryAuthError) as exc_info:
        recovery_auth.current_recovery_auth_context()
    assert exc_info.value.code == recovery_auth.RECOVERY_AUTH_UNBOUND


def _assert_lock_available(config: Any) -> None:
    probe = bootstrap.acquire_process_lock(config.db_path)
    probe.release()


@pytest.mark.integration
def test_normal_app_lifespan_should_bind_generation_before_ordinary_startup_and_close_on_exit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import main
    from src.services import auth_service

    monkeypatch.delenv("CRF_ENV", raising=False)
    monkeypatch.setattr(sys, "argv", ["main.py"])
    config = make_lifecycle_config(tmp_path / "normal_bridge")
    _initialize(config)
    events: list[str] = []
    contexts: list[Any] = []
    _install_main_stubs(
        monkeypatch,
        config,
        events,
        hooks={"init_db": lambda: contexts.append(recovery_auth.current_recovery_auth_context())},
    )
    calls, bindings = _spy_auth_registration(monkeypatch, events)
    fake_auth_config = SimpleNamespace(
        auth=SimpleNamespace(
            secret_key="test-secret-key-for-testing",
            algorithm="HS256",
            access_token_expire_minutes=30,
        )
    )
    monkeypatch.setattr(auth_service, "get_config", lambda: fake_auth_config)

    with TestClient(main.app, raise_server_exceptions=False):
        session = main.app.state.recovery_session
        assert session.mode == "normal"
        assert session.capability.available is False
        assert len(calls) == 1
        assert len(bindings) == 1
        binding = bindings[0]
        assert binding.closed is False
        assert session.recovery_auth_binding is binding
        assert contexts
        context = recovery_auth.current_recovery_auth_context()
        assert context.mode == recovery_auth.MODE_GENERATION
        assert context.snapshot == session.snapshot
        assert context == contexts[0]

        attached = recovery_auth.attach_recovery_generation_claim({"sub": "7", "username": "admin", "ver": 3})
        assert attached[recovery_auth.RECOVERY_GENERATION_CLAIM] == session.snapshot.generation
        assert recovery_auth.verify_recovery_generation_claim(attached) == context

        token = auth_service.create_access_token(7, "admin", 3)
        import jwt as pyjwt

        raw = pyjwt.decode(token, fake_auth_config.auth.secret_key, algorithms=["HS256"])
        assert raw[recovery_auth.RECOVERY_GENERATION_CLAIM] == session.snapshot.generation
        decoded = auth_service.decode_token(token)
        assert decoded == auth_service.TokenIdentity(7, "admin", 3)
        assert decoded.recovery_context == context

        assert events.index("bind") < events.index("init_db")
        assert events.index("bind") < events.index("status")
        assert events.index("bind") < events.index("start_jobs")
        assert events.index("init_db") < events.index("status") < events.index("start_jobs")

    assert binding.closed is True
    assert session.recovery_auth_binding is None
    _assert_unbound()
    assert maintenance.active_controller() is None
    _assert_lock_available(config)


@pytest.mark.integration
def test_real_initialized_development_and_production_sessions_should_bind_generation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _dev_config, dev_session, dev_snapshot = make_development_session(tmp_path, monkeypatch, name="dev_bridge")
    assert dev_session.capability.available is False
    try:
        dev_binding = dev_session.bind_recovery_auth()
        assert dev_session.bind_recovery_auth() is dev_binding
        dev_context = recovery_auth.current_recovery_auth_context()
        assert dev_context.mode == recovery_auth.MODE_GENERATION
        assert dev_context.snapshot == dev_snapshot
        assert dev_context.pid == os.getpid()
        payload = {"sub": "7", "username": "admin", "ver": 3}
        attached = recovery_auth.attach_recovery_generation_claim(payload)
        assert attached[recovery_auth.RECOVERY_GENERATION_CLAIM] == dev_snapshot.generation
        assert recovery_auth.RECOVERY_GENERATION_CLAIM not in payload
        assert recovery_auth.verify_recovery_generation_claim(attached) == dev_context
        with pytest.raises(recovery_auth.RecoveryAuthError) as missing:
            recovery_auth.verify_recovery_generation_claim(payload)
        assert missing.value.code == recovery_auth.RECOVERY_AUTH_TOKEN_CLAIM_MISSING
    finally:
        close_session(dev_session)
    assert dev_binding.closed is True
    _assert_unbound()

    _prod_config, prod_session, prod_snapshot = make_real_session(tmp_path, monkeypatch, name="prod_bridge")
    assert prod_session.capability.available is True
    try:
        prod_binding = prod_session.bind_recovery_auth()
        prod_context = recovery_auth.current_recovery_auth_context()
        assert prod_context.mode == recovery_auth.MODE_GENERATION
        assert prod_context.snapshot == prod_snapshot
        attached = recovery_auth.attach_recovery_generation_claim(payload)
        assert attached[recovery_auth.RECOVERY_GENERATION_CLAIM] == prod_snapshot.generation
        assert recovery_auth.verify_recovery_generation_claim(attached) == prod_context
    finally:
        close_session(prod_session)
    assert prod_binding.closed is True
    _assert_unbound()


@pytest.mark.integration
def test_fresh_unsupported_legacy_lifespan_should_bind_legacy_and_keep_ordinary_startup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import main

    monkeypatch.setattr(bootstrap.sys, "platform", "win32")
    config = make_lifecycle_config(tmp_path / "legacy_bridge")
    events: list[str] = []
    contexts: list[Any] = []
    _install_main_stubs(
        monkeypatch,
        config,
        events,
        hooks={"init_db": lambda: contexts.append(recovery_auth.current_recovery_auth_context())},
    )
    _spy_auth_registration(monkeypatch, events)

    with TestClient(main.app, raise_server_exceptions=False):
        session = main.app.state.recovery_session
        assert session.mode == "normal_unavailable"
        assert session.starts_business is True
        assert session.capability.available is False
        assert session.provider is None
        assert session.lock is None
        assert session.controller is None
        assert contexts
        context = recovery_auth.current_recovery_auth_context()
        assert context.mode == recovery_auth.MODE_LEGACY_UNAVAILABLE
        assert context.snapshot is None
        assert contexts[0] == context
        attached = recovery_auth.attach_recovery_generation_claim({"sub": "7", "username": "admin", "ver": 3})
        assert recovery_auth.RECOVERY_GENERATION_CLAIM not in attached
        assert recovery_auth.verify_recovery_generation_claim(attached) == context
        assert events.index("bind") < events.index("init_db")
        assert "status" in events
        assert "start_jobs" in events

    assert events.count("init_db") == 1
    assert events.count("status") == 1
    assert events.count("start_jobs") == 1
    assert events.count("stop_jobs") == 1
    assert events.count("cleanup") == 1
    assert session.recovery_auth_binding is None
    _assert_unbound()
    assert maintenance.active_controller() is None


@pytest.mark.integration
@pytest.mark.parametrize("scenario", ["lost_db", "anchored_unsupported"])
def test_blocked_session_lifespan_should_not_register_auth_binding(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, scenario: str
) -> None:
    import main

    config = make_lifecycle_config(tmp_path / scenario)
    _initialize(config)
    if scenario == "lost_db":
        Path(config.db_path).unlink()
    else:
        monkeypatch.setattr(bootstrap.sys, "platform", "win32")
    events: list[str] = []
    _install_main_stubs(monkeypatch, config, events)
    calls, bindings = _spy_auth_registration(monkeypatch, events)

    with TestClient(main.app, raise_server_exceptions=False) as client:
        session = main.app.state.recovery_session
        assert session.mode == "blocked"
        assert session.starts_business is False
        assert calls == []
        assert bindings == []
        _assert_unbound()
        response = client.get("/api/projects")
        assert response.status_code == 503
        payload = response.json()
        assert set(payload) == {"detail", "code"}
        assert payload["code"] == "recovery_blocked"
        assert events == []

    assert session.recovery_auth_binding is None
    _assert_unbound()
    assert maintenance.active_controller() is None
    _assert_lock_available(config)


@pytest.mark.integration
def test_audited_recovery_lifespan_should_bind_generation_after_verified_callbacks_without_ordinary_init(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import main
    from src.services.system_recovery_control import SystemRecoveryControl

    config = make_lifecycle_config(tmp_path / "audit_bridge")
    _initialize(config)
    request_id = create_accepted_request(config)
    enable_synthetic_production(monkeypatch)
    events: list[str] = []
    contexts: list[Any] = []
    outcome = bootstrap.RecoveryResumeOutcome(completed=True, quiescent=True, direction="pre_fence_abort")

    def clear_request(_context: Any) -> Any:
        events.append("storage_resume")
        control = SystemRecoveryControl(config)
        try:
            control.transition_request(request_id, to_phase="aborted_before_switch")
        finally:
            control.close()
        return outcome

    def verify_readiness(_context: Any) -> Any:
        events.append("auth_readiness")
        return outcome

    callbacks = bootstrap.RecoveryStartupCallbacks(
        storage=StagedCallbacks(storage=clear_request),
        auth=StagedCallbacks(auth=verify_readiness),
    )
    original_start = bootstrap.start_application

    async def start_with_callbacks(config_arg: Any) -> Any:
        result = await original_start(config_arg, callbacks=callbacks)
        return result

    monkeypatch.setattr(bootstrap, "start_application", start_with_callbacks)
    _install_main_stubs(monkeypatch, config, events)
    _spy_auth_registration(monkeypatch, events)

    with TestClient(main.app, raise_server_exceptions=False):
        session = main.app.state.recovery_session
        assert session.mode == "recovery_audit"
        assert session.audit_only is True
        assert session.starts_business is True
        context = recovery_auth.current_recovery_auth_context()
        contexts.append(context)
        assert context.mode == recovery_auth.MODE_GENERATION
        assert context.snapshot == session.snapshot
        attached = recovery_auth.attach_recovery_generation_claim({"sub": "7", "username": "admin", "ver": 3})
        assert attached[recovery_auth.RECOVERY_GENERATION_CLAIM] == session.snapshot.generation
        assert recovery_auth.verify_recovery_generation_claim(attached) == context
        assert events.index("storage_resume") < events.index("auth_readiness")
        assert events.index("auth_readiness") < events.index("bind")
        assert "init_db" not in events
        assert "status" not in events
        assert "start_jobs" not in events
        assert not Path(config.upload_path).exists()

    assert "cleanup" not in events
    assert session.recovery_auth_binding is None
    _assert_unbound()
    assert maintenance.active_controller() is None
    _assert_lock_available(config)


@pytest.mark.integration
@pytest.mark.parametrize("kind", ["normal", "legacy"])
def test_auth_binding_registration_failure_should_block_generic_503_without_ordinary_startup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture, kind: str
) -> None:
    import main

    config = make_lifecycle_config(tmp_path / f"bind_fail_{kind}")
    if kind == "normal":
        _initialize(config)
    else:
        monkeypatch.setattr(bootstrap.sys, "platform", "win32")
    events: list[str] = []
    _install_main_stubs(monkeypatch, config, events)
    calls, bindings = _spy_auth_registration(
        monkeypatch,
        failure=RuntimeError("synthetic-secret-path /tmp/synthetic-secret"),
    )

    with TestClient(main.app, raise_server_exceptions=False) as client:
        session = main.app.state.recovery_session
        assert session.mode == "blocked"
        assert session.starts_business is False
        assert session.reason_code == "auth_binding_failed"
        assert session.public_code == "recovery_blocked"
        assert session.controller is not None
        assert session.controller.snapshot().public_code == "recovery_blocked"
        assert len(calls) == 1
        assert bindings == []
        assert session.recovery_auth_binding is None
        _assert_unbound()
        assert "init_db" not in events
        assert "start_jobs" not in events
        assert not Path(config.upload_path).exists()
        if kind == "normal":
            with pytest.raises(bootstrap.ProcessLockBusy):
                bootstrap.acquire_process_lock(config.db_path)
        login = client.post("/api/auth/login", json={"username": "synthetic", "password": "synthetic"})
        assert login.status_code == 503
        payload = login.json()
        assert set(payload) == {"detail", "code"}
        assert payload["code"] == "recovery_blocked"
        assert "set-cookie" not in {key.lower() for key in login.headers}
        assert login.headers.get("cache-control") == "no-store"
        assert login.headers.get("x-content-type-options") == "nosniff"
        rendered = json.dumps(payload)
        for forbidden in ("/api/auth/login", "synthetic", "RECOVERY_AUTH", "auth_binding_failed", "RuntimeError"):
            assert forbidden not in rendered

    assert "synthetic-secret-path" not in caplog.text
    assert "/tmp/synthetic-secret" not in caplog.text
    assert "RuntimeError" in caplog.text
    assert events == []
    assert session.recovery_auth_binding is None
    _assert_unbound()
    assert maintenance.active_controller() is None
    if kind == "normal":
        _assert_lock_available(config)


@pytest.mark.integration
def test_start_application_exception_should_use_blocked_shell_without_auth_binding(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    import main

    config = make_lifecycle_config(tmp_path / "start_exception")
    events: list[str] = []
    _install_main_stubs(monkeypatch, config, events)
    calls, bindings = _spy_auth_registration(monkeypatch, events)

    async def failing_start(_config: Any) -> Any:
        raise RuntimeError("synthetic-secret-path /tmp/synthetic-secret")

    monkeypatch.setattr(bootstrap, "start_application", failing_start)
    with TestClient(main.app, raise_server_exceptions=False) as client:
        session = main.app.state.recovery_session
        assert session.mode == "blocked"
        assert session.reason_code == "startup_failure"
        assert session.starts_business is False
        assert calls == []
        assert bindings == []
        assert session.recovery_auth_binding is None
        _assert_unbound()
        assert events == []
        assert not Path(config.upload_path).exists()
        response = client.get("/api/projects")
        assert response.status_code == 503
        assert response.json()["code"] == "recovery_blocked"

    assert "synthetic-secret-path" not in caplog.text
    assert "/tmp/synthetic-secret" not in caplog.text
    assert "RuntimeError" in caplog.text
    _assert_unbound()
    assert maintenance.active_controller() is None


@pytest.mark.integration
def test_shutdown_should_close_auth_binding_before_provider_and_lock_and_be_idempotent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config, session, _snapshot = make_real_session(tmp_path, monkeypatch, name="shutdown_order")
    binding = session.bind_recovery_auth()
    events: list[str] = []
    original_binding_close = binding.close

    def close_binding() -> None:
        events.append("binding_close")
        original_binding_close()

    binding.close = close_binding
    provider = session.provider
    original_provider_close = provider.close

    def close_provider() -> None:
        events.append("provider_close")
        original_provider_close()

    monkeypatch.setattr(provider, "close", close_provider)
    lock = session.lock
    original_lock_release = lock.release

    def release_lock() -> None:
        events.append("lock_release")
        original_lock_release()

    monkeypatch.setattr(lock, "release", release_lock)

    outcome = session.shutdown()
    assert outcome.closed is True
    assert events.count("binding_close") == 1
    assert events.index("binding_close") < events.index("provider_close")
    assert events.index("provider_close") < events.index("lock_release")
    assert binding.closed is True
    assert session.recovery_auth_binding is None
    _assert_unbound()

    assert session.shutdown().closed is True
    assert events.count("binding_close") == 1
    _assert_lock_available(config)
    assert maintenance.active_controller() is None


@pytest.mark.integration
def test_auth_binding_close_failure_should_retain_blocked_ownership_and_allow_retry(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config, session, snapshot = make_development_session(tmp_path, monkeypatch, name="close_failure")
    binding = session.bind_recovery_auth()
    state = {"fail": True, "calls": 0}
    original_close = binding.close

    def flaky_close() -> None:
        state["calls"] += 1
        if state["fail"]:
            raise RuntimeError("synthetic binding close failure")
        original_close()

    binding.close = flaky_close
    first = session.shutdown()
    assert first.closed is False
    assert first.retained_reason == "auth_binding_close_failed"
    assert session.controller is not None
    assert session.controller.snapshot().public_code == "recovery_blocked"
    assert session.provider is not None
    assert session.lock is not None
    with pytest.raises(bootstrap.ProcessLockBusy):
        bootstrap.acquire_process_lock(config.db_path)
    assert binding.closed is False
    assert session.recovery_auth_binding is binding
    context = recovery_auth.current_recovery_auth_context()
    assert context.mode == recovery_auth.MODE_GENERATION
    assert context.snapshot == snapshot

    state["fail"] = False
    second = session.shutdown()
    assert second.closed is True
    assert state["calls"] == 2
    assert binding.closed is True
    assert session.recovery_auth_binding is None
    assert session.provider is None
    assert session.lock is None
    _assert_unbound()
    _assert_lock_available(config)
    assert maintenance.active_controller() is None


@pytest.mark.integration
def test_legacy_auth_binding_close_failure_should_be_bounded_and_retryable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _config, session = make_legacy_unavailable_session(tmp_path, monkeypatch, name="legacy_close_fail")
    binding = session.bind_recovery_auth()
    state = {"fail": True, "calls": 0}
    original_close = binding.close

    def flaky_close() -> None:
        state["calls"] += 1
        if state["fail"]:
            raise RuntimeError("synthetic legacy binding close failure")
        original_close()

    binding.close = flaky_close
    first = session.shutdown()
    assert first.closed is False
    assert first.retained_reason == "auth_binding_close_failed"
    assert binding.closed is False
    assert session.recovery_auth_binding is binding
    assert recovery_auth.current_recovery_auth_context().mode == recovery_auth.MODE_LEGACY_UNAVAILABLE

    state["fail"] = False
    second = session.shutdown()
    assert second.closed is True
    assert state["calls"] == 2
    assert binding.closed is True
    assert session.recovery_auth_binding is None
    _assert_unbound()


@pytest.mark.integration
def test_cancelled_app_lifespan_should_close_binding_and_release_lock(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import main

    monkeypatch.delenv("CRF_ENV", raising=False)
    monkeypatch.setattr(sys, "argv", ["main.py"])
    config = make_lifecycle_config(tmp_path / "cancel_bridge")
    _initialize(config)
    events: list[str] = []
    _install_main_stubs(monkeypatch, config, events)
    _spy_auth_registration(monkeypatch, events)
    ready = asyncio.Event()

    async def run_lifespan() -> None:
        async with main.lifespan(main.app):
            session = main.app.state.recovery_session
            assert session.mode == "normal"
            assert session.recovery_auth_binding is not None
            assert recovery_auth.current_recovery_auth_context().mode == recovery_auth.MODE_GENERATION
            ready.set()
            await asyncio.Event().wait()

    async def scenario() -> None:
        task = asyncio.create_task(run_lifespan())
        ready_wait = asyncio.create_task(ready.wait())
        done, pending = await asyncio.wait({task, ready_wait}, return_when=asyncio.FIRST_COMPLETED)
        for item in pending:
            item.cancel()
        if task in done:
            await task
        assert ready.is_set()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    _assert_unbound()
    assert maintenance.active_controller() is None
    _assert_lock_available(config)


@pytest.mark.integration
def test_failed_ordinary_startup_after_binding_should_close_binding_and_release_lock(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import main

    monkeypatch.delenv("CRF_ENV", raising=False)
    monkeypatch.setattr(sys, "argv", ["main.py"])
    config = make_lifecycle_config(tmp_path / "startup_failure_bridge")
    _initialize(config)
    events: list[str] = []
    _install_main_stubs(monkeypatch, config, events)
    _spy_auth_registration(monkeypatch, events)

    def failing_init() -> None:
        events.append("init_db")
        raise RuntimeError("synthetic ordinary startup failure")

    monkeypatch.setattr(main, "init_db", failing_init)

    async def scenario() -> None:
        async with main.lifespan(main.app):
            pass

    with pytest.raises(RuntimeError):
        asyncio.run(scenario())
    assert "status" not in events
    assert "start_jobs" not in events
    _assert_unbound()
    assert maintenance.active_controller() is None
    _assert_lock_available(config)


@pytest.mark.integration
def test_repeated_testclient_lifespans_should_not_leak_auth_bindings_or_lock(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import main

    monkeypatch.delenv("CRF_ENV", raising=False)
    monkeypatch.setattr(sys, "argv", ["main.py"])
    config = make_lifecycle_config(tmp_path / "repeat_client")
    _initialize(config)
    events: list[str] = []
    _install_main_stubs(monkeypatch, config, events)
    calls, bindings = _spy_auth_registration(monkeypatch, events)

    with TestClient(main.app, raise_server_exceptions=False):
        first_session = main.app.state.recovery_session
        first_context = recovery_auth.current_recovery_auth_context()
        assert first_session.mode == "normal"
        assert first_context.mode == recovery_auth.MODE_GENERATION
    assert len(calls) == 1
    assert len(bindings) == 1
    assert bindings[0].closed is True
    _assert_unbound()
    _assert_lock_available(config)

    with TestClient(main.app, raise_server_exceptions=False):
        second_session = main.app.state.recovery_session
        assert second_session.mode == "normal"
        second_context = recovery_auth.current_recovery_auth_context()
        assert second_session.snapshot == first_session.snapshot
        assert second_context.mode == recovery_auth.MODE_GENERATION
        assert second_context.binding_id != first_context.binding_id
    assert len(calls) == 2
    assert len(bindings) == 2
    assert bindings[0] is not bindings[1]
    assert all(binding.closed is True for binding in bindings)
    _assert_unbound()
    assert maintenance.active_controller() is None
    _assert_lock_available(config)


@pytest.mark.integration
def test_manual_d1_binding_should_survive_application_bridge_close(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import main

    _manual_config, manual_session, manual_snapshot = make_development_session(
        tmp_path, monkeypatch, name="manual_binding"
    )
    manual_binding = None
    try:
        manual_binding = recovery_auth.register_recovery_auth_binding(
            manual_session,
            validate_lifecycle=manual_session.lock.verify,
            close_admission=manual_session.controller.mark_blocked,
        )
        manual_context = recovery_auth.current_recovery_auth_context()
        assert manual_context.snapshot == manual_snapshot

        config = make_lifecycle_config(tmp_path / "app_with_manual")
        _initialize(config)
        events: list[str] = []
        _install_main_stubs(monkeypatch, config, events)
        _spy_auth_registration(monkeypatch, events)

        with TestClient(main.app, raise_server_exceptions=False):
            app_session = main.app.state.recovery_session
            app_context = recovery_auth.current_recovery_auth_context()
            assert app_context.binding_id != manual_context.binding_id
            assert app_context.snapshot == app_session.snapshot

        assert manual_binding.closed is False
        resumed = recovery_auth.current_recovery_auth_context()
        assert resumed.binding_id == manual_context.binding_id
        assert resumed.snapshot == manual_snapshot
    finally:
        if manual_binding is not None:
            manual_binding.close()
        close_session(manual_session)
    _assert_unbound()
    assert maintenance.active_controller() is None


@pytest.mark.integration
def test_forked_child_should_reject_inherited_bridged_context(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    config, session, snapshot = make_development_session(tmp_path, monkeypatch, name="fork_bridge")
    try:
        session.bind_recovery_auth()
        context = recovery_auth.current_recovery_auth_context()
        assert context.snapshot == snapshot
        read_fd, write_fd = os.pipe()
        pid = os.fork()
        if pid == 0:
            os.close(read_fd)
            try:
                try:
                    recovery_auth.current_recovery_auth_context()
                except recovery_auth.RecoveryAuthError as exc:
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
        assert data == recovery_auth.RECOVERY_AUTH_PROCESS_CHANGED.encode("ascii")
        assert recovery_auth.current_recovery_auth_context() == context
    finally:
        outcome = session.shutdown()
        assert outcome.closed is True
    _assert_unbound()
    _assert_lock_available(config)
    assert maintenance.active_controller() is None


@pytest.mark.integration
def test_legacy_bridge_validator_should_fail_closed_when_legacy_session_lifetime_ends(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _config, session = make_legacy_unavailable_session(tmp_path, monkeypatch, name="legacy_lifetime")
    try:
        binding = session.bind_recovery_auth()
        assert session.recovery_auth_binding is binding
        assert recovery_auth.current_recovery_auth_context().mode == recovery_auth.MODE_LEGACY_UNAVAILABLE
        session.validate_recovery_auth_lifecycle()
        session.note_shutdown_failure()
        with pytest.raises(recovery_auth.RecoveryAuthError) as exc_info:
            recovery_auth.current_recovery_auth_context()
        assert exc_info.value.code == recovery_auth.RECOVERY_AUTH_LIFECYCLE_LOST
        assert session.recovery_auth_blocked is True
        with pytest.raises(RuntimeError):
            session.validate_recovery_auth_lifecycle()
        with pytest.raises(recovery_auth.RecoveryAuthError) as again:
            recovery_auth.current_recovery_auth_context()
        assert again.value.code == recovery_auth.RECOVERY_AUTH_LIFECYCLE_LOST
    finally:
        session.close_recovery_auth_binding()
    assert binding.closed is True
    assert session.recovery_auth_binding is None
    _assert_unbound()


@pytest.mark.integration
def test_generation_bridge_validator_should_fail_closed_on_lock_identity_loss(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config, session, _snapshot = make_development_session(tmp_path, monkeypatch, name="lock_identity_lost")
    try:
        binding = session.bind_recovery_auth()
        assert recovery_auth.current_recovery_auth_context().mode == recovery_auth.MODE_GENERATION
        replace_lifecycle_lock(config.db_path)
        with pytest.raises(recovery_auth.RecoveryAuthError) as exc_info:
            recovery_auth.current_recovery_auth_context()
        assert exc_info.value.code == recovery_auth.RECOVERY_AUTH_LIFECYCLE_LOST
        assert session.recovery_auth_blocked is True
        assert session.controller is not None
        assert session.controller.snapshot().public_code == "recovery_blocked"
        with pytest.raises(recovery_auth.RecoveryAuthError) as again:
            recovery_auth.current_recovery_auth_context()
        assert again.value.code == recovery_auth.RECOVERY_AUTH_LIFECYCLE_LOST
    finally:
        outcome = session.shutdown()
        assert outcome.closed is True
    assert binding.closed is True
    _assert_unbound()
    assert maintenance.active_controller() is None
    _assert_lock_available(config)


@pytest.mark.integration
def test_public_bridge_helper_should_refuse_blocked_session_without_registration(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _config, blocked = make_blocked_unsupported_session(tmp_path, monkeypatch, name="blocked_bridge")
    try:
        with pytest.raises(recovery_auth.RecoveryAuthError) as exc_info:
            blocked.bind_recovery_auth()
        assert exc_info.value.code == recovery_auth.RECOVERY_AUTH_BLOCKED
        assert blocked.recovery_auth_binding is None
        _assert_unbound()
    finally:
        close_session(blocked)
    _assert_unbound()
    assert maintenance.active_controller() is None


@pytest.mark.integration
def test_repeated_bind_and_close_should_not_leak_or_return_dead_binding(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config, session, snapshot = make_development_session(tmp_path, monkeypatch, name="repeat_bind")
    try:
        binding = session.bind_recovery_auth()
        assert session.bind_recovery_auth() is binding
        assert recovery_auth.current_recovery_auth_context().snapshot == snapshot
        binding.close()
        _assert_unbound()
        with pytest.raises(recovery_auth.RecoveryAuthError) as dead:
            session.bind_recovery_auth()
        assert dead.value.code == recovery_auth.RECOVERY_AUTH_LIFECYCLE_LOST
        assert session.recovery_auth_binding is None
        session.close_recovery_auth_binding()
        session.close_recovery_auth_binding()
        _assert_unbound()
    finally:
        outcome = session.shutdown()
        assert outcome.closed is True
    assert binding.closed is True
    with pytest.raises(recovery_auth.RecoveryAuthError) as after_shutdown:
        session.bind_recovery_auth()
    assert after_shutdown.value.code == recovery_auth.RECOVERY_AUTH_LIFECYCLE_LOST
    _assert_unbound()
    _assert_lock_available(config)
    assert maintenance.active_controller() is None


@pytest.mark.integration
def test_fenced_session_should_invalidate_bridged_context_without_auto_refresh(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config, session, snapshot = make_development_session(tmp_path, monkeypatch, name="fence_bridge")
    try:
        binding = session.bind_recovery_auth()
        assert recovery_auth.current_recovery_auth_context().snapshot == snapshot
        old_payload = recovery_auth.attach_recovery_generation_claim({"sub": "7", "username": "admin", "ver": 3})
        new_snapshot = session.provider.fence()
        assert new_snapshot.generation != snapshot.generation
        assert session.snapshot == snapshot
        with pytest.raises(recovery_auth.RecoveryAuthError) as exc_info:
            recovery_auth.current_recovery_auth_context()
        assert exc_info.value.code == recovery_auth.RECOVERY_AUTH_GENERATION_CHANGED
        assert session.snapshot == snapshot
        assert session.recovery_auth_blocked is True
        assert session.controller is not None
        assert session.controller.snapshot().public_code == "recovery_blocked"
        with pytest.raises(recovery_auth.RecoveryAuthError) as rebind:
            session.bind_recovery_auth()
        assert rebind.value.code == recovery_auth.RECOVERY_AUTH_GENERATION_CHANGED
        assert session.snapshot == snapshot
        with pytest.raises(recovery_auth.RecoveryAuthError) as verify_exc:
            recovery_auth.verify_recovery_generation_claim(old_payload)
        assert verify_exc.value.code == recovery_auth.RECOVERY_AUTH_GENERATION_CHANGED
    finally:
        outcome = session.shutdown()
        assert outcome.closed is True
    assert binding.closed is True
    _assert_unbound()
    _assert_lock_available(config)
    assert maintenance.active_controller() is None


@pytest.mark.integration
def test_held_worker_should_retain_lock_and_auth_binding_until_finished(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import threading

    config, session, snapshot = make_development_session(tmp_path, monkeypatch, name="held_worker")
    binding = session.bind_recovery_auth()
    controller = session.controller
    assert controller is not None
    ticket = controller.acquire_root("synthetic_bridge_worker")
    started = threading.Event()
    release = threading.Event()
    thread = None
    try:

        def worker() -> None:
            started.set()
            try:
                release.wait(timeout=5.0)
            finally:
                ticket.close()

        thread = threading.Thread(target=worker)
        controller.attach_worker(ticket, thread)
        thread.start()
        assert started.wait(timeout=2.0)

        first = session.shutdown()
        assert first.closed is False
        assert first.retained_reason == "owned_work_active"
        assert controller.snapshot().public_code == "recovery_blocked"
        with pytest.raises(bootstrap.ProcessLockBusy):
            bootstrap.acquire_process_lock(config.db_path)
        assert binding.closed is False
        assert session.recovery_auth_binding is binding
        context = recovery_auth.current_recovery_auth_context()
        assert context.mode == recovery_auth.MODE_GENERATION
        assert context.snapshot == snapshot
    finally:
        release.set()
        if thread is not None:
            thread.join(timeout=2.0)
            assert not thread.is_alive()
    final = session.shutdown()
    assert final.closed is True
    assert binding.closed is True
    assert session.recovery_auth_binding is None
    _assert_unbound()
    _assert_lock_available(config)
    assert maintenance.active_controller() is None
