"""Admission ticket lifetime and child ownership tests for C8 slice B."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import subprocess
import sys
import threading
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import BackgroundTasks, Depends, FastAPI
from fastapi.responses import StreamingResponse

from src.services import system_maintenance as maintenance
from src.services.docx_screenshot_service import DocxScreenshotService
from tests.recovery_lifecycle_helpers import BlockingWorker, make_lifecycle_config, wait_until


def _http_scope() -> dict[str, Any]:
    return {
        "type": "http",
        "method": "POST",
        "path": "/api/auth/login",
        "raw_path": b"/api/auth/login",
        "query_string": b"",
        "headers": [(b"content-type", b"application/json")],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
        "scheme": "http",
    }


def _call_middleware(
    middleware: maintenance.MaintenanceAdmissionMiddleware,
    scope: dict[str, Any],
    receive: Any,
) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    asyncio.run(middleware(scope, receive, send))
    return sent


@pytest.mark.unit
def test_should_reject_atomically_without_inner_or_body_read_when_blocked() -> None:
    controller = maintenance.MaintenanceController()
    controller.mark_blocked()
    called = {"inner": False, "receive": False}

    async def inner(scope: Any, receive: Any, send: Any) -> None:
        called["inner"] = True

    async def receive() -> dict[str, Any]:
        called["receive"] = True
        return {"type": "http.request", "body": b"{}", "more_body": False}

    middleware = maintenance.MaintenanceAdmissionMiddleware(
        inner, security_headers={"X-Content-Type-Options": "nosniff"}
    )
    with maintenance.install_controller(controller):
        sent = _call_middleware(middleware, _http_scope(), receive)

    assert called == {"inner": False, "receive": False}
    start = sent[0]
    assert start["type"] == "http.response.start"
    assert start["status"] == 503
    headers = {key.decode().lower(): value.decode() for key, value in start["headers"]}
    assert headers["content-type"] == "application/json"
    assert headers["cache-control"] == "no-store"
    assert headers["x-content-type-options"] == "nosniff"
    body = json.loads(b"".join(message.get("body", b"") for message in sent[1:]).decode())
    assert set(body) == {"detail", "code"}
    assert body["code"] == "recovery_blocked"
    serialized = json.dumps(body, ensure_ascii=False)
    for forbidden in ("/api", "login", "phase", "request_id", "user", "admin", "source", "token"):
        assert forbidden not in serialized


@pytest.mark.integration
def test_should_keep_ticket_for_entire_pure_asgi_streaming_and_cleanup_lifetime() -> None:
    controller = maintenance.MaintenanceController()
    observations: list[tuple[str, int, bool]] = []
    events: list[str] = []

    async def inner(scope: Any, receive: Any, send: Any) -> None:
        observations.append(("enter", controller.snapshot().active_ordinary, maintenance.current_ticket() is not None))
        await send({"type": "http.response.start", "status": 200, "headers": []})
        observations.append(
            ("before_body", controller.snapshot().active_ordinary, maintenance.current_ticket() is not None)
        )
        await send({"type": "http.response.body", "body": b"a", "more_body": True})
        await asyncio.sleep(0.01)
        observations.append(
            ("during_stream", controller.snapshot().active_ordinary, maintenance.current_ticket() is not None)
        )
        await send({"type": "http.response.body", "body": b"b", "more_body": False})
        await asyncio.sleep(0.01)
        observations.append(
            ("cleanup", controller.snapshot().active_ordinary, maintenance.current_ticket() is not None)
        )
        events.append("inner_returned")

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    sent: list[dict[str, Any]] = []

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    middleware = maintenance.MaintenanceAdmissionMiddleware(inner)
    with maintenance.install_controller(controller):
        asyncio.run(middleware(_http_scope(), receive, send))
        assert events == ["inner_returned"]
        assert controller.snapshot().active_tickets == 0
        assert maintenance.current_ticket() is None

    assert [item[0] for item in observations] == ["enter", "before_body", "during_stream", "cleanup"]
    assert all(item[1] == 1 and item[2] for item in observations)
    assert sent[-1]["more_body"] is False


@pytest.mark.integration
def test_should_hold_ticket_through_starlette_streaming_dependency_background_and_teardown() -> None:
    controller = maintenance.MaintenanceController()
    records: list[tuple[str, bool]] = []

    async def scenario() -> None:
        release = asyncio.Event()
        started = asyncio.Event()
        background_done = asyncio.Event()
        app = FastAPI()

        async def dependency():
            records.append(("dependency_enter", maintenance.current_ticket() is not None))
            yield
            records.append(("dependency_exit", maintenance.current_ticket() is not None))

        async def background() -> None:
            records.append(("background", maintenance.current_ticket() is not None))
            background_done.set()

        @app.get("/stream")
        async def stream(bg: BackgroundTasks, _dep: Any = Depends(dependency)):
            async def generator():
                records.append(("stream_start", maintenance.current_ticket() is not None))
                started.set()
                yield b"first"
                await release.wait()
                records.append(("stream_end", maintenance.current_ticket() is not None))
                yield b"last"

            bg.add_task(background)
            return StreamingResponse(generator(), media_type="text/plain")

        app.add_middleware(maintenance.MaintenanceAdmissionMiddleware)
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/stream",
            "raw_path": b"/stream",
            "query_string": b"",
            "headers": [],
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }
        sent: list[dict[str, Any]] = []
        paused = asyncio.Event()

        async def receive() -> dict[str, Any]:
            if not hasattr(receive, "_sent"):
                receive._sent = True  # type: ignore[attr-defined]
                return {"type": "http.request", "body": b"", "more_body": False}
            await asyncio.sleep(3600)
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            sent.append(message)
            if message["type"] == "http.response.body" and message.get("more_body"):
                paused.set()
                await release.wait()

        with maintenance.install_controller(controller):
            task = asyncio.create_task(app(scope, receive, send))
            await started.wait()
            await paused.wait()
            assert controller.snapshot().active_ordinary == 1
            assert background_done.is_set() is False
            release.set()
            await task
            await background_done.wait()
            assert controller.snapshot().active_tickets == 0

        assert sent[0]["status"] == 200
        names = [name for name, _ in records]
        assert names.index("stream_end") < names.index("background")
        assert "dependency_exit" in names

    asyncio.run(scenario())
    assert all(present for _, present in records)


@pytest.mark.unit
def test_should_chain_children_only_from_active_parent_after_admission_closes() -> None:
    controller = maintenance.MaintenanceController()
    parent = controller.acquire_root("http_request")
    child = controller.open_child(parent, "detached_worker")
    controller.close_admission(maintenance.MAINTENANCE_RECOVERY_IN_PROGRESS)

    with pytest.raises(maintenance.AdmissionClosed) as exc:
        controller.acquire_root("http_request")
    assert exc.value.public_code == "recovery_in_progress"

    sibling = controller.open_child(parent, "another_child")
    parent.close()
    assert child.closed is False
    assert sibling.closed is False
    with pytest.raises(maintenance.TicketOwnershipError):
        controller.open_child(parent, "after_parent_closed")

    result = controller.wait_for_quiescence(0.02, exclude_coordinator=True)
    assert result.drained is False and result.timed_out is True

    child.close()
    sibling.close()
    result = controller.wait_for_quiescence(1.0, exclude_coordinator=True)
    assert result.drained is True
    assert controller.snapshot().active_tickets == 0


@pytest.mark.unit
def test_should_exclude_coordinator_ticket_from_its_own_ordinary_drain_wait() -> None:
    controller = maintenance.MaintenanceController()
    coordinator = controller.acquire_coordinator("coordinator")
    ordinary = controller.acquire_root("http_request")
    controller.close_admission(maintenance.MAINTENANCE_RECOVERY_IN_PROGRESS)

    wait = controller.wait_for_quiescence(0.03, exclude_coordinator=True)
    assert wait.timed_out is True
    ordinary.close()
    wait = controller.wait_for_quiescence(0.2, exclude_coordinator=True)
    assert wait.drained is True
    assert controller.snapshot().active_coordinator == 1

    full = controller.wait_for_quiescence(0.03, exclude_coordinator=False)
    assert full.timed_out is True
    coordinator.close()
    full = controller.wait_for_quiescence(0.2, exclude_coordinator=False)
    assert full.drained is True


@pytest.mark.unit
def test_should_wait_for_real_thread_stopped_even_after_ticket_close() -> None:
    controller = maintenance.MaintenanceController()
    ticket = controller.acquire_root("http_request")
    worker = BlockingWorker()

    def target() -> None:
        ticket.close()
        worker()

    thread = threading.Thread(target=target, daemon=True)
    controller.attach_worker(ticket, thread)
    thread.start()
    wait_until(worker.started.is_set)

    # Ticket is already closed by the worker, but the real thread is still alive.
    assert ticket.closed is True
    wait = controller.wait_for_quiescence(0.05)
    assert wait.timed_out is True
    assert wait.live_workers == 1

    worker.release.set()
    thread.join(timeout=5.0)
    wait_until(worker.finished.is_set)
    wait = controller.wait_for_quiescence(1.0)
    assert wait.drained is True
    assert wait.live_workers == 0


@pytest.mark.integration
def test_should_track_screenshot_child_across_parent_release_and_cancellation_window(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    monkeypatch.setattr("src.services.docx_screenshot_service.get_config", lambda: config)
    monkeypatch.setattr(DocxScreenshotService, "BASE_DIR", str(tmp_path / "screenshots"))
    worker = BlockingWorker()
    calls: list[str] = []

    @classmethod
    def blocking_run(cls, temp_id, docx_path, task, forms_snapshot):
        calls.append(temp_id)
        worker()
        task.status = "done"

    monkeypatch.setattr(DocxScreenshotService, "_run", blocking_run)
    controller = maintenance.MaintenanceController(config=config)
    root = controller.acquire_root("http_request")

    with maintenance.install_controller(controller):
        with maintenance.bind_ticket(root):
            task = DocxScreenshotService.start("synthetic-temp", str(tmp_path / "doc.docx"), [])
        assert task.status == "starting"
        wait_until(worker.started.is_set)
        root.close()
        controller.close_admission(maintenance.MAINTENANCE_RECOVERY_IN_PROGRESS)

        assert controller.snapshot().active_ordinary >= 1
        wait = controller.wait_for_quiescence(0.05)
        assert wait.timed_out is True

        worker.release.set()
        wait_until(worker.finished.is_set)
        wait = controller.wait_for_quiescence(2.0)
        assert wait.drained is True
        assert controller.snapshot().active_tickets == 0

        # No new detached screenshot work is admitted without an admitted parent.
        with pytest.raises(maintenance.AdmissionClosed):
            DocxScreenshotService.start("synthetic-temp-2", str(tmp_path / "doc2.docx"), [])

    DocxScreenshotService.remove_task("synthetic-temp")
    assert calls == ["synthetic-temp"]


@pytest.mark.integration
def test_await_with_drain_should_keep_child_ticket_while_cancelled_worker_runs() -> None:
    from src.services.await_drain import await_with_drain

    async def scenario() -> None:
        controller = maintenance.MaintenanceController()
        worker = BlockingWorker()
        with maintenance.install_controller(controller):
            root = controller.acquire_root("http_request")
            with maintenance.bind_ticket(root):
                task = asyncio.create_task(await_with_drain(asyncio.to_thread(worker)))
                while not worker.started.is_set():
                    await asyncio.sleep(0.005)
                assert controller.snapshot().active_ordinary >= 2
                task.cancel()
                await asyncio.sleep(0.05)
                assert task.done() is False
                root.close()
                controller.close_admission(maintenance.MAINTENANCE_RECOVERY_IN_PROGRESS)
                assert controller.snapshot().active_ordinary >= 1
                wait = controller.wait_for_quiescence(0.05)
                assert wait.timed_out is True
                worker.release.set()
                with pytest.raises(asyncio.CancelledError):
                    await task
                wait_until(lambda: controller.snapshot().active_ordinary == 0)
            assert controller.snapshot().active_tickets == 0

    asyncio.run(scenario())


@pytest.mark.unit
def test_should_reject_unsupported_worker_handle_without_consuming_ticket() -> None:
    controller = maintenance.MaintenanceController()
    ticket = controller.acquire_root("synthetic_worker")
    try:
        with pytest.raises((TypeError, maintenance.MaintenanceStateError, maintenance.TicketOwnershipError)):
            controller.attach_worker(ticket, object())
        snapshot = controller.snapshot()
        assert snapshot.live_workers == 0
        with pytest.raises((TypeError, maintenance.MaintenanceStateError, maintenance.TicketOwnershipError)):
            controller.open_child(ticket, "child", worker=object())
        snapshot = controller.snapshot()
        assert snapshot.active_children == 0
        assert snapshot.live_workers == 0
    finally:
        ticket.close()


@pytest.mark.unit
def test_cancelled_asyncio_future_should_not_prove_underlying_thread_stopped() -> None:
    async def scenario() -> None:
        controller = maintenance.MaintenanceController()
        ticket = controller.acquire_root("synthetic_worker")
        future = asyncio.get_running_loop().create_future()
        future.cancel()
        try:
            controller.attach_worker(ticket, future)
            wait = controller.wait_for_quiescence(0.02)
            assert wait.timed_out is True
            assert wait.live_workers == 1
        finally:
            ticket.close()

    asyncio.run(scenario())


@pytest.mark.integration
def test_screenshot_thread_start_failure_should_remove_new_task_and_ticket(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    monkeypatch.setattr("src.services.docx_screenshot_service.get_config", lambda: config)
    monkeypatch.setattr(DocxScreenshotService, "BASE_DIR", str(tmp_path / "screenshots"))
    controller = maintenance.MaintenanceController(config=config)
    root = controller.acquire_root("http_request")

    def failing_start(self: Any) -> None:
        raise RuntimeError("synthetic thread start failure")

    monkeypatch.setattr(threading.Thread, "start", failing_start)
    try:
        with maintenance.install_controller(controller):
            with maintenance.bind_ticket(root):
                with pytest.raises(RuntimeError):
                    DocxScreenshotService.start("synthetic-start-fail", str(tmp_path / "doc.docx"), [])
            assert DocxScreenshotService.get_task("synthetic-start-fail") is None
            snapshot = controller.snapshot()
            assert snapshot.active_children == 0
            assert snapshot.live_workers == 0
    finally:
        root.close()


@pytest.mark.unit
def test_controller_registration_close_should_not_resurrect_ended_controller() -> None:
    first = maintenance.MaintenanceController()
    second = maintenance.MaintenanceController()
    first_registration = maintenance.register_controller(first)
    try:
        assert maintenance.active_controller() is first
        second_registration = maintenance.register_controller(second)
        try:
            assert maintenance.active_controller() is second
            assert first_registration.close() is True
            assert maintenance.active_controller() is second
        finally:
            second_registration.close()
        assert maintenance.active_controller() is None
    finally:
        first_registration.close()
    assert maintenance.active_controller() is None


@pytest.mark.unit
def test_worker_handles_should_require_real_completion_and_closed_ticket_rejection() -> None:
    controller = maintenance.MaintenanceController()
    ticket = controller.acquire_root("synthetic_worker")
    completion = threading.Event()
    try:
        controller.attach_worker(ticket, maintenance.CompletionSignalledWorker(completion))
        assert controller.snapshot().live_workers == 1
        completion.set()
        assert controller.snapshot().live_workers == 0

        future: concurrent.futures.Future[str] = concurrent.futures.Future()
        controller.attach_worker(ticket, future)
        assert controller.snapshot().live_workers == 1
        future.set_result("done")
        assert controller.snapshot().live_workers == 0

        with pytest.raises((TypeError, maintenance.TicketOwnershipError)):
            controller.attach_worker(ticket, object())  # type: ignore[arg-type]
        ticket.close()
        assert controller.wait_for_quiescence(0.1).drained is True
        with pytest.raises(maintenance.TicketOwnershipError):
            controller.attach_worker(ticket, maintenance.CompletionSignalledWorker(completion))
        with pytest.raises(TypeError):
            controller.open_child_for_current("child", worker=object())
        assert controller.snapshot().active_tickets == 0
    finally:
        ticket.close()


@pytest.mark.unit
def test_worker_handles_should_fail_closed_when_observation_raises() -> None:
    class RaisingCompletion:
        def is_set(self) -> bool:
            raise RuntimeError("synthetic completion read failure")

    class RaisingThread(threading.Thread):
        def is_alive(self) -> bool:
            raise RuntimeError("synthetic thread probe failure")

    class RaisingFuture(concurrent.futures.Future):
        def done(self) -> bool:
            raise RuntimeError("synthetic future probe failure")

    controller = maintenance.MaintenanceController()
    ticket = controller.acquire_root("synthetic_worker")
    for expected_count, worker in enumerate(
        (
            maintenance.CompletionSignalledWorker(RaisingCompletion()),
            RaisingThread(),
            RaisingFuture(),
        ),
        start=1,
    ):
        controller.attach_worker(ticket, worker)
        assert controller.snapshot().live_workers == expected_count
    ticket.close()

    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.2)"])
    process_controller = maintenance.MaintenanceController()
    process_ticket = process_controller.acquire_root("synthetic_process")
    try:
        process_controller.attach_worker(process_ticket, process)
        assert process_controller.snapshot().live_workers == 1
        process.wait(timeout=5)
        assert process_controller.snapshot().live_workers == 0
    finally:
        process_ticket.close()
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)


@pytest.mark.unit
def test_asyncio_future_completion_and_adapter_validation() -> None:
    class InvalidAdapter:
        name = "invalid"

    async def scenario() -> None:
        controller = maintenance.MaintenanceController()
        ticket = controller.acquire_root("synthetic_worker")
        future = asyncio.get_running_loop().create_future()
        try:
            controller.attach_worker(ticket, future)
            assert controller.snapshot().live_workers == 1
            future.set_result(None)
            assert controller.snapshot().live_workers == 0
        finally:
            ticket.close()

        with pytest.raises(ValueError):
            controller.register_drain_adapter(SimpleNamespace(name="", stop_and_drain=lambda _t: None))
        with pytest.raises(TypeError):
            controller.register_drain_adapter(InvalidAdapter())
        with pytest.raises(ValueError):
            controller.require_backend("")

    asyncio.run(scenario())


@pytest.mark.unit
def test_controller_transition_guards_and_none_controller_install() -> None:
    controller = maintenance.MaintenanceController()
    with pytest.raises(maintenance.MaintenanceStateError):
        controller.fence_engine()
    with pytest.raises(ValueError):
        controller.close_admission("unsupported")
    controller.require_backend("system_backup")
    assert controller.required_backends() == ("system_backup",)
    controller.clear_required_backend("system_backup")
    assert controller.required_backends() == ()

    with maintenance.install_controller(controller):
        with maintenance.install_controller(None):
            assert maintenance.active_controller() is None
        assert maintenance.active_controller() is controller
    assert maintenance.active_controller() is None
