from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from helpers import auth_headers, login_as
from src.services.await_drain import await_with_drain as _real_await_with_drain

_MAGIC_STUB = b"SQLite format 3\x00stub"

_IMPORT_ENDPOINTS = [
    pytest.param(
        "/api/projects/import/project-db",
        "src.routers.projects.ProjectDbImportService.import_single_project",
        id="project-db",
    ),
    pytest.param(
        "/api/projects/import/database-merge",
        "src.routers.projects.DatabaseMergeService.merge",
        id="database-merge",
    ),
    pytest.param(
        "/api/projects/import/auto",
        "src.routers.projects.DatabaseMergeService.merge",
        id="auto",
    ),
]


def _error_cases():
    return [
        pytest.param(
            lambda: ValueError("schema broken"),
            400,
            "IMPORT_SCHEMA_INCOMPATIBLE",
            "schema broken",
            id="value-error",
        ),
        pytest.param(
            lambda: sqlite3.DatabaseError("corrupt db"),
            400,
            "IMPORT_DATABASE_ERROR",
            "数据库 schema 不兼容: corrupt db",
            id="database-error",
        ),
        pytest.param(
            lambda: RuntimeError("boom"),
            500,
            "IMPORT_UNEXPECTED_ERROR",
            "导入失败: boom",
            id="unexpected-error",
        ),
    ]


@pytest.mark.parametrize("endpoint,target", _IMPORT_ENDPOINTS)
@pytest.mark.parametrize("exc_factory,expected_status,expected_code,expected_detail", _error_cases())
def test_import_endpoints_map_errors_and_remove_temp_file(
    client,
    monkeypatch,
    endpoint: str,
    target: str,
    exc_factory,
    expected_status: int,
    expected_code: str,
    expected_detail: str,
) -> None:
    token = login_as(client, "alice")
    seen_paths: list[Path] = []
    exc = exc_factory()

    def _raise(path_str, *_args, **_kwargs):
        path = Path(path_str)
        seen_paths.append(path)
        assert path.exists()
        raise exc

    drain_calls = []

    async def _spy(awaitable):
        drain_calls.append(awaitable)
        return await _real_await_with_drain(awaitable)

    monkeypatch.setattr(target, _raise)
    monkeypatch.setattr("src.routers.projects.await_with_drain", _spy)

    response = client.post(
        endpoint,
        files={"file": ("test.db", _MAGIC_STUB, "application/octet-stream")},
        headers=auth_headers(token),
    )

    assert response.status_code == expected_status, response.text
    assert response.json() == {"detail": expected_detail, "code": expected_code}
    assert len(seen_paths) == 1
    assert not seen_paths[0].exists()
    assert len(drain_calls) == 1
