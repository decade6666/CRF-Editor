"""C6 S3b-3 restore route, receipt lookup/list, protection link and old-browser guards on init_db() schemas."""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import insert
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from main import app
from src.config import AppConfig
from src.database import get_plain_session
from src.models.design_quick import DesignRestoreRequest
from src.routers import design_baselines as routes
from src.services import design_baseline_state_service as baseline_state
from src.services.auth_service import create_access_token
from src.services.design_baseline_state_service import c6_heavy_slot, project_history_removal
from src.services.design_revision_service import REVISION_HEADER
from tests.restore_apply_helpers import (
    ADMIN,
    ADMIN_2,
    OTHER,
    OWNER,
    PROJECT,
    REQUEST,
    drifted_review,
    quick_rows,
    receipts,
    restore_db,
    review,
    revision,
    revision_tag,
    scalars,
    sql,
    state,
    stored_review,
)

pytestmark = pytest.mark.integration

APPLY = "/api/admin/projects/{project_id}/quick-history/{target}/restore"
RESTORES = "/api/admin/projects/{project_id}/quick-history/restores"
DETAIL = "/api/admin/projects/{project_id}/design-history/{record_id}"
APPLY_REFUSAL = "恢复确认请求格式不正确，请检查审阅编号、确认凭据和请求编号"
QUERY_REFUSAL = "历史查询参数无效，请检查分页或筛选范围"
READ_REFUSAL = "留档请求格式不正确，请检查编号、标签、备注和确认项"
UNKNOWN = {"detail": "恢复结果未确认；请刷新恢复记录查看是否已完成，不要自动重试", "code": "RESTORE_OUTCOME_UNKNOWN"}
CONTROL_LIMIT = 64 * 1024
SECOND = "fedcba9876543210" * 2
VALID = {"review_id": "a" * 32, "token": "b" * 64, "request_id": REQUEST}
ITEM_KEYS = ("request_id", "committed_at", "actor_username", "target", "resulting_revision", "retired_proposals")


@pytest.fixture(autouse=True)
def _short_manual_slot_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(baseline_state, "MANUAL_SLOT_WAIT_SECONDS", 0.05)


@dataclass(frozen=True)
class RestoreApi:
    client: Any
    engine: Engine
    admin: dict[str, str]
    admin_2: dict[str, str]
    owner: dict[str, str]


def _bearer(actor: tuple[int, str]) -> dict[str, str]:
    return {"Authorization": "Bearer " + create_access_token(actor[0], actor[1], 0)}


@pytest.fixture
def restore_api(restore_db: Engine, raw_client: Any, monkeypatch: pytest.MonkeyPatch) -> RestoreApi:
    """The routes over the seeded init_db() graph; restore_db migrates before the client patches config."""
    monkeypatch.setattr(routes, "get_config", AppConfig)
    return RestoreApi(raw_client, restore_db, _bearer(ADMIN), _bearer(ADMIN_2), _bearer(OWNER))


def _body(pinned: dict[str, str], request_id: str = REQUEST) -> dict[str, str]:
    return {"review_id": pinned["id"], "token": pinned["token"], "request_id": request_id}


def _apply(
    api: RestoreApi,
    target: str,
    body: dict[str, Any] | None = None,
    *,
    headers: dict[str, str] | None = None,
    project_id: int = PROJECT,
    **kwargs: Any,
) -> httpx.Response:
    if body is not None:
        kwargs["json"] = body
    url = APPLY.format(project_id=project_id, target=target)
    return api.client.post(url, headers=api.admin if headers is None else headers, **kwargs)


def _lookup(
    api: RestoreApi,
    request_id: str = REQUEST,
    *,
    headers: dict[str, str] | None = None,
    project_id: int = PROJECT,
    **kwargs: Any,
) -> httpx.Response:
    url = RESTORES.format(project_id=project_id) + "/" + request_id
    return api.client.get(url, headers=api.admin if headers is None else headers, **kwargs)


def _list(
    api: RestoreApi, *, headers: dict[str, str] | None = None, project_id: int = PROJECT, **kwargs: Any
) -> httpx.Response:
    url = RESTORES.format(project_id=project_id)
    return api.client.get(url, headers=api.admin if headers is None else headers, **kwargs)


def _route(
    api: RestoreApi,
    route: str,
    target: str,
    pinned: dict[str, str],
    *,
    headers: dict[str, str] | None = None,
    project_id: int = PROJECT,
) -> httpx.Response:
    if route == "apply":
        return _apply(api, target, _body(pinned), headers=headers, project_id=project_id)
    if route == "lookup":
        return _lookup(api, headers=headers, project_id=project_id)
    return _list(api, headers=headers, project_id=project_id)


def _restored(api: RestoreApi) -> tuple[str, dict[str, str], dict[str, Any]]:
    target, pinned = drifted_review(api.engine)
    response = _apply(api, target, _body(pinned))
    assert response.status_code == 200, response.text
    return target, pinned, response.json()


def _restored_back(api: RestoreApi) -> tuple[dict[str, Any], dict[str, Any]]:
    """A→B→A: ADMIN restores the drifted target, then ADMIN_2 restores ADMIN's protection with the same request id."""
    _target, _pinned, first = _restored(api)
    again = review(api.engine, first["protection"]["id"], actor=ADMIN_2)
    second = _apply(api, first["protection"]["id"], _body(again), headers=api.admin_2)
    assert second.status_code == 200, second.text
    return first, second.json()


def _item(receipt: dict[str, Any], *, retained: bool) -> dict[str, Any]:
    """The list projection of a committed receipt: no detail, the protection reduced to id and presence."""
    return {
        **{key: receipt[key] for key in ITEM_KEYS},
        "protection": {"id": receipt["protection"]["id"], "retained": retained},
    }


def _synthetic_receipts(engine: Engine, count: int, *, project_id: int = PROJECT) -> list[str]:
    """Bare committed rows whose protections were never kept; returns request ids in commit (receipt id) order.

    Neither the request ids (``index ^ 2``) nor the wall clock (stepping back on every even row) follow commit
    order, so only the receipt id can produce the contract's order.
    """
    started = datetime(2026, 12, 1, 8, 0, 0)
    rows = [
        {
            "project_id": project_id,
            "actor_user_id": ADMIN[0],
            "actor_username": ADMIN[1],
            "request_id": f"{index ^ 2:032x}",
            "input_hash": "1" * 64,
            "committed_at": started + timedelta(seconds=index if index % 2 else -index),
            "target_id": "a" * 32,
            "target_origin": "scheduled",
            "target_hash": "2" * 64,
            "protection_id": f"{index:032x}",
            "protection_hash": "3" * 64,
            "resulting_revision": f'"crf-design-v1:p{project_id}:{"b" * 32}:r{index}"',
            "retired_proposals": index % 3,
            "receipt_json": "{}",
        }
        for index in range(1, count + 1)
    ]
    with engine.begin() as connection:
        connection.execute(insert(DesignRestoreRequest.__table__), rows)
    return [row["request_id"] for row in rows]


@contextmanager
def _route_commits(engine: Engine, commit: Callable[[Callable[[], None]], None]) -> Iterator[list[str]]:
    """Route sessions whose COMMIT runs ``commit(original)``; every attempt is recorded."""
    attempts: list[str] = []
    previous = app.dependency_overrides[get_plain_session]

    def patched() -> Iterator[Session]:
        with Session(engine) as session:
            original = session.commit

            def recorded() -> None:
                attempts.append("commit")
                commit(original)

            session.commit = recorded  # type: ignore[method-assign]
            yield session

    app.dependency_overrides[get_plain_session] = patched
    try:
        yield attempts
    finally:
        app.dependency_overrides[get_plain_session] = previous


def _lost(_original: Callable[[], None]) -> None:
    raise OperationalError("COMMIT", {}, sqlite3.OperationalError("disk I/O error"))


def _committed_then_lost(original: Callable[[], None]) -> None:
    original()
    raise OperationalError("COMMIT", {}, sqlite3.OperationalError("disk I/O error"))


@pytest.mark.parametrize("route", ["apply", "lookup", "list"])
@pytest.mark.parametrize("identity,expected", [("anonymous", 401), ("agent", 401), ("owner", 403)])
def test_should_authorize_before_any_disclosure(
    restore_api: RestoreApi, route: str, identity: str, expected: int
) -> None:
    target, pinned = drifted_review(restore_api.engine)
    headers = {"anonymous": {}, "agent": {"Authorization": "Bearer crf_agent_synthetic"}, "owner": restore_api.owner}
    before = state(restore_api.engine)

    response = _route(restore_api, route, target, pinned, headers=headers[identity])

    assert response.status_code == expected
    assert "code" not in response.json()
    assert response.headers["Cache-Control"] == "no-store"
    assert state(restore_api.engine) == before


@pytest.mark.parametrize("route", ["apply", "lookup", "list"])
@pytest.mark.parametrize("recycled", [False, True])
def test_should_refuse_a_missing_or_recycled_project_after_authorization(
    restore_api: RestoreApi, route: str, recycled: bool
) -> None:
    target, pinned = drifted_review(restore_api.engine)
    if recycled:
        sql(restore_api.engine, "UPDATE project SET deleted_at=CURRENT_TIMESTAMP WHERE id=:id", id=OTHER)
    before = state(restore_api.engine)

    response = _route(restore_api, route, target, pinned, project_id=OTHER if recycled else 999)

    assert response.status_code == 404
    assert "code" not in response.json()
    assert response.headers["Cache-Control"] == "no-store"
    assert state(restore_api.engine) == before


@pytest.mark.parametrize(
    "kwargs",
    [
        {"json": {}},
        {"json": {**VALID, "confirm": True}},
        {"json": {"review_id": VALID["review_id"], "request_id": REQUEST}},
        {"json": {**VALID, "review_id": "A" * 32}},
        {"json": {**VALID, "review_id": "a" * 31}},
        {"json": {**VALID, "review_id": None}},
        {"json": {**VALID, "token": "b" * 63}},
        {"json": {**VALID, "token": "B" * 64}},
        {"json": {**VALID, "token": "g" * 64}},
        {"json": {**VALID, "request_id": "a" * 33}},
        {"json": {**VALID, "request_id": 1}},
        {"json": []},
        {"content": b"null"},
        {"content": b""},
        {"content": b"{"},
    ],
    ids=[
        "empty",
        "extra",
        "missing",
        "upper",
        "short",
        "null-id",
        "short-token",
        "upper-token",
        "nonhex-token",
        "long-request",
        "number",
        "array",
        "null",
        "no-body",
        "malformed",
    ],
)
def test_should_accept_only_the_closed_apply_body(restore_api: RestoreApi, kwargs: dict[str, Any]) -> None:
    target, _pinned = drifted_review(restore_api.engine)
    if "content" in kwargs:
        kwargs = {**kwargs, "headers": {**restore_api.admin, "Content-Type": "application/json"}}
    before = state(restore_api.engine)

    response = _apply(restore_api, target, **kwargs)

    assert response.status_code == 422
    assert response.json() == {"detail": APPLY_REFUSAL}
    assert response.headers["Cache-Control"] == "no-store"
    assert state(restore_api.engine) == before


@pytest.mark.parametrize("size,status", [(CONTROL_LIMIT, 200), (CONTROL_LIMIT + 1, 413)])
def test_should_cap_the_apply_body_at_the_64_kib_control_limit(restore_api: RestoreApi, size: int, status: int) -> None:
    target, pinned = drifted_review(restore_api.engine)
    content = json.dumps(_body(pinned)).encode("utf-8")
    headers = {**restore_api.admin, "Content-Type": "application/json"}

    response = _apply(restore_api, target, content=content + b" " * (size - len(content)), headers=headers)

    assert response.status_code == status, response.text
    assert response.headers["Cache-Control"] == "no-store"
    assert len(receipts(restore_api.engine)) == (1 if status == 200 else 0)
    if status == 413:
        assert response.json()["code"] == "BASELINE_LIMIT_EXCEEDED"
        assert stored_review(restore_api.engine, pinned["id"])["consumed_at"] is None


def test_should_refuse_an_overlong_snapshot_reference_as_a_malformed_request(restore_api: RestoreApi) -> None:
    _target, pinned = drifted_review(restore_api.engine)
    before = state(restore_api.engine)

    response = _apply(restore_api, "f" * 65, _body(pinned))

    assert (response.status_code, response.json()) == (422, {"detail": APPLY_REFUSAL})
    assert state(restore_api.engine) == before


def test_should_answer_one_review_404_for_every_unbound_confirmation(restore_api: RestoreApi) -> None:
    target, pinned = drifted_review(restore_api.engine)
    neighbour = target[:-1] + ("0" if target[-1] != "0" else "1")
    before = state(restore_api.engine)

    responses = [
        _apply(restore_api, target, {**_body(pinned), "token": "0" * 64}),
        _apply(restore_api, target, {**_body(pinned), "review_id": "0" * 32}),
        _apply(restore_api, target, _body(pinned), headers=restore_api.admin_2),
        _apply(restore_api, neighbour, _body(pinned)),
        _apply(restore_api, "c6-current", _body(pinned)),
        _apply(restore_api, "x", _body(pinned)),
    ]

    assert {response.status_code for response in responses} == {404}
    assert responses[0].json()["code"] == "RESTORE_REVIEW_NOT_FOUND"
    assert all(response.json() == responses[0].json() for response in responses)
    assert state(restore_api.engine) == before


@pytest.mark.parametrize("route", ["apply", "lookup"])
@pytest.mark.parametrize(
    "params,status,code",
    [({"retry": "1"}, 422, None), ({"x" * 4100: ""}, 413, "BASELINE_LIMIT_EXCEEDED")],
    ids=["any", "oversize"],
)
def test_should_refuse_any_query_on_the_apply_and_lookup_routes(
    restore_api: RestoreApi, route: str, params: dict[str, str], status: int, code: str | None
) -> None:
    target, pinned = drifted_review(restore_api.engine)
    before = state(restore_api.engine)

    if route == "apply":
        response = _apply(restore_api, target, _body(pinned), params=params)
    else:
        response = _lookup(restore_api, params=params)

    assert response.status_code == status
    if code is None:
        assert response.json() == {"detail": QUERY_REFUSAL}
    else:
        assert response.json()["code"] == code
    assert response.headers["Cache-Control"] == "no-store"
    assert state(restore_api.engine) == before


@pytest.mark.parametrize(
    "query,status,detail",
    [
        ("offset=0", 422, QUERY_REFUSAL),
        ("limit=1&limit=2", 422, QUERY_REFUSAL),
        ("limit=0", 422, READ_REFUSAL),
        ("limit=101", 422, READ_REFUSAL),
        ("before=0", 422, READ_REFUSAL),
        ("before=x", 422, READ_REFUSAL),
        (f"before={2**63}", 422, READ_REFUSAL),
        ("limit=1&" + "x" * 4100, 413, None),
    ],
    ids=["unknown", "duplicate", "zero", "over-100", "zero-cursor", "text-cursor", "int64-cursor", "oversize"],
)
def test_should_refuse_an_open_or_invalid_list_query(
    restore_api: RestoreApi, query: str, status: int, detail: str | None
) -> None:
    response = restore_api.client.get(RESTORES.format(project_id=PROJECT) + "?" + query, headers=restore_api.admin)

    assert response.status_code == status
    assert response.headers["Cache-Control"] == "no-store"
    if detail is None:
        assert response.json()["code"] == "BASELINE_LIMIT_EXCEEDED"
    else:
        assert response.json() == {"detail": detail}


def test_should_apply_through_the_route_and_return_the_committed_receipt(restore_api: RestoreApi) -> None:
    target, pinned = drifted_review(restore_api.engine)
    incarnation = revision(restore_api.engine)[0]

    response = _apply(restore_api, target, _body(pinned))

    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    assert REVISION_HEADER not in response.headers
    [row] = receipts(restore_api.engine)
    bound = stored_review(restore_api.engine, pinned["id"])
    assert response.json() == {
        "request_id": REQUEST,
        "committed_at": row["committed_at"].isoformat(timespec="microseconds") + "Z",
        "actor_username": ADMIN[1],
        "target": {"id": target, "origin": "scheduled", "content_hash": bound["target_hash"]},
        "protection": {"id": row["protection_id"], "content_hash": bound["current_hash"]},
        "resulting_revision": revision_tag(restore_api.engine),
        "retired_proposals": 0,
        "detail": json.loads(row["receipt_json"]),
    }
    assert bound["consumed_at"] is not None
    assert revision(restore_api.engine)[0] != incarnation
    assert scalars(restore_api.engine, "SELECT name FROM form WHERE id=501") == ["人口学"]


def test_should_replay_a_committed_request_without_applying_again(restore_api: RestoreApi) -> None:
    target, pinned, applied = _restored(restore_api)
    sql(restore_api.engine, "UPDATE form SET name='恢复后改名' WHERE id=501")
    history = quick_rows(restore_api.engine)

    replay = _apply(restore_api, target, _body(pinned))

    assert replay.status_code == 200
    assert replay.json() == applied
    assert replay.headers["Cache-Control"] == "no-store"
    assert len(receipts(restore_api.engine)) == 1
    assert quick_rows(restore_api.engine) == history
    assert scalars(restore_api.engine, "SELECT name FROM form WHERE id=501") == ["恢复后改名"]


def test_should_refuse_a_reused_request_id_with_another_input(restore_api: RestoreApi) -> None:
    _target, _pinned, applied = _restored(restore_api)
    protection = applied["protection"]["id"]
    again = review(restore_api.engine, protection)
    before = state(restore_api.engine)

    response = _apply(restore_api, protection, _body(again))

    assert (response.status_code, response.json()["code"]) == (409, "RESTORE_REQUEST_CONFLICT")
    assert state(restore_api.engine) == before


@pytest.mark.parametrize("hold", ["removal", "slot"])
def test_should_refuse_an_apply_while_the_project_or_slot_is_held(restore_api: RestoreApi, hold: str) -> None:
    target, pinned = drifted_review(restore_api.engine)
    before = state(restore_api.engine)
    held = project_history_removal(PROJECT) if hold == "removal" else c6_heavy_slot()

    with held:
        response = _apply(restore_api, target, _body(pinned))

    assert (response.status_code, response.json()["code"]) == (409, "BASELINE_BUSY")
    assert response.headers["Cache-Control"] == "no-store"
    assert state(restore_api.engine) == before


@pytest.mark.parametrize("durable", [False, True])
def test_should_leave_an_unknown_outcome_to_lookup_without_reapplying(restore_api: RestoreApi, durable: bool) -> None:
    target, pinned = drifted_review(restore_api.engine)

    with _route_commits(restore_api.engine, _committed_then_lost if durable else _lost) as attempts:
        response = _apply(restore_api, target, _body(pinned))
    lookup = _lookup(restore_api)

    assert (response.status_code, response.json()) == (500, UNKNOWN)
    assert response.headers["Cache-Control"] == "no-store"
    assert attempts == ["commit"]
    assert len(receipts(restore_api.engine)) == (1 if durable else 0)
    if durable:
        assert lookup.status_code == 200 and lookup.json()["request_id"] == REQUEST
    else:
        assert (lookup.status_code, lookup.json()["code"]) == (404, "RESTORE_REQUEST_NOT_FOUND")
        assert stored_review(restore_api.engine, pinned["id"])["consumed_at"] is None


def test_should_return_the_same_immutable_receipt_on_lookup(restore_api: RestoreApi) -> None:
    _target, _pinned, applied = _restored(restore_api)

    response = _lookup(restore_api)

    assert response.status_code == 200
    assert response.json() == applied
    assert response.headers["Cache-Control"] == "no-store"
    assert REVISION_HEADER not in response.headers


def test_should_bind_lookup_to_the_requesting_admin_and_project(restore_api: RestoreApi) -> None:
    _restored(restore_api)
    never = _lookup(restore_api, SECOND)

    others = [_lookup(restore_api, headers=restore_api.admin_2), _lookup(restore_api, project_id=OTHER)]

    assert (never.status_code, never.json()["code"]) == (404, "RESTORE_REQUEST_NOT_FOUND")
    assert never.headers["Cache-Control"] == "no-store"
    assert all(response.status_code == 404 and response.json() == never.json() for response in others)


@pytest.mark.parametrize("request_id", ["A" * 32, "a" * 31, "a" * 33, "g" * 32])
def test_should_refuse_a_malformed_request_id_on_lookup(restore_api: RestoreApi, request_id: str) -> None:
    response = _lookup(restore_api, request_id)

    assert (response.status_code, response.json()) == (422, {"detail": READ_REFUSAL})
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("route", ["lookup", "list"])
def test_should_answer_busy_while_an_apply_holds_the_project(restore_api: RestoreApi, route: str) -> None:
    target, pinned, _applied = _restored(restore_api)

    with project_history_removal(PROJECT):
        busy = _route(restore_api, route, target, pinned)
        hidden = _route(restore_api, route, target, pinned, headers=restore_api.owner)
    after = _route(restore_api, route, target, pinned)

    assert (busy.status_code, busy.json()["code"]) == (409, "BASELINE_BUSY")
    assert busy.headers["Cache-Control"] == "no-store"
    assert hidden.status_code == 403
    assert after.status_code == 200


def test_should_list_every_admins_receipts_newest_first(restore_api: RestoreApi) -> None:
    first, second = _restored_back(restore_api)

    listed = [_list(restore_api, headers=headers) for headers in (restore_api.admin, restore_api.admin_2)]
    mine = [_lookup(restore_api, headers=headers).json() for headers in (restore_api.admin, restore_api.admin_2)]

    expected = [_item(second, retained=True), _item(first, retained=True)]
    for response in listed:
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        assert response.json() == {"items": expected, "total": 2, "limit": 20, "next_before": None}
    assert [item["actor_username"] for item in expected] == [ADMIN_2[1], ADMIN[1]]
    assert all(item["committed_at"].endswith("Z") for item in expected)
    assert mine == [first, second]


def test_should_page_receipts_by_keyset_newest_first(restore_api: RestoreApi) -> None:
    oldest, middle, newest = _synthetic_receipts(restore_api.engine, 3)
    _synthetic_receipts(restore_api.engine, 1, project_id=OTHER)

    first = _list(restore_api, params={"limit": 2}).json()
    second = _list(restore_api, params={"limit": 2, "before": first["next_before"]}).json()
    exact = _list(restore_api, params={"limit": 3}).json()

    assert [item["request_id"] for item in first["items"]] == [newest, middle]
    assert [item["request_id"] for item in second["items"]] == [oldest]
    assert (first["total"], first["limit"], second["total"], second["next_before"]) == (3, 2, 3, None)
    assert isinstance(first["next_before"], int)
    assert [item["request_id"] for item in exact["items"]] == [newest, middle, oldest]
    assert exact["next_before"] is None
    assert all(item["protection"]["retained"] is False for item in first["items"] + second["items"])


def test_should_default_to_20_and_allow_at_most_100_receipts_per_page(restore_api: RestoreApi) -> None:
    requested = _synthetic_receipts(restore_api.engine, 101)

    default = _list(restore_api).json()
    widest = _list(restore_api, params={"limit": 100}).json()

    assert [item["request_id"] for item in default["items"]] == requested[::-1][:20]
    assert (default["limit"], default["total"]) == (20, 101)
    assert [item["request_id"] for item in widest["items"]] == requested[::-1][:100]
    assert widest["next_before"] is not None


def test_should_report_a_deleted_protection_and_keep_its_receipt(restore_api: RestoreApi) -> None:
    first, second = _restored_back(restore_api)
    sql(restore_api.engine, "DELETE FROM design_quick_snapshot WHERE id=:id", id=first["protection"]["id"])

    listed = _list(restore_api).json()["items"]
    lookup = _lookup(restore_api)

    assert listed == [_item(second, retained=True), _item(first, retained=False)]
    assert lookup.status_code == 200 and lookup.json() == first


def test_should_link_a_protection_detail_to_its_receipt(restore_api: RestoreApi) -> None:
    target, _pinned, applied = _restored(restore_api)

    linked = restore_api.client.get(
        DETAIL.format(project_id=PROJECT, record_id=applied["protection"]["id"]), headers=restore_api.admin
    )
    scheduled = restore_api.client.get(DETAIL.format(project_id=PROJECT, record_id=target), headers=restore_api.admin)

    assert linked.status_code == 200 and scheduled.status_code == 200
    assert linked.json()["origin"] == "restore_protection"
    assert linked.json()["restore_receipt"] == _item(applied, retained=True)
    assert scheduled.json()["restore_receipt"] is None


def test_should_refuse_pre_restore_tags_on_core_and_management_writers(restore_api: RestoreApi) -> None:
    target, pinned = drifted_review(restore_api.engine)
    loaded = restore_api.client.get(f"/api/projects/{PROJECT}/forms", headers=restore_api.owner)
    assert loaded.status_code == 200, loaded.text
    seed = loaded.headers[REVISION_HEADER]
    applied = _apply(restore_api, target, _body(pinned)).json()
    restored = state(restore_api.engine)
    stale = {**restore_api.owner, "If-Match": seed}

    core = restore_api.client.put("/api/forms/501", json={"name": "旧页面改名"}, headers=stale)
    management = restore_api.client.put("/api/units/101", json={"symbol": "g"}, headers=stale)

    assert seed.split(":")[2] != applied["resulting_revision"].split(":")[2]
    for response in (core, management):
        assert (response.status_code, response.json()["code"]) == (409, "STALE_STATE")
    assert state(restore_api.engine) == restored
    reloaded = restore_api.client.get(f"/api/projects/{PROJECT}/forms", headers=restore_api.owner)
    assert reloaded.headers[REVISION_HEADER] == applied["resulting_revision"]
    fresh = {**restore_api.owner, "If-Match": applied["resulting_revision"]}
    assert restore_api.client.put("/api/forms/501", json={"name": "恢复后新名称"}, headers=fresh).status_code == 200
    assert restore_api.client.put("/api/units/101", json={"symbol": "g"}, headers=fresh).status_code == 200


def test_should_add_no_route_log_line_and_never_log_or_echo_the_token(
    restore_api: RestoreApi, caplog: pytest.LogCaptureFixture
) -> None:
    target, pinned = drifted_review(restore_api.engine)

    with caplog.at_level(logging.DEBUG):
        responses = [_apply(restore_api, target, _body(pinned)), _lookup(restore_api), _list(restore_api)]

    names = [record.name for record in caplog.records]
    assert [response.status_code for response in responses] == [200, 200, 200]
    assert not {routes.__name__, "src.services.design_restore_receipt_service"} & set(names)
    assert names.count("src.services.design_restore_apply_service") == 1
    assert not any(pinned["token"] in record.getMessage() for record in caplog.records)
    assert not any(pinned["token"] in response.text for response in responses)
