"""C8 step 3: the HTTP API replaces the oldest protection when a fifth restore is added."""

from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

import src.routers.system_recovery as routes
from src.rate_limit import limiter
from src.services import system_recovery_types as recovery_types
from src.services.auth_service import hash_password
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_coordinator import RecoveryCoordinator
from src.services.system_recovery_protection import load_protection
from src.services.system_recovery_service import SystemRecoveryService
from tests import test_system_recovery_review_creation as reviews
from tests.recovery_control_helpers import direct_control_connect
from tests.recovery_lifecycle_helpers import isolated_engine
from tests.recovery_pair_removal_file_helpers import _case_paths, _file_hashes, non_decreasing_control_clock
from tests.test_system_recovery_api import BASE, LIVE_PASSWORD
from tests.test_system_recovery_lifecycle_auth_bridge import _install_main_stubs

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures(non_decreasing_control_clock.__name__)]

REVIEW_MISMATCH_TEXT = "应用、数据库结构或将被删除的保护已变化，请重新预览"
TARGET_ADMIN = reviews.TARGET_ADMIN_NAME
TARGET_PASSWORD = reviews.ADMIN_PASSWORD


class _Application:
    def __init__(self, case: SimpleNamespace, app: Any) -> None:
        self.case = case
        self.app = app
        self.client: TestClient | None = None
        self.admin: dict[str, str] = {}
        self._cm: Any = None

    def open(self) -> None:
        self._cm = TestClient(self.app, raise_server_exceptions=False)
        self.client = self._cm.__enter__()
        assert self.app.state.recovery_session.mode == "normal"

    def close(self) -> None:
        cm, self._cm = self._cm, None
        if cm is not None:
            cm.__exit__(None, None, None)
        self.client = None

    def restart(self) -> None:
        self.close()
        self.open()


@contextmanager
def _application(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_Application]:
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
        built = _Application(case, main.app)
        built.open()
        built.admin = _login_as(built, "admin", LIVE_PASSWORD)
        try:
            yield built
        finally:
            coordinator = getattr(main.app.state, "recovery_coordinator", None)
            if coordinator is not None:
                assert coordinator.join(90)
            built.close()
            main.app.state.recovery_coordinator = None
            main.app.state.recovery_loop = None
            limiter.reset()


@pytest.fixture
def api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_Application]:
    with _application(tmp_path, monkeypatch) as built:
        yield built


def _request_id(index: int) -> str:
    return f"{0x100 + index:032x}"


def _login_as(api: _Application, username: str, password: str) -> dict[str, str]:
    limiter.reset()
    response = api.client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def _preview(api: _Application, headers: dict[str, str], **overrides: Any) -> Any:
    body = {
        "target_kind": "full_set",
        "target_id": api.case.set_id,
        "expected_manifest_sha256": api.case.digest,
        "admin_username": TARGET_ADMIN,
        "admin_password": TARGET_PASSWORD,
    }
    body.update(overrides)
    return api.client.post(BASE + "/preview", json=body, headers=headers)


def _confirm_body(preview: dict[str, Any], request_id: str) -> dict[str, Any]:
    names = (
        "review_id",
        "token",
        "target_kind",
        "target_id",
        "expected_manifest_sha256",
        "compatibility_digest",
        "contract_digest",
    )
    return {**{name: preview[name] for name in names}, "request_id": request_id, "confirmed": True}


def _confirm(api: _Application, preview: dict[str, Any], headers: dict[str, str], request_id: str) -> Any:
    return api.client.post(BASE + "/confirm", json=_confirm_body(preview, request_id), headers=headers)


def _restore(api: _Application, headers: dict[str, str], request_id: str, **overrides: Any) -> dict[str, Any]:
    response = _preview(api, headers, **overrides)
    assert response.status_code == 200, response.text
    preview = response.json()
    confirmed = _confirm(api, preview, headers, request_id)
    assert confirmed.status_code == 202, confirmed.text
    assert api.app.state.recovery_coordinator.join(90)
    return preview


def _four_restores(api: _Application) -> tuple[dict[str, str], list[str]]:
    headers = api.admin
    request_ids: list[str] = []
    for index in range(4):
        request_id = _request_id(index + 1)
        preview = _restore(api, headers, request_id)
        assert preview["impact"]["retained_pairs"] == index
        assert preview["impact"]["replaced_protection"] is None
        request_ids.append(request_id)
        headers = _login_as(api, TARGET_ADMIN, TARGET_PASSWORD)
    return headers, request_ids


def _ordered_pairs(config: Any) -> list[dict[str, Any]]:
    connection = direct_control_connect(config)
    try:
        rows = connection.execute(
            "SELECT pair_id, request_id, protection_id, created_at, state"
            " FROM recovery_retained_pair ORDER BY created_at, rowid"
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def _pair_paths(config: Any, pair: dict[str, Any]) -> list[Path]:
    view = SimpleNamespace(protection_id=pair["protection_id"], request_id=pair["request_id"])
    return _case_paths(config, view)


def _snapshot_pairs(config: Any, pairs: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    return {str(path): _file_hashes(path) for pair in pairs for path in _pair_paths(config, pair)}


def _live_hashes(config: Any, unrelated: Path) -> dict[str, Any]:
    return {
        "logos": _file_hashes(Path(config.upload_path) / "logos"),
        "organization_logos": _file_hashes(Path(config.upload_path) / "organization-logos"),
        "history": _file_hashes(Path(config.design_history_path) / "objects"),
        "unrelated": hashlib.sha256(unrelated.read_bytes()).hexdigest(),
    }


def _protections(api: _Application, headers: dict[str, str]) -> dict[str, dict[str, Any]]:
    response = api.client.get(BASE + "/protections", headers=headers)
    assert response.status_code == 200, response.text
    return {item["id"]: item for item in response.json()["items"]}


def _requests(api: _Application, headers: dict[str, str]) -> dict[str, dict[str, Any]]:
    response = api.client.get(BASE + "/requests", headers=headers)
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    return {item["request_id"]: item for item in items}


def _detail(api: _Application, headers: dict[str, str], request_id: str) -> Any:
    return api.client.get(BASE + "/requests/" + request_id, headers=headers)


def _unrelated_file(api: _Application) -> Path:
    path = Path(api.case.config.upload_path) / "keep-me.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"synthetic-unrelated-file")
    os.chmod(path, 0o600)
    return path


def test_fifth_completed_restore_should_delete_oldest_protection_and_allow_sixth(api: _Application) -> None:
    config = api.case.config
    unrelated = _unrelated_file(api)
    headers, request_ids = _four_restores(api)
    pairs = _ordered_pairs(config)
    assert len(pairs) == 4
    victim, others = pairs[0], pairs[1:]
    protections_before = _protections(api, headers)
    assert set(protections_before) == {pair["protection_id"] for pair in pairs}
    victim_manifest = protections_before[victim["protection_id"]]["manifest_sha256"]
    victim_paths = _pair_paths(config, victim)
    assert any(os.path.lexists(path) for path in victim_paths)
    others_before = _snapshot_pairs(config, others)
    live_before = _live_hashes(config, unrelated)

    fifth = _request_id(5)
    preview_response = _preview(api, headers)
    assert preview_response.status_code == 200, preview_response.text
    preview = preview_response.json()
    assert preview["impact"]["retained_pairs"] == 4
    assert preview["impact"]["replaced_protection"] == {"created_at": victim["created_at"]}
    assert _confirm(api, preview, headers, fifth).status_code == 202
    assert api.app.state.recovery_coordinator.join(90)

    headers = _login_as(api, TARGET_ADMIN, TARGET_PASSWORD)
    assert all(not os.path.lexists(path) for path in victim_paths)
    assert _snapshot_pairs(config, others) == others_before
    assert _live_hashes(config, unrelated) == live_before
    pairs_after = _ordered_pairs(config)
    assert len(pairs_after) == 4
    new_pair = next(pair for pair in pairs_after if pair["request_id"] == fifth)
    protections_after = _protections(api, headers)
    assert set(protections_after) == ({*protections_before} - {victim["protection_id"]}) | {new_pair["protection_id"]}
    assert {item["request_id"] for item in protections_after.values()} == {
        *(pair["request_id"] for pair in others),
        fifth,
    }
    records = _requests(api, headers)
    assert set(records) == {*request_ids, fifth}
    assert records[victim["request_id"]]["protection_removed"] is True
    assert records[fifth]["protection_removed"] is False
    for request_id in [pair["request_id"] for pair in others]:
        assert records[request_id]["protection_removed"] is False
    detail = _detail(api, headers, victim["request_id"])
    assert detail.status_code == 200 and detail.json() == records[victim["request_id"]]
    detail = _detail(api, headers, fifth)
    assert detail.status_code == 200 and detail.json() == records[fifth]
    assert detail.json()["phase"] == "completed"

    removed = _preview(
        api,
        headers,
        target_kind="protection",
        target_id=victim["protection_id"],
        expected_manifest_sha256=victim_manifest,
        admin_username="admin",
        admin_password=LIVE_PASSWORD,
    )
    assert (removed.status_code, removed.json()["code"]) == (404, "SYSTEM_RECOVERY_NOT_FOUND")

    sixth = _request_id(6)
    sixth_preview = _preview(api, headers)
    assert sixth_preview.status_code == 200, sixth_preview.text
    sixth_body = sixth_preview.json()
    assert sixth_body["impact"]["replaced_protection"] == {"created_at": others[0]["created_at"]}
    assert _confirm(api, sixth_body, headers, sixth).status_code == 202
    assert api.app.state.recovery_coordinator.join(90)
    headers = _login_as(api, TARGET_ADMIN, TARGET_PASSWORD)
    assert _detail(api, headers, sixth).json()["phase"] == "completed"
    assert all(not os.path.lexists(path) for path in _pair_paths(config, others[0]))


def test_fifth_rolled_back_restore_should_delete_oldest_protection(api: _Application, monkeypatch) -> None:
    config = api.case.config
    unrelated = _unrelated_file(api)
    headers, request_ids = _four_restores(api)
    pairs = _ordered_pairs(config)
    victim, others = pairs[0], pairs[1:]
    protections_before = _protections(api, headers)
    victim_paths = _pair_paths(config, victim)
    others_before = _snapshot_pairs(config, others)
    live_before = _live_hashes(config, unrelated)
    fifth = _request_id(5)
    preview_response = _preview(api, headers)
    assert preview_response.status_code == 200, preview_response.text
    preview = preview_response.json()
    assert preview["impact"]["replaced_protection"] == {"created_at": victim["created_at"]}

    real_switch = SystemRecoveryService._switch_resources

    def switch_then_fail(self: Any, *args: Any, **kwargs: Any) -> None:
        real_switch(self, *args, **kwargs)
        raise RuntimeError("synthetic failure after switch")

    with monkeypatch.context() as patch:
        patch.setattr(SystemRecoveryService, "_switch_resources", switch_then_fail)
        assert _confirm(api, preview, headers, fifth).status_code == 202
        assert api.app.state.recovery_coordinator.join(90)

    headers = _login_as(api, TARGET_ADMIN, TARGET_PASSWORD)
    detail = _detail(api, headers, fifth)
    assert (detail.status_code, detail.json()["phase"], detail.json()["outcome"]) == (200, "rolled_back", "rolled_back")
    assert all(not os.path.lexists(path) for path in victim_paths)
    assert _snapshot_pairs(config, others) == others_before
    assert _live_hashes(config, unrelated) == live_before
    pairs_after = _ordered_pairs(config)
    assert len(pairs_after) == 4
    new_pair = next(pair for pair in pairs_after if pair["request_id"] == fifth)
    protections_after = _protections(api, headers)
    assert set(protections_after) == ({*protections_before} - {victim["protection_id"]}) | {new_pair["protection_id"]}
    records = _requests(api, headers)
    assert set(records) == {*request_ids, fifth}
    assert records[victim["request_id"]]["protection_removed"] is True
    assert records[fifth]["protection_removed"] is False
    for request_id in [pair["request_id"] for pair in others]:
        assert records[request_id]["protection_removed"] is False


def test_oldest_protection_target_should_survive_and_delete_second_oldest(api: _Application) -> None:
    config = api.case.config
    unrelated = _unrelated_file(api)
    headers, request_ids = _four_restores(api)
    pairs = _ordered_pairs(config)
    oldest, victim, others = pairs[0], pairs[1], pairs[2:]
    protections_before = _protections(api, headers)
    oldest_manifest = protections_before[oldest["protection_id"]]["manifest_sha256"]
    oldest_before = {str(path): _file_hashes(path) for path in _pair_paths(config, oldest)}
    victim_paths = _pair_paths(config, victim)
    others_before = _snapshot_pairs(config, others)
    live_before = _live_hashes(config, unrelated)
    fifth = _request_id(5)
    preview_response = _preview(
        api,
        headers,
        target_kind="protection",
        target_id=oldest["protection_id"],
        expected_manifest_sha256=oldest_manifest,
        admin_username="admin",
        admin_password=LIVE_PASSWORD,
    )
    assert preview_response.status_code == 200, preview_response.text
    preview = preview_response.json()
    assert preview["target_kind"] == "protection"
    assert preview["impact"]["replaced_protection"] == {"created_at": victim["created_at"]}
    assert _confirm(api, preview, headers, fifth).status_code == 202
    assert api.app.state.recovery_coordinator.join(90)

    headers = _login_as(api, "admin", LIVE_PASSWORD)
    assert all(not os.path.lexists(path) for path in victim_paths)
    assert {str(path): _file_hashes(path) for path in _pair_paths(config, oldest)} == oldest_before
    assert _snapshot_pairs(config, others) == others_before
    assert _live_hashes(config, unrelated) == live_before
    loaded = load_protection(
        config, oldest["protection_id"], oldest_manifest, snapshot=api.app.state.recovery_session.snapshot
    )
    assert loaded.source_id == oldest["protection_id"]
    pairs_after = _ordered_pairs(config)
    assert len(pairs_after) == 4
    assert oldest["pair_id"] in {pair["pair_id"] for pair in pairs_after}
    protections_after = _protections(api, headers)
    assert oldest["protection_id"] in protections_after
    assert victim["protection_id"] not in protections_after
    assert len(protections_after) == 4
    records = _requests(api, headers)
    assert set(records) == {*request_ids, fifth}
    assert records[victim["request_id"]]["protection_removed"] is True
    assert records[oldest["request_id"]]["protection_removed"] is False
    assert records[fifth]["phase"] == "completed" and records[fifth]["protection_removed"] is False


def test_changed_victim_between_preview_and_confirm_should_be_refused_without_request_row(
    api: _Application,
) -> None:
    config = api.case.config
    headers, request_ids = _four_restores(api)
    pairs = _ordered_pairs(config)
    victim, second = pairs[0], pairs[1]
    preview_response = _preview(api, headers)
    assert preview_response.status_code == 200, preview_response.text
    preview = preview_response.json()
    assert preview["impact"]["replaced_protection"] == {"created_at": victim["created_at"]}
    connection = direct_control_connect(config)
    try:
        connection.execute(
            "UPDATE recovery_retained_pair SET created_at = ? WHERE pair_id = ?",
            ("2099-01-01T00:00:00Z", victim["pair_id"]),
        )
    finally:
        connection.close()
    fifth = _request_id(5)
    refused = _confirm(api, preview, headers, fifth)
    assert (refused.status_code, refused.json()["code"]) == (409, "SYSTEM_RECOVERY_REVIEW_MISMATCH")
    assert refused.json()["detail"] == REVIEW_MISMATCH_TEXT
    assert set(_requests(api, headers)) == set(request_ids)
    assert _detail(api, headers, fifth).status_code == 404

    changed = _preview(api, headers)
    assert changed.status_code == 200, changed.text
    changed_body = changed.json()
    assert changed_body["impact"]["replaced_protection"] == {"created_at": second["created_at"]}
    assert _confirm(api, changed_body, headers, fifth).status_code == 202
    assert api.app.state.recovery_coordinator.join(90)
    headers = _login_as(api, TARGET_ADMIN, TARGET_PASSWORD)
    assert all(not os.path.lexists(path) for path in _pair_paths(config, second))


def test_repeated_confirmation_should_return_record_although_victim_changes_or_is_deleted(
    api: _Application, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = api.case.config
    headers, _request_ids = _four_restores(api)
    pairs = _ordered_pairs(config)
    victim = pairs[0]
    preview_response = _preview(api, headers)
    assert preview_response.status_code == 200, preview_response.text
    preview = preview_response.json()
    calls: list[str] = []

    def start(_self: Any, request_id: str) -> None:
        calls.append(request_id)

    monkeypatch.setattr(RecoveryCoordinator, "start", start)
    monkeypatch.setattr(RecoveryCoordinator, "runs", lambda _self, request_id: request_id in calls)
    fifth = _request_id(5)
    accepted = _confirm(api, preview, headers, fifth)
    assert (accepted.status_code, accepted.json()["phase"]) == (202, "accepted")
    connection = direct_control_connect(config)
    try:
        connection.execute(
            "UPDATE recovery_retained_pair SET created_at = ? WHERE pair_id = ?",
            ("2099-01-01T00:00:00Z", victim["pair_id"]),
        )
    finally:
        connection.close()
    replay = _confirm(api, preview, headers, fifth)
    assert (replay.status_code, replay.json()["request_id"], replay.json()["phase"]) == (200, fifth, "accepted")
    assert calls == [fifth]
    connection = direct_control_connect(config)
    try:
        connection.execute(
            "UPDATE recovery_request SET phase = 'aborted_before_switch' WHERE request_id = ?",
            (victim["request_id"],),
        )
    finally:
        connection.close()
    control = SystemRecoveryControl(config)
    try:
        control.begin_pair_removals()
        assert [row.pair_id for row in control.list_pair_removals()] == [victim["pair_id"]]
        control.finish_pair_removal(victim["pair_id"])
    finally:
        control.close()
    replay_after_delete = _confirm(api, preview, headers, fifth)
    assert replay_after_delete.status_code == 200
    assert replay_after_delete.json()["request_id"] == fifth
    assert len(_requests(api, headers)) == 5
    assert calls == [fifth]


def test_unfinished_removal_should_refuse_until_restart_finishes_it(
    api: _Application, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = api.case.config
    headers, request_ids = _four_restores(api)
    pairs = _ordered_pairs(config)
    victim, others = pairs[0], pairs[1:]
    victim_paths = _pair_paths(config, victim)
    fifth = _request_id(5)
    preview_response = _preview(api, headers)
    assert preview_response.status_code == 200, preview_response.text
    preview = preview_response.json()
    real_finish = SystemRecoveryControl.finish_pair_removal

    def failing_finish(self: Any, pair_id: str, **kwargs: Any) -> Any:
        if pair_id == victim["pair_id"]:
            raise RuntimeError("synthetic finish failure")
        return real_finish(self, pair_id, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(SystemRecoveryControl, "finish_pair_removal", failing_finish)
        assert _confirm(api, preview, headers, fifth).status_code == 202
        assert api.app.state.recovery_coordinator.join(90)

    control = SystemRecoveryControl(config)
    try:
        removals = control.list_pair_removals()
        assert len(removals) == 1 and removals[0].pair_id == victim["pair_id"]
        assert removals[0].removed_at is None
    finally:
        control.close()
    headers = _login_as(api, TARGET_ADMIN, TARGET_PASSWORD)
    capability = api.client.get(BASE + "/capability", headers=headers).json()
    assert (capability["available"], capability["reason"], capability["retained_pairs"]) == (
        False,
        "retained_limit",
        4,
    )
    refused_preview = _preview(api, headers)
    assert (refused_preview.status_code, refused_preview.json()["code"]) == (507, "SYSTEM_RECOVERY_RETAINED_LIMIT")
    refused_confirm = _confirm(api, preview, headers, _request_id(6))
    assert (refused_confirm.status_code, refused_confirm.json()["code"]) == (507, "SYSTEM_RECOVERY_RETAINED_LIMIT")
    assert set(_requests(api, headers)) == {*request_ids, fifth}
    records = _requests(api, headers)
    assert records[victim["request_id"]]["protection_removed"] is False

    api.restart()
    headers = _login_as(api, TARGET_ADMIN, TARGET_PASSWORD)
    capability = api.client.get(BASE + "/capability", headers=headers).json()
    assert (capability["available"], capability["reason"], capability["retained_pairs"]) == (True, None, 4)
    records = _requests(api, headers)
    assert records[victim["request_id"]]["protection_removed"] is True
    control = SystemRecoveryControl(config)
    try:
        assert control.list_pair_removals()[0].removed_at is not None
    finally:
        control.close()
    assert all(not os.path.lexists(path) for path in victim_paths)
    usable = _preview(api, headers)
    assert usable.status_code == 200, usable.text
    usable_body = usable.json()
    assert usable_body["impact"]["replaced_protection"] == {"created_at": others[0]["created_at"]}
    sixth = _request_id(7)
    assert _confirm(api, usable_body, headers, sixth).status_code == 202
    assert api.app.state.recovery_coordinator.join(90)
    headers = _login_as(api, TARGET_ADMIN, TARGET_PASSWORD)
    assert _detail(api, headers, sixth).json()["phase"] == "completed"
    assert all(not os.path.lexists(path) for path in _pair_paths(config, others[0]))


def test_space_shortage_with_four_pairs_should_refuse_and_delete_nothing(
    api: _Application, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = api.case.config
    unrelated = _unrelated_file(api)
    headers, request_ids = _four_restores(api)
    pairs = _ordered_pairs(config)
    before = _snapshot_pairs(config, pairs)
    live_before = _live_hashes(config, unrelated)
    root = Path(config.system_backup_root)
    real_usage = shutil.disk_usage

    def usage(path: Any) -> Any:
        return SimpleNamespace(free=1000) if Path(path).is_relative_to(root) else real_usage(path)

    monkeypatch.setattr(shutil, "disk_usage", usage)
    refused = _preview(api, headers)
    assert refused.json()["code"] == "SYSTEM_RECOVERY_STORAGE_INVALID"
    assert refused.status_code != 200
    assert _ordered_pairs(config) == pairs
    assert _snapshot_pairs(config, pairs) == before
    assert _live_hashes(config, unrelated) == live_before
    assert len(_protections(api, headers)) == 4
    assert set(_requests(api, headers)) == set(request_ids)
    control = SystemRecoveryControl(config)
    try:
        assert control.list_pair_removals() == ()
    finally:
        control.close()


@pytest.mark.parametrize("outcome", ["completed", "rolled_back"])
def test_skipped_move_inside_savepoint_should_keep_service_open_and_repair_at_restart(
    api: _Application, monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    config = api.case.config
    headers, _request_ids = _four_restores(api)
    pairs = _ordered_pairs(config)
    victim, others = pairs[0], pairs[1:]
    victim_paths = _pair_paths(config, victim)
    fifth = _request_id(5)
    preview_response = _preview(api, headers)
    assert preview_response.status_code == 200, preview_response.text
    preview = preview_response.json()
    assert preview["impact"]["replaced_protection"] == {"created_at": victim["created_at"]}

    def failing_move(self: Any, connection: Any, pair_row: Any, requested_at: str) -> Any:
        raise sqlite3.OperationalError("injected move failure")

    with monkeypatch.context() as patch:
        patch.setattr(SystemRecoveryControl, "_move_pair_row_in", failing_move)
        if outcome == "rolled_back":
            real_switch = SystemRecoveryService._switch_resources

            def switch_then_fail(self: Any, *args: Any, **kwargs: Any) -> None:
                real_switch(self, *args, **kwargs)
                raise RuntimeError("synthetic failure after switch")

            patch.setattr(SystemRecoveryService, "_switch_resources", switch_then_fail)
        assert _confirm(api, preview, headers, fifth).status_code == 202
        assert api.app.state.recovery_coordinator.join(90)

    state = api.app.state.recovery_session.controller.snapshot()
    assert (state.state, state.admission_open) == ("normal", True)
    headers = _login_as(api, TARGET_ADMIN, TARGET_PASSWORD)
    detail = _detail(api, headers, fifth)
    assert (detail.status_code, detail.json()["phase"], detail.json()["outcome"]) == (200, outcome, outcome)
    assert len(_ordered_pairs(config)) == 5
    assert any(os.path.lexists(path) for path in victim_paths)
    control = SystemRecoveryControl(config)
    try:
        assert control.list_pair_removals() == ()
    finally:
        control.close()
    capability = api.client.get(BASE + "/capability", headers=headers).json()
    assert (capability["available"], capability["reason"], capability["retained_pairs"]) == (
        False,
        "retained_limit",
        5,
    )

    api.restart()
    headers = _login_as(api, TARGET_ADMIN, TARGET_PASSWORD)
    control = SystemRecoveryControl(config)
    try:
        removals = control.list_pair_removals()
        assert len(removals) == 1
        assert (removals[0].pair_id, removals[0].request_id) == (victim["pair_id"], victim["request_id"])
        assert removals[0].removed_at is not None
        assert control.count_retained_pairs() == 4
    finally:
        control.close()
    assert all(not os.path.lexists(path) for path in victim_paths)
    capability = api.client.get(BASE + "/capability", headers=headers).json()
    assert (capability["available"], capability["reason"], capability["retained_pairs"]) == (True, None, 4)
    usable = _preview(api, headers)
    assert usable.status_code == 200, usable.text
    assert usable.json()["impact"]["replaced_protection"] == {"created_at": others[0]["created_at"]}


def test_preview_and_confirm_should_bind_module_contract_version(
    api: _Application, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(routes, "CONTRACT_VERSION", "synthetic-next")
        response = _preview(api, api.admin)
        assert response.status_code == 200, response.text
        preview = response.json()
        assert preview["contract_digest"] == recovery_types.recovery_contract_digest(None, contract="synthetic-next")
        assert _confirm(api, preview, api.admin, _request_id(1)).status_code == 202
        assert api.app.state.recovery_coordinator.join(90)
    headers = _login_as(api, TARGET_ADMIN, TARGET_PASSWORD)
    detail = _detail(api, headers, _request_id(1))
    assert detail.status_code == 200 and detail.json()["phase"] == "completed"


def test_removed_ids_read_failure_after_start_should_be_unknown_and_restore_should_finish(
    api: _Application, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[bool] = []

    def failing_removed_ids(self: Any) -> frozenset[str]:
        calls.append(True)
        raise RuntimeError("synthetic removed ids failure")

    with monkeypatch.context() as patch:
        patch.setattr(SystemRecoveryControl, "removed_request_ids", failing_removed_ids)
        preview_response = _preview(api, api.admin)
        assert preview_response.status_code == 200, preview_response.text
        preview = preview_response.json()
        response = _confirm(api, preview, api.admin, _request_id(1))
        assert (response.status_code, response.json()["code"]) == (500, "SYSTEM_RECOVERY_OUTCOME_UNKNOWN")
    assert calls
    assert api.app.state.recovery_coordinator.join(90)
    headers = _login_as(api, TARGET_ADMIN, TARGET_PASSWORD)
    detail = _detail(api, headers, _request_id(1))
    assert (detail.status_code, detail.json()["phase"]) == (200, "completed")
