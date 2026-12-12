"""Policy saves use current-admin admission and only a per-test temporary file."""

from __future__ import annotations

import asyncio
import errno
import json
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any, Iterator
from unittest.mock import patch

import httpx
import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from src import config as cfg
from src.models.user import User
from src.routers import design_baselines as routes
from src.services.agent_state_service import compute_project_fingerprint
from src.services.design_revision_service import read_design_revision
from test_design_baselines import ArchiveApi, api, wal_api
from test_design_quick_cleanup_preview_api import _sql
from test_design_quick_history_api import _quick, history_api

pytestmark = pytest.mark.integration
PATH = "/api/admin/quick-history/policy"
POLICY = {"age": {"enabled": False, "days": 9}, "size": {"enabled": True, "bytes": 123456}}
PROBE = "policy-api-diagnostic-probe"


@pytest.fixture
def policy_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    path = tmp_path / "api-policy.yaml"
    path.write_text("app:\n  title: preserved\n", encoding="utf-8")
    monkeypatch.setattr(cfg, "CONFIG_FILE", path)
    cfg.get_config.cache_clear()
    yield path
    cfg.get_config.cache_clear()


@pytest.fixture
def policy_api(history_api: ArchiveApi, policy_file: Path, monkeypatch: pytest.MonkeyPatch) -> ArchiveApi:
    # ArchiveApi's fixed lambda must not hide real file publication/cache clearing.
    monkeypatch.setattr(routes, "get_config", cfg.get_config)
    return history_api


def _put(api: ArchiveApi, **kwargs: Any) -> httpx.Response:
    return api.client.put(PATH, headers=api.admin, json=deepcopy(POLICY), **kwargs)


def test_should_save_only_policy_return_exact_response_and_read_it_back(
    policy_api: ArchiveApi, policy_file: Path
) -> None:
    before = cfg.get_config()

    response = _put(policy_api)

    expected = {**POLICY, "interval_seconds": 300}
    assert response.status_code == 200 and response.json() == expected
    assert response.headers["Cache-Control"] == "no-store"
    assert policy_api.client.get(PATH, headers=policy_api.admin).json() == expected
    assert cfg.get_config() is not before
    assert "preserved" in policy_file.read_text()
    assert _put(policy_api).json() == expected


@pytest.mark.parametrize("identity,expected", [("anonymous", 401), ("agent", 401), ("owner", 403)])
def test_should_refuse_non_admin_saves_without_touching_file_or_cache(
    policy_api: ArchiveApi, policy_file: Path, identity: str, expected: int
) -> None:
    cached = cfg.get_config()
    before = (policy_file.read_bytes(), policy_file.stat().st_ino)
    headers = {} if identity == "anonymous" else policy_api.owner
    if identity == "agent":
        headers = {"Authorization": "Bearer " + "crfag_" + "not-a-browser-token"}

    response = policy_api.client.put(PATH, headers=headers, json=POLICY)

    assert response.status_code == expected and response.headers["Cache-Control"] == "no-store"
    if identity == "anonymous":
        assert response.headers["WWW-Authenticate"] == "Bearer"
    assert (policy_file.read_bytes(), policy_file.stat().st_ino) == before
    assert cfg.get_config() is cached


def _invalid_bodies() -> list[Any]:
    invalid: list[Any] = [{}, [], None, {"age": {}}, {"size": {}}, {"age": {}, "size": {}}]
    for rule, key in (("age", "enabled"), ("age", "days"), ("size", "enabled"), ("size", "bytes")):
        body = deepcopy(POLICY)
        del body[rule][key]
        invalid.append(body)
    for rule, key, value in (
        ("age", "days", True),
        ("age", "days", "9"),
        ("age", "days", 1.0),
        ("age", "days", 0),
        ("age", "days", 2**53),
        ("size", "bytes", False),
        ("size", "bytes", "123"),
        ("size", "bytes", 1.0),
        ("size", "bytes", 0),
        ("size", "bytes", 2**53),
        ("size", "bytes", None),
        ("age", "enabled", 1),
        ("size", "enabled", "true"),
        ("age", "days", None),
        ("age", PROBE, "unknown"),
        ("size", PROBE, "unknown"),
    ):
        body = deepcopy(POLICY)
        body[rule][key] = value
        invalid.append(body)
    for key in ("interval_seconds", "config", "path", "retry", "force", PROBE):
        invalid.append({**deepcopy(POLICY), key: PROBE})
    return invalid


@pytest.mark.parametrize("body", _invalid_bodies())
def test_should_reject_incomplete_open_or_coerced_input_with_safe_422(
    policy_api: ArchiveApi, policy_file: Path, body: Any
) -> None:
    cached = cfg.get_config()
    before = (policy_file.read_bytes(), policy_file.stat().st_ino)

    response = policy_api.client.put(PATH, headers=policy_api.admin, content=json.dumps(body))

    assert response.status_code == 422 and response.headers["Cache-Control"] == "no-store"
    assert PROBE not in response.text and str(policy_file) not in response.text
    assert (policy_file.read_bytes(), policy_file.stat().st_ino) == before
    assert cfg.get_config() is cached


@pytest.mark.parametrize("body", ["{", '{"age": ' + PROBE, '"' + PROBE + '"'])
def test_should_sanitize_malformed_json_and_nonobject_input(policy_api: ArchiveApi, body: str) -> None:
    response = policy_api.client.put(PATH, headers=policy_api.admin, content=body)
    assert response.status_code == 422 and response.headers["Cache-Control"] == "no-store"
    assert PROBE not in response.text


@pytest.mark.parametrize("scenario", ["invalid_utf8", "integer_parser_limit"])
@pytest.mark.parametrize("method,path", [("put", PATH), ("post", "/api/admin/projects/11/design-baselines")])
def test_should_refuse_decoder_failures_before_auth_without_exposing_or_saving_input(
    policy_api: ArchiveApi, policy_file: Path, scenario: str, method: str, path: str
) -> None:
    cached = cfg.get_config()
    before = (policy_file.read_bytes(), policy_file.stat().st_ino)
    body = b'{"x":"\xff"}'
    if scenario == "integer_parser_limit":
        limit = getattr(sys, "get_int_max_str_digits", lambda: 0)()
        if not 0 < limit < 60000:
            pytest.skip("A finite integer parser limit must fit within the request budget")
        body = b'{"x":' + b"9" * (limit + 1) + b"}"

    response = policy_api.client.request(method, path, content=body)

    assert response.status_code == 400 and response.headers["Cache-Control"] == "no-store"
    assert response.json() == {"detail": "There was an error parsing the body"}
    assert (policy_file.read_bytes(), policy_file.stat().st_ino) == before
    assert cfg.get_config() is cached


@pytest.mark.parametrize("query,expected", [("path=x", 422), ("x=1&x=2", 422), ("x=" + "z" * 4097, 413)])
def test_should_reject_query_overrides(policy_api: ArchiveApi, policy_file: Path, query: str, expected: int) -> None:
    before = policy_file.read_bytes()
    response = policy_api.client.put(PATH + "?" + query, headers=policy_api.admin, json=POLICY)
    assert response.status_code == expected and response.headers["Cache-Control"] == "no-store"
    assert policy_file.read_bytes() == before


@pytest.mark.parametrize("length,expected", [("65537", 413), ("-1", 400), ("not-a-length", 400)])
def test_should_bound_declared_put_length_before_auth(policy_api: ArchiveApi, length: str, expected: int) -> None:
    response = policy_api.client.put(PATH, headers={"Content-Length": length}, content=b"{}")
    assert response.status_code == expected and response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("size,expected", [(65536, 200), (65537, 413)])
def test_should_enforce_actual_streamed_bytes_without_content_length(
    policy_api: ArchiveApi, policy_file: Path, size: int, expected: int
) -> None:
    from main import app

    raw = json.dumps(POLICY).encode()
    before = policy_file.read_bytes()

    async def send() -> httpx.Response:
        async def chunks() -> Any:
            yield raw
            yield b" " * (size - len(raw))

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            return await client.put(PATH, headers=policy_api.admin, content=chunks())

    response = asyncio.run(send())
    assert response.status_code == expected and response.headers["Cache-Control"] == "no-store"
    if expected == 413:
        assert policy_file.read_bytes() == before


@pytest.mark.parametrize("method", ["post", "patch", "delete"])
def test_should_keep_unsupported_methods_closed(policy_api: ArchiveApi, method: str) -> None:
    response = policy_api.client.request(method, PATH, headers=policy_api.admin, json=POLICY)
    assert response.status_code == 405


@pytest.mark.parametrize("kind", ["config_invalid", "write_failed"])
def test_should_map_sanitized_file_errors_to_distinct_no_store_500(
    policy_api: ArchiveApi,
    policy_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    kind: str,
) -> None:
    cached = cfg.get_config()
    if kind == "config_invalid":
        policy_file.write_text("server:\n  port: " + PROBE + "\n", encoding="utf-8")
    else:
        monkeypatch.setattr(cfg.os, "replace", lambda *a: (_ for _ in ()).throw(OSError(errno.EIO, PROBE)))
    before = (policy_file.read_bytes(), policy_file.stat().st_ino)
    caplog.clear()

    response = _put(policy_api)

    code = "QUICK_POLICY_CONFIG_INVALID" if kind == "config_invalid" else "QUICK_POLICY_SAVE_FAILED"
    assert response.status_code == 500 and response.json()["code"] == code
    assert response.headers["Cache-Control"] == "no-store"
    assert PROBE not in response.text + caplog.text and str(policy_file) not in response.text
    assert (policy_file.read_bytes(), policy_file.stat().st_ino) == before
    assert cfg.get_config() is cached


@pytest.mark.parametrize("change,expected", [("role", 403), ("auth_version", 401)])
def test_should_reauthorize_in_a_fresh_global_wal_snapshot_before_any_save(
    wal_api: ArchiveApi, policy_file: Path, monkeypatch: pytest.MonkeyPatch, change: str, expected: int
) -> None:
    monkeypatch.setattr(routes, "get_config", cfg.get_config)
    cached = cfg.get_config()
    before = (policy_file.read_bytes(), policy_file.stat().st_ino)
    original = routes.access.begin_snapshot
    calls = 0

    def interleave(session: Session, *, write: bool) -> None:
        nonlocal calls
        calls += 1
        assert write is False
        if calls == 2:
            assert not session.in_transaction()
            with Session(wal_api.engine) as writer:
                values = {"is_admin": False} if change == "role" else {"auth_version": 1}
                writer.execute(update(User).where(User.id == 1).values(**values))
                writer.commit()
        original(session, write=write)

    monkeypatch.setattr(routes.access, "begin_snapshot", interleave)
    response = _put(wal_api)
    assert calls == 2 and response.status_code == expected
    assert response.headers["Cache-Control"] == "no-store"
    assert (policy_file.read_bytes(), policy_file.stat().st_ino) == before
    assert cfg.get_config() is cached


def test_should_save_with_no_db_mutation_revision_fingerprint_or_job_effect(policy_api: ArchiveApi) -> None:
    _quick(policy_api)
    with Session(policy_api.engine) as session:
        before = (read_design_revision(session, 11), compute_project_fingerprint(session, 11))
    with _sql(policy_api) as statements:
        response = _put(policy_api)
    with Session(policy_api.engine) as session:
        after = (read_design_revision(session, 11), compute_project_fingerprint(session, 11))

    assert response.status_code == 200 and before == after
    assert statements[0] == "begin"
    assert not any(
        sql.startswith(("insert", "update", "delete", "replace", "vacuum", "begin immediate")) for sql in statements
    )
    assert not any("design_quick_" in sql for sql in statements)
    assert not cfg._config_lock.locked()


@pytest.mark.parametrize("size", [{"enabled": False, "bytes": None}, {"enabled": False, "bytes": 2**53 - 1}])
def test_should_preserve_valid_inactive_size_and_exact_integer_limits(
    policy_api: ArchiveApi, size: dict[str, Any]
) -> None:
    body = {"age": {"enabled": True, "days": 2**53 - 1}, "size": size}
    response = policy_api.client.put(PATH, headers=policy_api.admin, json=body)
    assert response.status_code == 200 and response.json() == {**body, "interval_seconds": 300}


def test_should_authorize_before_dto_validation_but_not_claim_atomic_revocation(
    policy_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    response = policy_api.client.put(PATH, headers=policy_api.owner, json={})
    assert response.status_code == 403
