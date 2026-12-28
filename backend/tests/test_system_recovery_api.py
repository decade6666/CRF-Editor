"""C8-E: the administrator recovery API over the real application lifespan."""

from __future__ import annotations

import dataclasses
import json
import logging
import shutil
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

import src.routers.system_recovery as routes
from src.rate_limit import limiter
from src.services import system_backup_guard as backup_guard
from src.services.auth_service import hash_password
from src.services.system_recovery_coordinator import RecoveryCoordinator
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_errors import SYSTEM_RECOVERY_BUSY, SystemRecoveryError, outcome_unknown
from src.services.system_recovery_service import SystemRecoveryService
from src.services.system_recovery_storage import SCRATCH_MARGIN_BYTES, H2BudgetState
from tests import agent_access_helpers as agents
from tests import test_system_recovery_review_creation as reviews
from tests.recovery_lifecycle_helpers import isolated_engine, run_application
from tests.test_system_recovery_lifecycle_auth_bridge import _install_main_stubs

pytestmark = pytest.mark.integration

BASE = "/api/admin/system-recovery"
REQUEST = "7" * 32
SECOND_REQUEST = "8" * 32
LIVE_PASSWORD = "-".join(("synthetic", "live", "pass"))
ROUTES = [
    ("GET", "/capability"),
    ("GET", "/protections"),
    ("POST", "/preview"),
    ("DELETE", f"/reviews/{'1' * 32}"),
    ("POST", "/confirm"),
    ("GET", "/requests"),
    ("GET", f"/requests/{REQUEST}"),
]


@pytest.fixture
def api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    with _application(tmp_path, monkeypatch) as built:
        yield built
        coordinator = getattr(built.app.state, "recovery_coordinator", None)
        if coordinator is not None:
            assert coordinator.join(90)


@contextmanager
def _application(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    import main

    with reviews._full_set_case(tmp_path, monkeypatch) as case:
        pass
    connection = sqlite3.connect(case.config.db_path, isolation_level=None)
    hashed = hash_password(LIVE_PASSWORD)
    connection.execute("UPDATE user SET hashed_password=? WHERE id=1", (hashed,))
    connection.execute(
        "INSERT INTO user(id,username,hashed_password,is_admin,auth_version) VALUES(9,'ordinary',?,0,1)", (hashed,)
    )
    connection.close()
    _install_main_stubs(monkeypatch, case.config, [])
    monkeypatch.setattr(routes, "get_config", lambda: case.config)
    limiter.reset()
    with isolated_engine(monkeypatch, case.config):
        with TestClient(main.app, raise_server_exceptions=False) as client:
            assert main.app.state.recovery_session.mode == "normal"
            built = SimpleNamespace(client=client, app=main.app, case=case)
            built.admin = _login(built, "admin", LIVE_PASSWORD)
            yield built
    main.app.state.recovery_coordinator = None
    main.app.state.recovery_loop = None
    limiter.reset()


def _login(api: SimpleNamespace, username: str, password: str) -> dict[str, str]:
    response = api.client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def _call(api: SimpleNamespace, method: str, path: str, *, json: Any = None, headers: Any = None) -> Any:
    return api.client.request(method, BASE + path, json=json, headers=api.admin if headers is None else headers)


def _preview_body(api: SimpleNamespace, **changes: Any) -> dict[str, Any]:
    body = {
        "target_kind": "full_set",
        "target_id": api.case.set_id,
        "expected_manifest_sha256": api.case.digest,
        "admin_username": reviews.TARGET_ADMIN_NAME,
        "admin_password": reviews.ADMIN_PASSWORD,
    }
    return {**body, **changes}


def _confirm_body(preview: dict[str, Any], **changes: Any) -> dict[str, Any]:
    names = ("review_id", "token", "target_kind", "target_id", "expected_manifest_sha256")
    names += ("compatibility_digest", "contract_digest")
    return {**{name: preview[name] for name in names}, "request_id": REQUEST, "confirmed": True, **changes}


def _previewed(api: SimpleNamespace) -> dict[str, Any]:
    response = _call(api, "POST", "/preview", json=_preview_body(api))
    assert response.status_code == 200, response.text
    return response.json()


def _count_starts(monkeypatch: pytest.MonkeyPatch, *, run: bool = False) -> list[str]:
    calls: list[str] = []
    real = RecoveryCoordinator.start

    def start(self: Any, request_id: str) -> None:
        calls.append(request_id)
        if run:
            real(self, request_id)

    monkeypatch.setattr(RecoveryCoordinator, "start", start)
    if not run:
        monkeypatch.setattr(RecoveryCoordinator, "runs", lambda _self, request_id: request_id in calls)
    return calls


def _phase(api: SimpleNamespace) -> str:
    control = SystemRecoveryControl(api.case.config)
    try:
        return control.get_request(REQUEST).phase
    finally:
        control.close()


def test_confirmed_restore_should_finish_and_require_a_new_login(api: SimpleNamespace) -> None:
    preview = _previewed(api)
    assert preview["login_username"] == reviews.TARGET_ADMIN_NAME
    assert preview["impact"]["project_count"] == 2
    response = _call(api, "POST", "/confirm", json=_confirm_body(preview))
    assert (response.status_code, response.json()["request_id"]) == (202, REQUEST)
    assert response.json()["outcome"] is None
    assert api.app.state.recovery_coordinator.join(90)
    assert _phase(api) == "completed"

    assert _call(api, "GET", "/requests").status_code == 401
    fresh = _login(api, reviews.TARGET_ADMIN_NAME, reviews.ADMIN_PASSWORD)
    found = _call(api, "GET", f"/requests/{REQUEST}", headers=fresh)
    assert (found.status_code, found.json()["phase"], found.json()["outcome"]) == (200, "completed", "completed")
    protections = _call(api, "GET", "/protections", headers=fresh).json()["items"]
    assert [item["request_id"] for item in protections] == [REQUEST]
    assert _call(api, "GET", "/capability", headers=fresh).json()["retained_pairs"] == 1


def test_protection_should_bring_back_the_state_before_the_first_restore(api: SimpleNamespace) -> None:
    before = _project_rows(api)
    assert _call(api, "POST", "/confirm", json=_confirm_body(_previewed(api))).status_code == 202
    assert api.app.state.recovery_coordinator.join(90)
    assert _project_rows(api) != before
    fresh = _login(api, reviews.TARGET_ADMIN_NAME, reviews.ADMIN_PASSWORD)
    [protection] = _call(api, "GET", "/protections", headers=fresh).json()["items"]

    selected = {"target_kind": "protection", "target_id": protection["id"]}
    selected["expected_manifest_sha256"] = protection["manifest_sha256"]
    # Only an administrator of the protected state may open it, with the password of that time.
    refused = _call(api, "POST", "/preview", json=_preview_body(api, **selected), headers=fresh)
    assert (refused.status_code, refused.json()["code"]) == (422, "SYSTEM_RECOVERY_PROOF_DENIED")
    selected.update(admin_username="admin", admin_password=LIVE_PASSWORD)
    preview = _call(api, "POST", "/preview", json=_preview_body(api, **selected), headers=fresh)
    assert (preview.status_code, preview.json()["target_kind"]) == (200, "protection"), preview.text
    body = _confirm_body(preview.json(), request_id=SECOND_REQUEST)
    assert _call(api, "POST", "/confirm", json=body, headers=fresh).status_code == 202
    assert api.app.state.recovery_coordinator.join(90)

    assert _project_rows(api) == before
    again = _login(api, "admin", LIVE_PASSWORD)
    found = _call(api, "GET", f"/requests/{SECOND_REQUEST}", headers=again).json()
    assert (found["target_kind"], found["outcome"]) == ("protection", "completed")
    assert _call(api, "GET", "/capability", headers=again).json()["retained_pairs"] == 2


def _project_rows(api: SimpleNamespace) -> list[tuple[Any, ...]]:
    connection = sqlite3.connect(api.case.config.db_path)
    try:
        return connection.execute("SELECT id, name, owner_id FROM project ORDER BY id").fetchall()
    finally:
        connection.close()


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_agent_token_should_be_refused_on_every_route(api: SimpleNamespace, method: str, path: str) -> None:
    project_id = _project_rows(api)[0][0]
    connection = sqlite3.connect(api.case.config.db_path, isolation_level=None)
    connection.execute("UPDATE project SET owner_id=1 WHERE id=?", (project_id,))
    connection.close()
    issued = agents.issue_credential(
        api.client, api.admin["Authorization"].partition(" ")[2], project_id, permission="read_write"
    )
    headers = agents.agent_headers(issued["token"])
    assert api.client.get("/api/agent/tools", headers=headers).status_code == 200
    response = _call(api, method, path, json={}, headers=headers)
    assert (response.status_code, response.headers["cache-control"]) == (401, "no-store"), response.text


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_every_route_should_require_a_current_administrator(api: SimpleNamespace, method: str, path: str) -> None:
    ordinary = _login(api, "ordinary", LIVE_PASSWORD)
    for headers, status in (({"Authorization": "Bearer synthetic"}, 401), (ordinary, 403)):
        response = _call(api, method, path, json={}, headers=headers)
        assert response.status_code == status, response.text
        assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    "body",
    [
        b'{"target_kind":"full_set","target_kind":"full_set"}',
        b'{"target_kind":"project","target_id":"x"}',
        b"not json",
    ],
)
def test_malformed_input_should_be_refused_without_an_echo(api: SimpleNamespace, body: bytes) -> None:
    for path in ("/preview", "/confirm"):
        response = api.client.post(BASE + path, content=body, headers=api.admin)
        assert (response.status_code, response.json()["code"]) == (400, "SYSTEM_RECOVERY_INVALID_INPUT")
    assert _call(api, "GET", "/capability?extra=1").status_code == 400


def test_refused_password_should_not_be_echoed_or_logged(
    api: SimpleNamespace, caplog: pytest.LogCaptureFixture
) -> None:
    wrong = _call(api, "POST", "/preview", json=_preview_body(api, admin_password=reviews.WRONG_PASSWORD))
    assert (wrong.status_code, wrong.json()["code"]) == (422, "SYSTEM_RECOVERY_PROOF_DENIED")
    extra = _call(api, "POST", "/preview", json=_preview_body(api, unknown=1))
    assert extra.status_code == 400
    for secret in (reviews.WRONG_PASSWORD, reviews.ADMIN_PASSWORD):
        assert secret not in wrong.text + extra.text + caplog.text
    # The current session stays valid: a refused proof is not a lost login.
    assert _call(api, "GET", "/capability").json()["available"] is True


def test_repeated_password_failures_should_reach_the_limit(api: SimpleNamespace) -> None:
    body = _preview_body(api, admin_password=reviews.WRONG_PASSWORD)
    assert [_call(api, "POST", "/preview", json=body).status_code for _ in range(5)] == [422] * 5
    limited = _call(api, "POST", "/preview", json=_preview_body(api))
    assert limited.json()["code"] == "SYSTEM_RECOVERY_PROOF_LIMIT"


def test_same_confirmation_should_start_one_restore(api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _count_starts(monkeypatch)
    body = _confirm_body(_previewed(api))
    results: list[Any] = []
    threads = [
        threading.Thread(target=lambda: results.append(_call(api, "POST", "/confirm", json=body))) for _ in range(4)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert sorted(item.status_code for item in results) == [200, 200, 200, 202]
    assert calls == [REQUEST]
    changed = _call(api, "POST", "/confirm", json={**body, "token": "synthetic-other"})
    assert (changed.status_code, changed.json()["code"]) == (409, "SYSTEM_RECOVERY_REQUEST_CONFLICT")
    assert _call(api, "GET", "/capability").json()["reason"] == "busy"


def test_confirmation_repeated_by_the_browser_should_run_one_real_restore(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A browser repeats a request on its own when the connection drops before the answer."""
    calls = _count_starts(monkeypatch, run=True)
    body = _confirm_body(_previewed(api))
    codes: list[int] = []
    threads = [
        threading.Thread(target=lambda: codes.append(_call(api, "POST", "/confirm", json=body).status_code))
        for _ in range(7)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(90)
    assert api.app.state.recovery_coordinator.join(90)
    assert (len(codes), codes.count(202), calls) == (7, 1, [REQUEST])
    # A repeat may also meet the maintenance or the ended session, but never a second start.
    assert set(codes) <= {200, 202, 401, 503}
    assert _phase(api) == "completed"
    assert _rows(api, "recovery_request") == _rows(api, "recovery_retained_pair") == 1


def test_restore_that_cannot_start_should_be_ended(api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(_self: Any, _request_id: str) -> None:
        raise RuntimeError("synthetic thread failure")

    monkeypatch.setattr(RecoveryCoordinator, "start", fail)
    response = _call(api, "POST", "/confirm", json=_confirm_body(_previewed(api)))
    assert (response.status_code, response.json()["code"]) == (409, "SYSTEM_RECOVERY_UNAVAILABLE")
    assert _phase(api) == "aborted_before_switch"
    assert _call(api, "GET", "/capability").json()["available"] is True


@pytest.mark.parametrize("committed", [True, False])
def test_uncertain_acceptance_should_still_start_exactly_once(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, committed: bool
) -> None:
    calls = _count_starts(monkeypatch)
    body = _confirm_body(_previewed(api))
    real = SystemRecoveryControl.accept_request
    seen: list[int] = []

    def accept(self: Any, *args: Any, **kwargs: Any) -> Any:
        seen.append(1)
        if len(seen) == 1:
            if committed:
                real(self, *args, **kwargs)
            raise outcome_unknown()
        return real(self, *args, **kwargs)

    monkeypatch.setattr(SystemRecoveryControl, "accept_request", accept)
    assert _call(api, "POST", "/confirm", json=body).status_code == 202
    assert calls == [REQUEST]


def test_changed_contract_or_cancelled_review_should_be_refused(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _count_starts(monkeypatch)
    preview = _previewed(api)
    with monkeypatch.context() as patch:
        patch.setattr(routes, "CONTRACT_VERSION", "synthetic-next")
        changed = _call(api, "POST", "/confirm", json=_confirm_body(preview))
    assert (changed.status_code, changed.json()["code"]) == (409, "SYSTEM_RECOVERY_REVIEW_MISMATCH")
    path = f"/reviews/{preview['review_id']}"
    assert _call(api, "DELETE", path).json() == {"cancelled": True}
    assert _call(api, "DELETE", path).json() == {"cancelled": False}
    refused = _call(api, "POST", "/confirm", json=_confirm_body(preview))
    assert (refused.status_code, refused.json()["code"]) == (409, "SYSTEM_RECOVERY_REVIEW_MISMATCH")
    assert calls == []


def test_confirmation_during_another_preview_should_be_refused(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _count_starts(monkeypatch)
    body = _confirm_body(_previewed(api))
    with backup_guard.recovery_preview_slot():
        refused = _call(api, "POST", "/confirm", json=body)
    assert (refused.status_code, refused.json()["code"]) == (409, "SYSTEM_RECOVERY_BUSY")
    assert (calls, _call(api, "GET", "/requests").json()["total"]) == ([], 0)
    assert _call(api, "POST", "/confirm", json=body).status_code == 202


@pytest.mark.parametrize("failing", ["retry", "read"])
def test_failure_after_a_possible_acceptance_should_be_reported_as_unknown(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    calls = _count_starts(monkeypatch)
    body = _confirm_body(_previewed(api))
    accept, attempts = SystemRecoveryControl.accept_request, []

    def busy(*_args: Any, **_kwargs: Any) -> Any:
        raise SystemRecoveryError(SYSTEM_RECOVERY_BUSY, "synthetic lock wait", 409)

    def uncertain(self: Any, *args: Any, **kwargs: Any) -> Any:
        attempts.append(1)
        if len(attempts) > 1:
            busy()
        accept(self, *args, **kwargs)
        raise outcome_unknown()

    with monkeypatch.context() as patch:
        if failing == "retry":
            patch.setattr(SystemRecoveryControl, "accept_request", uncertain)
        else:
            patch.setattr(SystemRecoveryControl, "get_request", busy)
        answer = _call(api, "POST", "/confirm", json=body)
    assert (answer.status_code, answer.json()["code"]) == (500, "SYSTEM_RECOVERY_OUTCOME_UNKNOWN")
    assert (calls, _phase(api)) == ([], "accepted")
    assert _call(api, "POST", "/confirm", json=body).status_code == 202
    assert calls == [REQUEST]


@pytest.mark.parametrize("rule", [None, "age", "size"])
def test_preview_should_tell_that_the_recycle_bin_is_cleaned_automatically(
    api: SimpleNamespace, rule: str | None
) -> None:
    if rule is not None:
        setattr(getattr(api.case.config.recycle_bin, rule), "enabled", True)
    assert _previewed(api)["impact"]["recycle_cleanup_enabled"] is (rule is not None)


def test_preview_should_need_room_for_its_own_copy(api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    root = Path(api.case.config.system_backup_root)
    scratch = root / "recovery" / "scratch"
    real = shutil.disk_usage

    def usage(path: Any) -> Any:
        return SimpleNamespace(free=1000) if Path(path).is_relative_to(root) else real(path)

    monkeypatch.setattr(shutil, "disk_usage", usage)
    refused = _call(api, "POST", "/preview", json=_preview_body(api))
    assert refused.json()["code"] == "SYSTEM_RECOVERY_STORAGE_INVALID"
    assert (_rows(api, "recovery_review"), scratch.exists()) == (0, False)
    service = routes._service(api.app.state.recovery_session, None)
    assert service.lowest_free_bytes() == 1000


def test_preview_should_need_room_for_the_later_copy_of_the_live_database(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = Path(api.case.config.system_backup_root)
    live = Path(api.case.config.db_path)
    connection = sqlite3.connect(live, isolation_level=None)
    connection.execute("CREATE TABLE synthetic_ballast(value)")
    connection.execute("INSERT INTO synthetic_ballast VALUES(zeroblob(8000000))")
    connection.execute("DROP TABLE synthetic_ballast")
    connection.close()
    source = (api.case.directory / "database" / "main.sqlite3").stat().st_size
    assert live.stat().st_size > source + 4_000_000
    real, room = shutil.disk_usage, source + SCRATCH_MARGIN_BYTES + 1_000_000

    def usage(path: Any) -> Any:
        return SimpleNamespace(free=room) if Path(path).is_relative_to(root) else real(path)

    monkeypatch.setattr(shutil, "disk_usage", usage)
    refused = _call(api, "POST", "/preview", json=_preview_body(api))
    assert refused.json()["code"] == "SYSTEM_RECOVERY_STORAGE_INVALID"
    assert _rows(api, "recovery_review") == 0


def test_preview_should_need_room_for_a_backup_larger_than_the_live_database(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = Path(api.case.config.system_backup_root)
    source = (api.case.directory / "database" / "main.sqlite3").stat().st_size
    real, room = shutil.disk_usage, source + SCRATCH_MARGIN_BYTES - 1

    def usage(path: Any) -> Any:
        return SimpleNamespace(free=room) if Path(path).is_relative_to(root) else real(path)

    # Only the check of the source is left to notice that one byte is missing.
    monkeypatch.setattr(SystemRecoveryService, "_require_scratch_room", lambda _self: None)
    monkeypatch.setattr(shutil, "disk_usage", usage)
    refused = _call(api, "POST", "/preview", json=_preview_body(api))
    assert refused.json()["code"] == "SYSTEM_RECOVERY_STORAGE_INVALID"
    room += 1
    assert _call(api, "POST", "/preview", json=_preview_body(api)).status_code == 200


def test_unreadable_configuration_should_not_leave_a_review_behind(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = SystemRecoveryService.create_review

    def losing(self: Any, *args: Any, **kwargs: Any) -> Any:
        created = real(self, *args, **kwargs)

        def broken() -> Any:
            raise RuntimeError("synthetic configuration error")

        monkeypatch.setattr(routes, "get_config", broken)
        return created

    monkeypatch.setattr(SystemRecoveryService, "create_review", losing)
    assert _call(api, "POST", "/preview", json=_preview_body(api)).status_code == 200


def test_expired_review_should_be_refused_and_allow_a_new_preview(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _count_starts(monkeypatch)
    preview = _previewed(api)
    reviews._exec(api.case.config, "UPDATE recovery_review SET expires_at='2020-01-01T00:00:00Z'")
    refused = _call(api, "POST", "/confirm", json=_confirm_body(preview))
    assert (refused.status_code, refused.json()["code"]) == (409, "SYSTEM_RECOVERY_REVIEW_EXPIRED")
    assert (calls, _call(api, "GET", "/requests").json()["total"]) == ([], 0)
    assert _call(api, "POST", "/confirm", json=_confirm_body(_previewed(api))).status_code == 202
    assert calls == [REQUEST]


@pytest.mark.parametrize(("mode", "reason"), [("recovery_audit", "restart_required"), ("blocked", "unavailable")])
def test_unusable_session_should_be_reported_and_refuse_a_preview(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, mode: str, reason: str
) -> None:
    session = SimpleNamespace(mode=mode, reason_code="ok")
    monkeypatch.setattr(api.app.state, "recovery_session", session)
    capability = _call(api, "GET", "/capability").json()
    assert (capability["available"], capability["reason"]) == (False, reason)
    assert _call(api, "POST", "/preview", json=_preview_body(api)).status_code == 409


def test_four_retained_pairs_should_give_a_preview_naming_the_victim(api: SimpleNamespace) -> None:
    from src.services.system_recovery_types import RecoveryActor
    from tests.test_system_recovery_pair_removal import _abort_pair

    control = SystemRecoveryControl(api.case.config)
    try:
        generation = api.app.state.recovery_session.snapshot.generation
        actor = RecoveryActor(user_id=1, username="admin", auth_version=7, generation=generation)
        pairs = [_abort_pair(control, actor, rid) for rid in ("3" * 32, "4" * 32, "5" * 32, "6" * 32)]
    finally:
        control.close()
    capability = _call(api, "GET", "/capability").json()
    assert (capability["available"], capability["reason"], capability["retained_pairs"]) == (True, None, 4)
    preview = _call(api, "POST", "/preview", json=_preview_body(api))
    assert preview.status_code == 200, preview.text
    replaced = preview.json()["impact"]["replaced_protection"]
    assert replaced == {"created_at": pairs[0].created_at}


def test_running_request_should_get_only_the_generic_maintenance_answer(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    release, entered = threading.Event(), threading.Event()
    real = RecoveryCoordinator._restore

    def held(self: Any, *args: Any) -> str:
        self._session.controller.close_admission()
        entered.set()
        assert release.wait(30)
        return real(self, *args)

    monkeypatch.setattr(RecoveryCoordinator, "_restore", held)
    assert _call(api, "POST", "/confirm", json=_confirm_body(_previewed(api))).status_code == 202
    assert entered.wait(30)
    try:
        response = _call(api, "GET", f"/requests/{REQUEST}")
        assert (response.status_code, response.json()["code"]) == (503, "recovery_in_progress")
        assert set(response.json()) == {"detail", "code"}
    finally:
        release.set()
    assert api.app.state.recovery_coordinator.join(90)
    assert _phase(api) == "completed"


def test_changed_storage_path_should_require_a_restart(api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    config = api.case.config.model_copy(deep=True)
    config.storage.upload_path = str(Path(config.storage.upload_path).parent / "elsewhere")
    monkeypatch.setattr(routes, "get_config", lambda: config)
    assert _call(api, "GET", "/capability").json()["reason"] == "config_changed"
    refused = _call(api, "POST", "/preview", json=_preview_body(api))
    assert (refused.status_code, refused.json()["code"]) == (409, "SYSTEM_RECOVERY_RESTART_REQUIRED")


def test_application_exit_should_end_a_restore_before_the_fence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Leaving the real lifespan stops the running restore, waits for it and frees the installation lock."""
    entered = threading.Event()
    seen: list[Any] = []
    real = RecoveryCoordinator._drain

    def drain(self: Any) -> None:
        real(self)
        seen.append(self)
        entered.set()
        assert self._stopping.wait(30)

    monkeypatch.setattr(RecoveryCoordinator, "_drain", drain)
    with _application(tmp_path, monkeypatch) as built:
        assert _call(built, "POST", "/confirm", json=_confirm_body(_previewed(built))).status_code == 202
        assert entered.wait(30)
    assert seen[0].join(0)
    assert _phase(built) == "aborted_before_switch"
    restarted = run_application(built.case.config)
    try:
        assert restarted.mode == "normal", restarted.reason_code
    finally:
        restarted.shutdown()


def _rows(api: SimpleNamespace, table: str) -> int:
    connection = sqlite3.connect(Path(api.case.config.system_backup_root) / "control.sqlite3")
    try:
        return connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        connection.close()


def test_unowned_accepted_request_should_be_started_by_the_same_confirmation(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The commit happened, but its answer and the repeat both failed: no thread owns the request."""
    calls = _count_starts(monkeypatch)
    body = _confirm_body(_previewed(api))
    real = SystemRecoveryControl.accept_request
    with monkeypatch.context() as patch:

        def lost(self: Any, *args: Any, **kwargs: Any) -> Any:
            if _rows(api, "recovery_request") == 0:
                real(self, *args, **kwargs)
            raise outcome_unknown()

        patch.setattr(SystemRecoveryControl, "accept_request", lost)
        unknown = _call(api, "POST", "/confirm", json=body)
    assert (unknown.status_code, unknown.json()["code"]) == (500, "SYSTEM_RECOVERY_OUTCOME_UNKNOWN")
    assert (_phase(api), calls) == ("accepted", [])
    assert _call(api, "GET", "/capability").json()["reason"] == "restart_required"
    assert _call(api, "POST", "/confirm", json=body).status_code == 202
    assert calls == [REQUEST]


def test_error_after_the_thread_started_should_not_end_the_running_restore(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, ended = RecoveryCoordinator.start, []
    transition = SystemRecoveryControl.transition_request

    def late_error(self: Any, request_id: str) -> None:
        real(self, request_id)
        raise RuntimeError("synthetic error after the start")

    def recording(self: Any, request_id: str, **changes: Any) -> Any:
        ended.append(changes["to_phase"])
        return transition(self, request_id, **changes)

    monkeypatch.setattr(RecoveryCoordinator, "start", late_error)
    monkeypatch.setattr(SystemRecoveryControl, "transition_request", recording)
    assert _call(api, "POST", "/confirm", json=_confirm_body(_previewed(api))).status_code == 202
    assert api.app.state.recovery_coordinator.join(90)
    assert (_phase(api), "aborted_before_switch" in ended) == ("completed", False)


def test_repeat_during_a_failing_start_should_not_start_or_end_the_restore_twice(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered, release, calls = threading.Event(), threading.Event(), []

    def start(_self: Any, request_id: str) -> None:
        calls.append(request_id)
        entered.set()
        assert release.wait(30)
        raise RuntimeError("synthetic thread failure")

    monkeypatch.setattr(RecoveryCoordinator, "start", start)
    body = _confirm_body(_previewed(api))
    results: list[Any] = []
    threads = [
        threading.Thread(target=lambda: results.append(_call(api, "POST", "/confirm", json=body))) for _ in range(2)
    ]
    threads[0].start()
    assert entered.wait(30)
    threads[1].start()
    threads[1].join(1)
    release.set()
    for thread in threads:
        thread.join(30)
    assert sorted(item.status_code for item in results) == [200, 409]
    assert next(item for item in results if item.status_code == 200).json()["phase"] == "aborted_before_switch"
    assert calls == [REQUEST]


def test_coordinator_that_cannot_be_created_should_leave_no_accepted_request(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("synthetic construction failure")

    body = _confirm_body(_previewed(api))
    monkeypatch.setattr(RecoveryCoordinator, "__init__", fail)
    assert _call(api, "POST", "/confirm", json=body).status_code == 500
    assert _rows(api, "recovery_request") == 0


def test_administrator_changed_while_confirming_should_be_refused(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _count_starts(monkeypatch)
    body = _confirm_body(_previewed(api))
    real = routes._digests

    def digests(*args: Any) -> Any:
        connection = sqlite3.connect(api.case.config.db_path, isolation_level=None)
        connection.execute("UPDATE user SET auth_version=auth_version+1 WHERE id=1")
        connection.close()
        return real(*args)

    monkeypatch.setattr(routes, "_digests", digests)
    refused = _call(api, "POST", "/confirm", json=body)
    assert (refused.status_code, refused.json()["code"]) == (409, "SYSTEM_RECOVERY_STALE_STATE")
    assert (_rows(api, "recovery_request"), calls) == (0, [])


@pytest.mark.parametrize("setting", ["upload_path", "reserved_admin"])
def test_confirmation_should_be_bound_to_the_previewed_configuration(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, setting: str
) -> None:
    """The application was restarted with another configuration between preview and confirm."""
    calls = _count_starts(monkeypatch)
    body = _confirm_body(_previewed(api))
    config = api.case.config.model_copy(deep=True)
    if setting == "upload_path":
        config.storage.upload_path = str(Path(config.upload_path).parent / "elsewhere")
    else:
        config.admin.username = "another-admin"
    monkeypatch.setattr(routes, "get_config", lambda: config)
    monkeypatch.setattr(api.app.state.recovery_session, "config", config)
    refused = _call(api, "POST", "/confirm", json=body)
    assert (refused.status_code, refused.json()["code"]) == (409, "SYSTEM_RECOVERY_REVIEW_MISMATCH")
    assert calls == []


def test_control_bodies_should_be_bounded_and_refused_where_none_is_defined(api: SimpleNamespace) -> None:
    raw = json.dumps(_preview_body(api)).encode()
    for size, status in ((64 * 1024 + 1, 413), (64 * 1024, 200)):
        padded = raw + b" " * (size - len(raw))
        assert api.client.post(BASE + "/preview", content=padded, headers=api.admin).status_code == status
    preview = _previewed(api)
    for method, path in (("DELETE", f"/reviews/{preview['review_id']}"), ("GET", "/requests"), ("GET", "/capability")):
        for content in (b'{"unknown":1}', b"\xff"):
            response = api.client.request(method, BASE + path, content=content, headers=api.admin)
            assert (response.status_code, response.json()["code"]) == (400, "SYSTEM_RECOVERY_INVALID_INPUT")
    assert _call(api, "DELETE", f"/reviews/{preview['review_id']}").json() == {"cancelled": True}


@pytest.mark.parametrize(
    ("budget", "capture", "restore"),
    [
        (H2BudgetState(True), True, True),
        (H2BudgetState(True, True, 10, 10, 10, 9), True, False),
        (H2BudgetState(True, True, 10, 10, 9, 10), False, True),
        (H2BudgetState(True, True, 10, 10, 9, 9), False, False),
    ],
    ids=["unconfigured", "capture-full", "protection-full", "ready"],
)
def test_preview_should_tell_which_quick_history_parts_stay_paused(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, budget: H2BudgetState, capture: bool, restore: bool
) -> None:
    real = SystemRecoveryService.create_review

    def create(self: Any, *args: Any, **kwargs: Any) -> Any:
        created = real(self, *args, **kwargs)
        report = dataclasses.replace(created.preview.report, h2=budget)
        return dataclasses.replace(created, preview=dataclasses.replace(created.preview, report=report))

    monkeypatch.setattr(SystemRecoveryService, "create_review", create)
    impact = _previewed(api)["impact"]
    assert (impact["quick_history_paused"], impact["quick_restore_paused"]) == (capture, restore)


def test_failed_space_reading_should_not_leave_a_review_behind(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(_path: Any) -> int:
        raise OSError("synthetic")

    monkeypatch.setattr("src.services.system_recovery_service.directory_free_bytes", fail)
    assert _call(api, "POST", "/preview", json=_preview_body(api)).status_code == 500
    assert (_rows(api, "recovery_review"), _rows(api, "pin")) == (0, 0)


def test_access_log_should_not_keep_a_query_sent_to_the_recovery_routes() -> None:
    import main

    access = logging.getLogger("uvicorn.access")
    before = list(access.filters)
    try:
        main._install_access_log_filter()
        main._install_access_log_filter()
        assert len(access.filters) <= len(before) + 2
        seen = []
        hidden = BASE + "/capability?admin_password=synthetic"
        for path in (hidden, "/api/projects?page=2", "/crf" + hidden):
            args = ("client", "GET", path, "1.1", 400)
            record = logging.LogRecord(access.name, logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d', args, None)
            assert access.filter(record)
            seen.append(record.getMessage())
        for line in (seen[0], seen[2]):
            assert "synthetic" not in line and BASE + "/capability" in line
        assert "/api/projects?page=2" in seen[1]
    finally:
        access.filters[:] = before


def _live_space(live: Path) -> tuple[int, int]:
    import os

    size = {
        s: os.path.getsize(f"{live}{s}") if os.path.exists(f"{live}{s}") else 0 for s in ("-wal", "-shm", "-journal")
    }
    assert size["-shm"] > 0
    main = live.stat().st_size
    return main + size["-wal"], main + 2 * sum(size.values()) + SCRATCH_MARGIN_BYTES


def _preview_space_need(api: SimpleNamespace) -> tuple[int, int]:
    import json

    from src.services.system_backup_types import MAX_MANIFEST_BYTES
    from src.services.system_recovery_types import MAX_PLAN_BYTES
    from src.services.system_backup_inventory import capture_inventory
    from src.services.system_recovery_storage import MIN_FREE_BYTES

    live = Path(api.case.config.db_path)
    live_bytes, rollback = _live_space(live)
    files = sum(item.byte_count for item in capture_inventory(live, api.case.config).files)
    protection_total = live_bytes + files
    manifest = json.loads((api.case.directory / "manifest.json").read_text(encoding="utf-8"))
    target_total = manifest["database"]["bytes"] + sum(
        entry["byte_count"]
        for entry in manifest["entries"]
        if entry["logical_name"] != manifest["database"]["logical_name"]
    )
    peak = protection_total + max(live_bytes, target_total + rollback)
    overhead = MAX_MANIFEST_BYTES + 2 * MAX_PLAN_BYTES + 4 * (4 << 20) + 2 * 65536
    return peak, MIN_FREE_BYTES + peak + overhead


def test_preview_should_report_required_bytes_for_the_tighter_volume(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    _peak, required = _preview_space_need(api)
    room = required + 123456
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: SimpleNamespace(free=room))
    impact = _previewed(api)["impact"]
    assert (impact["free_bytes"], impact["required_bytes"]) == (room, required)


def test_preview_should_report_both_bytes_for_the_scratch_volume_when_it_is_tighter(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    import src.services.system_recovery_service as recovery_service_module
    from src.services.system_recovery_storage import MIN_FREE_BYTES

    live = Path(api.case.config.db_path)
    source_db = (api.case.directory / "database" / "main.sqlite3").stat().st_size
    layout_device = recovery_service_module.build_layout(api.case.config).db.device
    from src.services.system_backup_types import MAX_MANIFEST_BYTES
    from src.services.system_recovery_types import MAX_PLAN_BYTES

    scratch_required = MIN_FREE_BYTES + MAX_MANIFEST_BYTES + 2 * (4 << 20)
    scratch_required += max(_live_space(live)[1] + 2 * MAX_PLAN_BYTES + 2 * (4 << 20), source_db + SCRATCH_MARGIN_BYTES)
    scratch_room = scratch_required + 7
    monkeypatch.setattr(recovery_service_module, "scratch_device", lambda _config: layout_device + 23)
    monkeypatch.setattr(recovery_service_module, "scratch_free_bytes", lambda _config: scratch_room)
    monkeypatch.setattr(recovery_service_module, "directory_free_bytes", lambda _path: 1 << 40)
    impact = _previewed(api)["impact"]
    assert (impact["free_bytes"], impact["required_bytes"]) == (scratch_room, scratch_required)


def test_preview_should_report_server_side_remaining_seconds(api: SimpleNamespace) -> None:
    from datetime import datetime, timezone

    preview = _previewed(api)
    expires_in = preview["expires_in_seconds"]
    expires_at = datetime.fromisoformat(preview["expires_at"].replace("Z", "+00:00"))
    remaining = (expires_at - datetime.now(timezone.utc)).total_seconds()
    assert type(expires_in) is int
    assert 0 <= expires_in <= 600
    assert abs(expires_in - remaining) <= 2


def test_refused_preview_below_device_floor_should_publish_nothing(
    api: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    scratch = Path(api.case.config.system_backup_root) / "recovery" / "scratch"
    live = Path(api.case.config.db_path).stat().st_size
    # Passes the scratch room check but not the 1 GiB device floor.
    room = live + SCRATCH_MARGIN_BYTES + 1_000_000
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: SimpleNamespace(free=room))
    refused = _call(api, "POST", "/preview", json=_preview_body(api))
    assert refused.json().get("code") == "SYSTEM_RECOVERY_STORAGE_INVALID", (refused.status_code, refused.text)
    assert (_rows(api, "recovery_review"), _rows(api, "pin"), scratch.exists()) == (0, 0, False)


# --- end-to-end effects of a completed restore ------------------------------

BACKUP_AGENT_TOKEN = "crfag_" + "synthetic-backup-agent-token"


@contextmanager
def _application_with_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source_statements: tuple[tuple[str, tuple], ...]
) -> Iterator[SimpleNamespace]:
    real = reviews._full_set_case
    with monkeypatch.context() as patch:
        patch.setattr(
            reviews,
            "_full_set_case",
            lambda *args, **kwargs: real(*args, **kwargs, source_statements=source_statements),
        )
        with _application(tmp_path, monkeypatch) as built:
            yield built


def _source_with_owner_password(*extra: tuple[str, tuple]) -> tuple[tuple[str, tuple], ...]:
    return (
        ("UPDATE user SET hashed_password = ? WHERE id = 1", (hash_password(reviews.ADMIN_PASSWORD),)),
        *extra,
    )


def test_restored_agent_credentials_should_be_refused_while_a_fresh_owner_issue_works(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.agent_dependencies import agent_limiter
    from src.services.agent_access_service import _hash_token

    agent_limiter.reset()
    backup_hash = _hash_token(BACKUP_AGENT_TOKEN)
    statements = _source_with_owner_password(
        (
            "INSERT INTO agent_credential(id,project_id,owner_id,name,token_hash,permission,auth_version,"
            "expires_at,revoked,created_at) VALUES(2,1,1,'backup-agent',?,'read_write',7,"
            "'2099-01-01 00:00:00',0,'2026-01-01 00:00:00')",
            (backup_hash,),
        )
    )
    with _application_with_source(tmp_path, monkeypatch, statements) as api:
        owner_token = api.admin["Authorization"].partition(" ")[2]
        before = agents.issue_credential(api.client, owner_token, 1, name="before-restore", permission="read")
        before_headers = agents.agent_headers(before["token"])
        backup_headers = agents.agent_headers(BACKUP_AGENT_TOKEN)
        assert api.client.get("/api/agent/tools", headers=before_headers).status_code == 200
        connection = sqlite3.connect(api.case.directory / "database" / "main.sqlite3")
        try:
            stored = connection.execute(
                "SELECT COUNT(*) FROM agent_credential WHERE token_hash=?", (backup_hash,)
            ).fetchone()[0]
        finally:
            connection.close()
        assert stored == 1
        assert api.client.get("/api/agent/tools", headers=backup_headers).status_code == 401

        assert _call(api, "POST", "/confirm", json=_confirm_body(_previewed(api))).status_code == 202
        assert api.app.state.recovery_coordinator.join(90)
        assert _phase(api) == "completed"

        assert api.client.get("/api/agent/tools", headers=before_headers).status_code == 401
        assert api.client.get("/api/agent/tools", headers=backup_headers).status_code == 401
        connection = sqlite3.connect(api.case.config.db_path)
        try:
            revoked = connection.execute(
                "SELECT revoked FROM agent_credential WHERE token_hash=?", (backup_hash,)
            ).fetchall()
        finally:
            connection.close()
        assert revoked == [(1,)]
        fresh = _login(api, "admin", reviews.ADMIN_PASSWORD)
        fresh_token = fresh["Authorization"].partition(" ")[2]
        issued = agents.issue_credential(api.client, fresh_token, 1, name="after-restore", permission="read")
        assert api.client.get("/api/agent/tools", headers=agents.agent_headers(issued["token"])).status_code == 200


def test_restored_logos_and_formal_original_should_match_the_backup_after_live_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib

    from src.routers import design_baselines
    from src.services import logo_storage_service
    from tests.recovery_storage_helpers import PNG_BYTES

    with _application_with_source(tmp_path, monkeypatch, _source_with_owner_password()) as api:
        monkeypatch.setattr(logo_storage_service, "get_config", lambda: api.case.config)
        monkeypatch.setattr(design_baselines, "get_config", lambda: api.case.config)
        directory = api.case.directory
        key = "a1" * 16
        baseline_id = "b2" * 16
        backup_logo = (directory / "logos" / "logo-a.png").read_bytes()
        backup_org = (directory / "organization-logos" / "org-a.png").read_bytes()
        backup_ecrf = (directory / "history" / "objects" / key / "ecrf.docx").read_bytes()
        backup_acrf = (directory / "history" / "objects" / key / "acrf.docx").read_bytes()
        backup_history_logo = (directory / "history" / "objects" / key / "logo.bitmap").read_bytes()
        config = api.case.config
        upload = Path(config.upload_path)
        history = Path(config.design_history_path) / "objects" / key
        live_ecrf = b"synthetic-live-ecrf-docx-bytes"
        live_acrf = b"synthetic-live-acrf-docx-bytes"
        live_history_logo = PNG_BYTES + b"-live-history"
        for path, data in (
            (upload / "logos" / "logo-a.png", PNG_BYTES + b"-live-project"),
            (upload / "organization-logos" / "org-a.png", PNG_BYTES + b"-live-org"),
            (history / "ecrf.docx", live_ecrf),
            (history / "acrf.docx", live_acrf),
            (history / "logo.bitmap", live_history_logo),
        ):
            path.write_bytes(data)
        connection = sqlite3.connect(config.db_path, isolation_level=None)
        connection.row_factory = sqlite3.Row
        baseline = dict(connection.execute("SELECT * FROM design_baseline WHERE id=?", (baseline_id,)).fetchone())
        baseline["asset_hash"] = hashlib.sha256(live_history_logo).hexdigest()
        connection.execute("DELETE FROM design_baseline WHERE id=?", (baseline_id,))
        connection.execute("DELETE FROM design_baseline_artifact WHERE baseline_id=?", (baseline_id,))
        for kind, data in (("ecrf", live_ecrf), ("acrf", live_acrf)):
            connection.execute(
                "INSERT INTO design_baseline_artifact(baseline_id,kind,relative_name,byte_count,sha256)"
                " VALUES(?,?,?,?,?)",
                (baseline_id, kind, f"{kind}.docx", len(data), hashlib.sha256(data).hexdigest()),
            )
        columns = ", ".join(baseline)
        placeholders = ", ".join("?" for _ in baseline)
        connection.execute(f"INSERT INTO design_baseline ({columns}) VALUES ({placeholders})", tuple(baseline.values()))
        connection.close()

        assert _call(api, "POST", "/confirm", json=_confirm_body(_previewed(api))).status_code == 202
        assert api.app.state.recovery_coordinator.join(90)
        assert _phase(api) == "completed"

        fresh = _login(api, "admin", reviews.ADMIN_PASSWORD)
        logo = api.client.get("/api/projects/1/logo", headers=fresh)
        assert (logo.status_code, logo.content) == (200, backup_logo)
        org = api.client.get("/api/organization-presets/1/logo", headers=fresh)
        assert (org.status_code, org.content) == (200, backup_org)
        for kind, expected in (("ecrf", backup_ecrf), ("acrf", backup_acrf)):
            original = api.client.get(
                f"/api/admin/projects/1/design-baselines/{baseline_id}/originals/{kind}", headers=fresh
            )
            assert (original.status_code, original.content) == (200, expected), original.text
        assert (Path(config.design_history_path) / "objects" / key / "logo.bitmap").read_bytes() == backup_history_logo


def test_backup_retention_after_restore_should_keep_sets_protection_and_policy(
    api: SimpleNamespace, tmp_path: Path
) -> None:
    from datetime import datetime, timezone

    from src.services import system_backup_retention as retention
    from src.services.system_backup_control import ControlStore, Policy
    from src.services.system_backup_types import SetDescriptor
    from tests.recovery_storage_helpers import (
        make_config,
        manifest_sha256,
        seed_business_database,
        write_sealed_full_set,
    )

    config = api.case.config
    scheduled_id = "5" * 32
    store = ControlStore(config)
    try:
        saved = store.save_policy(
            expected_generation=store.get_policy().generation,
            policy=Policy(
                schedule_enabled=True,
                schedule_time="02:00",
                age_enabled=True,
                age_days=1,
                size_enabled=True,
                size_bytes=1,
            ),
        )
        source = seed_business_database(make_config(tmp_path / "scheduled-source"))
        directory = write_sealed_full_set(config, source, set_id=scheduled_id, register=False)
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        byte_count = manifest["database"]["bytes"] + sum(
            entry["byte_count"]
            for entry in manifest["entries"]
            if entry["logical_name"] != manifest["database"]["logical_name"]
        )
        store.register_set(
            SetDescriptor(
                set_id=scheduled_id,
                run_id="4" * 32,
                origin="scheduled",
                captured_at="2026-01-01T00:00:00Z",
                completed_at="2026-01-01T00:01:00Z",
                byte_count=byte_count,
                project_count=len(source.project_ids),
                active_project_count=len(source.project_ids),
                manifest_sha256=manifest_sha256(directory),
                usable=True,
            )
        )
    finally:
        store.close()

    assert _call(api, "POST", "/confirm", json=_confirm_body(_previewed(api))).status_code == 202
    assert api.app.state.recovery_coordinator.join(90)
    assert _phase(api) == "completed"

    fresh = _login(api, reviews.TARGET_ADMIN_NAME, reviews.ADMIN_PASSWORD)
    protections = _call(api, "GET", "/protections", headers=fresh).json()["items"]
    assert len(protections) == 1
    after_store = ControlStore(config)
    try:
        assert after_store.get_policy() == saved
        outcome = retention.run_scheduled_retention(config, after_store, now=datetime(2027, 1, 1, tzinfo=timezone.utc))
        assert scheduled_id in outcome.removed_ids
        assert after_store.get_policy() == saved
        sets = {item.set_id for item in after_store.list_sets(page=1, limit=100).items}
        assert api.case.set_id in sets and scheduled_id not in sets
    finally:
        after_store.close()
    assert _call(api, "GET", "/protections", headers=fresh).json()["items"] == protections
    sets_root = Path(config.system_backup_root) / "sets"
    assert (sets_root / api.case.set_id / "manifest.json").is_file()
    assert not (sets_root / scheduled_id).exists()
    protection_root = Path(config.system_backup_root) / "recovery" / "protection"
    assert list(protection_root.glob("*.json"))


def test_recovery_routes_should_be_exactly_the_seven_declared(api: SimpleNamespace) -> None:
    expected = {
        ("GET", "/capability"),
        ("GET", "/protections"),
        ("GET", "/requests"),
        ("GET", "/requests/{request_id}"),
        ("POST", "/preview"),
        ("POST", "/confirm"),
        ("DELETE", "/reviews/{review_id}"),
    }
    seen: list[tuple[str, str]] = []
    for route in api.app.routes:
        path = getattr(route, "path", "")
        if path != BASE and not path.startswith(BASE + "/"):
            continue
        for method in sorted(getattr(route, "methods", None) or ()):
            seen.append((method, path[len(BASE) :]))
    assert len(seen) == len(expected)
    assert len(set(seen)) == len(seen)
    assert set(seen) == expected
