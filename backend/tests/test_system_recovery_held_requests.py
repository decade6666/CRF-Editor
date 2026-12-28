"""Security review fixes: held request bodies, stale tickets, queued screenshots, project limit.

These tests use a real uvicorn server on an OS-chosen loopback port, real
coordinator/service objects over synthetic temporary installations, and the real
screenshot worker thread.  No real service, port or database is touched.
"""

from __future__ import annotations

import asyncio
import contextlib
import http.client
import json
import logging
import socket
import sqlite3
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

import src.background_jobs as jobs
import src.services.system_recovery_coordinator as coordinator_module
from src.config import DocxScreenshotBackend
from src.services import docx_screenshot_service as screenshot_module
from src.services import system_maintenance as maintenance
from src.services.auth_service import hash_password
from src.services.docx_screenshot_service import DocxScreenshotService
from src.services.system_recovery_coordinator import RecoveryCoordinator
from tests import test_system_recovery_review_creation as reviews
from tests.recovery_lifecycle_helpers import (
    initialize_installation,
    isolated_engine,
    make_lifecycle_config,
    wait_until,
)
from tests.test_system_recovery_coordinator import (
    REQUEST,
    SECOND,
    _accept,
    _assert_serving,
    _projects,
)
from tests.test_system_recovery_rebind import _install_jobs

pytestmark = pytest.mark.integration


# --- real uvicorn server helpers ------------------------------------------

_HOST = "127.0.0.1"
_SECURITY_HEADERS = {"X-Content-Type-Options": "nosniff"}


class LoginBody(BaseModel):
    username: str
    password: str


def _apply_security_headers(response: Any) -> Any:
    for header, value in _SECURITY_HEADERS.items():
        response.headers.setdefault(header, value)
    return response


def _build_http_app(stream_state: dict[str, Any] | None = None, copy_state: dict[str, Any] | None = None) -> FastAPI:
    state = stream_state or {}
    copy = copy_state or {}
    app = FastAPI()

    @app.middleware("http")
    async def security_headers_middleware(request: Request, call_next: Any) -> Any:
        try:
            response = await call_next(request)
        except Exception:
            logging.getLogger("src.main").exception("unhandled exception %s %s", request.method, request.url.path)
            response = JSONResponse(status_code=500, content={"detail": "internal server error"})
        return _apply_security_headers(response)

    app.add_middleware(maintenance.MaintenanceAdmissionMiddleware, security_headers=dict(_SECURITY_HEADERS))

    @app.post("/api/auth/login")
    async def login(data: LoginBody) -> dict[str, Any]:
        return {"received": len(data.username)}

    @app.post("/copy-row")
    async def copy_row() -> JSONResponse:
        connection = sqlite3.connect(str(copy["db_path"]), isolation_level=None)
        try:
            connection.execute("CREATE TABLE IF NOT EXISTS copied_row (id INTEGER PRIMARY KEY)")
            connection.execute("INSERT INTO copied_row DEFAULT VALUES")
        finally:
            connection.close()
        copy["committed"].set()
        await asyncio.to_thread(copy["answer_release"].wait, 10.0)
        return JSONResponse(status_code=201, content={"copied": True})

    @app.get("/ping")
    async def ping() -> dict[str, Any]:
        return {"ok": True}

    @app.post("/stream")
    async def stream(request: Request) -> StreamingResponse:
        await request.body()

        async def generate() -> Any:
            for index in range(5):
                yield str(index).encode("ascii")
                if index == 0 and "stream_started" in state:
                    state["stream_started"].set()
                await asyncio.sleep(0.15)

        return StreamingResponse(generate(), media_type="text/plain")

    @app.post("/error-after-body")
    async def error_after_body(request: Request) -> dict[str, Any]:
        await request.body()
        state["error_body_read"].set()
        await asyncio.to_thread(state["error_release"].wait, 10.0)
        raise RuntimeError("synthetic failure during drain")

    @app.post("/stream-fail")
    async def stream_fail(request: Request) -> StreamingResponse:
        await request.body()

        async def generate() -> Any:
            yield b"first"
            state["stream_fail_started"].set()
            await asyncio.to_thread(state["stream_fail_release"].wait, 10.0)
            raise RuntimeError("synthetic stream failure during drain")

        return StreamingResponse(generate(), media_type="text/plain")

    return app


@contextlib.contextmanager
def _running_server(app: FastAPI) -> Iterator[int]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((_HOST, 0))
    sock.listen(128)
    port = sock.getsockname()[1]
    config = uvicorn.Config(
        app,
        log_config=None,
        lifespan="off",
        access_log=False,
        timeout_graceful_shutdown=2,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(
        target=server.run,
        kwargs={"sockets": [sock]},
        name="synthetic-uvicorn",
        daemon=True,
    )
    thread.start()
    try:
        wait_until(lambda: server.started, timeout=10.0)
        yield port
    finally:
        server.should_exit = True
        thread.join(timeout=10.0)
        if thread.is_alive():
            server.force_exit = True
            thread.join(timeout=5.0)
        with contextlib.suppress(OSError):
            sock.close()


def _held_request_head() -> bytes:
    return (
        "POST /api/auth/login HTTP/1.1\r\n"
        f"Host: {_HOST}\r\n"
        "Content-Type: application/json\r\n"
        "Content-Length: 100\r\n"
        "Connection: close\r\n\r\n"
    ).encode("ascii")


def _send_partial(port: int, head: bytes, partial: bytes) -> socket.socket:
    sock = socket.create_connection((_HOST, port), timeout=5.0)
    sock.sendall(head + partial)
    return sock


def _http_get_json(port: int, path: str) -> tuple[int, Any]:
    connection = http.client.HTTPConnection(_HOST, port, timeout=5.0)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        body = response.read()
        return response.status, json.loads(body.decode("utf-8"))
    finally:
        connection.close()


def _post_in_thread(port: int, path: str, body: bytes, result_box: dict[str, Any]) -> None:
    connection = http.client.HTTPConnection(_HOST, port, timeout=10.0)
    try:
        connection.request("POST", path, body=body, headers={"Content-Type": "application/json"})
        response = connection.getresponse()
        result_box["status"] = response.status
        result_box["body"] = response.read()
    except Exception as exc:  # noqa: BLE001 - reported through the assertion in the test
        result_box["error"] = exc
    finally:
        connection.close()


def _drain_in_thread(controller: maintenance.MaintenanceController, drain_box: dict[str, Any]) -> None:
    drain_box["result"] = asyncio.run(controller.drain_for_maintenance(timeout=5.0))


def _contains_runtime_error(exc: BaseException, text: str) -> bool:
    if isinstance(exc, RuntimeError) and text in str(exc):
        return True
    return any(
        _contains_runtime_error(item, text)
        for item in getattr(exc, "exceptions", ())
        if isinstance(item, BaseException)
    )


def _drainable_controller(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[Any, maintenance.MaintenanceController]:
    config = make_lifecycle_config(tmp_path / "install")
    initialize_installation(config)
    controller = maintenance.MaintenanceController(config=config)
    return config, controller


def test_committed_response_should_finish_after_admission_closes_before_body_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config, controller = _drainable_controller(monkeypatch, tmp_path)
    db_path = tmp_path / "copy.db"
    copy_state: dict[str, Any] = {
        "db_path": db_path,
        "committed": threading.Event(),
        "answer_release": threading.Event(),
    }
    app = _build_http_app(copy_state=copy_state)
    with isolated_engine(monkeypatch, config), maintenance.install_controller(controller):
        with _running_server(app) as port:
            result_box: dict[str, Any] = {}
            client_thread = threading.Thread(
                target=_post_in_thread,
                args=(port, "/copy-row", b"{}", result_box),
                name="synthetic-copy-client",
                daemon=True,
            )
            client_thread.start()
            try:
                assert copy_state["committed"].wait(timeout=5.0)
                controller.close_admission(maintenance.MAINTENANCE_RECOVERY_IN_PROGRESS)
                copy_state["answer_release"].set()
                client_thread.join(timeout=10.0)
                assert result_box.get("error") is None, result_box
                assert result_box.get("status") == 201
                connection = sqlite3.connect(str(db_path))
                try:
                    rows = connection.execute("SELECT COUNT(*) FROM copied_row").fetchone()[0]
                finally:
                    connection.close()
                assert rows == 1
            finally:
                copy_state["answer_release"].set()
                client_thread.join(timeout=5.0)


def test_held_request_ticket_should_age_past_stale_threshold_until_client_leaves(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config, controller = _drainable_controller(monkeypatch, tmp_path)
    app = _build_http_app()
    with isolated_engine(monkeypatch, config), maintenance.install_controller(controller):
        with _running_server(app) as port:
            sock = _send_partial(port, _held_request_head(), b"{")
            try:
                wait_until(lambda: controller.snapshot().active_ordinary == 1, timeout=5.0)
                assert controller.has_stale_admission_ticket(60) is False
                assert controller.has_stale_admission_ticket(60, now=time.monotonic() + 65.0) is True
            finally:
                sock.close()
            wait_until(lambda: controller.snapshot().active_ordinary == 0, timeout=5.0)
            assert controller.has_stale_admission_ticket(60) is False
            assert controller.has_stale_admission_ticket(60, now=time.monotonic() + 65.0) is False


def test_complete_body_slow_streaming_response_should_finish_during_drain(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config, controller = _drainable_controller(monkeypatch, tmp_path)
    stream_state = {"stream_started": threading.Event()}
    app = _build_http_app(stream_state)
    with isolated_engine(monkeypatch, config), maintenance.install_controller(controller):
        with _running_server(app) as port:
            result_box: dict[str, Any] = {}

            def client() -> None:
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10.0)
                try:
                    connection.request(
                        "POST",
                        "/stream",
                        body=b'{"complete":true}',
                        headers={"Content-Type": "application/json"},
                    )
                    response = connection.getresponse()
                    result_box["status"] = response.status
                    result_box["body"] = response.read()
                except Exception as exc:  # noqa: BLE001 - reported through the assertion below
                    result_box["error"] = exc
                finally:
                    connection.close()

            client_thread = threading.Thread(target=client, name="synthetic-stream-client", daemon=True)
            client_thread.start()
            try:
                assert stream_state["stream_started"].wait(timeout=5.0)
                result = asyncio.run(controller.drain_for_maintenance(timeout=5.0))
                client_thread.join(timeout=10.0)
                assert result.drained is True
                assert result.reason_code == "ok"
                assert result_box.get("error") is None, result_box
                assert result_box.get("status") == 200
                assert result_box.get("body") == b"01234"
                assert controller.snapshot().active_tickets == 0
                controller.reopen_pre_fence()
            finally:
                client_thread.join(timeout=5.0)


def test_exception_during_drain_after_complete_body_should_stay_500_and_log(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    config, controller = _drainable_controller(monkeypatch, tmp_path)
    state = {"error_body_read": threading.Event(), "error_release": threading.Event()}
    app = _build_http_app(state)
    with isolated_engine(monkeypatch, config), maintenance.install_controller(controller):
        with _running_server(app) as port:
            with caplog.at_level(logging.ERROR):
                result_box: dict[str, Any] = {}
                client_thread = threading.Thread(
                    target=_post_in_thread,
                    args=(port, "/error-after-body", b'{"x":1}', result_box),
                    name="synthetic-error-client",
                    daemon=True,
                )
                client_thread.start()
                assert state["error_body_read"].wait(timeout=5.0)
                drain_box: dict[str, Any] = {}
                drain_thread = threading.Thread(
                    target=_drain_in_thread,
                    args=(controller, drain_box),
                    name="synthetic-error-drain",
                    daemon=True,
                )
                drain_thread.start()
                try:
                    wait_until(lambda: not controller.snapshot().admission_open, timeout=5.0)
                    state["error_release"].set()
                    drain_thread.join(timeout=10.0)
                    client_thread.join(timeout=10.0)
                    assert drain_box["result"].drained is True
                    assert result_box.get("error") is None, result_box
                    assert result_box.get("status") == 500
                    logged = [
                        record
                        for record in caplog.records
                        if record.exc_info is not None
                        and _contains_runtime_error(record.exc_info[1], "synthetic failure during drain")
                    ]
                    assert logged, [record.getMessage() for record in caplog.records]
                    controller.reopen_pre_fence()
                finally:
                    state["error_release"].set()
                    drain_thread.join(timeout=5.0)
                    client_thread.join(timeout=5.0)


def test_streaming_response_failure_during_drain_should_not_look_complete(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    config, controller = _drainable_controller(monkeypatch, tmp_path)
    state = {"stream_fail_started": threading.Event(), "stream_fail_release": threading.Event()}
    app = _build_http_app(state)
    with isolated_engine(monkeypatch, config), maintenance.install_controller(controller):
        with _running_server(app) as port:
            with caplog.at_level(logging.ERROR):
                result_box: dict[str, Any] = {}
                client_thread = threading.Thread(
                    target=_post_in_thread,
                    args=(port, "/stream-fail", b'{"x":1}', result_box),
                    name="synthetic-stream-fail-client",
                    daemon=True,
                )
                client_thread.start()
                assert state["stream_fail_started"].wait(timeout=5.0)
                drain_box: dict[str, Any] = {}
                drain_thread = threading.Thread(
                    target=_drain_in_thread,
                    args=(controller, drain_box),
                    name="synthetic-stream-fail-drain",
                    daemon=True,
                )
                drain_thread.start()
                try:
                    wait_until(lambda: not controller.snapshot().admission_open, timeout=5.0)
                    state["stream_fail_release"].set()
                    drain_thread.join(timeout=10.0)
                    client_thread.join(timeout=10.0)
                    error = result_box.get("error")
                    assert error is not None, result_box
                    assert isinstance(error, (http.client.IncompleteRead, ConnectionError, OSError)), repr(error)
                    assert result_box.get("body") != b"first"
                    logged = [
                        record
                        for record in caplog.records
                        if record.exc_info is not None
                        and _contains_runtime_error(record.exc_info[1], "synthetic stream failure during drain")
                    ]
                    assert logged, [record.getMessage() for record in caplog.records]
                    controller.reopen_pre_fence()
                finally:
                    state["stream_fail_release"].set()
                    drain_thread.join(timeout=5.0)
                    client_thread.join(timeout=5.0)


# --- coordinator stale ticket refusal -------------------------------------


@pytest.fixture
def accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A bound session with one accepted request, real authentication and fake backup hosts."""
    with reviews._full_set_case(tmp_path, monkeypatch) as case, isolated_engine(monkeypatch, case.config):
        connection = sqlite3.connect(case.config.db_path, isolation_level=None)
        connection.execute("UPDATE user SET hashed_password=? WHERE id=1", (hash_password("synthetic-pass-1"),))
        connection.close()
        case.session.bind_recovery_auth()
        _accept(case, case.service, case.actor)
        case.hosts = []
        _install_jobs(monkeypatch, case.hosts)
        case.before = _projects(case.config)
        yield case


def _old_clock() -> Any:
    return lambda: time.monotonic() + coordinator_module.STALE_REQUEST_TICKET_SECONDS + 5.0


def _wait_admission_closed(controller: maintenance.MaintenanceController, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while controller.snapshot().admission_open:
        if time.monotonic() > deadline:
            raise AssertionError("admission did not close for the running restore")
        time.sleep(0.01)


@pytest.mark.parametrize("held_kind", ["http_request", "screenshot_thread"])
def test_old_request_ticket_should_refuse_restore_before_maintenance(
    accepted: SimpleNamespace,
    caplog: pytest.LogCaptureFixture,
    held_kind: str,
) -> None:
    controller = accepted.session.controller
    counter = accepted.session.snapshot.counter
    held = controller.acquire_root(held_kind)

    async def scenario() -> None:
        app = SimpleNamespace(state=SimpleNamespace())
        jobs.start_background_jobs(app)
        await asyncio.sleep(0)
        ordinary_before = controller.snapshot().active_ordinary
        coordinator = RecoveryCoordinator(
            app,
            accepted.session,
            accepted.config,
            loop=asyncio.get_running_loop(),
            drain_seconds=0.5,
            clock=_old_clock(),
        )
        second: RecoveryCoordinator | None = None
        try:
            with caplog.at_level(logging.WARNING):
                coordinator.start(REQUEST)
                assert await asyncio.to_thread(coordinator.join, 90)
            snapshot = controller.snapshot()
            assert snapshot.admission_open is True
            assert snapshot.state == "normal"
            assert snapshot.active_coordinator == 0
            assert snapshot.active_ordinary == ordinary_before
            assert accepted.control.get_request(REQUEST).phase == "aborted_before_switch"
            # Jobs that were running before the refusal keep running.
            assert app.state.recycle_bin_cleanup_task is not None
            assert not app.state.recycle_bin_cleanup_task.done()
            assert app.state.docx_temp_sweep_task is not None
            assert not app.state.docx_temp_sweep_task.done()
            assert app.state.quick_history_task is not None
            assert not app.state.quick_history_task.done()
            assert app.state.system_backup_task is not None
            assert not app.state.system_backup_task.done()
            assert app.state.system_backup_host is not None
            assert app.state.system_backup_host.stop.is_set() is False
            assert len(accepted.hosts) == 1
            warnings = [
                record.getMessage()
                for record in caplog.records
                if record.levelno == logging.WARNING and record.name.endswith("system_recovery_coordinator")
            ]
            assert any("stale_request_ticket" in message for message in warnings), warnings
            messages = "\n".join(record.getMessage() for record in caplog.records)
            for private in (str(accepted.config.db_path), REQUEST, accepted.actor.username + " "):
                assert private not in messages
            # Once the held ticket is gone the next restore works normally.
            held.close()
            assert controller.snapshot().active_ordinary == ordinary_before - 1
            _accept(accepted, accepted.service, accepted.actor, request_id=SECOND)
            second = RecoveryCoordinator(
                app,
                accepted.session,
                accepted.config,
                loop=asyncio.get_running_loop(),
                drain_seconds=20.0,
            )
            second.start(SECOND)
            assert await asyncio.to_thread(second.join, 90)
            assert accepted.control.get_request(SECOND).phase == "completed"
            _assert_serving(accepted, controller.snapshot(), counter=counter + 1)
        finally:
            held.close()
            await jobs.stop_background_jobs(app)

    asyncio.run(scenario())


def test_stale_held_connection_should_abort_restore_and_keep_service_answering(
    accepted: SimpleNamespace,
) -> None:
    controller = accepted.session.controller
    app = _build_http_app()
    baseline = controller.snapshot().active_ordinary
    with _running_server(app) as port:
        sock = _send_partial(port, _held_request_head(), b"{")
        try:
            wait_until(lambda: controller.snapshot().active_ordinary == baseline + 1, timeout=5.0)

            async def scenario() -> None:
                coordinator = RecoveryCoordinator(
                    SimpleNamespace(state=SimpleNamespace()),
                    accepted.session,
                    accepted.config,
                    loop=asyncio.get_running_loop(),
                    drain_seconds=0.5,
                    clock=_old_clock(),
                )
                coordinator.start(REQUEST)
                assert await asyncio.to_thread(coordinator.join, 90)

            asyncio.run(scenario())
            assert accepted.control.get_request(REQUEST).phase == "aborted_before_switch"
            snapshot = controller.snapshot()
            assert snapshot.admission_open is True
            assert snapshot.state == "normal"
            assert _http_get_json(port, "/ping") == (200, {"ok": True})
        finally:
            sock.close()
            wait_until(lambda: controller.snapshot().active_ordinary == baseline, timeout=5.0)


def test_young_request_ticket_should_not_refuse_restore(accepted: SimpleNamespace) -> None:
    controller = accepted.session.controller
    held = controller.acquire_root("http_request")

    async def scenario() -> None:
        app = SimpleNamespace(state=SimpleNamespace())
        jobs.start_background_jobs(app)
        await asyncio.sleep(0)
        coordinator = RecoveryCoordinator(
            app,
            accepted.session,
            accepted.config,
            loop=asyncio.get_running_loop(),
            drain_seconds=20.0,
        )
        try:
            coordinator.start(REQUEST)
            await asyncio.to_thread(_wait_admission_closed, controller)
            held.close()
            assert await asyncio.to_thread(coordinator.join, 90)
            assert accepted.control.get_request(REQUEST).phase == "completed"
        finally:
            held.close()
            await jobs.stop_background_jobs(app)

    asyncio.run(scenario())


def test_old_loop_and_coordinator_tickets_should_not_refuse_restore(accepted: SimpleNamespace) -> None:
    controller = accepted.session.controller
    coordinator_ticket = controller.acquire_coordinator("coordinator")

    async def scenario() -> None:
        app = SimpleNamespace(state=SimpleNamespace())
        jobs.start_background_jobs(app)
        await asyncio.sleep(0)
        # Background loops and the backup scheduler hold long-lived ordinary tickets.
        assert controller.snapshot().active_ordinary >= 4
        coordinator = RecoveryCoordinator(
            app,
            accepted.session,
            accepted.config,
            loop=asyncio.get_running_loop(),
            drain_seconds=20.0,
            clock=_old_clock(),
        )
        try:
            coordinator.start(REQUEST)
            assert await asyncio.to_thread(coordinator.join, 90)
            assert accepted.control.get_request(REQUEST).phase == "completed"
        finally:
            coordinator_ticket.close()
            await jobs.stop_background_jobs(app)

    asyncio.run(scenario())


def test_old_confirming_request_ticket_should_not_refuse_restore(accepted: SimpleNamespace) -> None:
    controller = accepted.session.controller
    confirming = controller.acquire_root("http_request")

    async def scenario() -> None:
        app = SimpleNamespace(state=SimpleNamespace())
        jobs.start_background_jobs(app)
        await asyncio.sleep(0)
        coordinator = RecoveryCoordinator(
            app,
            accepted.session,
            accepted.config,
            loop=asyncio.get_running_loop(),
            drain_seconds=20.0,
            clock=_old_clock(),
        )
        try:
            with maintenance.bind_ticket(confirming):
                coordinator.start(REQUEST)
            await asyncio.to_thread(_wait_admission_closed, controller)
            confirming.close()
            assert await asyncio.to_thread(coordinator.join, 90)
            assert accepted.control.get_request(REQUEST).phase == "completed"
        finally:
            confirming.close()
            await jobs.stop_background_jobs(app)

    asyncio.run(scenario())


# --- queued screenshot worker ---------------------------------------------


def test_queued_screenshot_should_fail_when_admission_closes_while_running_one_finishes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    controller = maintenance.MaintenanceController()
    monkeypatch.setattr(DocxScreenshotService, "BASE_DIR", str(tmp_path / "screenshots"))
    monkeypatch.setattr(screenshot_module, "_semaphore", threading.Semaphore(1))
    started = threading.Event()
    release = threading.Event()
    converted: list[str] = []

    @classmethod
    def fake_select(cls: Any) -> Any:
        return SimpleNamespace(backend=DocxScreenshotBackend.LIBREOFFICE, soffice_path="/synthetic/soffice")

    @classmethod
    def fake_convert(cls: Any, docx_path: str, output_dir: Path, backend: Any = None) -> str:
        converted.append(docx_path)
        started.set()
        assert release.wait(timeout=10.0)
        pdf = output_dir / "synthetic.pdf"
        pdf.write_bytes(b"%PDF-1.4\n")
        return str(pdf)

    @classmethod
    def fake_images(cls: Any, pdf_path: str, output_dir: Path) -> list[str]:
        return [str(output_dir / "page1.png")]

    monkeypatch.setattr(DocxScreenshotService, "_select_pdf_backend", fake_select)
    monkeypatch.setattr(DocxScreenshotService, "_convert_to_pdf", fake_convert)
    monkeypatch.setattr(DocxScreenshotService, "_convert_to_images", fake_images)

    root = controller.acquire_root("http_request")
    try:
        with maintenance.install_controller(controller):
            with maintenance.bind_ticket(root):
                running = DocxScreenshotService.start("running-temp", "/synthetic/running.docx", [])
                assert started.wait(timeout=5.0)
                queued = DocxScreenshotService.start("queued-temp", "/synthetic/queued.docx", [])
                wait_until(lambda: controller.snapshot().active_children == 2, timeout=5.0)
                assert queued.status == "starting"
                controller.close_admission(maintenance.MAINTENANCE_RECOVERY_IN_PROGRESS)
                release.set()
                wait_until(lambda: running.status == "done", timeout=5.0)
                wait_until(lambda: queued.status == "failed", timeout=5.0)
                wait_until(lambda: controller.snapshot().active_children == 0, timeout=5.0)
            assert running.status == "done" and running.page_count == 1
            assert queued.status == "failed"
            assert queued.error == "系统正在维护或回档，暂时无法生成预览截图，请稍后重试"
            assert converted == ["/synthetic/running.docx"]
    finally:
        release.set()
        root.close()
        DocxScreenshotService.remove_task("running-temp")
        DocxScreenshotService.remove_task("queued-temp")


# --- pre-protection project limit -----------------------------------------


def test_pre_protection_should_accept_more_than_10000_active_projects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.test_system_recovery_switch import _close_case, _prepare_service_case

    config, _current, _source, _snapshot, session, control, service, request_id, _actor, _proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        connection = sqlite3.connect(str(config.db_path), isolation_level=None)
        connection.execute("PRAGMA foreign_keys = OFF")
        try:
            connection.execute("BEGIN")
            connection.executemany(
                "INSERT INTO project(id,name,version,created_at,owner_id,company_logo_path,deleted_at)"
                " VALUES(?,?,?,?,?,?,NULL)",
                [(pid, f"P{pid}", "1.0", "2026-01-01 00:00:00", 1, None) for pid in range(2, 10002)],
            )
            connection.execute("COMMIT")
        finally:
            connection.close()
        descriptor = service.create_pre_protection(request_id)
        manifest_path = Path(config.system_backup_root) / "recovery" / "protection" / f"{descriptor.protection_id}.json"
        document = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert len(document["projects"]) == 10001
    finally:
        _close_case(session, control)
