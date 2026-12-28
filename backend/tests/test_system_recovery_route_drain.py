"""Real route/middleware native-cancellation drain tests for the B supplement.

These tests drive real FastAPI routers through the real maintenance admission
middleware and real Starlette threadpool workers, stubbing only service/I/O
boundaries (parsing, screenshot conversion, cleanup, Agent DB execution).
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from types import SimpleNamespace
from typing import Any

import anyio.to_thread
import pytest
from fastapi import FastAPI

from src.agent_dependencies import get_agent_engine
from src.database import get_session
from src.dependencies import get_current_user, require_admin
from src.routers import agent_tools, import_docx
from src.services import system_maintenance as maintenance
from src.services.docx_import_service import DocxImportService
from src.services.docx_screenshot_service import DocxScreenshotService

pytestmark = pytest.mark.integration

TEMP_ID = "a" * 32


def _scope(
    method: str,
    path: str,
    *,
    headers: list[tuple[bytes, bytes]] | None = None,
    query_string: bytes = b"",
) -> dict[str, Any]:
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": query_string,
        "root_path": "",
        "headers": [(b"host", b"testserver")] + list(headers or []),
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }


def _json_headers(body: bytes) -> list[tuple[bytes, bytes]]:
    return [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
    ]


def _multipart_docx() -> tuple[bytes, list[tuple[bytes, bytes]]]:
    boundary = "----crf-synthetic-boundary"
    body = (
        (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="file"; filename="sample.docx"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode("utf-8")
        + b"PK\x03\x04synthetic"
        + f"\r\n--{boundary}--\r\n".encode("utf-8")
    )
    headers = [
        (b"content-type", f"multipart/form-data; boundary={boundary}".encode("ascii")),
        (b"content-length", str(len(body)).encode("ascii")),
    ]
    return body, headers


def _response_parts(sent: list[dict[str, Any]]) -> tuple[int, dict[str, str], bytes]:
    start = next(message for message in sent if message["type"] == "http.response.start")
    headers = {key.decode("latin-1").lower(): value.decode("latin-1") for key, value in start["headers"]}
    body = b"".join(message.get("body", b"") for message in sent if message["type"] == "http.response.body")
    return start["status"], headers, body


async def _invoke(app: FastAPI, scope: dict[str, Any], body: bytes = b"") -> tuple[int, dict[str, str], bytes]:
    sent: list[dict[str, Any]] = []
    delivered = False

    async def receive() -> dict[str, Any]:
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    await app(scope, receive, send)
    return _response_parts(sent)


async def _wait_event(event: threading.Event, *, timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while not event.is_set():
        if time.monotonic() > deadline:
            raise AssertionError("synthetic worker did not reach expected state")
        await asyncio.sleep(0.005)


async def _wait_children(controller: maintenance.MaintenanceController, minimum: int, *, timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while controller.snapshot().active_children < minimum:
        if time.monotonic() > deadline:
            raise AssertionError("expected drain child ticket did not open")
        await asyncio.sleep(0.005)


async def _assert_cancelled(task: asyncio.Task[Any]) -> None:
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=5.0)


def _build_import_app(*, events: list[str] | None = None) -> FastAPI:
    app = FastAPI()

    async def fake_user() -> Any:
        return SimpleNamespace(id=7, is_admin=True)

    async def fake_admin() -> Any:
        return SimpleNamespace(id=7, is_admin=True)

    async def fake_session() -> Any:
        if events is not None:
            events.append("session_open")
        try:
            yield SimpleNamespace()
        finally:
            if events is not None:
                events.append("session_closed")

    app.dependency_overrides[get_current_user] = fake_user
    app.dependency_overrides[require_admin] = fake_admin
    app.dependency_overrides[get_session] = fake_session
    app.include_router(import_docx.router, prefix="/api")
    app.add_middleware(maintenance.MaintenanceAdmissionMiddleware)
    return app


def _build_agent_app() -> FastAPI:
    app = FastAPI()
    sentinel_engine = object()

    async def fake_engine() -> Any:
        yield sentinel_engine

    app.dependency_overrides[get_agent_engine] = fake_engine
    app.include_router(agent_tools.router, prefix="/api")
    app.add_middleware(maintenance.MaintenanceAdmissionMiddleware)
    return app


def _patch_import_boundaries(monkeypatch: pytest.MonkeyPatch, events: list[str]) -> None:
    monkeypatch.setattr(import_docx, "limit_import_action", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        import_docx,
        "verify_project_owner",
        lambda *args, **kwargs: SimpleNamespace(db_type=None),
    )

    async def fake_stream_upload(file: Any, dest: Any, **kwargs: Any) -> None:
        events.append("upload_streamed")

    monkeypatch.setattr(import_docx, "stream_upload_to_file", fake_stream_upload)
    monkeypatch.setattr(
        DocxImportService,
        "discard_upload",
        lambda temp_id: events.append("upload_discarded"),
    )
    monkeypatch.setattr(
        DocxImportService,
        "get_owned_temp_path",
        lambda *args, **kwargs: "/synthetic/doc.docx",
    )


def _install_and_run(controller: maintenance.MaintenanceController, scenario: Any) -> None:
    with maintenance.install_controller(controller):
        asyncio.run(scenario())


def test_preview_cancellation_should_drain_parse_worker_before_discard_and_session_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = maintenance.MaintenanceController()
    events: list[str] = []
    started = threading.Event()
    release = threading.Event()
    calls = {"parse": 0}

    def blocking_parse(file_path: str, *, allow_multiselect: bool = True) -> list[dict[str, Any]]:
        calls["parse"] += 1
        started.set()
        assert release.wait(timeout=5.0)
        events.append("worker_finished")
        return [{"name": "表单A", "fields": [{"label": "字段1", "field_type": "文本"}]}]

    _patch_import_boundaries(monkeypatch, events)
    monkeypatch.setattr(DocxImportService, "parse_full", blocking_parse)
    app = _build_import_app(events=events)
    body, headers = _multipart_docx()
    scope = _scope("POST", "/api/projects/1/import-docx/preview", headers=headers)

    async def scenario() -> None:
        task = asyncio.create_task(_invoke(app, scope, body))
        try:
            await _wait_event(started)
            assert calls["parse"] == 1
            snapshot = controller.snapshot()
            assert snapshot.active_ordinary >= 2
            assert snapshot.active_children >= 1
            assert controller.wait_for_quiescence(0.05).timed_out is True
            assert "upload_discarded" not in events
            assert "session_closed" not in events
            task.cancel()
            await asyncio.sleep(0.05)
            assert task.done() is False
            task.cancel()
            await asyncio.sleep(0.05)
            assert task.done() is False
            assert "upload_discarded" not in events
            assert "session_closed" not in events
            release.set()
            await _assert_cancelled(task)
        finally:
            release.set()
        assert calls["parse"] == 1
        assert events.count("upload_discarded") == 1
        assert events.index("worker_finished") < events.index("upload_discarded") < events.index("session_closed")
        assert controller.wait_for_quiescence(1.0).drained is True

    _install_and_run(controller, scenario)


def test_preview_screenshot_start_cancellation_should_drain_worker_before_discard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = maintenance.MaintenanceController()
    events: list[str] = []
    started = threading.Event()
    release = threading.Event()
    calls = {"start": 0}

    monkeypatch.setattr(
        DocxImportService,
        "parse_full",
        lambda file_path, **kwargs: [{"name": "表单A", "fields": [{"label": "字段1", "field_type": "文本"}]}],
    )

    def blocking_start(temp_id: str, docx_path: str, forms_data: Any = None) -> Any:
        calls["start"] += 1
        started.set()
        assert release.wait(timeout=5.0)
        events.append("worker_finished")
        return SimpleNamespace(status="running")

    _patch_import_boundaries(monkeypatch, events)
    monkeypatch.setattr(DocxScreenshotService, "start", blocking_start)
    app = _build_import_app(events=events)
    body, headers = _multipart_docx()
    scope = _scope("POST", "/api/projects/1/import-docx/preview", headers=headers)

    async def scenario() -> None:
        task = asyncio.create_task(_invoke(app, scope, body))
        try:
            await _wait_event(started)
            assert calls["start"] == 1
            assert controller.snapshot().active_children >= 1
            assert controller.wait_for_quiescence(0.05).timed_out is True
            task.cancel()
            await asyncio.sleep(0.05)
            assert task.done() is False
            assert "upload_discarded" not in events
            release.set()
            await _assert_cancelled(task)
        finally:
            release.set()
        assert calls["start"] == 1
        assert events.count("upload_discarded") == 1
        assert events.index("worker_finished") < events.index("upload_discarded") < events.index("session_closed")
        assert controller.wait_for_quiescence(1.0).drained is True

    _install_and_run(controller, scenario)


def test_preview_parse_failure_should_keep_400_mapping_and_discard_upload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = maintenance.MaintenanceController()
    events: list[str] = []

    def failing_parse(file_path: str, *, allow_multiselect: bool = True) -> list[dict[str, Any]]:
        raise ValueError("synthetic parse failure")

    _patch_import_boundaries(monkeypatch, events)
    monkeypatch.setattr(DocxImportService, "parse_full", failing_parse)
    app = _build_import_app(events=events)
    body, headers = _multipart_docx()
    scope = _scope("POST", "/api/projects/1/import-docx/preview", headers=headers)

    async def scenario() -> None:
        status, response_headers, response_body = await _invoke(app, scope, body)
        assert status == 400
        assert json.loads(response_body) == {"detail": "Word文档解析失败，请检查文件格式是否正确"}
        assert response_headers["content-type"].startswith("application/json")
        assert "upload_discarded" in events
        assert controller.wait_for_quiescence(1.0).drained is True

    _install_and_run(controller, scenario)


def test_start_screenshot_parse_cancellation_should_drain_worker_without_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = maintenance.MaintenanceController()
    events: list[str] = []
    started = threading.Event()
    release = threading.Event()
    calls = {"parse": 0, "start": 0}

    def blocking_parse(file_path: str, *, allow_multiselect: bool = True) -> list[dict[str, Any]]:
        calls["parse"] += 1
        started.set()
        assert release.wait(timeout=5.0)
        return [{"name": "表单A", "fields": [{"label": "字段1", "field_type": "文本"}]}]

    def fake_start(temp_id: str, docx_path: str, forms_data: Any = None) -> Any:
        calls["start"] += 1
        return SimpleNamespace(status="running")

    _patch_import_boundaries(monkeypatch, events)
    monkeypatch.setattr(DocxImportService, "parse_full", blocking_parse)
    monkeypatch.setattr(DocxScreenshotService, "start", fake_start)
    app = _build_import_app(events=events)
    body = json.dumps({"form_names": ["表单A"]}).encode("utf-8")
    scope = _scope(
        "POST",
        f"/api/projects/1/import-docx/{TEMP_ID}/screenshots/start",
        headers=_json_headers(body),
    )

    async def scenario() -> None:
        task = asyncio.create_task(_invoke(app, scope, body))
        try:
            await _wait_event(started)
            assert controller.snapshot().active_children >= 1
            assert controller.wait_for_quiescence(0.05).timed_out is True
            task.cancel()
            await asyncio.sleep(0.05)
            assert task.done() is False
            task.cancel()
            await asyncio.sleep(0.05)
            assert task.done() is False
            release.set()
            await _assert_cancelled(task)
        finally:
            release.set()
        assert calls == {"parse": 1, "start": 0}
        assert controller.wait_for_quiescence(1.0).drained is True

    _install_and_run(controller, scenario)


def test_start_screenshot_parse_failure_should_keep_fallback_and_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = maintenance.MaintenanceController()
    events: list[str] = []
    calls: list[Any] = []

    def failing_parse(file_path: str, *, allow_multiselect: bool = True) -> list[dict[str, Any]]:
        calls.append(("parse", file_path))
        raise RuntimeError("synthetic parse failure")

    def fake_start(temp_id: str, docx_path: str, forms_data: Any = None) -> Any:
        calls.append(("start", temp_id, forms_data))
        return SimpleNamespace(status="running")

    _patch_import_boundaries(monkeypatch, events)
    monkeypatch.setattr(DocxImportService, "parse_full", failing_parse)
    monkeypatch.setattr(DocxScreenshotService, "start", fake_start)
    app = _build_import_app(events=events)
    body = json.dumps({"form_names": ["表单A"]}).encode("utf-8")
    scope = _scope(
        "POST",
        f"/api/projects/1/import-docx/{TEMP_ID}/screenshots/start",
        headers=_json_headers(body),
    )

    async def scenario() -> None:
        status, headers, response_body = await _invoke(app, scope, body)
        assert status == 200
        assert headers["content-type"].startswith("application/json")
        assert json.loads(response_body) == {"status": "running"}
        assert calls == [
            ("parse", "/synthetic/doc.docx"),
            ("start", TEMP_ID, [{"name": "表单A", "fields": []}]),
        ]
        assert controller.wait_for_quiescence(1.0).drained is True

    _install_and_run(controller, scenario)


def test_start_screenshot_should_keep_screenshot_child_owned_through_parent_release(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    controller = maintenance.MaintenanceController()
    events: list[str] = []
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    calls = {"run": 0}
    observed: dict[str, Any] = {}

    monkeypatch.setattr(DocxScreenshotService, "BASE_DIR", str(tmp_path / "screenshots"))

    @classmethod
    def blocking_run(cls: Any, temp_id: str, docx_path: str, task: Any, forms_snapshot: Any) -> None:
        calls["run"] += 1
        observed["ticket"] = maintenance.current_ticket()
        started.set()
        try:
            assert release.wait(timeout=5.0)
        finally:
            finished.set()
            task.status = "done"

    monkeypatch.setattr(DocxScreenshotService, "_run", blocking_run)
    _patch_import_boundaries(monkeypatch, events)
    app = _build_import_app(events=events)
    body = json.dumps({"forms_data": [{"name": "A", "fields": []}]}).encode("utf-8")
    scope = _scope(
        "POST",
        f"/api/projects/1/import-docx/{TEMP_ID}/screenshots/start",
        headers=_json_headers(body),
    )

    async def scenario() -> None:
        task = asyncio.create_task(_invoke(app, scope, body))
        try:
            await _wait_event(started)
            status, headers, response_body = await asyncio.wait_for(task, timeout=5.0)
            assert status == 200
            assert headers["content-type"].startswith("application/json")
            assert json.loads(response_body) == {"status": "starting"}
            assert calls["run"] == 1
            ticket = observed["ticket"]
            assert ticket is not None and ticket.kind == "screenshot_thread"
            snapshot = controller.snapshot()
            assert snapshot.active_children == 1
            assert snapshot.live_workers >= 1
            assert controller.wait_for_quiescence(0.05).timed_out is True
            release.set()
            await _wait_event(finished)
            while controller.snapshot().active_tickets != 0:
                await asyncio.sleep(0.005)
        finally:
            release.set()
        assert controller.wait_for_quiescence(1.0).drained is True

    try:
        _install_and_run(controller, scenario)
    finally:
        DocxScreenshotService.remove_task(TEMP_ID)


def test_cleanup_route_should_keep_response_envelope_and_run_worker_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = maintenance.MaintenanceController()
    calls: list[int] = []

    def fake_cleanup(days: int = 7) -> dict[str, int]:
        calls.append(days)
        return {"deleted_count": 2, "freed_bytes": 3 * 1024 * 1024}

    monkeypatch.setattr(DocxScreenshotService, "cleanup_old_caches", fake_cleanup)
    app = _build_import_app()
    scope = _scope("POST", "/api/admin/cleanup-screenshots", query_string=b"days=5")

    async def scenario() -> None:
        status, headers, response_body = await _invoke(app, scope)
        assert status == 200
        assert headers["content-type"].startswith("application/json")
        assert json.loads(response_body) == {"deleted_count": 2, "freed_bytes": 3145728, "freed_mb": 3.0}
        assert calls == [5]
        assert controller.wait_for_quiescence(1.0).drained is True

    _install_and_run(controller, scenario)


def test_cleanup_route_cancellation_should_drain_running_worker_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = maintenance.MaintenanceController()
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    calls: list[int] = []

    def blocking_cleanup(days: int = 7) -> dict[str, int]:
        calls.append(days)
        started.set()
        try:
            assert release.wait(timeout=5.0)
        finally:
            finished.set()
        return {"deleted_count": 0, "freed_bytes": 0}

    monkeypatch.setattr(DocxScreenshotService, "cleanup_old_caches", blocking_cleanup)
    app = _build_import_app()
    scope = _scope("POST", "/api/admin/cleanup-screenshots", query_string=b"days=7")

    async def scenario() -> None:
        task = asyncio.create_task(_invoke(app, scope))
        try:
            await _wait_event(started)
            assert controller.snapshot().active_children >= 1
            assert controller.wait_for_quiescence(0.05).timed_out is True
            task.cancel()
            await asyncio.sleep(0.05)
            assert task.done() is False
            task.cancel()
            await asyncio.sleep(0.05)
            assert task.done() is False
            assert finished.is_set() is False
            release.set()
            await _assert_cancelled(task)
        finally:
            release.set()
        assert finished.is_set() is True
        assert calls == [7]
        assert controller.wait_for_quiescence(1.0).drained is True

    _install_and_run(controller, scenario)


def test_cleanup_route_cancellation_while_worker_queued_should_wait_for_real_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = maintenance.MaintenanceController()
    calls: list[int] = []

    def fake_cleanup(days: int = 7) -> dict[str, int]:
        calls.append(days)
        return {"deleted_count": 1, "freed_bytes": 0}

    monkeypatch.setattr(DocxScreenshotService, "cleanup_old_caches", fake_cleanup)
    app = _build_import_app()
    scope = _scope("POST", "/api/admin/cleanup-screenshots", query_string=b"days=7")

    async def scenario() -> None:
        limiter = anyio.to_thread.current_default_thread_limiter()
        borrowers = [object() for _ in range(limiter.total_tokens)]
        for borrower in borrowers:
            await limiter.acquire_on_behalf_of(borrower)
        try:
            task = asyncio.create_task(_invoke(app, scope))
            try:
                await _wait_children(controller, 1)
                await asyncio.sleep(0.02)
                assert calls == []
                task.cancel()
                await asyncio.sleep(0.05)
                assert task.done() is False
                task.cancel()
                await asyncio.sleep(0.05)
                assert task.done() is False
                assert calls == []
                assert controller.wait_for_quiescence(0.05).timed_out is True
            finally:
                for borrower in borrowers:
                    limiter.release_on_behalf_of(borrower)
                borrowers = []
            await _assert_cancelled(task)
        finally:
            for borrower in borrowers:
                limiter.release_on_behalf_of(borrower)
        assert calls == [7]
        assert controller.wait_for_quiescence(1.0).drained is True

    _install_and_run(controller, scenario)


def test_agent_dispatch_should_keep_envelope_headers_and_single_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = maintenance.MaintenanceController()
    app = _build_agent_app()
    calls: list[tuple[str, dict[str, Any]]] = []
    envelope = {"data": {"projects": []}, "project_fingerprint": "f" * 64, "warnings": []}

    def fake_execute(tool_name: str, spec: dict[str, Any], request: Any, body: dict[str, Any], engine: Any) -> dict:
        calls.append((tool_name, body))
        return dict(envelope)

    monkeypatch.setattr(agent_tools, "_execute_tool", fake_execute)
    body = json.dumps({"project_id": 1}).encode("utf-8")
    scope = _scope("POST", "/api/agent/tools/crf_list_projects", headers=_json_headers(body))

    async def scenario() -> None:
        status, headers, response_body = await _invoke(app, scope, body)
        assert status == 200
        assert json.loads(response_body) == envelope
        assert headers["cache-control"] == "no-store"
        assert calls == [("crf_list_projects", {"project_id": 1})]
        assert controller.wait_for_quiescence(1.0).drained is True

    _install_and_run(controller, scenario)


def test_agent_dispatch_should_preserve_error_mapping_and_not_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = maintenance.MaintenanceController()
    app = _build_agent_app()
    calls: list[str] = []

    def failing_execute(tool_name: str, spec: dict[str, Any], request: Any, body: dict[str, Any], engine: Any) -> dict:
        calls.append(tool_name)
        raise agent_tools.AgentToolError(409, "冲突", "STALE_STATE")

    monkeypatch.setattr(agent_tools, "_execute_tool", failing_execute)
    body = json.dumps({"project_id": 1}).encode("utf-8")
    scope = _scope("POST", "/api/agent/tools/crf_list_projects", headers=_json_headers(body))

    async def scenario() -> None:
        status, headers, response_body = await _invoke(app, scope, body)
        assert status == 409
        assert json.loads(response_body) == {"detail": "冲突", "code": "STALE_STATE"}
        assert headers["cache-control"] == "no-store"
        assert calls == ["crf_list_projects"]
        assert controller.wait_for_quiescence(1.0).drained is True

    _install_and_run(controller, scenario)


def test_agent_dispatch_cancellation_should_drain_worker_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = maintenance.MaintenanceController()
    app = _build_agent_app()
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    calls: list[str] = []

    def blocking_execute(tool_name: str, spec: dict[str, Any], request: Any, body: dict[str, Any], engine: Any) -> dict:
        calls.append(tool_name)
        started.set()
        try:
            assert release.wait(timeout=5.0)
        finally:
            finished.set()
        return {"data": {}, "project_fingerprint": None, "warnings": []}

    monkeypatch.setattr(agent_tools, "_execute_tool", blocking_execute)
    body = json.dumps({"project_id": 1}).encode("utf-8")
    scope = _scope("POST", "/api/agent/tools/crf_list_projects", headers=_json_headers(body))

    async def scenario() -> None:
        task = asyncio.create_task(_invoke(app, scope, body))
        try:
            await _wait_event(started)
            assert controller.snapshot().active_children >= 1
            assert controller.wait_for_quiescence(0.05).timed_out is True
            task.cancel()
            await asyncio.sleep(0.05)
            assert task.done() is False
            task.cancel()
            await asyncio.sleep(0.05)
            assert task.done() is False
            release.set()
            await _assert_cancelled(task)
        finally:
            release.set()
        assert finished.is_set() is True
        assert calls == ["crf_list_projects"]
        assert controller.wait_for_quiescence(1.0).drained is True

    _install_and_run(controller, scenario)


def test_agent_result_lookup_should_keep_envelopes_and_single_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = maintenance.MaintenanceController()
    app = _build_agent_app()
    calls: list[tuple[str, dict[str, Any]]] = []
    envelope = {"data": {"ok": True}, "project_fingerprint": "a" * 64, "warnings": []}
    responses: list[dict[str, Any] | None] = [dict(envelope), None]

    def fake_lookup(request_id: str, body: dict[str, Any], request: Any, engine: Any) -> dict[str, Any] | None:
        calls.append((request_id, body))
        return responses[len(calls) - 1]

    monkeypatch.setattr(agent_tools, "_load_operation_result", fake_lookup)
    payload = {"tool_name": "crf_list_projects", "arguments": {"project_id": 1}}
    body = json.dumps(payload).encode("utf-8")
    headers = _json_headers(body)
    scope_ok = _scope("POST", "/api/agent/operations/req-1", headers=headers)
    scope_none = _scope("POST", "/api/agent/operations/req-2", headers=headers)

    async def scenario() -> None:
        status, response_headers, response_body = await _invoke(app, scope_ok, body)
        assert status == 200
        assert json.loads(response_body) == envelope
        assert response_headers["cache-control"] == "no-store"
        status, response_headers, response_body = await _invoke(app, scope_none, body)
        assert status == 404
        assert json.loads(response_body) == {
            "detail": "该请求 ID 暂无已提交结果，结果未知；请用同一 request_id 重试",
            "code": "UNKNOWN_OUTCOME",
        }
        assert response_headers["cache-control"] == "no-store"
        assert calls == [("req-1", payload), ("req-2", payload)]
        assert controller.wait_for_quiescence(1.0).drained is True

    _install_and_run(controller, scenario)


def test_agent_result_lookup_cancellation_should_drain_worker_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = maintenance.MaintenanceController()
    app = _build_agent_app()
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    calls: list[str] = []

    def blocking_lookup(request_id: str, body: dict[str, Any], request: Any, engine: Any) -> dict:
        calls.append(request_id)
        started.set()
        try:
            assert release.wait(timeout=5.0)
        finally:
            finished.set()
        return {"data": {}, "project_fingerprint": None, "warnings": []}

    monkeypatch.setattr(agent_tools, "_load_operation_result", blocking_lookup)
    payload = {"tool_name": "crf_list_projects", "arguments": {"project_id": 1}}
    body = json.dumps(payload).encode("utf-8")
    scope = _scope("POST", "/api/agent/operations/req-1", headers=_json_headers(body))

    async def scenario() -> None:
        task = asyncio.create_task(_invoke(app, scope, body))
        try:
            await _wait_event(started)
            assert controller.snapshot().active_children >= 1
            assert controller.wait_for_quiescence(0.05).timed_out is True
            task.cancel()
            await asyncio.sleep(0.05)
            assert task.done() is False
            task.cancel()
            await asyncio.sleep(0.05)
            assert task.done() is False
            release.set()
            await _assert_cancelled(task)
        finally:
            release.set()
        assert finished.is_set() is True
        assert calls == ["req-1"]
        assert controller.wait_for_quiescence(1.0).drained is True

    _install_and_run(controller, scenario)
