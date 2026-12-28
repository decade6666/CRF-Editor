"""C8: what an administrator can actually read after a restore process dies."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

import src.routers.system_recovery as routes
from src.rate_limit import limiter
from src.services import auth_service, system_recovery_control, system_recovery_service
from tests import test_system_recovery_startup as startup
from tests.recovery_lifecycle_helpers import isolated_engine
from tests.test_system_recovery_api import BASE, _login
from tests.test_system_recovery_lifecycle_auth_bridge import _install_main_stubs
from tests.test_system_recovery_retention import _child

pytestmark = pytest.mark.integration

# The synthetic account seeded by startup._seed_real_admin_hash.
PASSWORD = "-".join(("synthetic", "pass", "1"))


def _interrupt(case: SimpleNamespace, point: str) -> None:
    if point == "after_fence":
        startup._kill_after_fence(case)
        return

    def die() -> None:
        if point == "before_fence":
            case.session.provider.fence = lambda **kwargs: os._exit(9)
        else:
            switch = case.service._switch_resources

            def switch_then_die(*args: Any, **kwargs: Any) -> None:
                switch(*args, **kwargs)
                os._exit(9)

            case.service._switch_resources = switch_then_die
        case.service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof)

    try:
        assert _child(die) == 9
        if point == "after_switch":
            assert startup._project_state(case.config)[0] == [1, 2]
    finally:
        startup._close_parent(case)


@pytest.fixture
def interrupted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> Iterator[SimpleNamespace]:
    import main

    case = startup._ready_case(tmp_path, monkeypatch, wal=True)
    # Issue through the real old binding without opening another DB connection during the switch.
    case.session.bind_recovery_auth()
    actor = case.actor
    token = auth_service.create_access_token(actor.user_id, actor.username, actor.auth_version)
    assert auth_service.decode_token(token).recovery_context.snapshot == case.snapshot
    case.old = {"Authorization": "Bearer " + token}
    _interrupt(case, request.param)
    case.events = []
    _install_main_stubs(monkeypatch, case.config, case.events)
    monkeypatch.setattr(routes, "get_config", lambda: case.config)
    for name in ("recovery_session", "recovery_loop", "recovery_coordinator"):
        monkeypatch.setattr(main.app.state, name, None, raising=False)
    limiter.reset()
    try:
        yield case
    finally:
        limiter.reset()


@contextmanager
def _restart(case: SimpleNamespace, identity: str, mode: str) -> Iterator[TestClient]:
    import main

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(system_recovery_control, "current_process_instance_id", lambda: identity * 32)
        with isolated_engine(patch, case.config), TestClient(main.app, raise_server_exceptions=False) as client:
            session = main.app.state.recovery_session
            assert session.mode == mode, session.reason_code
            yield client
    if mode != "normal":
        assert case.events == []


def _assert_records(client: TestClient, case: SimpleNamespace, phase: str, *, audit: bool = True) -> None:
    fresh = _login(SimpleNamespace(client=client), case.actor.username, PASSWORD)
    capability = client.get(BASE + "/capability", headers=fresh)
    assert capability.status_code == 200
    assert capability.json()["available"] is (not audit)
    assert capability.json()["reason"] == ("restart_required" if audit else None)
    records = client.get(BASE + "/requests", headers=fresh)
    assert records.status_code == 200
    assert records.json()["total"] == 1
    (row,) = records.json()["items"]
    assert (row["request_id"], row["phase"], row["outcome"]) == (case.request_id, phase, phase)
    detail = client.get(BASE + "/requests/" + case.request_id, headers=fresh)
    assert detail.status_code == 200
    assert detail.json() == row
    assert client.get(BASE + "/protections", headers=fresh).status_code == (409 if audit else 200)
    old_status = 200 if phase == "aborted_before_switch" else 401
    for path in ("/capability", "/requests"):
        assert client.get(BASE + path, headers=case.old).status_code == old_status


@pytest.mark.parametrize(
    ("interrupted", "phase"),
    [("before_fence", "aborted_before_switch"), ("after_switch", "rolled_back")],
    indirect=["interrupted"],
)
def test_first_restart_should_show_the_final_phase_before_jobs_resume(interrupted: SimpleNamespace, phase: str) -> None:
    case = interrupted
    with _restart(case, "b", "recovery_audit") as client:
        _assert_records(client, case, phase)
        expected = case.before if phase == "aborted_before_switch" else case.rolled_back
        assert startup._project_state(case.config) == expected


def _assert_blocked(case: SimpleNamespace, identity: str, failures: int) -> None:
    with _restart(case, identity, "blocked") as client:
        login = client.post("/api/auth/login", json={"username": case.actor.username, "password": PASSWORD})
        capability = client.get(BASE + "/capability", headers=case.old)
        records = client.get(BASE + "/requests", headers=case.old)
        for response in (login, capability, records):
            assert response.status_code == 503
            assert response.json()["code"] == "recovery_blocked"
            assert set(response.json()) == {"code", "detail"}
            assert case.request_id not in response.text
    # Only the external journal, not the HTTP client, distinguishes these two states.
    view, _, attempts, _ = startup._request_state(case)
    expected = ("rolling_back", "rollback_pending_restart") if failures == 1 else ("blocked", "blocked")
    assert (view.phase, view.outcome) == expected
    assert [attempt.status for attempt in attempts] == ["failed"] * failures


def _fail_transform(*args: Any, **kwargs: Any) -> None:
    raise RuntimeError("injected rollback transform failure")


@pytest.mark.parametrize("interrupted", ["after_fence"], indirect=True)
def test_second_attempt_should_reopen_records_in_audit_then_normal_mode(interrupted: SimpleNamespace) -> None:
    case = interrupted
    with pytest.MonkeyPatch.context() as fault:
        fault.setattr(system_recovery_service, "apply_fixed_activation_plan", _fail_transform)
        _assert_blocked(case, "b", 1)
    with _restart(case, "c", "recovery_audit") as client:
        _assert_records(client, case, "rolled_back")
        assert startup._project_state(case.config) == case.rolled_back
    with _restart(case, "d", "normal") as client:
        _assert_records(client, case, "rolled_back", audit=False)
        assert case.events[:3] == ["init_db", "status", "start_jobs"]


@pytest.mark.parametrize("interrupted", ["after_fence"], indirect=True)
def test_exhausted_rollback_should_keep_login_and_records_blocked_even_after_restart(
    interrupted: SimpleNamespace,
) -> None:
    with pytest.MonkeyPatch.context() as fault:
        fault.setattr(system_recovery_service, "apply_fixed_activation_plan", _fail_transform)
        _assert_blocked(interrupted, "b", 1)
        _assert_blocked(interrupted, "c", 2)
    _assert_blocked(interrupted, "d", 2)
