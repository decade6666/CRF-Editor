"""C8 maintenance admission tickets, typed drain adapters and the engine fence.

This module owns request/lifetime admission and the process-local maintenance
state machine.  It deliberately does not perform restore/switch work: recovery
coordinators and typed drain adapters are supplied by callers.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import contextvars
import json
import os
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Iterator, Protocol, runtime_checkable

from src.services.system_recovery_types import (
    INITIALIZED,
    MAINTENANCE_RECOVERY_BLOCKED,
    MAINTENANCE_RECOVERY_IN_PROGRESS,
    MAINTENANCE_NORMAL,
    MAX_PROJECTION_PAGE,
    PRE_FENCE_PHASES,
    TERMINAL_PHASES,
)

import hashlib as _baseline_hashlib
import stat as _baseline_stat
from pathlib import Path as _baseline_Path

from src.services.system_backup_types import (
    MAX_DB_BYTES as _baseline_MAX_DB_BYTES,
    MAX_FILES as _baseline_MAX_FILES,
    MAX_SET_BYTES as _baseline_MAX_SET_BYTES,
)
from src.services.system_recovery_types import canonical_bytes as _baseline_canonical_bytes
from src.services.system_recovery_types import RecoveryJournalEntry

_ALLOWED_PUBLIC_CODES = frozenset({MAINTENANCE_RECOVERY_IN_PROGRESS, MAINTENANCE_RECOVERY_BLOCKED})
_MAINTENANCE_DETAIL = "Service temporarily unavailable for maintenance"
_WAIT_POLL_SECONDS = 0.02
_REQUEST_LOCK_POLL_SECONDS = 0.05
# Ticket kinds whose long-held tickets refuse a restore before maintenance.
_ADMISSION_TICKET_KINDS = frozenset({"http_request", "screenshot_thread"})


class AdmissionClosed(RuntimeError):
    """New ordinary work was refused by the maintenance admission gate."""

    def __init__(self, public_code: str) -> None:
        code = public_code if public_code in _ALLOWED_PUBLIC_CODES else MAINTENANCE_RECOVERY_BLOCKED
        super().__init__(code)
        self.public_code = code


class TicketOwnershipError(RuntimeError):
    """A child ticket was requested from a missing, closed or foreign parent."""


class MaintenanceStateError(RuntimeError):
    """The maintenance state machine rejected an unsafe transition."""


class EngineFencedError(RuntimeError):
    """Creating or obtaining the business database engine is fenced."""


@dataclass(frozen=True)
class AdapterDrainResult:
    backend: str
    drained: bool
    detail_code: str = ""
    unadapted: tuple[str, ...] = ()


@runtime_checkable
class MaintenanceDrainAdapter(Protocol):
    """Typed stop-and-drain seam owned by each background subsystem."""

    name: str

    async def stop_and_drain(self, timeout: float) -> AdapterDrainResult: ...


@dataclass(frozen=True)
class MaintenanceSnapshot:
    admission_open: bool
    public_code: str | None
    engine_allowed: bool
    epoch: int
    active_tickets: int
    active_ordinary: int
    active_coordinator: int
    active_children: int
    live_workers: int
    state: str


@dataclass(frozen=True)
class DrainWaitResult:
    drained: bool
    timed_out: bool
    active_tickets: int
    active_children: int
    live_workers: int


@dataclass(frozen=True)
class DrainResult:
    drained: bool
    timed_out: bool
    reason_code: str
    remaining_tickets: int
    remaining_children: int
    live_workers: int
    adapters: tuple[AdapterDrainResult, ...] = ()
    unadapted_backends: tuple[str, ...] = ()
    checked_out_connections: int = 0
    open_db_handles: int = 0
    engine_disposed: bool = False


class TicketHandle:
    """Explicit ownership token for admitted or detached internal work."""

    def __init__(self, controller: "MaintenanceController", ticket_id: int, kind: str, epoch: int) -> None:
        self._controller = controller
        self.ticket_id = ticket_id
        self.kind = kind
        self._epoch = epoch
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        self._controller.release(self)

    def __repr__(self) -> str:
        return f"TicketHandle(id={self.ticket_id}, kind={self.kind!r}, closed={self._closed})"


@dataclass
class _TicketState:
    handle: TicketHandle
    ticket_id: int
    kind: str
    parent_id: int | None
    coordinator_family: bool
    epoch: int
    created_at: float
    closed: bool = False
    worker: object | None = None


@dataclass
class _WorkerEntry:
    ticket_id: int
    coordinator_family: bool
    worker: object


@dataclass(frozen=True)
class _DrainProof:
    config: Any
    snapshot: Any
    status: str
    request_total: int
    requests: tuple[tuple[str, str], ...]
    active_journals: tuple[tuple[str, int], ...]
    config_paths: object | None = None
    process_lock: object | None = None
    active_journal_prefixes: tuple[tuple[str, tuple[RecoveryJournalEntry, ...]], ...] = ()
    live_baseline: _LiveBaseline | None = None
    reopen_allowed: bool = True


class CompletionSignalledWorker:
    """Worker handle whose completion event is set only after real work ends."""

    def __init__(self, completion: threading.Event) -> None:
        self.completion = completion

    def is_alive(self) -> bool:
        return not self.completion.is_set()


_CURRENT_TICKET: contextvars.ContextVar[tuple["MaintenanceController", TicketHandle] | None] = contextvars.ContextVar(
    "crf_c8_current_ticket", default=None
)


def _validate_worker_handle(worker: object) -> None:
    if isinstance(
        worker,
        (
            CompletionSignalledWorker,
            threading.Thread,
            concurrent.futures.Future,
            asyncio.Future,
            subprocess.Popen,
        ),
    ):
        return
    raise TypeError(f"unsupported worker handle type: {type(worker).__name__}")


def _worker_alive(worker: object) -> bool:
    if isinstance(worker, CompletionSignalledWorker):
        try:
            return not bool(worker.completion.is_set())
        except Exception:  # noqa: BLE001 - unreadable handle is not proven stopped
            return True
    if isinstance(worker, threading.Thread):
        try:
            return bool(worker.is_alive())
        except Exception:  # noqa: BLE001
            return True
    if isinstance(worker, asyncio.Future):
        try:
            if not worker.done():
                return True
            if worker.cancelled():
                # Cancelling a Future does not prove the underlying thread stopped.
                return True
            return False
        except Exception:  # noqa: BLE001
            return True
    if isinstance(worker, concurrent.futures.Future):
        try:
            return not bool(worker.done())
        except Exception:  # noqa: BLE001
            return True
    if isinstance(worker, subprocess.Popen):
        try:
            return worker.poll() is None
        except Exception:  # noqa: BLE001
            return True
    return True


class MaintenanceController:
    """Process-local admission and maintenance state machine."""

    def __init__(self, *, config: Any = None, clock: Any = None) -> None:
        self._config = config
        self._clock = clock or time.monotonic
        self._owner_pid = os.getpid()
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._epoch = 1
        self._next_ticket_id = 1
        self._tickets: dict[int, _TicketState] = {}
        self._workers: list[_WorkerEntry] = []
        self._admission_open = True
        self._public_code: str | None = None
        self._engine_allowed = True
        self._adapters: dict[str, MaintenanceDrainAdapter] = {}
        self._required_backends: set[str] = set()
        self._drain_proof: _DrainProof | None = None
        self._reopening = False
        self._requests_held = False
        self._process_lock: Any = None

    def attach_process_lock(self, lock: Any) -> None:
        with self._cond:
            self._process_lock = lock

    def _verify_process_lock_locked(self) -> None:
        if self._process_lock is None:
            return
        try:
            self._process_lock.verify()
        except Exception as exc:  # noqa: BLE001 - replaced/unreadable lock is unsafe
            raise MaintenanceStateError("lifecycle lock verification failed") from exc

    @classmethod
    def blocked(
        cls, *, config: Any = None, clock: Any = None, public_code: str = MAINTENANCE_RECOVERY_BLOCKED
    ) -> "MaintenanceController":
        controller = cls(config=config, clock=clock)
        controller._admission_open = False
        controller._public_code = public_code if public_code in _ALLOWED_PUBLIC_CODES else MAINTENANCE_RECOVERY_BLOCKED
        controller._engine_allowed = False
        return controller

    def database_path(self) -> str | None:
        db_path = getattr(self._config, "db_path", None)
        return str(db_path) if db_path else None

    def _owner_matches_process(self) -> bool:
        return self._owner_pid == os.getpid()

    def _new_ticket_locked(self, kind: str, *, parent_id: int | None, coordinator_family: bool) -> TicketHandle:
        if not isinstance(kind, str) or not kind:
            raise ValueError("ticket kind must be a non-empty string")
        ticket_id = self._next_ticket_id
        self._next_ticket_id += 1
        handle = TicketHandle(self, ticket_id, kind, self._epoch)
        self._tickets[ticket_id] = _TicketState(
            handle=handle,
            ticket_id=ticket_id,
            kind=kind,
            parent_id=parent_id,
            coordinator_family=coordinator_family,
            epoch=self._epoch,
            created_at=self._clock(),
        )
        return handle

    def acquire_root(self, kind: str = "http_request") -> TicketHandle:
        with self._cond:
            if not self._owner_matches_process():
                raise AdmissionClosed(MAINTENANCE_RECOVERY_BLOCKED)
            if not self._admission_open:
                raise AdmissionClosed(self._public_code or MAINTENANCE_RECOVERY_BLOCKED)
            return self._new_ticket_locked(kind, parent_id=None, coordinator_family=False)

    def acquire_request(self) -> TicketHandle:
        # A reopen holds the lock while it checks files; the event loop must not wait for it.
        while self._reopening or not self._cond.acquire(timeout=_REQUEST_LOCK_POLL_SECONDS):
            if self._reopening:
                raise AdmissionClosed(MAINTENANCE_RECOVERY_IN_PROGRESS)
        try:
            if self._requests_held and self._admission_open:
                raise AdmissionClosed(MAINTENANCE_RECOVERY_IN_PROGRESS)
            return self.acquire_root("http_request")
        finally:
            self._cond.release()

    def release_requests(self) -> None:
        """Admit requests again after a reopen that held them until the background jobs were back."""
        with self._cond:
            self._requests_held = False
            self._cond.notify_all()

    def acquire_coordinator(self, kind: str = "coordinator") -> TicketHandle:
        with self._cond:
            if not self._owner_matches_process():
                raise AdmissionClosed(MAINTENANCE_RECOVERY_BLOCKED)
            return self._new_ticket_locked(kind, parent_id=None, coordinator_family=True)

    def open_child(self, parent: TicketHandle | None, kind: str, *, worker: object | None = None) -> TicketHandle:
        if parent is None or not isinstance(parent, TicketHandle) or parent._controller is not self:
            raise TicketOwnershipError("child work requires an owned parent ticket")
        if worker is not None:
            _validate_worker_handle(worker)
        with self._cond:
            if not self._owner_matches_process():
                raise TicketOwnershipError("controller belongs to another process")
            state = self._tickets.get(parent.ticket_id)
            if state is None or state.closed or parent.closed or state.epoch != self._epoch:
                raise TicketOwnershipError("parent ticket is closed or from another epoch")
            child = self._new_ticket_locked(
                kind, parent_id=parent.ticket_id, coordinator_family=state.coordinator_family
            )
            if worker is not None:
                self._attach_worker_locked(child, worker)
            return child

    def open_child_for_current(self, kind: str, *, worker: object | None = None) -> TicketHandle:
        """Open a child of the bound ticket, or an admitted detached ticket when none is bound."""
        if worker is not None:
            _validate_worker_handle(worker)
        parent = current_ticket(self)
        if parent is not None:
            return self.open_child(parent, kind, worker=worker)
        handle = self.acquire_root(kind)
        try:
            if worker is not None:
                self.attach_worker(handle, worker)
        except BaseException:
            handle.close()
            raise
        return handle

    def _attach_worker_locked(self, handle: TicketHandle, worker: object) -> None:
        _validate_worker_handle(worker)
        state = self._tickets.get(handle.ticket_id)
        if state is None or state.closed or state.epoch != self._epoch or handle.closed:
            raise TicketOwnershipError("worker ticket is closed or from another epoch")
        state.worker = worker
        self._workers.append(
            _WorkerEntry(ticket_id=handle.ticket_id, coordinator_family=state.coordinator_family, worker=worker)
        )

    def attach_worker(self, handle: TicketHandle, worker: object) -> None:
        if not isinstance(handle, TicketHandle) or handle._controller is not self:
            raise TicketOwnershipError("worker requires an owned ticket")
        _validate_worker_handle(worker)
        with self._cond:
            if not self._owner_matches_process():
                raise TicketOwnershipError("controller belongs to another process")
            self._attach_worker_locked(handle, worker)

    def _prune_workers_locked(self) -> None:
        self._workers = [entry for entry in self._workers if _worker_alive(entry.worker)]

    def release(self, handle: TicketHandle) -> None:
        if not isinstance(handle, TicketHandle) or handle._controller is not self:
            return
        with self._cond:
            state = self._tickets.get(handle.ticket_id)
            if state is None or state.handle is not handle:
                handle._closed = True
                return
            if state.closed:
                handle._closed = True
                return
            state.closed = True
            handle._closed = True
            self._tickets.pop(handle.ticket_id, None)
            self._prune_workers_locked()
            self._cond.notify_all()

    def has_stale_admission_ticket(
        self, max_age: float, *, exclude_ticket_id: int | None = None, now: float | None = None
    ) -> bool:
        """True when an ordinary request or screenshot ticket is older than ``max_age`` seconds."""
        current = self._clock() if now is None else now
        with self._cond:
            for state in self._tickets.values():
                if state.closed or state.coordinator_family or state.ticket_id == exclude_ticket_id:
                    continue
                if state.kind in _ADMISSION_TICKET_KINDS and current - state.created_at > max_age:
                    return True
        return False

    def close_admission(self, public_code: str = MAINTENANCE_RECOVERY_IN_PROGRESS) -> None:
        if public_code not in _ALLOWED_PUBLIC_CODES:
            raise ValueError("unsupported maintenance public code")
        with self._cond:
            if self._public_code == MAINTENANCE_RECOVERY_BLOCKED:
                self._admission_open = False
                self._engine_allowed = False
                self._cond.notify_all()
                return
            self._admission_open = False
            self._public_code = public_code
            if public_code == MAINTENANCE_RECOVERY_BLOCKED:
                self._engine_allowed = False
            self._cond.notify_all()

    def fence_engine(self) -> None:
        with self._cond:
            if self._admission_open:
                raise MaintenanceStateError("admission must close before fencing the engine")
            self._engine_allowed = False
            self._cond.notify_all()

    def mark_blocked(self) -> None:
        with self._cond:
            self._admission_open = False
            self._public_code = MAINTENANCE_RECOVERY_BLOCKED
            self._engine_allowed = False
            self._drain_proof = None
            self._cond.notify_all()

    def owned_work_remaining(self) -> tuple[int, int, int, int]:
        with self._cond:
            if not self._owner_matches_process():
                return (1, 0, 0, len(self._tickets))
            self._prune_workers_locked()
            children = sum(1 for state in self._tickets.values() if state.parent_id is not None)
            return (len(self._tickets), children, len(self._workers), len(self._tickets))

    def has_owned_work(self) -> bool:
        tickets, _children, workers, _total = self.owned_work_remaining()
        return bool(tickets or workers)

    def engine_gate_allowed(self) -> bool:
        with self._cond:
            if not self._owner_matches_process():
                return False
            return self._engine_allowed

    def _quiescence_probe_locked(
        self, exclude_coordinator: bool, exclude_ticket_id: int | None
    ) -> tuple[int, int, int, int]:
        self._prune_workers_locked()
        eligible = [
            state
            for state in self._tickets.values()
            if state.ticket_id != exclude_ticket_id and not (exclude_coordinator and state.coordinator_family)
        ]
        children = sum(1 for state in eligible if state.parent_id is not None)
        live_workers = [
            entry
            for entry in self._workers
            if entry.ticket_id != exclude_ticket_id and not (exclude_coordinator and entry.coordinator_family)
        ]
        return len(eligible), children, len(live_workers), len(self._tickets)

    def wait_for_quiescence(
        self,
        timeout: float,
        *,
        exclude_coordinator: bool = True,
        exclude_ticket_id: int | None = None,
    ) -> DrainWaitResult:
        deadline = self._clock() + max(0.0, float(timeout))
        with self._cond:
            while True:
                active, children, live_workers, _ = self._quiescence_probe_locked(
                    exclude_coordinator, exclude_ticket_id
                )
                if active == 0 and live_workers == 0:
                    return DrainWaitResult(True, False, 0, 0, 0)
                remaining = deadline - self._clock()
                if remaining <= 0:
                    return DrainWaitResult(False, True, active, children, live_workers)
                wait_time = min(remaining, _WAIT_POLL_SECONDS) if live_workers and active == 0 else remaining
                self._cond.wait(max(0.0, wait_time))

    async def _wait_quiescence_async(
        self,
        timeout: float,
        *,
        exclude_coordinator: bool = True,
        exclude_ticket_id: int | None = None,
    ) -> DrainWaitResult:
        deadline = time.monotonic() + max(0.0, float(timeout))
        while True:
            with self._cond:
                active, children, live_workers, _ = self._quiescence_probe_locked(
                    exclude_coordinator, exclude_ticket_id
                )
            if active == 0 and live_workers == 0:
                return DrainWaitResult(True, False, 0, 0, 0)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return DrainWaitResult(False, True, active, children, live_workers)
            await asyncio.sleep(min(0.005, remaining))

    def snapshot(self) -> MaintenanceSnapshot:
        with self._cond:
            active_ordinary = sum(1 for state in self._tickets.values() if not state.coordinator_family)
            active_coordinator = len(self._tickets) - active_ordinary
            children = sum(1 for state in self._tickets.values() if state.parent_id is not None)
            self._prune_workers_locked()
            if self._public_code == MAINTENANCE_RECOVERY_BLOCKED:
                state = "blocked"
            elif self._admission_open and self._engine_allowed:
                state = "normal"
            elif self._engine_allowed:
                state = "closing"
            else:
                state = "fenced"
            return MaintenanceSnapshot(
                admission_open=self._admission_open,
                public_code=self._public_code,
                engine_allowed=self._engine_allowed,
                epoch=self._epoch,
                active_tickets=len(self._tickets),
                active_ordinary=active_ordinary,
                active_coordinator=active_coordinator,
                active_children=children,
                live_workers=len(self._workers),
                state=state,
            )

    def register_drain_adapter(self, adapter: MaintenanceDrainAdapter) -> None:
        name = getattr(adapter, "name", None)
        if not isinstance(name, str) or not name:
            raise ValueError("drain adapter requires a non-empty name")
        if not callable(getattr(adapter, "stop_and_drain", None)):
            raise TypeError("drain adapter must implement stop_and_drain")
        with self._cond:
            self._adapters[name] = adapter
            self._cond.notify_all()

    def unregister_drain_adapter(self, name: str) -> None:
        with self._cond:
            self._adapters.pop(name, None)
            self._cond.notify_all()

    def require_backend(self, name: str) -> None:
        if not isinstance(name, str) or not name:
            raise ValueError("backend name must be non-empty")
        with self._cond:
            self._required_backends.add(name)
            self._cond.notify_all()

    def clear_required_backend(self, name: str) -> None:
        with self._cond:
            self._required_backends.discard(name)
            self._cond.notify_all()

    def adapter_names(self) -> tuple[str, ...]:
        with self._cond:
            return tuple(sorted(self._adapters))

    def required_backends(self) -> tuple[str, ...]:
        with self._cond:
            return tuple(sorted(self._required_backends))

    async def drain_for_maintenance(
        self, timeout: float = 180.0, *, exclude_ticket: TicketHandle | None = None
    ) -> DrainResult:
        deadline = time.monotonic() + max(0.0, float(timeout))
        with self._cond:
            if not self._owner_matches_process() or self._public_code == MAINTENANCE_RECOVERY_BLOCKED:
                self._drain_proof = None
                return DrainResult(False, False, "blocked", len(self._tickets), 0, 0)
            if self._admission_open:
                self._admission_open = False
                self._public_code = MAINTENANCE_RECOVERY_IN_PROGRESS
                self._cond.notify_all()
            adapters = list(self._adapters.items())
            missing = sorted(self._required_backends - set(self._adapters))
            exclude_ticket_id = exclude_ticket.ticket_id if exclude_ticket is not None else None

        adapter_results: list[AdapterDrainResult] = []
        failed: list[str] = []
        unadapted: list[str] = list(missing)
        for name, adapter in adapters:
            remaining = max(0.0, deadline - time.monotonic())
            try:
                result = await asyncio.wait_for(adapter.stop_and_drain(remaining), timeout=max(0.001, remaining))
            except asyncio.TimeoutError:
                failed.append(name)
                adapter_results.append(AdapterDrainResult(backend=name, drained=False, detail_code="timeout"))
                continue
            except Exception:  # noqa: BLE001 - adapter failure becomes blocked maintenance
                failed.append(name)
                adapter_results.append(AdapterDrainResult(backend=name, drained=False, detail_code="failed"))
                continue
            if not isinstance(result, AdapterDrainResult):
                failed.append(name)
                adapter_results.append(AdapterDrainResult(backend=name, drained=False, detail_code="invalid_result"))
                continue
            adapter_results.append(result)
            if result.unadapted:
                unadapted.extend(result.unadapted)
            if not result.drained and not result.unadapted:
                failed.append(name)

        wait_result = await self._wait_quiescence_async(
            max(0.0, deadline - time.monotonic()),
            exclude_coordinator=True,
            exclude_ticket_id=exclude_ticket_id,
        )
        unadapted_sorted = tuple(sorted(set(unadapted)))
        if unadapted_sorted:
            reason = "adapter_unadapted"
        elif failed:
            reason = "adapter_failed"
        elif wait_result.timed_out:
            reason = "timeout"
        else:
            reason = "ok"

        if reason != "ok":
            with self._cond:
                self._admission_open = False
                self._public_code = MAINTENANCE_RECOVERY_BLOCKED
                self._engine_allowed = False
                self._drain_proof = None
                self._cond.notify_all()
            return DrainResult(
                drained=False,
                timed_out=wait_result.timed_out or reason == "timeout",
                reason_code=reason,
                remaining_tickets=wait_result.active_tickets,
                remaining_children=wait_result.active_children,
                live_workers=wait_result.live_workers,
                adapters=tuple(adapter_results),
                unadapted_backends=unadapted_sorted,
            )

        with self._cond:
            # A block set while this drain waited (shutdown, lost authentication) is final.
            blocked = self._public_code == MAINTENANCE_RECOVERY_BLOCKED
            self._admission_open = False
            self._engine_allowed = False
            if not blocked:
                self._public_code = MAINTENANCE_RECOVERY_IN_PROGRESS
            self._cond.notify_all()
        if blocked:
            return DrainResult(
                drained=False,
                timed_out=False,
                reason_code="blocked",
                remaining_tickets=wait_result.active_tickets,
                remaining_children=wait_result.active_children,
                live_workers=wait_result.live_workers,
                adapters=tuple(adapter_results),
            )

        try:
            from src.database import quiesce_engine_for_maintenance

            proof = await self._run_owned("engine_shutdown", quiesce_engine_for_maintenance)
        except Exception as exc:  # noqa: BLE001 - bounded refusal keeps maintenance blocked
            with self._cond:
                self._engine_allowed = False
                self._public_code = MAINTENANCE_RECOVERY_BLOCKED
                self._drain_proof = None
                self._cond.notify_all()
            return DrainResult(
                drained=False,
                timed_out=False,
                reason_code="engine_refused",
                remaining_tickets=wait_result.active_tickets,
                remaining_children=wait_result.active_children,
                live_workers=wait_result.live_workers,
                adapters=tuple(adapter_results),
                unadapted_backends=unadapted_sorted,
                checked_out_connections=int(getattr(exc, "checked_out", 0) or 0),
                open_db_handles=int(getattr(exc, "open_handles", 0) or 0),
            )

        try:
            # Hashing the live files can take long; the event loop keeps answering meanwhile.
            drain_proof = await self._run_owned("drain_proof", lambda: self._capture_drain_proof(deadline=deadline))
        except Exception:  # noqa: BLE001 - unverifiable durable state cannot authorize reopen
            with self._cond:
                self._engine_allowed = False
                self._public_code = MAINTENANCE_RECOVERY_BLOCKED
                self._drain_proof = None
                self._cond.notify_all()
            return DrainResult(
                drained=False,
                timed_out=False,
                reason_code="state_refused",
                remaining_tickets=wait_result.active_tickets,
                remaining_children=wait_result.active_children,
                live_workers=wait_result.live_workers,
                adapters=tuple(adapter_results),
                unadapted_backends=unadapted_sorted,
                checked_out_connections=proof.checked_out_connections,
                open_db_handles=proof.open_db_handles,
                engine_disposed=proof.disposed_engine,
            )

        with self._cond:
            if self._public_code == MAINTENANCE_RECOVERY_BLOCKED:
                self._drain_proof = None
            else:
                self._drain_proof = drain_proof
            self._cond.notify_all()
        if self._drain_proof is None:
            return DrainResult(
                drained=False,
                timed_out=False,
                reason_code="blocked",
                remaining_tickets=wait_result.active_tickets,
                remaining_children=wait_result.active_children,
                live_workers=wait_result.live_workers,
                adapters=tuple(adapter_results),
                unadapted_backends=unadapted_sorted,
                checked_out_connections=proof.checked_out_connections,
                open_db_handles=proof.open_db_handles,
                engine_disposed=proof.disposed_engine,
            )
        return DrainResult(
            drained=True,
            timed_out=False,
            reason_code="ok",
            remaining_tickets=wait_result.active_tickets,
            remaining_children=wait_result.active_children,
            live_workers=wait_result.live_workers,
            adapters=tuple(adapter_results),
            unadapted_backends=unadapted_sorted,
            checked_out_connections=proof.checked_out_connections,
            open_db_handles=proof.open_db_handles,
            engine_disposed=proof.disposed_engine,
        )

    async def _run_owned(self, kind: str, work: Callable[[], Any]) -> Any:
        """Run one drain step on a thread that stays registered until it ends, also after a cancel."""
        ticket = self.acquire_coordinator(kind)
        claim_lock = threading.Lock()
        claim = {"state": "pending"}

        def run() -> Any:
            with claim_lock:
                if claim["state"] != "pending":
                    return None
                claim["state"] = "running"
            try:
                return work()
            finally:
                ticket.close()

        try:
            future = asyncio.get_running_loop().run_in_executor(None, run)
        except BaseException:
            # A failed submission may still be taken by a worker: only unclaimed work is given up.
            with claim_lock:
                abandoned = claim["state"] == "pending"
                if abandoned:
                    claim["state"] = "abandoned"
            if abandoned:
                ticket.close()
            raise
        try:
            return await asyncio.shield(future)
        except asyncio.CancelledError:
            # The thread cannot be stopped; it closes its own ticket when it ends.
            self.mark_blocked()
            raise

    def _capture_drain_proof(self, *, deadline: float | None = None) -> _DrainProof:
        from src.services import system_recovery_generation as generation
        from src.services.system_recovery_control import SystemRecoveryControl

        config = self._config
        if config is None:
            raise MaintenanceStateError("controller config is required for durable drain proof")
        with self._cond:
            if not self._owner_matches_process():
                raise MaintenanceStateError("forked process cannot capture drain proof")
            self._verify_process_lock_locked()
            sampled_lock = self._process_lock
        inspection = generation.inspect_installation(config)
        if (
            inspection.state != INITIALIZED
            or inspection.pending_fence is not None
            or not inspection.active_db_present
            or inspection.snapshot is None
        ):
            raise MaintenanceStateError("installation state does not allow a pre-fence drain")
        control = SystemRecoveryControl(config)
        try:
            status = control.maintenance_status()
            page = control.list_requests(limit=MAX_PROJECTION_PAGE)
            nonterminal = [item for item in page.items if item.phase not in TERMINAL_PHASES]
            journals: list[tuple[str, int]] = []
            active_pages: list[tuple[str, tuple[RecoveryJournalEntry, ...]]] = []
            if status not in (MAINTENANCE_NORMAL, MAINTENANCE_RECOVERY_IN_PROGRESS):
                raise MaintenanceStateError("maintenance status is not reopenable")
            if len(page.items) != min(page.total, page.limit):
                raise MaintenanceStateError("recovery request projection is incomplete")
            if any(item.phase not in PRE_FENCE_PHASES for item in nonterminal):
                raise MaintenanceStateError("recovery request is already past the pre-fence phase")
            if inspection.active_request_pending and not nonterminal:
                raise MaintenanceStateError("active request marker has no observable request")
            if status == MAINTENANCE_NORMAL and (inspection.active_request_pending or nonterminal):
                raise MaintenanceStateError("maintenance status disagrees with observable requests")
            for item in nonterminal:
                journal = control.list_journal(item.request_id, limit=MAX_PROJECTION_PAGE)
                if journal.total > journal.limit or journal.total != len(journal.items):
                    raise MaintenanceStateError("recovery request journal is incomplete")
                journals.append((item.request_id, journal.total))
                active_pages.append((item.request_id, journal.items))
        finally:
            control.close()
        with self._cond:
            self._verify_process_lock_locked()
        config_paths, process_lock, live_baseline = _audit_capture_drain_candidate(
            self,
            config=config,
            deadline=deadline,
            sampled_lock=sampled_lock,
            inspection=inspection,
            status=status,
            page=page,
            journals=tuple(journals),
            active_journal_prefixes=tuple(active_pages),
        )
        if inspection.artifact_count != 0:
            from src.services.system_recovery_retention import leftovers_recognised

            if (
                live_baseline is None
                or not leftovers_recognised(config, inspection.snapshot)
                or generation.inspect_installation(config) != inspection
            ):
                raise MaintenanceStateError("leftover recovery files are not recognised")
        return _DrainProof(
            config=config,
            snapshot=inspection.snapshot,
            status=status,
            request_total=page.total,
            requests=tuple((item.request_id, item.phase) for item in page.items),
            active_journals=tuple(journals),
            config_paths=config_paths,
            process_lock=process_lock,
            active_journal_prefixes=tuple(active_pages),
            live_baseline=live_baseline,
            # Reopening in this process is proven only without leftovers and with every request visible.
            reopen_allowed=inspection.artifact_count == 0 and page.total <= page.limit,
        )

    def _verify_reopen_authority_locked(self, proof: _DrainProof | None) -> None:
        from src.services import system_recovery_generation as generation
        from src.services.system_recovery_control import SystemRecoveryControl
        from src.services.system_recovery_types import BLOCKED_ARTIFACTS

        if proof is None or proof.config is not self._config:
            raise MaintenanceStateError("reopen requires a proven pre-fence drain")
        if not proof.reopen_allowed:
            raise MaintenanceStateError("this drain does not allow reopening")
        self._verify_process_lock_locked()
        if any(phase == "staged_verified" for _request_id, phase in proof.requests) or any(
            entry.event_code == "staged_verified"
            for _request_id, entries in proof.active_journal_prefixes
            for entry in entries
        ):
            raise MaintenanceStateError("staged recovery request cannot reopen before switch")
        try:
            inspection = generation.inspect_installation(proof.config)
        except Exception as exc:  # noqa: BLE001 - unknown state refuses reopen
            raise MaintenanceStateError("installation state is unknown") from exc
        if inspection.state == BLOCKED_ARTIFACTS and inspection.artifact_count > 0:
            self._audit_verify_reopen_locked(proof, inspection)
            return
        if (
            inspection.state != INITIALIZED
            or inspection.pending_fence is not None
            or inspection.artifact_count != 0
            or inspection.active_request_pending
            or not inspection.active_db_present
            or inspection.snapshot != proof.snapshot
        ):
            raise MaintenanceStateError("installation or generation changed since drain")
        control = SystemRecoveryControl(proof.config)
        try:
            status = control.maintenance_status()
            page = control.list_requests(limit=MAX_PROJECTION_PAGE)
            if status != MAINTENANCE_NORMAL:
                raise MaintenanceStateError("maintenance status is not normal")
            if page.total != proof.request_total or page.total > page.limit or len(page.items) != page.total:
                raise MaintenanceStateError("recovery request set changed since drain")
            current = {item.request_id: item.phase for item in page.items}
            if set(current) != {request_id for request_id, _phase in proof.requests}:
                raise MaintenanceStateError("recovery request identity changed since drain")
            for request_id, recorded_phase in proof.requests:
                current_phase = current[request_id]
                if recorded_phase in TERMINAL_PHASES:
                    if current_phase != recorded_phase:
                        raise MaintenanceStateError("terminal recovery request changed")
                elif recorded_phase in PRE_FENCE_PHASES:
                    if current_phase != "aborted_before_switch":
                        raise MaintenanceStateError("pre-fence request did not abort before switch")
                else:
                    raise MaintenanceStateError("recorded request phase is not pre-fence")
            for request_id, recorded_total in proof.active_journals:
                journal = control.list_journal(request_id, limit=MAX_PROJECTION_PAGE)
                if journal.total > journal.limit or journal.total != len(journal.items):
                    raise MaintenanceStateError("recovery request journal is incomplete")
                if any(entry.event_code == "staged_verified" for entry in journal.items):
                    raise MaintenanceStateError("staged recovery request cannot reopen before switch")
                new_events = [entry.event_code for entry in journal.items if entry.seq > recorded_total]
                # The coordinator records ``quiescent`` right after the drain, before it creates any file.
                if new_events not in (["aborted_before_switch"], ["quiescent", "aborted_before_switch"]):
                    raise MaintenanceStateError("pre-fence request history changed since drain")
        finally:
            control.close()
        if proof.live_baseline is not None:
            from src.services.system_recovery_storage import phase_guard

            try:
                baseline = _capture_live_baseline(proof.config, deadline=phase_guard("verify").deadline)
            except Exception as exc:  # noqa: BLE001 - unreadable live files refuse reopen
                raise MaintenanceStateError("live data is unprovable since drain") from exc
            if baseline != proof.live_baseline:
                raise MaintenanceStateError("live data changed since drain")
        self._verify_process_lock_locked()

    def reopen_pre_fence(self, *, hold_requests: bool = False, may_open: Callable[[], bool] | None = None) -> None:
        from src.database import reopen_engine_after_abort

        with self._cond:
            if not self._owner_matches_process():
                raise MaintenanceStateError("forked process cannot reopen maintenance")
            if self._reopening:
                raise MaintenanceStateError("reopen is already in progress")
            if self._drain_proof is None or self._admission_open or self._engine_allowed:
                raise MaintenanceStateError("reopen requires a proven pre-fence drain")
            active, children, live_workers, _ = self._quiescence_probe_locked(True, None)
            if active or children or live_workers:
                raise MaintenanceStateError("owned work is still active")
            proof = self._drain_proof
            self._reopening = True
            try:
                self._verify_reopen_authority_locked(proof)
                reopen_engine_after_abort()
                if self._drain_proof is not proof or self._public_code == MAINTENANCE_RECOVERY_BLOCKED:
                    raise MaintenanceStateError("drain proof was invalidated")
                if may_open is not None and not may_open():
                    raise MaintenanceStateError("the application is stopping")
                self._epoch += 1
                self._requests_held = hold_requests
                self._admission_open = True
                self._public_code = None
                self._engine_allowed = True
                self._drain_proof = None
                self._cond.notify_all()
            finally:
                self._reopening = False

    def reopen_after_recovery(
        self,
        rebind: Callable[[], None],
        *,
        hold_requests: bool = False,
        may_open: Callable[[], bool] | None = None,
    ) -> None:
        """Serve again after a finished restore; ``rebind`` must prove and bind the new state first."""
        from src.database import reopen_engine_after_abort

        with self._cond:
            if not self._owner_matches_process():
                raise MaintenanceStateError("forked process cannot reopen maintenance")
            if self._reopening:
                raise MaintenanceStateError("reopen is already in progress")
            if self._admission_open or self._engine_allowed or self._public_code != MAINTENANCE_RECOVERY_IN_PROGRESS:
                raise MaintenanceStateError("reopen requires fenced recovery maintenance")
            active, children, live_workers, _ = self._quiescence_probe_locked(True, None)
            if active or children or live_workers:
                raise MaintenanceStateError("owned work is still active")
            self._reopening = True
            try:
                self._verify_process_lock_locked()
                rebind()
                reopen_engine_after_abort()
                self._verify_process_lock_locked()
                if self._public_code != MAINTENANCE_RECOVERY_IN_PROGRESS:
                    raise MaintenanceStateError("maintenance was blocked while reopening")
                if may_open is not None and not may_open():
                    raise MaintenanceStateError("the application is stopping")
                self._epoch += 1
                self._requests_held = hold_requests
                self._admission_open = True
                self._public_code = None
                self._engine_allowed = True
                self._drain_proof = None
                self._cond.notify_all()
            finally:
                self._reopening = False

    def _audit_verify_reopen_locked(self, proof: _DrainProof, inspection: Any) -> None:
        try:
            _audit_verify_nonzero_reopen(self, proof, inspection)
        except Exception as exc:
            raise MaintenanceStateError("nonzero reopen audit is unprovable") from exc


_active_lock = threading.RLock()
_active_controller: MaintenanceController | None = None
_controller_registrations: list["ControllerRegistration"] = []


class ControllerRegistration:
    """One process-global controller slot that can be replaced without a gap."""

    def __init__(self, controller: MaintenanceController | None) -> None:
        self.controller = controller
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    def replace(self, controller: MaintenanceController | None) -> "ControllerRegistration":
        with _active_lock:
            if self._closed:
                raise MaintenanceStateError("controller registration is closed")
            self.controller = controller
            _refresh_active_controller_locked()
            return self

    def close(self) -> bool:
        global _controller_registrations
        with _active_lock:
            if self._closed:
                return False
            self._closed = True
            _controller_registrations = [item for item in _controller_registrations if item is not self]
            _refresh_active_controller_locked()
            return True


def _refresh_active_controller_locked() -> None:
    global _active_controller
    _active_controller = _controller_registrations[-1].controller if _controller_registrations else None


def register_controller(controller: MaintenanceController | None) -> ControllerRegistration:
    registration = ControllerRegistration(controller)
    with _active_lock:
        _controller_registrations.append(registration)
        _refresh_active_controller_locked()
    return registration


def active_controller() -> MaintenanceController | None:
    with _active_lock:
        return _active_controller


@contextlib.contextmanager
def install_controller(controller: MaintenanceController | None) -> Iterator[MaintenanceController | None]:
    registration = register_controller(controller)
    try:
        yield controller
    finally:
        registration.close()


def current_ticket(controller: MaintenanceController | None = None) -> TicketHandle | None:
    value = _CURRENT_TICKET.get()
    if value is None:
        return None
    bound_controller, handle = value
    if controller is not None and bound_controller is not controller:
        return None
    return handle


@contextlib.contextmanager
def bind_ticket(handle: TicketHandle | None) -> Iterator[TicketHandle | None]:
    if handle is None:
        yield None
        return
    token = _CURRENT_TICKET.set((handle._controller, handle))
    try:
        yield handle
    finally:
        _CURRENT_TICKET.reset(token)


def ensure_engine_allowed() -> None:
    controller = active_controller()
    if controller is not None and not controller.engine_gate_allowed():
        raise EngineFencedError("engine is fenced for system maintenance")


class MaintenanceAdmissionMiddleware:
    """Outer pure-ASGI admission middleware for the full response lifetime."""

    def __init__(self, app: Any, *, security_headers: dict[str, str] | None = None) -> None:
        self.app = app
        self._security_headers = dict(security_headers or {})

    async def _send_rejection(self, send: Any, public_code: str) -> None:
        code = public_code if public_code in _ALLOWED_PUBLIC_CODES else MAINTENANCE_RECOVERY_BLOCKED
        body = json.dumps({"detail": _MAINTENANCE_DETAIL, "code": code}, ensure_ascii=False).encode("utf-8")
        headers = dict(self._security_headers)
        headers["Content-Type"] = "application/json"
        headers["Cache-Control"] = "no-store"
        headers["Content-Length"] = str(len(body))
        raw_headers = [(key.encode("latin-1"), value.encode("latin-1")) for key, value in headers.items()]
        await send({"type": "http.response.start", "status": 503, "headers": raw_headers})
        await send({"type": "http.response.body", "body": body, "more_body": False})

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        controller = active_controller()
        if controller is None:
            await self.app(scope, receive, send)
            return
        try:
            ticket = controller.acquire_request()
        except AdmissionClosed as exc:
            await self._send_rejection(send, exc.public_code)
            return
        except Exception:  # noqa: BLE001 - unknown admission state fails closed
            await self._send_rejection(send, MAINTENANCE_RECOVERY_BLOCKED)
            return
        with bind_ticket(ticket):
            try:
                await self.app(scope, receive, send)
            finally:
                ticket.close()


@dataclass(frozen=True)
class _LiveBaseline:
    """Opaque live-state observation: database identity+bytes and managed stat digest."""

    db_identity: str
    db_sha256: str
    managed_stat_sha256: str


_baseline_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_baseline_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_baseline_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_baseline_O_BINARY = getattr(os, "O_BINARY", 0)
_baseline_CHUNK_BYTES = 1024 * 1024
_baseline_MAX_DEPTH = 64
_baseline_MAX_PATH_BYTES = 4096
_baseline_MAX_SHM_BYTES = 32768
_baseline_FRAME_BYTES = 8
_baseline_DIR_FLAGS = (
    os.O_RDONLY | _baseline_O_DIRECTORY | _baseline_O_NOFOLLOW | _baseline_O_NONBLOCK | _baseline_O_BINARY
)
_baseline_FILE_FLAGS = os.O_RDONLY | _baseline_O_NOFOLLOW | _baseline_O_NONBLOCK | _baseline_O_BINARY
_baseline_CAPABILITIES = {
    "open_dir_fd": os.open in getattr(os, "supports_dir_fd", ()),
    "stat_dir_fd": os.stat in getattr(os, "supports_dir_fd", ()),
    "stat_nofollow": os.stat in getattr(os, "supports_follow_symlinks", ()),
    "scandir_fd": os.scandir in getattr(os, "supports_fd", ()),
    "O_NOFOLLOW": bool(_baseline_O_NOFOLLOW),
    "O_DIRECTORY": bool(_baseline_O_DIRECTORY),
    "O_NONBLOCK": bool(_baseline_O_NONBLOCK),
}


class _baseline_Refusal(RuntimeError):
    """Private refusal signal translated at the public helper boundary."""


@dataclass(frozen=True)
class _baseline_Chain:
    prefixes: tuple[tuple[str, int, int], ...]
    missing: str | None
    missing_parent: tuple[int, int] | None


class _baseline_ChainHandle:
    __slots__ = ("chain", "meta", "parent_fd", "target_fd")

    def __init__(
        self,
        chain: _baseline_Chain,
        parent_fd: int | None,
        target_fd: int | None,
        meta: dict[str, int] | None,
    ) -> None:
        self.chain = chain
        self.parent_fd = parent_fd
        self.target_fd = target_fd
        self.meta = meta

    def close_target(self) -> None:
        if self.target_fd is not None:
            descriptor = self.target_fd
            self.target_fd = None
            os.close(descriptor)

    def close_parent(self) -> None:
        if self.parent_fd is not None:
            descriptor = self.parent_fd
            self.parent_fd = None
            os.close(descriptor)


class _baseline_Budget:
    __slots__ = ("db_size", "dirs", "entries", "files", "managed_bytes", "max_files", "max_set_bytes")

    def __init__(self, db_size: int) -> None:
        self.files = 0
        self.dirs = 0
        self.entries = 0
        self.managed_bytes = 0
        self.db_size = db_size
        self.max_files = _baseline_MAX_FILES
        self.max_set_bytes = _baseline_MAX_SET_BYTES

    def charge_entry(self) -> None:
        self.entries += 1
        if self.entries > self.max_files * 2 + 3:
            raise _baseline_Refusal()

    def charge_file(self, size: int) -> None:
        self.files += 1
        if self.files > self.max_files:
            raise _baseline_Refusal()
        self.managed_bytes += size
        if self.managed_bytes + self.db_size > self.max_set_bytes:
            raise _baseline_Refusal()

    def charge_dir(self) -> None:
        self.dirs += 1
        if self.dirs > self.max_files:
            raise _baseline_Refusal()


def _baseline_stat_dict(info: Any) -> dict[str, int]:
    return {
        "dev": int(info.st_dev),
        "ino": int(info.st_ino),
        "mode": int(info.st_mode),
        "uid": int(info.st_uid),
        "gid": int(info.st_gid),
        "nlink": int(info.st_nlink),
        "size": int(info.st_size),
        "mtime_ns": int(info.st_mtime_ns),
        "ctime_ns": int(info.st_ctime_ns),
    }


def _baseline_validate_directory(info: Any, *, final: bool, parent_shared: bool) -> bool:
    mode = int(info.st_mode)
    uid = int(info.st_uid)
    writable = bool(_baseline_stat.S_IMODE(mode) & 0o022)
    if final:
        if uid != os.geteuid() or writable:
            raise _baseline_Refusal()
        return False
    if uid not in (0, os.geteuid()):
        raise _baseline_Refusal()
    if writable:
        if parent_shared or not (mode & _baseline_stat.S_ISVTX):
            raise _baseline_Refusal()
        return True
    return False


@contextlib.contextmanager
def _baseline_open_chain(
    path: _baseline_Path,
    *,
    guard: Any,
    final_service_only: bool,
    keep_parent: bool,
) -> Iterator[_baseline_ChainHandle]:
    parts = path.parts
    if len(parts) < 2:
        raise _baseline_Refusal()
    guard.check()
    current_fd: int | None = None
    handle: _baseline_ChainHandle | None = None
    try:
        try:
            current_fd = os.open(parts[0], _baseline_DIR_FLAGS)
        except OSError as exc:
            raise _baseline_Refusal() from exc
        guard.check()
        anchor_info = os.fstat(current_fd)
        anchor_meta = _baseline_stat_dict(anchor_info)
        parent_shared = _baseline_validate_directory(anchor_info, final=False, parent_shared=False)
        prefixes: list[tuple[str, int, int]] = [(parts[0], anchor_meta["dev"], anchor_meta["ino"])]
        current_identity = (anchor_meta["dev"], anchor_meta["ino"])
        for index, component in enumerate(parts[1:]):
            guard.check()
            is_final = index == len(parts) - 2
            try:
                named = os.stat(component, dir_fd=current_fd, follow_symlinks=False)
            except FileNotFoundError:
                if parent_shared:
                    raise _baseline_Refusal() from None
                chain = _baseline_Chain(tuple(prefixes), component, current_identity)
                if keep_parent:
                    handle = _baseline_ChainHandle(chain, current_fd, None, None)
                    current_fd = None
                else:
                    closing = current_fd
                    current_fd = None
                    os.close(closing)
                    handle = _baseline_ChainHandle(chain, None, None, None)
                break
            except OSError as exc:
                raise _baseline_Refusal() from exc
            if not _baseline_stat.S_ISDIR(named.st_mode):
                raise _baseline_Refusal()
            named_meta = _baseline_stat_dict(named)
            try:
                child_fd = os.open(component, _baseline_DIR_FLAGS, dir_fd=current_fd)
            except OSError as exc:
                raise _baseline_Refusal() from exc
            try:
                guard.check()
                opened = os.fstat(child_fd)
                opened_meta = _baseline_stat_dict(opened)
                if opened_meta != named_meta:
                    raise _baseline_Refusal()
                new_shared = _baseline_validate_directory(
                    opened,
                    final=(is_final and final_service_only),
                    parent_shared=parent_shared,
                )
            except BaseException:
                os.close(child_fd)
                raise
            prefixes.append((component, opened_meta["dev"], opened_meta["ino"]))
            if is_final:
                parent_fd = current_fd if keep_parent else None
                if keep_parent:
                    current_fd = None
                handle = _baseline_ChainHandle(
                    _baseline_Chain(tuple(prefixes), None, None), parent_fd, child_fd, opened_meta
                )
                break
            closing = current_fd
            current_fd = child_fd
            os.close(closing)
            current_identity = (opened_meta["dev"], opened_meta["ino"])
            parent_shared = new_shared
        assert handle is not None
        yield handle
    finally:
        try:
            if handle is not None:
                try:
                    handle.close_target()
                finally:
                    handle.close_parent()
        finally:
            if current_fd is not None:
                descriptor = current_fd
                current_fd = None
                os.close(descriptor)


def _baseline_managed_roots(paths: Any) -> tuple[tuple[str, _baseline_Path], ...]:
    upload = _baseline_Path(paths.upload_path)
    history = _baseline_Path(paths.design_history_path)
    return (
        ("logos", upload / "logos"),
        ("organization_logos", upload / "organization-logos"),
        ("history_objects", history / "objects"),
    )


def _baseline_validate_layout(paths: Any, managed_roots: tuple[tuple[str, _baseline_Path], ...]) -> None:
    for value in (paths.db_path, paths.upload_path, paths.design_history_path, paths.system_backup_root):
        if _baseline_Path(value).anchor == "//":
            raise _baseline_Refusal()
    backup = _baseline_Path(paths.system_backup_root)
    roots = [root for _role, root in managed_roots]
    for index, root in enumerate(roots):
        if root == backup or root.is_relative_to(backup) or backup.is_relative_to(root):
            raise _baseline_Refusal()
        for other in roots[index + 1 :]:
            if root == other or root.is_relative_to(other) or other.is_relative_to(root):
                raise _baseline_Refusal()


def _baseline_feed(digest: Any, record: dict[str, Any]) -> None:
    data = _baseline_canonical_bytes(record)
    digest.update(len(data).to_bytes(_baseline_FRAME_BYTES, "big"))
    digest.update(data)


def _baseline_record(role: str, name: str, kind: str, meta: dict[str, int]) -> dict[str, Any]:
    return {
        "role": role,
        "status": "present",
        "name": name,
        "kind": kind,
        "dev": meta["dev"],
        "ino": meta["ino"],
        "mode": meta["mode"],
        "uid": meta["uid"],
        "gid": meta["gid"],
        "nlink": meta["nlink"],
        "size": meta["size"],
        "mtime_ns": meta["mtime_ns"],
        "ctime_ns": meta["ctime_ns"],
    }


def _baseline_scan_directory(
    directory_fd: int,
    role: str,
    rel_prefix: str,
    depth: int,
    root_dev: int,
    budget: _baseline_Budget,
    guard: Any,
    digest: Any,
) -> None:
    guard.check()
    names: list[str] = []
    with os.scandir(directory_fd) as iterator:
        for item in iterator:
            guard.check()
            name = item.name
            budget.charge_entry()
            relative = name if not rel_prefix else rel_prefix + "/" + name
            if len(os.fsencode(relative)) > _baseline_MAX_PATH_BYTES:
                raise _baseline_Refusal()
            if depth + 1 > _baseline_MAX_DEPTH:
                raise _baseline_Refusal()
            names.append(name)
    guard.check()
    names.sort(key=os.fsencode)
    for name in names:
        guard.check()
        relative = name if not rel_prefix else rel_prefix + "/" + name
        try:
            info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        except OSError as exc:
            raise _baseline_Refusal() from exc
        is_directory = _baseline_stat.S_ISDIR(info.st_mode)
        is_regular = _baseline_stat.S_ISREG(info.st_mode)
        if not (is_directory or is_regular):
            raise _baseline_Refusal()
        meta = _baseline_stat_dict(info)
        if meta["uid"] != os.geteuid() or (meta["mode"] & 0o022) != 0 or meta["dev"] != root_dev:
            raise _baseline_Refusal()
        if is_regular:
            if meta["nlink"] != 1:
                raise _baseline_Refusal()
            budget.charge_file(meta["size"])
            _baseline_feed(digest, _baseline_record(role, relative, "regular", meta))
            continue
        budget.charge_dir()
        _baseline_feed(digest, _baseline_record(role, relative, "directory", meta))
        try:
            child_fd = os.open(name, _baseline_DIR_FLAGS, dir_fd=directory_fd)
        except OSError as exc:
            raise _baseline_Refusal() from exc
        try:
            guard.check()
            if _baseline_stat_dict(os.fstat(child_fd)) != meta:
                raise _baseline_Refusal()
            _baseline_scan_directory(child_fd, role, relative, depth + 1, root_dev, budget, guard, digest)
            guard.check()
            if _baseline_stat_dict(os.fstat(child_fd)) != meta:
                raise _baseline_Refusal()
        finally:
            os.close(child_fd)
        guard.check()
        try:
            after = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        except OSError as exc:
            raise _baseline_Refusal() from exc
        if _baseline_stat_dict(after) != meta:
            raise _baseline_Refusal()
    guard.check()


def _baseline_managed_pass(
    managed_roots: tuple[tuple[str, _baseline_Path], ...],
    *,
    guard: Any,
    db_size: int,
) -> tuple[str, tuple[_baseline_Chain, ...], tuple[dict[str, int] | None, ...]]:
    budget = _baseline_Budget(db_size)
    digest = _baseline_hashlib.sha256()
    chains: list[_baseline_Chain] = []
    roots: list[dict[str, int] | None] = []
    for role, root in managed_roots:
        guard.check()
        with _baseline_open_chain(root, guard=guard, final_service_only=True, keep_parent=True) as handle:
            guard.check()
            chains.append(handle.chain)
            if handle.target_fd is None:
                parent_fd = handle.parent_fd
                missing = handle.chain.missing
                assert parent_fd is not None and missing is not None
                try:
                    os.stat(missing, dir_fd=parent_fd, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    raise _baseline_Refusal() from exc
                else:
                    raise _baseline_Refusal()
                _baseline_feed(digest, {"role": role, "status": "absent"})
                roots.append(None)
                guard.check()
                continue
            parent_fd = handle.parent_fd
            root_fd = handle.target_fd
            root_meta = handle.meta
            assert parent_fd is not None and root_meta is not None
            guard.check()
            if _baseline_stat_dict(os.fstat(root_fd)) != root_meta:
                raise _baseline_Refusal()
            try:
                named_root = os.stat(root.name, dir_fd=parent_fd, follow_symlinks=False)
            except OSError as exc:
                raise _baseline_Refusal() from exc
            if _baseline_stat_dict(named_root) != root_meta:
                raise _baseline_Refusal()
            budget.charge_dir()
            budget.charge_entry()
            _baseline_feed(digest, _baseline_record(role, "", "directory", root_meta))
            _baseline_scan_directory(root_fd, role, "", 0, root_meta["dev"], budget, guard, digest)
            guard.check()
            if _baseline_stat_dict(os.fstat(root_fd)) != root_meta:
                raise _baseline_Refusal()
            handle.close_target()
            guard.check()
            try:
                named_after = os.stat(root.name, dir_fd=parent_fd, follow_symlinks=False)
            except OSError as exc:
                raise _baseline_Refusal() from exc
            if _baseline_stat_dict(named_after) != root_meta:
                raise _baseline_Refusal()
            roots.append(root_meta)
            guard.check()
    return digest.hexdigest(), tuple(chains), tuple(roots)


def _baseline_revalidate_managed(
    managed_roots: tuple[tuple[str, _baseline_Path], ...],
    *,
    guard: Any,
    expected_chains: tuple[_baseline_Chain, ...],
    expected_roots: tuple[dict[str, int] | None, ...],
) -> None:
    for (_role, root), expected_chain, expected_root in zip(managed_roots, expected_chains, expected_roots):
        guard.check()
        with _baseline_open_chain(root, guard=guard, final_service_only=True, keep_parent=False) as handle:
            if handle.chain != expected_chain:
                raise _baseline_Refusal()
            if expected_root is not None and (
                handle.target_fd is None or _baseline_stat_dict(os.fstat(handle.target_fd)) != expected_root
            ):
                raise _baseline_Refusal()
            guard.check()


def _baseline_validate_main_entry(info: Any, parent_dev: int) -> dict[str, int]:
    if not _baseline_stat.S_ISREG(info.st_mode):
        raise _baseline_Refusal()
    meta = _baseline_stat_dict(info)
    if meta["uid"] != os.geteuid() or meta["nlink"] != 1 or (meta["mode"] & 0o022) != 0:
        raise _baseline_Refusal()
    if meta["dev"] != parent_dev:
        raise _baseline_Refusal()
    return meta


def _baseline_observe_sidecar(
    parent_fd: int, name: str, parent_dev: int, guard: Any, *, max_size: int
) -> dict[str, int] | None:
    guard.check()
    try:
        info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise _baseline_Refusal() from exc
    if not _baseline_stat.S_ISREG(info.st_mode):
        raise _baseline_Refusal()
    meta = _baseline_stat_dict(info)
    if meta["uid"] != os.geteuid() or meta["nlink"] != 1 or (meta["mode"] & 0o022) != 0:
        raise _baseline_Refusal()
    if meta["dev"] != parent_dev or meta["size"] > max_size:
        raise _baseline_Refusal()
    return meta


def _baseline_observe_family(
    parent_fd: int,
    main_name: str,
    guard: Any,
) -> tuple[tuple[tuple[str, dict[str, int] | None], ...], dict[str, int]]:
    guard.check()
    parent_dev = int(os.fstat(parent_fd).st_dev)
    try:
        main_info = os.stat(main_name, dir_fd=parent_fd, follow_symlinks=False)
    except OSError as exc:
        raise _baseline_Refusal() from exc
    main_meta = _baseline_validate_main_entry(main_info, parent_dev)
    try:
        os.stat(main_name + "-journal", dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise _baseline_Refusal() from exc
    else:
        raise _baseline_Refusal()
    wal_meta = _baseline_observe_sidecar(parent_fd, main_name + "-wal", parent_dev, guard, max_size=0)
    shm_meta = _baseline_observe_sidecar(
        parent_fd, main_name + "-shm", parent_dev, guard, max_size=_baseline_MAX_SHM_BYTES
    )
    if shm_meta is not None and wal_meta is None:
        raise _baseline_Refusal()
    family = (
        ("main", main_meta),
        ("wal", wal_meta),
        ("shm", shm_meta),
        ("journal", None),
    )
    guard.check()
    return family, main_meta


def _baseline_hash_database(
    parent_fd: int,
    main_name: str,
    expected_meta: dict[str, int],
    guard: Any,
) -> tuple[str, str]:
    guard.check()
    try:
        preflight = os.stat(main_name, dir_fd=parent_fd, follow_symlinks=False)
    except OSError as exc:
        raise _baseline_Refusal() from exc
    if _baseline_stat_dict(preflight) != expected_meta:
        raise _baseline_Refusal()
    try:
        descriptor = os.open(main_name, _baseline_FILE_FLAGS, dir_fd=parent_fd)
    except OSError as exc:
        raise _baseline_Refusal() from exc
    try:
        guard.check()
        if _baseline_stat_dict(os.fstat(descriptor)) != expected_meta:
            raise _baseline_Refusal()
        size = expected_meta["size"]
        digest = _baseline_hashlib.sha256()
        remaining = size
        while remaining > 0:
            guard.check()
            to_read = min(_baseline_CHUNK_BYTES, remaining)
            chunk = os.read(descriptor, to_read)
            guard.check()
            if len(chunk) != to_read:
                raise _baseline_Refusal()
            remaining -= len(chunk)
            digest.update(chunk)
        guard.check()
        if _baseline_stat_dict(os.fstat(descriptor)) != expected_meta:
            raise _baseline_Refusal()
        try:
            named_after = os.stat(main_name, dir_fd=parent_fd, follow_symlinks=False)
        except OSError as exc:
            raise _baseline_Refusal() from exc
        if _baseline_stat_dict(named_after) != expected_meta:
            raise _baseline_Refusal()
    finally:
        os.close(descriptor)
    payload = {
        "dev": expected_meta["dev"],
        "ino": expected_meta["ino"],
        "mode": expected_meta["mode"],
        "size": expected_meta["size"],
        "mtime_ns": expected_meta["mtime_ns"],
    }
    identity = _baseline_hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    ).hexdigest()
    guard.check()
    return identity, digest.hexdigest()


def _capture_live_baseline(config: Any, *, deadline: float | None = None) -> _LiveBaseline:
    try:
        from src.services.system_recovery_artifact_inventory import _lexical_paths as baseline_lexical_paths
        from src.services.system_recovery_artifact_inventory import (
            _runtime_root_mismatch as baseline_runtime_root_mismatch,
        )
        from src.services.system_recovery_generation import _paths_overlap as baseline_paths_overlap
        from src.services.system_recovery_storage import phase_guard as baseline_phase_guard

        guard = baseline_phase_guard("verify", overall_deadline=deadline)
        guard.check()
        if not all(_baseline_CAPABILITIES.values()):
            raise _baseline_Refusal()
        original_paths = baseline_lexical_paths(config)
        if baseline_runtime_root_mismatch(config, original_paths) is not None:
            raise _baseline_Refusal()
        if baseline_paths_overlap(original_paths):
            raise _baseline_Refusal()
        managed_roots = _baseline_managed_roots(original_paths)
        _baseline_validate_layout(original_paths, managed_roots)
        db_path = _baseline_Path(original_paths.db_path)
        db_parent = db_path.parent
        main_name = db_path.name
        guard.check()
        with _baseline_open_chain(db_parent, guard=guard, final_service_only=True, keep_parent=False) as db_handle:
            if db_handle.target_fd is None:
                raise _baseline_Refusal()
            db_chain_initial = db_handle.chain
            guard.check()
            db_parent_initial = _baseline_stat_dict(os.fstat(db_handle.target_fd))
            family_a, main_meta = _baseline_observe_family(db_handle.target_fd, main_name, guard)
            db_size = main_meta["size"]
            if db_size > _baseline_MAX_DB_BYTES or db_size > _baseline_MAX_SET_BYTES:
                raise _baseline_Refusal()
            guard.check()
            digest_a, chains_a, roots_a = _baseline_managed_pass(managed_roots, guard=guard, db_size=db_size)
            guard.check()
            db_identity, db_sha256 = _baseline_hash_database(db_handle.target_fd, main_name, main_meta, guard)
            guard.check()
            digest_b, chains_b, roots_b = _baseline_managed_pass(managed_roots, guard=guard, db_size=db_size)
            guard.check()
            if digest_a != digest_b or chains_a != chains_b or roots_a != roots_b:
                raise _baseline_Refusal()
            family_b, main_meta_b = _baseline_observe_family(db_handle.target_fd, main_name, guard)
            guard.check()
            if family_b != family_a or main_meta_b != main_meta:
                raise _baseline_Refusal()
            if _baseline_stat_dict(os.fstat(db_handle.target_fd)) != db_parent_initial:
                raise _baseline_Refusal()
            guard.check()
        guard.check()
        current_paths = baseline_lexical_paths(config)
        if current_paths != original_paths:
            raise _baseline_Refusal()
        if baseline_runtime_root_mismatch(config, original_paths) is not None:
            raise _baseline_Refusal()
        with _baseline_open_chain(db_parent, guard=guard, final_service_only=True, keep_parent=False) as recheck:
            if recheck.target_fd is None or recheck.chain != db_chain_initial:
                raise _baseline_Refusal()
            if _baseline_stat_dict(os.fstat(recheck.target_fd)) != db_parent_initial:
                raise _baseline_Refusal()
            guard.check()
        _baseline_revalidate_managed(
            managed_roots,
            guard=guard,
            expected_chains=chains_a,
            expected_roots=roots_a,
        )
        guard.check()
        return _LiveBaseline(
            db_identity=db_identity,
            db_sha256=db_sha256,
            managed_stat_sha256=digest_a,
        )
    except Exception as exc:  # all observation failures become one safe refusal
        raise MaintenanceStateError("live state baseline is unprovable") from exc


def _audit_require(condition: bool, message: str) -> None:
    if not condition:
        raise MaintenanceStateError(message)


def _audit_check_deadline(deadline: float | None) -> None:
    _audit_require(deadline is None or time.monotonic() <= deadline, "maintenance drain deadline expired")


def _audit_validate_prefix(
    request_id: str,
    phase: str,
    entries: tuple[RecoveryJournalEntry, ...],
    recorded_total: int,
) -> None:
    coherent = (
        type(recorded_total) is int
        and recorded_total >= 1
        and isinstance(entries, tuple)
        and len(entries) == recorded_total
    )
    _audit_require(coherent, "captured recovery journal prefix is incoherent")
    codes: list[str] = []
    for expected_seq, entry in enumerate(entries, start=1):
        valid_entry = (
            isinstance(entry, RecoveryJournalEntry) and entry.request_id == request_id and entry.seq == expected_seq
        )
        _audit_require(valid_entry, "captured recovery journal prefix is incoherent")
        codes.append(entry.event_code)
    _audit_require(
        _audit_event_prefix_phases.get(tuple(codes)) == phase, "captured recovery journal prefix is incoherent"
    )


def _audit_validate_owner_request(owner_view: Any, snapshot: Any) -> None:
    _audit_require(
        owner_view.outcome is None and owner_view.rollback_attempts_used == 0,
        "candidate recovery request has outcome or rollback history",
    )
    _audit_require(
        owner_view.generation == snapshot.generation,
        "candidate recovery request generation changed",
    )


def _audit_validate_closed_gates(controller: "MaintenanceController") -> None:
    _audit_require(controller._owner_matches_process(), "forked process cannot capture drain proof")
    _audit_require(active_controller() is controller, "candidate controller is not the active registration")
    _audit_require(
        not controller._admission_open and not controller._engine_allowed,
        "maintenance gates are not closed for candidate proof",
    )
    _audit_require(
        controller._public_code == MAINTENANCE_RECOVERY_IN_PROGRESS,
        "maintenance status is not in progress",
    )


def _audit_validate_quiescence_locked(controller: "MaintenanceController") -> None:
    ordinary_active, ordinary_children, ordinary_workers, _ordinary_total = controller._quiescence_probe_locked(
        True, None
    )
    _audit_require(
        not (ordinary_active or ordinary_children or ordinary_workers),
        "ordinary work remains active for candidate proof",
    )
    inclusive_active, inclusive_children, inclusive_workers, _inclusive_total = controller._quiescence_probe_locked(
        False, None
    )
    _audit_require(
        not (inclusive_children or inclusive_workers),
        "non-coordinator work remains active for candidate proof",
    )
    coordinator_roots = sum(
        1
        for state in controller._tickets.values()
        if state.coordinator_family and state.parent_id is None and not state.closed
    )
    non_coordinator = sum(
        1 for state in controller._tickets.values() if not state.coordinator_family and not state.closed
    )
    _audit_require(
        non_coordinator == 0 and inclusive_active == coordinator_roots,
        "non-coordinator work remains active for candidate proof",
    )


def _audit_validate_lock_registry(handle: Any, expected_path: Any) -> None:
    from src.services import system_recovery_bootstrap as bootstrap

    _audit_require(type(handle) is bootstrap.ProcessLockHandle, "candidate lifecycle lock is not the exact handle type")
    expected = os.path.abspath(str(expected_path))
    _audit_require(os.path.abspath(str(handle.path)) == expected, "candidate lifecycle lock path changed")
    _audit_require(not handle.closed and handle.pid == os.getpid(), "candidate lifecycle lock is closed or forked")
    try:
        handle.verify()
    except Exception as exc:  # noqa: BLE001 - verification failure refuses candidate
        raise MaintenanceStateError("candidate lifecycle lock verification failed") from exc
    with bootstrap._lock_state_lock:
        registered = bootstrap._held_locks.get(expected) is handle
    _audit_require(registered, "candidate lifecycle lock is not registered")


def _audit_validate_lexical_binding(config: Any, expected_paths: Any) -> Any:
    from src.services.system_recovery_artifact_inventory import (
        _LexicalPaths,
        _lexical_paths,
        _runtime_root_mismatch,
    )

    _audit_require(type(expected_paths) is _LexicalPaths, "candidate lexical path binding missing")
    _audit_require(_runtime_root_mismatch(config, expected_paths) is None, "candidate runtime root mismatch")
    _audit_require(_lexical_paths(config) == expected_paths, "candidate lexical paths drifted")
    return expected_paths


def _audit_validate_page_identities(page: Any) -> None:
    from src.services.system_recovery_types import is_hex_id

    request_ids = [item.request_id for item in page.items]
    _audit_require(len(set(request_ids)) == len(request_ids), "recovery request identities are duplicated")
    _audit_require(
        all(is_hex_id(item.request_id, 32) for item in page.items), "recovery request identity is incomplete"
    )


def _audit_observe_candidate_control(
    config: Any,
    owner_id: str,
    deadline: float | None,
) -> tuple[str, Any, tuple[RecoveryJournalEntry, ...], int]:
    from src.services.system_recovery_control import SystemRecoveryControl

    _audit_check_deadline(deadline)
    control = SystemRecoveryControl(config)
    try:
        status = control.maintenance_status()
        page = control.list_requests(limit=MAX_PROJECTION_PAGE)
        _audit_require(
            len(page.items) == min(page.total, page.limit),
            "recovery request projection is incomplete",
        )
        _audit_validate_page_identities(page)
        request_ids = [item.request_id for item in page.items]
        _audit_require(owner_id in request_ids, "candidate owner request is missing")
        journal = control.list_journal(owner_id, limit=MAX_PROJECTION_PAGE)
        _audit_require(
            journal.total <= journal.limit and journal.total == len(journal.items),
            "recovery request journal is incomplete",
        )
        pair_count = control.count_retained_pairs_for_admission(owner_id)
    finally:
        control.close()
    _audit_check_deadline(deadline)
    return status, page, journal.items, pair_count


def _audit_sample_candidate_boundary_locked(
    controller: "MaintenanceController",
    *,
    config: Any,
    sampled_lock: Any,
    expected_lock_path: Any,
) -> None:
    with controller._cond:
        _audit_require(controller._config is config, "candidate controller config identity changed")
        _audit_require(controller._process_lock is sampled_lock, "candidate lifecycle lock changed")
        _audit_validate_closed_gates(controller)
        _audit_validate_quiescence_locked(controller)
        _audit_validate_lock_registry(sampled_lock, expected_lock_path)


def _audit_capture_drain_candidate(
    controller: "MaintenanceController",
    *,
    config: Any,
    deadline: float | None,
    sampled_lock: Any,
    inspection: Any,
    status: str,
    page: Any,
    journals: tuple[tuple[str, int], ...],
    active_journal_prefixes: tuple[tuple[str, tuple[RecoveryJournalEntry, ...]], ...],
) -> tuple[Any, Any, Any]:
    nonterminal = [item for item in page.items if item.phase not in TERMINAL_PHASES]
    staged_history = any(item.phase == "staged_verified" for item in nonterminal) or any(
        entry.event_code == "staged_verified" for _request_id, entries in active_journal_prefixes for entry in entries
    )
    if sampled_lock is None or not nonterminal or staged_history or status != MAINTENANCE_RECOVERY_IN_PROGRESS:
        return None, None, None
    from src.services import system_recovery_bootstrap as bootstrap

    if type(sampled_lock) is not bootstrap.ProcessLockHandle:
        return None, None, None
    from src.services import system_recovery_generation as generation
    from src.services.system_recovery_artifact_inventory import _lexical_paths, _runtime_root_mismatch

    _audit_check_deadline(deadline)
    _audit_require(controller._config is config, "candidate controller config identity changed")
    _audit_validate_page_identities(page)
    _audit_require(len(nonterminal) == 1, "candidate capture requires exactly one active request")
    owner_view = nonterminal[0]
    _audit_require(
        inspection.active_request_pending and inspection.snapshot is not None,
        "candidate active request marker is missing",
    )
    _audit_require(
        inspection.pending_fence is None and inspection.active_db_present,
        "installation state does not allow a pre-fence drain",
    )
    _audit_validate_owner_request(owner_view, inspection.snapshot)
    original_paths = _lexical_paths(config)
    _audit_require(_runtime_root_mismatch(config, original_paths) is None, "candidate runtime root mismatch")
    expected_lock_path = _baseline_Path(original_paths.db_path).parent / bootstrap.LOCK_NAME
    _audit_sample_candidate_boundary_locked(
        controller, config=config, sampled_lock=sampled_lock, expected_lock_path=expected_lock_path
    )
    _audit_validate_lexical_binding(config, original_paths)
    _audit_check_deadline(deadline)
    prefix_map = dict(active_journal_prefixes)
    prefix_entries = prefix_map.get(owner_view.request_id)
    _audit_require(prefix_entries is not None, "candidate journal prefix missing")
    recorded_total = dict(journals).get(owner_view.request_id)
    _audit_require(recorded_total is not None, "candidate journal total missing")
    _audit_validate_prefix(owner_view.request_id, owner_view.phase, prefix_entries, recorded_total)
    _audit_check_deadline(deadline)
    observation_before = generation.inspect_installation(config)
    _audit_require(observation_before == inspection, "installation state changed during candidate capture")
    status_before, page_before, journal_before, pairs_before = _audit_observe_candidate_control(
        config, owner_view.request_id, deadline
    )
    _audit_require(
        status_before == MAINTENANCE_RECOVERY_IN_PROGRESS and page_before == page and journal_before == prefix_entries,
        "recovery control changed during candidate capture",
    )
    baseline = _capture_live_baseline(config, deadline=deadline)
    _audit_check_deadline(deadline)
    observation_after = generation.inspect_installation(config)
    _audit_require(observation_after == inspection, "installation state changed during candidate capture")
    status_after, page_after, journal_after, pairs_after = _audit_observe_candidate_control(
        config, owner_view.request_id, deadline
    )
    _audit_require(
        status_after == MAINTENANCE_RECOVERY_IN_PROGRESS and page_after == page and journal_after == prefix_entries,
        "recovery control changed during candidate capture",
    )
    _audit_require(pairs_after == pairs_before, "candidate retained pair count changed")
    _audit_sample_candidate_boundary_locked(
        controller, config=config, sampled_lock=sampled_lock, expected_lock_path=expected_lock_path
    )
    _audit_validate_lexical_binding(config, original_paths)
    _audit_check_deadline(deadline)
    return original_paths, sampled_lock, baseline


_audit_event_prefix_phases = {
    ("accepted",): "accepted",
    ("accepted", "admission_closed"): "admission_closed",
    ("accepted", "admission_closed", "quiescent"): "quiescent",
    ("accepted", "admission_closed", "quiescent", "protection_started"): "quiescent",
    (
        "accepted",
        "admission_closed",
        "quiescent",
        "protection_started",
        "protection_verified",
    ): "protection_verified",
}


@dataclass(frozen=True)
class _audit_ReceiptObservation:
    chain: tuple[tuple[int, int], ...]
    missing: str | None
    missing_parent: tuple[int, int] | None
    directory_meta: tuple[tuple[str, int], ...] | None
    leaf_meta: tuple[tuple[str, int], ...] | None
    receipt_sha256: str | None


def _audit_receipt_validate_inputs(paths: Any, owner_id: Any, snapshot: Any, artifact: Any) -> str:
    from src.services.system_recovery_artifact_inventory import _LexicalPaths
    from src.services.system_recovery_types import GenerationSnapshot, ProtectionArtifact, is_hex_id

    _audit_require(type(paths) is _LexicalPaths, "abort receipt observation is unprovable")
    _audit_require(type(snapshot) is GenerationSnapshot, "abort receipt observation is unprovable")
    _audit_require(type(artifact) is ProtectionArtifact, "abort receipt observation is unprovable")
    _audit_require(type(owner_id) is str and is_hex_id(owner_id, 32), "abort receipt observation is unprovable")
    generation_id = snapshot.generation
    _audit_require(
        type(generation_id) is str and is_hex_id(generation_id, 64), "abort receipt observation is unprovable"
    )
    _audit_require(artifact.request_id == owner_id, "abort receipt observation is unprovable")
    _audit_require(
        type(artifact.protection_id) is str and is_hex_id(artifact.protection_id, 32),
        "abort receipt observation is unprovable",
    )
    if artifact.state == "intent":
        _audit_require(artifact.manifest_sha256 is None, "abort receipt observation is unprovable")
    else:
        _audit_require(artifact.state == "verified", "abort receipt observation is unprovable")
        manifest = artifact.manifest_sha256
        _audit_require(type(manifest) is str and is_hex_id(manifest, 64), "abort receipt observation is unprovable")
    root = paths.system_backup_root
    bad = "abort receipt observation is unprovable"
    _audit_require(type(root) is str and 1 <= len(root) <= _baseline_MAX_PATH_BYTES, bad)
    _audit_require("\x00" not in root, bad)
    _audit_require(root.startswith("/") and not root.startswith("//"), bad)
    _audit_require(os.path.normpath(root) == root and str(_baseline_Path(root)) == root, bad)
    _audit_require(len(_baseline_Path(root).parts) >= 2, bad)
    components = root.split("/")[1:]
    _audit_require(all(component and component not in {".", ".."} for component in components), bad)
    leaf = f"{owner_id}-aborted.json"
    full = root + "/recovery/receipts/" + leaf
    _audit_require(len(full.split("/")) - 1 <= _baseline_MAX_DEPTH, bad)
    _audit_require(len(os.fsencode(full)) <= _baseline_MAX_PATH_BYTES, bad)
    return leaf


def _audit_receipt_guard(deadline: Any) -> Any:
    import math

    from src.services.system_recovery_storage import phase_guard

    bad = "abort receipt observation is unprovable"
    _audit_require(deadline is None or type(deadline) in {int, float}, bad)
    if deadline is not None:
        try:
            finite = bool(math.isfinite(deadline))
        except (OverflowError, TypeError):
            finite = False
        _audit_require(finite, bad)
    guard = phase_guard("verify", overall_deadline=deadline)
    guard.check()
    return guard


def _audit_receipt_private_dir_meta(meta: dict[str, int]) -> None:
    _audit_require(meta["uid"] == os.geteuid(), "abort receipt observation is unprovable")
    _audit_require(_baseline_stat.S_IMODE(meta["mode"]) == 0o700, "abort receipt observation is unprovable")


def _audit_receipt_check_root_handle(handle: Any, guard: Any) -> dict[str, int]:
    guard.check()
    bad = "abort receipt observation is unprovable"
    _audit_require(handle.chain.missing is None, bad)
    _audit_require(handle.target_fd is not None and handle.meta is not None, bad)
    root_meta = handle.meta
    _audit_receipt_private_dir_meta(root_meta)
    _audit_require(_baseline_stat_dict(os.fstat(handle.target_fd)) == root_meta, bad)
    return root_meta


def _audit_receipt_read(descriptor: int, size: int, guard: Any) -> bytes:
    chunks: list[bytes] = []
    remaining = size
    bad = "abort receipt observation is unprovable"
    while remaining > 0:
        guard.check()
        requested = min(_baseline_CHUNK_BYTES, remaining)
        chunk = os.read(descriptor, requested)
        guard.check()
        _audit_require(0 < len(chunk) <= requested, bad)
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _audit_receipt_track_leaf(
    leaf_name: str, receipts_fd: int, guard: Any, *, read: bool
) -> tuple[dict[str, int] | None, bytes | None]:
    from src.services.system_recovery_types import MAX_RECEIPT_BYTES

    bad = "abort receipt observation is unprovable"
    guard.check()
    try:
        named = os.stat(leaf_name, dir_fd=receipts_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None, None
    guard.check()
    preflight = _baseline_stat_dict(named)
    _audit_require(_baseline_stat.S_ISREG(named.st_mode), bad)
    _audit_require(preflight["uid"] == os.geteuid(), bad)
    _audit_require(_baseline_stat.S_IMODE(named.st_mode) == 0o600, bad)
    _audit_require(preflight["nlink"] == 1, bad)
    _audit_require(preflight["dev"] == os.fstat(receipts_fd).st_dev, bad)
    _audit_require(1 <= preflight["size"] <= MAX_RECEIPT_BYTES, bad)
    guard.check()
    try:
        descriptor = os.open(leaf_name, _baseline_FILE_FLAGS, dir_fd=receipts_fd)
    except OSError as exc:
        raise _baseline_Refusal() from exc
    try:
        guard.check()
        _audit_require(_baseline_stat_dict(os.fstat(descriptor)) == preflight, bad)
        raw = _audit_receipt_read(descriptor, preflight["size"], guard) if read else b""
        guard.check()
        _audit_require(_baseline_stat_dict(os.fstat(descriptor)) == preflight, bad)
        guard.check()
        try:
            named_after = os.stat(leaf_name, dir_fd=receipts_fd, follow_symlinks=False)
        except OSError as exc:
            raise _baseline_Refusal() from exc
        _audit_require(_baseline_stat_dict(named_after) == preflight, bad)
        return preflight, raw
    finally:
        os.close(descriptor)
        guard.check()


def _audit_receipt_validate_document(raw: bytes, owner_id: str, snapshot: Any, artifact: Any) -> None:
    import json
    import re

    from src.services.system_recovery_control import _valid_timestamp
    from src.services.system_recovery_service import _RECEIPT_FIELDS, _RECEIPT_FORMAT
    from src.services.system_recovery_types import canonical_bytes

    bad = "abort receipt observation is unprovable"
    _audit_require(artifact.state != "intent", bad)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _baseline_Refusal() from exc
    _audit_require(text.isascii(), bad)

    def reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            _audit_require(key not in result, bad)
            result[key] = value
        return result

    try:
        document = json.loads(text, object_pairs_hook=reject_duplicates)
    except (ValueError, TypeError) as exc:
        raise _baseline_Refusal() from exc
    _audit_require(type(document) is dict, bad)
    _audit_require(set(document.keys()) == _RECEIPT_FIELDS, bad)
    _audit_require(canonical_bytes(document) == raw, bad)
    _audit_require(document["format"] == _RECEIPT_FORMAT, bad)
    _audit_require(document["outcome"] == "aborted_before_switch", bad)
    _audit_require(document["direction"] == "pre_fence_abort", bad)
    _audit_require(type(document["request_id"]) is str and document["request_id"] == owner_id, bad)
    _audit_require(document["protection_id"] == artifact.protection_id, bad)
    _audit_require(document["manifest_sha256"] == artifact.manifest_sha256, bad)
    _audit_require(document["generation"] == snapshot.generation, bad)
    for field_name in ("binding_digest", "plan_sha256", "state_digest", "rollback_attempt"):
        _audit_require(document[field_name] is None, bad)
    authority = document["authority"]
    phase = document["control_phase"]
    _audit_require(
        (authority == "authoritative" and phase == "aborted_before_switch")
        or (authority == "tentative" and phase == "protection_verified"),
        bad,
    )
    created = document["created_at"]
    _audit_require(type(created) is str and created.isascii(), bad)
    _audit_require(_valid_timestamp(created), bad)
    _audit_require(
        re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z", created) is not None,
        bad,
    )


def _audit_receipt_observation(
    prefixes: tuple[tuple[str, int, int], ...],
    missing: str | None,
    missing_parent: tuple[int, int] | None,
    directory_meta: dict[str, int] | None,
    leaf_meta: dict[str, int] | None,
) -> dict[str, Any]:
    return {
        "prefixes": tuple(prefixes),
        "chain": tuple((dev, ino) for _component, dev, ino in prefixes),
        "missing": missing,
        "missing_parent": missing_parent,
        "directory_meta": None if directory_meta is None else tuple(sorted(directory_meta.items())),
        "leaf_meta": None if leaf_meta is None else tuple(sorted(leaf_meta.items())),
    }


def _audit_receipt_pass(
    root: _baseline_Path, leaf_name: str, guard: Any, *, read: bool
) -> tuple[dict[str, Any], bytes | None]:
    bad = "abort receipt observation is unprovable"
    with _baseline_open_chain(root, guard=guard, final_service_only=True, keep_parent=False) as root_handle:
        root_meta = _audit_receipt_check_root_handle(root_handle, guard)
        root_prefixes = root_handle.chain.prefixes
        root_identity = (root_meta["dev"], root_meta["ino"])
        with _baseline_open_chain(
            root / "recovery", guard=guard, final_service_only=True, keep_parent=True
        ) as recovery_handle:
            guard.check()
            recovery_chain = recovery_handle.chain
            _audit_require(recovery_chain.prefixes[: len(root_prefixes)] == root_prefixes, bad)
            if recovery_chain.missing is not None:
                _audit_require(recovery_chain.missing == "recovery", bad)
                _audit_require(recovery_chain.missing_parent == root_identity, bad)
                _audit_require(recovery_handle.target_fd is None and recovery_handle.parent_fd is not None, bad)
                _audit_require(_baseline_stat_dict(os.fstat(recovery_handle.parent_fd)) == root_meta, bad)
                _audit_require(len(recovery_chain.prefixes) == len(root_prefixes), bad)
                return _audit_receipt_observation(recovery_chain.prefixes, "recovery", root_identity, None, None), None
            recovery_meta = recovery_handle.meta
            _audit_require(recovery_handle.target_fd is not None and recovery_meta is not None, bad)
            _audit_receipt_private_dir_meta(recovery_meta)
            _audit_require(_baseline_stat_dict(os.fstat(recovery_handle.target_fd)) == recovery_meta, bad)
            _audit_require(recovery_handle.parent_fd is not None, bad)
            _audit_require(_baseline_stat_dict(os.fstat(recovery_handle.parent_fd)) == root_meta, bad)
            recovery_identity = (recovery_meta["dev"], recovery_meta["ino"])
            _audit_require(recovery_chain.prefixes[-1] == ("recovery", *recovery_identity), bad)
            with _baseline_open_chain(
                root / "recovery" / "receipts", guard=guard, final_service_only=True, keep_parent=True
            ) as receipts_handle:
                guard.check()
                receipts_chain = receipts_handle.chain
                _audit_require(receipts_chain.prefixes[: len(recovery_chain.prefixes)] == recovery_chain.prefixes, bad)
                if receipts_chain.missing is not None:
                    _audit_require(receipts_chain.missing == "receipts", bad)
                    _audit_require(receipts_chain.missing_parent == recovery_identity, bad)
                    _audit_require(receipts_handle.target_fd is None and receipts_handle.parent_fd is not None, bad)
                    _audit_require(_baseline_stat_dict(os.fstat(receipts_handle.parent_fd)) == recovery_meta, bad)
                    _audit_require(len(receipts_chain.prefixes) == len(recovery_chain.prefixes), bad)
                    return _audit_receipt_observation(
                        receipts_chain.prefixes, "receipts", recovery_identity, None, None
                    ), None
                receipts_meta = receipts_handle.meta
                _audit_require(receipts_handle.target_fd is not None and receipts_meta is not None, bad)
                _audit_receipt_private_dir_meta(receipts_meta)
                receipts_target_fd = receipts_handle.target_fd
                _audit_require(_baseline_stat_dict(os.fstat(receipts_target_fd)) == receipts_meta, bad)
                receipts_parent_fd = receipts_handle.parent_fd
                _audit_require(receipts_parent_fd is not None, bad)
                _audit_require(_baseline_stat_dict(os.fstat(receipts_parent_fd)) == recovery_meta, bad)
                receipts_identity = (receipts_meta["dev"], receipts_meta["ino"])
                _audit_require(receipts_chain.prefixes[-1] == ("receipts", *receipts_identity), bad)
                leaf_meta, raw = _audit_receipt_track_leaf(leaf_name, receipts_target_fd, guard, read=read)
                guard.check()
                _audit_require(_baseline_stat_dict(os.fstat(receipts_target_fd)) == receipts_meta, bad)
                guard.check()
                try:
                    named_receipts = os.stat("receipts", dir_fd=recovery_handle.target_fd, follow_symlinks=False)
                except OSError as exc:
                    raise _baseline_Refusal() from exc
                guard.check()
                _audit_require(_baseline_stat_dict(named_receipts) == receipts_meta, bad)
                guard.check()
                _audit_require(_baseline_stat_dict(os.fstat(root_handle.target_fd)) == root_meta, bad)
                guard.check()
                if leaf_meta is None:
                    return _audit_receipt_observation(
                        receipts_chain.prefixes, leaf_name, receipts_identity, receipts_meta, None
                    ), None
                return _audit_receipt_observation(receipts_chain.prefixes, None, None, receipts_meta, leaf_meta), (
                    raw if read else None
                )


def _audit_observe_abort_receipt(
    *, paths: Any, owner_id: str, snapshot: Any, artifact: Any, deadline: float | None
) -> _audit_ReceiptObservation:
    """Point-in-time observation of one abort receipt under caller lifecycle ownership.

    This is not an atomic or ABA proof and grants no serving authority.
    """
    try:
        _audit_require(all(_baseline_CAPABILITIES.values()), "abort receipt observation is unprovable")
        leaf_name = _audit_receipt_validate_inputs(paths, owner_id, snapshot, artifact)
        guard = _audit_receipt_guard(deadline)
        root = _baseline_Path(paths.system_backup_root)
        first, raw = _audit_receipt_pass(root, leaf_name, guard, read=True)
        if raw is not None:
            _audit_receipt_validate_document(raw, owner_id, snapshot, artifact)
        second, _ignored = _audit_receipt_pass(root, leaf_name, guard, read=False)
        _audit_require(first == second, "abort receipt observation is unprovable")
        guard.check()
        digest = None if raw is None else _baseline_hashlib.sha256(raw).hexdigest()
        return _audit_ReceiptObservation(
            chain=first["chain"],
            missing=first["missing"],
            missing_parent=first["missing_parent"],
            directory_meta=first["directory_meta"],
            leaf_meta=first["leaf_meta"],
            receipt_sha256=digest,
        )
    except Exception as exc:
        raise MaintenanceStateError("abort receipt observation is unprovable") from exc


# --- B audited nonzero pre-fence reopen verification (S1/I1/I3/I2/control/receipt/baseline) ---

_audit_reopen_full_events = {
    "intent": (
        "accepted",
        "admission_closed",
        "quiescent",
        "protection_started",
        "aborted_before_switch",
    ),
    "verified": (
        "accepted",
        "admission_closed",
        "quiescent",
        "protection_started",
        "protection_verified",
        "aborted_before_switch",
    ),
}


def _audit_reopen_owner(proof: Any) -> tuple[str, str, int, tuple[RecoveryJournalEntry, ...]]:
    from src.services.system_recovery_types import (
        MAX_PROJECTION_PAGE,
        PRE_FENCE_PHASES,
        TERMINAL_PHASES,
        GenerationSnapshot,
        is_hex_id,
    )

    _audit_require(type(proof) is _DrainProof, "nonzero reopen drain proof is invalid")
    snapshot = proof.snapshot
    _audit_require(
        type(snapshot) is GenerationSnapshot
        and is_hex_id(snapshot.installation_id, 32)
        and is_hex_id(snapshot.control_id, 32)
        and is_hex_id(snapshot.generation, 64)
        and type(snapshot.counter) is int
        and 0 <= snapshot.counter < (1 << 63) - 1,
        "nonzero reopen drain proof is invalid",
    )
    _audit_require(proof.status == MAINTENANCE_RECOVERY_IN_PROGRESS, "nonzero reopen drain proof is invalid")
    requests = proof.requests
    _audit_require(
        type(requests) is tuple
        and type(proof.request_total) is int
        and 0 < proof.request_total == len(requests) <= MAX_PROJECTION_PAGE,
        "nonzero reopen drain proof is invalid",
    )
    _audit_require(
        all(
            type(item) is tuple
            and len(item) == 2
            and type(item[0]) is str
            and type(item[1]) is str
            and is_hex_id(item[0], 32)
            for item in requests
        )
        and len({item[0] for item in requests}) == len(requests),
        "nonzero reopen drain proof is invalid",
    )
    nonterminal = [item for item in requests if item[1] not in TERMINAL_PHASES]
    _audit_require(len(nonterminal) == 1, "nonzero reopen drain proof is invalid")
    owner_id, recorded_phase = nonterminal[0]
    _audit_require(
        all(item[1] in TERMINAL_PHASES for item in requests if item[0] != owner_id)
        and recorded_phase in PRE_FENCE_PHASES
        and recorded_phase != "staged_verified",
        "nonzero reopen drain proof is invalid",
    )
    journals = proof.active_journals
    prefixes = proof.active_journal_prefixes
    _audit_require(
        type(journals) is tuple
        and len(journals) == 1
        and type(journals[0]) is tuple
        and len(journals[0]) == 2
        and journals[0][0] == owner_id
        and type(journals[0][1]) is int
        and 1 <= journals[0][1] <= MAX_PROJECTION_PAGE,
        "nonzero reopen drain proof is invalid",
    )
    _audit_require(
        type(prefixes) is tuple
        and len(prefixes) == 1
        and type(prefixes[0]) is tuple
        and len(prefixes[0]) == 2
        and prefixes[0][0] == owner_id
        and type(prefixes[0][1]) is tuple,
        "nonzero reopen drain proof is invalid",
    )
    recorded_total = journals[0][1]
    prefix_entries = prefixes[0][1]
    _audit_validate_prefix(owner_id, recorded_phase, prefix_entries, recorded_total)
    _audit_require(
        proof.config_paths is not None
        and proof.process_lock is not None
        and type(proof.live_baseline) is _LiveBaseline,
        "nonzero reopen drain proof is invalid",
    )
    return owner_id, recorded_phase, recorded_total, prefix_entries


def _audit_reopen_boundary_locked(controller: MaintenanceController, proof: Any, deadline: float) -> None:
    from src import database
    from src.services import system_recovery_bootstrap as bootstrap

    _audit_check_deadline(deadline)
    _audit_require(
        controller._reopening is True
        and controller._drain_proof is proof
        and controller._config is proof.config
        and proof.config is not None
        and controller._owner_matches_process()
        and active_controller() is controller
        and not controller._admission_open
        and not controller._engine_allowed
        and controller._public_code == MAINTENANCE_RECOVERY_IN_PROGRESS
        and controller._process_lock is proof.process_lock,
        "nonzero reopen controller state is invalid",
    )
    original_paths = _audit_validate_lexical_binding(proof.config, proof.config_paths)
    expected_lock_path = _baseline_Path(original_paths.db_path).parent / bootstrap.LOCK_NAME
    _audit_sample_candidate_boundary_locked(
        controller, config=proof.config, sampled_lock=proof.process_lock, expected_lock_path=expected_lock_path
    )
    _audit_require(
        database._engine is None
        and database._engine_stats is None
        and database._count_open_database_family_handles(proof.config.db_path) == 0,
        "nonzero reopen engine state is invalid",
    )
    _audit_check_deadline(deadline)


def _audit_observe_anchor(config: Any, legacy_count: int, snapshot: Any, deadline: float) -> Any:
    from src.services import system_recovery_generation as generation
    from src.services.system_recovery_types import AUDIT_ANCHORS_BOUND, InstallationInspection

    _audit_check_deadline(deadline)
    inspection = generation.inspect_anchor_binding(config)
    _audit_check_deadline(deadline)
    _audit_require(
        type(inspection) is InstallationInspection
        and inspection.state == AUDIT_ANCHORS_BOUND
        and type(inspection.artifact_count) is int
        and inspection.artifact_count == legacy_count
        and legacy_count > 0
        and inspection.marker_present is True
        and inspection.control_present is True
        and inspection.c8_tables_present is True
        and inspection.active_db_present is True
        and inspection.pending_fence is None
        and inspection.active_request_pending is False
        and inspection.snapshot == snapshot,
        "nonzero reopen anchor binding is unprovable",
    )
    return inspection


def _audit_observe_inventory(config: Any, expected_count: int, deadline: float) -> Any:
    from src.services.system_recovery_artifact_inventory import inventory_recovery_artifacts
    from src.services.system_recovery_types import (
        RESOURCE_KINDS,
        RecoveryArtifactEntry,
        RecoveryArtifactInventory,
        RecoveryArtifactScope,
        is_hex_id,
    )

    _audit_check_deadline(deadline)
    inventory = inventory_recovery_artifacts(config)
    _audit_check_deadline(deadline)
    _audit_require(
        type(inventory) is RecoveryArtifactInventory
        and inventory.status == "complete"
        and inventory.unknown_reserved_count == 0
        and is_hex_id(inventory.digest, 64),
        "nonzero reopen artifact inventory is unprovable",
    )
    scopes = inventory.scopes
    entries = inventory.entries
    _audit_require(type(scopes) is tuple and type(entries) is tuple, "nonzero reopen artifact inventory is unprovable")
    allowed_roles = set(RESOURCE_KINDS) | {"marker_temp"}
    seen_roles: list[str] = []
    scope_device: dict[str, int] = {}
    for scope in scopes:
        _audit_require(
            type(scope) is RecoveryArtifactScope
            and scope.status in {"complete", "absent"}
            and type(scope.roles) is tuple
            and len(scope.roles) > 0
            and len(set(scope.roles)) == len(scope.roles)
            and set(scope.roles) <= allowed_roles
            and ("marker_temp" not in scope.roles or "database" in scope.roles),
            "nonzero reopen artifact inventory is unprovable",
        )
        if scope.status == "complete":
            _audit_require(
                type(scope.device) is int and type(scope.inode) is int,
                "nonzero reopen artifact inventory is unprovable",
            )
            for role in scope.roles:
                scope_device[role] = scope.device
        seen_roles.extend(scope.roles)
    _audit_require(
        len(seen_roles) == len(set(seen_roles)) and set(seen_roles) == allowed_roles,
        "nonzero reopen artifact inventory is unprovable",
    )
    _audit_require(
        len(entries) == expected_count and len(entries) > 0, "nonzero reopen artifact inventory is unprovable"
    )
    entry_roles: list[str] = []
    for entry in entries:
        _audit_require(
            type(entry) is RecoveryArtifactEntry
            and entry.role in RESOURCE_KINDS
            and entry.kind == "protection"
            and is_hex_id(entry.token, 32)
            and entry.companion is None
            and entry.newline_alias is False
            and entry.service_owned is True
            and entry.file_type == ("regular" if entry.role == "database" else "directory")
            and (entry.nlink == 1 if entry.role == "database" else entry.nlink >= 1)
            and scope_device.get(entry.role) == entry.device,
            "nonzero reopen artifact inventory is unprovable",
        )
        entry_roles.append(entry.role)
    _audit_require(len(entry_roles) == len(set(entry_roles)), "nonzero reopen artifact inventory is unprovable")
    return inventory


def _audit_observe_artifact_metadata(config: Any, owner_id: str, snapshot: Any, deadline: float) -> Any:
    from src.services.system_recovery_control import SystemRecoveryControl
    from src.services.system_recovery_types import (
        MAX_PROJECTION_PAGE,
        PROTECTION_ARTIFACT_STATES,
        FenceObservation,
        ProtectionArtifact,
        ProtectionArtifactPage,
        RecoveryArtifactControlMetadata,
        RetainedPair,
        RetainedPairPage,
        derive_protection_id,
        is_hex_id,
    )

    _audit_check_deadline(deadline)
    control = SystemRecoveryControl(config)
    try:
        metadata = control.read_artifact_metadata()
    finally:
        control.close()
    _audit_check_deadline(deadline)
    _audit_require(
        type(metadata) is RecoveryArtifactControlMetadata
        and metadata.snapshot == snapshot
        and metadata.registry_present is True,
        "nonzero reopen artifact metadata is unprovable",
    )
    protections = metadata.protections
    pairs = metadata.pairs
    fences = metadata.fences
    _audit_require(
        type(protections) is ProtectionArtifactPage
        and type(pairs) is RetainedPairPage
        and type(fences) is tuple
        and protections.total == len(protections.items) == 1
        and protections.limit == MAX_PROJECTION_PAGE
        and pairs.total == len(pairs.items) == 1
        and pairs.limit == MAX_PROJECTION_PAGE
        and len(fences) == 1,
        "nonzero reopen artifact metadata is unprovable",
    )
    artifact = protections.items[0]
    pair = pairs.items[0]
    fence = fences[0]
    _audit_require(
        type(artifact) is ProtectionArtifact
        and is_hex_id(artifact.protection_id, 32)
        and artifact.request_id == owner_id
        and is_hex_id(artifact.pair_id, 32)
        and artifact.state in PROTECTION_ARTIFACT_STATES
        and artifact.installation_id == snapshot.installation_id
        and artifact.control_id == snapshot.control_id
        and artifact.pre_counter == snapshot.counter
        and artifact.pre_generation == snapshot.generation
        and derive_protection_id(
            request_id=artifact.request_id,
            installation_id=artifact.installation_id,
            control_id=artifact.control_id,
            generation=artifact.pre_generation,
            counter=artifact.pre_counter,
        )
        == artifact.protection_id,
        "nonzero reopen artifact metadata is unprovable",
    )
    _audit_require(
        type(pair) is RetainedPair
        and is_hex_id(pair.pair_id, 32)
        and pair.pair_id == artifact.pair_id
        and pair.request_id == owner_id
        and pair.state == "incomplete"
        and pair.protection_id is None
        and pair.old_generation_id is None
        and pair.activated_at is None,
        "nonzero reopen artifact metadata is unprovable",
    )
    _audit_require(
        type(fence) is FenceObservation and fence.request_id == owner_id and fence.evidence is None,
        "nonzero reopen artifact metadata is unprovable",
    )
    return metadata


def _audit_project_metadata(metadata: Any, inventory: Any, deadline: float) -> Any:
    from collections import Counter

    from src.services.system_recovery_artifact_projection import project_recovery_artifact_metadata
    from src.services.system_recovery_types import (
        RESOURCE_KINDS,
        ArtifactPairProjection,
        ArtifactProtectionProjection,
        ProjectedArtifactEntry,
        RecoveryArtifactMetadataProjection,
    )

    _audit_check_deadline(deadline)
    projection = project_recovery_artifact_metadata(
        snapshot=metadata.snapshot,
        inventory=inventory,
        protections=metadata.protections,
        pairs=metadata.pairs,
        fences=metadata.fences,
    )
    _audit_check_deadline(deadline)
    artifact = metadata.protections.items[0]
    pair = metadata.pairs.items[0]
    expected_reason = "intent_unfenced" if artifact.state == "intent" else "verified_incomplete"
    all_roles = tuple(sorted(RESOURCE_KINDS))
    present_roles = tuple(sorted(entry.role for entry in inventory.entries))
    expected_present = all_roles if artifact.state == "verified" else present_roles
    expected_missing = () if artifact.state == "verified" else tuple(sorted(set(RESOURCE_KINDS) - set(present_roles)))
    _audit_require(
        type(projection) is RecoveryArtifactMetadataProjection
        and projection.coverage == "complete"
        and projection.coverage_reasons == ()
        and projection.protection_total == 1
        and projection.pair_total == 1
        and projection.snapshot == metadata.snapshot
        and projection.inventory.status == inventory.status
        and projection.inventory.digest == inventory.digest
        and projection.inventory.unknown_reserved_count == inventory.unknown_reserved_count
        and Counter(projection.inventory.scopes) == Counter(inventory.scopes)
        and Counter(projection.inventory.entries) == Counter(inventory.entries)
        and type(projection.protections) is tuple
        and len(projection.protections) == 1
        and type(projection.pairs) is tuple
        and len(projection.pairs) == 1
        and type(projection.entries) is tuple,
        "nonzero reopen metadata projection is unprovable",
    )
    protection_output = projection.protections[0]
    pair_output = projection.pairs[0]
    _audit_require(
        type(protection_output) is ArtifactProtectionProjection
        and protection_output.protection_id == artifact.protection_id
        and protection_output.request_id == artifact.request_id
        and protection_output.pair_id == artifact.pair_id
        and protection_output.metadata_state == artifact.state
        and protection_output.classification == "owned_incomplete"
        and protection_output.reasons == (expected_reason,)
        and protection_output.present_roles == expected_present
        and protection_output.missing_roles == expected_missing
        and protection_output.unobserved_roles == ()
        and protection_output.invalid_roles == (),
        "nonzero reopen metadata projection is unprovable",
    )
    _audit_require(
        type(pair_output) is ArtifactPairProjection
        and pair_output.pair_id == pair.pair_id
        and pair_output.request_id == pair.request_id
        and pair_output.state == pair.state
        and pair_output.protection_id is None
        and pair_output.classification == "owned_incomplete"
        and pair_output.reasons == (expected_reason,),
        "nonzero reopen metadata projection is unprovable",
    )
    expected_entries = Counter(
        ProjectedArtifactEntry(
            entry=entry,
            protection_id=artifact.protection_id,
            classification="owned_incomplete",
            reasons=(expected_reason,),
        )
        for entry in inventory.entries
    )
    _audit_require(
        all(type(item) is ProjectedArtifactEntry for item in projection.entries)
        and Counter(projection.entries) == expected_entries,
        "nonzero reopen metadata projection is unprovable",
    )
    return projection


def _audit_observe_post_abort_control(
    config: Any,
    proof: Any,
    owner_id: str,
    recorded_total: int,
    prefix_entries: tuple[RecoveryJournalEntry, ...],
    artifact: Any,
    deadline: float,
) -> tuple[str, Any, Any]:
    from src.services.system_recovery_control import SystemRecoveryControl
    from src.services.system_recovery_types import (
        MAX_PROJECTION_PAGE,
        TERMINAL_PHASES,
        JournalPage,
        RecoveryJournalEntry,
        RecoveryRequestView,
        RequestPage,
        is_hex_id,
    )

    _audit_check_deadline(deadline)
    control = SystemRecoveryControl(config)
    try:
        status = control.maintenance_status()
        page = control.list_requests(limit=MAX_PROJECTION_PAGE)
        journal = control.list_journal(owner_id, limit=MAX_PROJECTION_PAGE)
    finally:
        control.close()
    _audit_check_deadline(deadline)
    _audit_require(
        status == MAINTENANCE_NORMAL
        and type(page) is RequestPage
        and type(journal) is JournalPage
        and type(page.total) is int
        and type(journal.total) is int
        and 0 < page.total == len(page.items) <= page.limit == MAX_PROJECTION_PAGE
        and 0 < journal.total == len(journal.items) <= journal.limit == MAX_PROJECTION_PAGE,
        "nonzero reopen control history is unprovable",
    )
    request_ids = [
        item.request_id for item in page.items if type(item) is RecoveryRequestView and is_hex_id(item.request_id, 32)
    ]
    _audit_require(
        len(request_ids) == len(page.items)
        and len(set(request_ids)) == len(request_ids)
        and page.total == proof.request_total
        and set(request_ids) == {request_id for request_id, _phase in proof.requests},
        "nonzero reopen control history is unprovable",
    )
    current = {item.request_id: item for item in page.items}
    for request_id, recorded in proof.requests:
        item = current[request_id]
        if recorded in TERMINAL_PHASES:
            _audit_require(item.phase == recorded, "nonzero reopen control history is unprovable")
        else:
            _audit_require(
                item.phase == "aborted_before_switch"
                and item.outcome == "aborted_before_switch"
                and item.generation == proof.snapshot.generation
                and item.rollback_attempts_used == 0,
                "nonzero reopen control history is unprovable",
            )
    expected_events = _audit_reopen_full_events[artifact.state]
    _audit_require(
        tuple(entry.event_code for entry in journal.items) == expected_events
        and all(
            type(entry) is RecoveryJournalEntry and entry.request_id == owner_id and entry.seq == index
            for index, entry in enumerate(journal.items, start=1)
        )
        and 1 <= recorded_total <= len(expected_events) - 1
        and journal.items[:recorded_total] == prefix_entries,
        "nonzero reopen control history is unprovable",
    )
    return status, page, journal


def _audit_observe_receipt(proof: Any, owner_id: str, artifact: Any, deadline: float) -> _audit_ReceiptObservation:
    return _audit_observe_abort_receipt(
        paths=proof.config_paths,
        owner_id=owner_id,
        snapshot=proof.snapshot,
        artifact=artifact,
        deadline=deadline,
    )


def _audit_verify_nonzero_reopen(controller: MaintenanceController, proof: Any, inspection: Any) -> None:
    from src.services.system_recovery_storage import phase_guard
    from src.services.system_recovery_types import BLOCKED_ARTIFACTS, InstallationInspection

    guard = phase_guard("verify")
    guard.check()
    deadline = guard.deadline
    _audit_require(
        type(inspection) is InstallationInspection
        and inspection.state == BLOCKED_ARTIFACTS
        and type(inspection.artifact_count) is int
        and inspection.artifact_count > 0,
        "nonzero reopen installation inspection is unprovable",
    )
    _audit_check_deadline(deadline)
    owner_id, _recorded_phase, recorded_total, prefix_entries = _audit_reopen_owner(proof)
    _audit_reopen_boundary_locked(controller, proof, deadline)
    anchor_first = _audit_observe_anchor(proof.config, inspection.artifact_count, proof.snapshot, deadline)
    inventory_first = _audit_observe_inventory(proof.config, inspection.artifact_count, deadline)
    metadata_first = _audit_observe_artifact_metadata(proof.config, owner_id, proof.snapshot, deadline)
    artifact = metadata_first.protections.items[0]
    _audit_project_metadata(metadata_first, inventory_first, deadline)
    control_first = _audit_observe_post_abort_control(
        proof.config, proof, owner_id, recorded_total, prefix_entries, artifact, deadline
    )
    receipt_first = _audit_observe_receipt(proof, owner_id, artifact, deadline)
    _audit_check_deadline(deadline)
    baseline = _capture_live_baseline(proof.config, deadline=deadline)
    _audit_require(baseline == proof.live_baseline, "nonzero reopen live baseline is unprovable")
    _audit_check_deadline(deadline)
    receipt_second = _audit_observe_receipt(proof, owner_id, artifact, deadline)
    _audit_require(receipt_second == receipt_first, "nonzero reopen receipt changed")
    control_second = _audit_observe_post_abort_control(
        proof.config, proof, owner_id, recorded_total, prefix_entries, artifact, deadline
    )
    _audit_require(control_second == control_first, "nonzero reopen control history changed")
    metadata_second = _audit_observe_artifact_metadata(proof.config, owner_id, proof.snapshot, deadline)
    _audit_require(metadata_second == metadata_first, "nonzero reopen artifact metadata changed")
    inventory_second = _audit_observe_inventory(proof.config, inspection.artifact_count, deadline)
    _audit_require(inventory_second == inventory_first, "nonzero reopen artifact inventory changed")
    anchor_second = _audit_observe_anchor(proof.config, inspection.artifact_count, proof.snapshot, deadline)
    _audit_require(anchor_second == anchor_first, "nonzero reopen anchor binding changed")
    _audit_reopen_owner(proof)
    _audit_reopen_boundary_locked(controller, proof, deadline)
    guard.check()
