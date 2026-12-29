"""B11: projected retained bytes must count every candidate not selected for removal."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from src.services import system_backup_retention as retention
from src.services import system_backup_storage as storage
from src.services.system_backup_types import SetDescriptor
from tests import test_system_backup_api as backup_api
from tests.test_system_backup_api import PREFIX, _store
from tests.test_system_backup_retention import _descriptor, _write_set

pytestmark = pytest.mark.integration
api = backup_api.api

CLEANUP_PREVIEW_KEYS = {
    "preview_id",
    "preview_hash",
    "expires_at",
    "catalog_generation",
    "eligible",
    "protected",
    "eligible_bytes",
    "projected_retained_bytes",
    "warnings",
}
POLICY_PREVIEW_KEYS = {"preview_id", "preview_hash", "expires_at", "current_generation", "policy", "cleanup"}
POLICY_CLEANUP_KEYS = {"eligible", "protected", "eligible_bytes", "projected_retained_bytes", "warnings"}
DEFAULT_POLICY_BODY = {
    "schedule": {"enabled": True, "time": "02:00"},
    "age": {"enabled": True, "days": 30},
    "size": {"enabled": False, "bytes": None},
}
SIZE_POLICY_BODY = {
    "schedule": {"enabled": True, "time": "02:00"},
    "age": {"enabled": False, "days": 30},
    "size": {"enabled": True, "bytes": 450},
}


def _utc_days_ago(days: int) -> str:
    moment = datetime.now(timezone.utc) - timedelta(days=days)
    return moment.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _register_set(
    api: Any,
    set_id: str,
    *,
    days_ago: int,
    byte_count: int,
    origin: str = "scheduled",
    usable: bool = True,
    write: bool = True,
) -> SetDescriptor:
    descriptor = _descriptor(set_id, origin=origin, captured=_utc_days_ago(days_ago), bytes_=byte_count, usable=usable)
    if write:
        _write_set(api.config, descriptor)
        blob = (storage.backup_root(api.config) / "sets" / set_id / "manifest.json").read_bytes()
        descriptor = replace(descriptor, manifest_sha256=hashlib.sha256(blob).hexdigest())
    store = _store(api.config)
    try:
        store.register_set(descriptor)
    finally:
        store.close()
    return descriptor


def _state(api: Any) -> tuple[list[tuple], dict[str, bool], object, list[tuple[str, str]]]:
    store = _store(api.config)
    try:
        descriptors = retention._catalog_scan(store)
        pins = {item.set_id: store.is_pinned(item.set_id) for item in descriptors}
        policy = store.get_policy()
    finally:
        store.close()
    root = storage.backup_root(api.config) / "sets"
    files: list[tuple[str, str]] = []
    if root.exists():
        for path in sorted(root.rglob("*")):
            if path.is_file():
                files.append((str(path.relative_to(root)), hashlib.sha256(path.read_bytes()).hexdigest()))
    snapshot = [
        (item.set_id, item.origin, item.captured_at, item.byte_count, item.usable, item.manifest_sha256)
        for item in descriptors
    ]
    return snapshot, pins, policy, files


def _save_policy(api: Any, policy_body: dict) -> None:
    generation = api.client.get(PREFIX + "/policy", headers=api.admin).json()["generation"]
    preview = api.client.post(
        PREFIX + "/policy/preview",
        headers=api.admin,
        json={"expected_generation": generation, "policy": policy_body},
    )
    assert preview.status_code == 200
    saved = api.client.put(
        PREFIX + "/policy",
        headers=api.admin,
        json={
            "expected_generation": generation,
            "policy": policy_body,
            "preview_id": preview.json()["preview_id"],
            "preview_hash": preview.json()["preview_hash"],
            "confirmed": True,
        },
    )
    assert saved.status_code == 200


def _both_previews(api: Any, policy_body: dict) -> tuple[dict, dict]:
    before = _state(api)
    cleanup_response = api.client.post(PREFIX + "/cleanup/preview", headers=api.admin, json={})
    assert cleanup_response.status_code == 200
    generation = api.client.get(PREFIX + "/policy", headers=api.admin).json()["generation"]
    policy_response = api.client.post(
        PREFIX + "/policy/preview",
        headers=api.admin,
        json={"expected_generation": generation, "policy": policy_body},
    )
    assert policy_response.status_code == 200
    assert _state(api) == before
    cleanup = cleanup_response.json()
    body = policy_response.json()
    assert set(cleanup) == CLEANUP_PREVIEW_KEYS
    assert set(body) == POLICY_PREVIEW_KEYS
    assert set(body["cleanup"]) == POLICY_CLEANUP_KEYS
    return cleanup, body["cleanup"]


def _assert_projection(
    cleanup: dict,
    impact: dict,
    *,
    eligible: list[tuple[str, int]],
    protected_reasons: dict[str, set[str]],
    eligible_bytes: int,
    projected: int,
    total: int,
) -> None:
    assert cleanup["eligible"] == [{"id": set_id, "byte_count": size} for set_id, size in eligible]
    protected_ids = [item["id"] for item in cleanup["protected"]]
    assert len(protected_ids) == len(set(protected_ids))
    assert set(protected_ids) == set(protected_reasons)
    assert {item["id"]: set(item["reasons"]) for item in cleanup["protected"]} == protected_reasons
    assert cleanup["eligible_bytes"] == eligible_bytes
    assert cleanup["projected_retained_bytes"] == projected
    assert cleanup["projected_retained_bytes"] + cleanup["eligible_bytes"] == total
    assert impact["eligible"] == len(eligible)
    assert impact["protected"] == len(protected_reasons)
    assert impact["eligible_bytes"] == eligible_bytes
    assert impact["projected_retained_bytes"] == projected
    assert impact["projected_retained_bytes"] + impact["eligible_bytes"] == total
    assert cleanup["warnings"] == []
    assert impact["warnings"] == []


@pytest.mark.parametrize("scenario", ["none", "partial", "all"])
def test_should_project_every_retained_candidate_on_both_preview_endpoints(api: Any, scenario: str) -> None:
    if scenario == "none":
        _register_set(api, "1" * 32, days_ago=10, byte_count=100)
        _register_set(api, "2" * 32, days_ago=0, byte_count=200)
        policy_body = DEFAULT_POLICY_BODY
        expected = {
            "eligible": [],
            "protected_reasons": {"2" * 32: {"最近可用备份"}},
            "eligible_bytes": 0,
            "projected": 300,
            "total": 300,
        }
    elif scenario == "partial":
        _register_set(api, "1" * 32, days_ago=10, byte_count=100)
        _register_set(api, "2" * 32, days_ago=8, byte_count=200)
        _register_set(api, "3" * 32, days_ago=5, byte_count=300)
        _register_set(api, "4" * 32, days_ago=0, byte_count=400)
        policy_body = SIZE_POLICY_BODY
        _save_policy(api, policy_body)
        expected = {
            "eligible": [("1" * 32, 100), ("2" * 32, 200)],
            "protected_reasons": {"4" * 32: {"最近可用备份"}},
            "eligible_bytes": 300,
            "projected": 700,
            "total": 1000,
        }
    else:
        _register_set(api, "1" * 32, days_ago=40, byte_count=100)
        _register_set(api, "2" * 32, days_ago=35, byte_count=200)
        _register_set(api, "3" * 32, days_ago=50, byte_count=50, origin="manual")
        _register_set(api, "4" * 32, days_ago=0, byte_count=400)
        policy_body = DEFAULT_POLICY_BODY
        expected = {
            "eligible": [("1" * 32, 100), ("2" * 32, 200)],
            "protected_reasons": {"3" * 32: {"手动备份"}, "4" * 32: {"最近可用备份"}},
            "eligible_bytes": 300,
            "projected": 450,
            "total": 750,
        }
    cleanup, impact = _both_previews(api, policy_body)
    _assert_projection(cleanup, impact, **expected)


@pytest.mark.parametrize(
    ("target", "expected_eligible", "expected_protected", "projected"),
    [
        pytest.param("1" * 32, [("1" * 32, 100)], {"4" * 32, "5" * 32}, 950, id="scheduled"),
        pytest.param("5" * 32, [("5" * 32, 50)], {"4" * 32, "5" * 32}, 1000, id="manual-overlap"),
        pytest.param("4" * 32, [], {"4" * 32, "5" * 32}, 1050, id="latest-blocked"),
    ],
)
def test_should_project_every_retained_candidate_for_explicit_delete_overlap(
    api: Any,
    target: str,
    expected_eligible: list[tuple[str, int]],
    expected_protected: set[str],
    projected: int,
) -> None:
    _register_set(api, "1" * 32, days_ago=40, byte_count=100)
    _register_set(api, "2" * 32, days_ago=35, byte_count=200)
    _register_set(api, "3" * 32, days_ago=20, byte_count=300)
    _register_set(api, "4" * 32, days_ago=0, byte_count=400)
    _register_set(api, "5" * 32, days_ago=50, byte_count=50, origin="manual")
    before = _state(api)
    response = api.client.post(PREFIX + f"/sets/{target}/delete/preview", headers=api.admin, json={})
    assert response.status_code == 200
    assert _state(api) == before
    payload = response.json()
    assert set(payload) == CLEANUP_PREVIEW_KEYS
    assert payload["eligible"] == [{"id": set_id, "byte_count": size} for set_id, size in expected_eligible]
    assert {item["id"] for item in payload["protected"]} == expected_protected
    assert payload["eligible_bytes"] == sum(size for _, size in expected_eligible)
    assert payload["projected_retained_bytes"] == projected
    assert payload["projected_retained_bytes"] + payload["eligible_bytes"] == 1050
    assert payload["warnings"] == []


def test_should_report_zero_retained_bytes_for_an_empty_catalog_on_both_previews(api: Any) -> None:
    cleanup, impact = _both_previews(api, DEFAULT_POLICY_BODY)
    assert cleanup["eligible"] == [] and cleanup["protected"] == []
    assert cleanup["eligible_bytes"] == 0 and cleanup["projected_retained_bytes"] == 0
    assert cleanup["warnings"] == []
    assert impact == {
        "eligible": 0,
        "protected": 0,
        "eligible_bytes": 0,
        "projected_retained_bytes": 0,
        "warnings": [],
    }


def test_should_count_every_candidate_when_no_safe_point_can_be_proven(api: Any) -> None:
    _register_set(api, "1" * 32, days_ago=40, byte_count=100, write=False)
    _register_set(api, "2" * 32, days_ago=0, byte_count=200, write=False)
    before = _state(api)
    cleanup_response = api.client.post(PREFIX + "/cleanup/preview", headers=api.admin, json={})
    assert cleanup_response.status_code == 200
    cleanup = cleanup_response.json()
    assert set(cleanup) == CLEANUP_PREVIEW_KEYS
    assert cleanup["eligible"] == []
    assert {item["id"] for item in cleanup["protected"]} == {"1" * 32, "2" * 32}
    assert cleanup["eligible_bytes"] == 0
    assert cleanup["projected_retained_bytes"] == 300
    codes = {item["code"] for item in cleanup["warnings"]}
    assert {"SYSTEM_BACKUP_NO_SAFE_POINT", "SYSTEM_BACKUP_INTEGRITY_FAILED"} <= codes

    generation = api.client.get(PREFIX + "/policy", headers=api.admin).json()["generation"]
    policy_response = api.client.post(
        PREFIX + "/policy/preview",
        headers=api.admin,
        json={"expected_generation": generation, "policy": DEFAULT_POLICY_BODY},
    )
    assert policy_response.status_code == 200
    impact = policy_response.json()["cleanup"]
    assert impact == {
        "eligible": 1,
        "protected": 1,
        "eligible_bytes": 100,
        "projected_retained_bytes": 200,
        "warnings": [],
    }
    assert impact["projected_retained_bytes"] + impact["eligible_bytes"] == 300
    assert _state(api) == before
