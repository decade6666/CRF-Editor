"""C8 B-final slice 4: run one accepted restore on an owned thread.

Order: drain, protection, staging, plans, last check, switch, then serve again.
Before the fence a failure aborts the request; after it the recorded rollback decides.
Whenever safe service is not proven, maintenance stays closed until a restart.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable

from src import background_jobs, database
from src.config import AppConfig
from src.services import system_maintenance as maintenance
from src.services import system_recovery_types as recovery_types
from src.services.system_recovery_auth import soft_revoke_agent_credentials
from src.services.system_recovery_bootstrap import configuration_binding
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_retention import finish_pair_removals
from src.services.system_recovery_service import (
    RecoveryReadinessContext,
    RecoveryReadinessProof,
    RecoverySecurityCallbacks,
    SystemRecoveryService,
)
from src.services.system_recovery_startup import StartupRecoveryRefused, account_digest, reason_of, rollback_readiness
from src.services.system_recovery_storage import PHASE_SECONDS, build_layout

logger = logging.getLogger("src.services.system_recovery_coordinator")

_LOOP_POLL_SECONDS = 0.5
_LOOP_MARGIN_SECONDS = 30.0
# What the overall limit leaves for everything before the fence.
_BEFORE_FENCE_SECONDS = PHASE_SECONDS["overall"] - PHASE_SECONDS["switch"] - PHASE_SECONDS["verify"]
# A request ticket older than this before the drain would hold maintenance open for up to the
# whole drain limit; refusing early keeps the service running instead of risking an outage.
STALE_REQUEST_TICKET_SECONDS = 60.0


class RecoveryCoordinator:
    """Owns at most one restore thread for one application session."""

    def __init__(
        self,
        app: Any,
        session: Any,
        config: AppConfig,
        *,
        loop: asyncio.AbstractEventLoop,
        drain_seconds: float = PHASE_SECONDS["drain"],
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._app = app
        self._session = session
        self._config = config
        self._loop = loop
        self._drain_seconds = drain_seconds
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._request_id: str | None = None
        self._busy = False
        self._stopping = threading.Event()
        self._fencing = False
        self._deadline = 0.0
        self._confirming_ticket_id: int | None = None

    def belongs_to(self, session: Any) -> bool:
        return self._session is session

    def runs(self, request_id: str) -> bool:
        with self._lock:
            return self._busy and self._request_id == request_id

    def request_stop(self) -> None:
        """The application shuts down: abort before the fence, finish after it, never serve again."""
        with self._lock:
            self._stopping.set()

    def _may_open(self) -> bool:
        return not self._stopping.is_set()

    def _enter_fence(self) -> None:
        """The last moment a stop can prevent the switch; afterwards the switch or its rollback finishes."""
        with self._lock:
            self._checkpoint()
            self._fencing = True

    def _config_changed(self) -> bool:
        """A new engine would open other paths than the ones this restore was prepared for."""
        return configuration_binding(database.get_config()) != configuration_binding(self._config)

    def _must_stop(self) -> bool:
        return not self._fencing and (self._stopping.is_set() or time.monotonic() > self._deadline)

    def _checkpoint(self) -> None:
        if self._must_stop():
            raise StartupRecoveryRefused("stopping" if self._stopping.is_set() else "time_limit")

    def start(self, request_id: str) -> None:
        """Start the thread for a durably accepted request; it waits for the caller's own response."""
        controller = self._session.controller
        if self._session.mode != "normal" or controller is None:
            raise StartupRecoveryRefused("session_refused")
        with self._lock:
            if self._stopping.is_set():
                raise StartupRecoveryRefused("stopping")
            if self._busy:
                raise StartupRecoveryRefused("already_running")
            confirming = maintenance.current_ticket(controller)
            confirming_id = confirming.ticket_id if confirming is not None else None
            ticket = controller.acquire_coordinator("recovery_coordinator")
            # Not a daemon: process exit waits, and a forced exit is resolved by the next start.
            try:
                thread = threading.Thread(
                    target=self._run, args=(ticket, request_id), name="system-recovery", daemon=False
                )
                self._fencing, self._deadline = False, time.monotonic() + _BEFORE_FENCE_SECONDS
                self._thread, self._request_id, self._busy = thread, request_id, True
                self._confirming_ticket_id = confirming_id
                thread.start()
            except BaseException:
                self._thread, self._busy = None, False
                ticket.close()
                raise

    def join(self, timeout: float | None = None) -> bool:
        with self._lock:
            thread = self._thread
        if thread is not None:
            thread.join(timeout)
        return thread is None or not thread.is_alive()

    def _run(self, ticket: maintenance.TicketHandle, request_id: str) -> None:
        serving = False
        try:
            serving = self._execute(request_id)
        except BaseException as exc:  # noqa: BLE001 - thread boundary: unknown state stays closed
            logger.error("system recovery stopped: %s; restart the application", reason_of(exc))
        finally:
            if not serving:
                self._session.controller.mark_blocked()
            ticket.close()
            with self._lock:
                self._busy = False
            # Last: the first admitted request may accept the next restore.
            self._session.controller.release_requests()

    def _execute(self, request_id: str) -> bool:
        control = SystemRecoveryControl(self._config)
        try:
            view = control.get_request(request_id)
            if view.phase != "accepted":
                raise StartupRecoveryRefused("request_phase_refused")
            readiness = _Readiness(self._config, request_id)
            service = SystemRecoveryService(
                self._config,
                session=self._session,
                control=control,
                callbacks=RecoverySecurityCallbacks(
                    soft_revoke_agent_credentials=soft_revoke_agent_credentials,
                    verify_admin_readiness=readiness,
                ),
                stop=self._must_stop,
            )
            try:
                phase = self._restore(control, service, view, readiness)
            except Exception as exc:  # noqa: BLE001 - the recorded phase decides what is still possible
                logger.warning("system recovery failed: %s", reason_of(exc))
                return self._abort(control, service, request_id)
            if phase not in {"completed", "rolled_back"}:
                logger.error("system recovery ended without a result; restart the application")
                return False
            service.read_authoritative_receipt(request_id, expected_outcome=phase)
        finally:
            control.close()
        if self._stopping.is_set():
            logger.info("system recovery ended while the application stops: %s", phase)
            return False
        if self._config_changed():
            raise StartupRecoveryRefused("config_changed")
        self._session.rebind_after_recovery(request_id, hold_requests=True, may_open=self._may_open)
        # The data is proven: missing background jobs are logged and shown, but do not stop the service.
        if not self._restart_jobs() and self._stopping.is_set():
            return False
        if not self._stopping.is_set():
            finish_pair_removals(self._config, should_stop=self._stopping.is_set)
        logger.info("system recovery ended: %s", phase)
        return True

    def _restore(self, control: SystemRecoveryControl, service: Any, view: Any, readiness: "_Readiness") -> str:
        request_id = view.request_id
        actor = recovery_types.RecoveryActor(
            user_id=view.actor_user_id,
            username=view.actor_username,
            auth_version=view.actor_auth_version,
            generation=view.generation,
        )
        proof = control.get_request_target_proof(request_id)
        service.check_actor(actor)
        self._checkpoint()
        self._refuse_if_stale_request_tickets()
        control.transition_request(request_id, to_phase="admission_closed")
        self._drain()
        service.check_actor(actor)
        if self._config_changed():
            raise StartupRecoveryRefused("config_changed")
        control.transition_request(request_id, to_phase="quiescent")
        for step in (service.create_pre_protection, service.stage_target, service.prepare_activation_plans):
            self._checkpoint()
            step(request_id)
        readiness.expect_staged_admin(proof)
        service.check_before_fence(request_id, previous_admin=actor)
        self._checkpoint()
        return service.apply_recovery(
            request_id, previous_admin=actor, target_admin_proof=proof, enter_fence=self._enter_fence
        ).phase

    def _refuse_if_stale_request_tickets(self) -> None:
        controller = self._session.controller
        if controller.has_stale_admission_ticket(
            STALE_REQUEST_TICKET_SECONDS,
            exclude_ticket_id=self._confirming_ticket_id,
            now=self._clock(),
        ):
            logger.warning("system recovery refused before maintenance: stale_request_ticket")
            raise StartupRecoveryRefused("stale_request_ticket")

    def _drain(self) -> None:
        from src.services.system_backup_worker import BackupDrainAdapter

        controller = self._session.controller
        host = getattr(self._app.state, "system_backup_host", None)
        if host is not None:
            controller.register_drain_adapter(BackupDrainAdapter(host))
        result = self._on_loop(
            controller.drain_for_maintenance(timeout=self._drain_seconds),
            self._drain_seconds + _LOOP_MARGIN_SECONDS,
            drain=True,
        )
        if not result.drained:
            raise StartupRecoveryRefused(f"drain_{result.reason_code}")

    def _abort(self, control: SystemRecoveryControl, service: Any, request_id: str) -> bool:
        """End a request that is still before the fence; True when the old state is served again."""
        phase = control.get_request(request_id).phase
        if phase not in recovery_types.PRE_FENCE_PHASES:
            return False
        if phase in {"protection_verified", "staged_verified"}:
            service.abort_before_switch(request_id)
        else:
            control.transition_request(request_id, to_phase="aborted_before_switch")
        if phase == "accepted" and self._session.controller.snapshot().admission_open:
            logger.info("system recovery refused before maintenance; the service keeps running")
            return True
        if self._stopping.is_set():
            logger.info("system recovery aborted while the application stops")
            return False
        if self._config_changed():
            logger.warning("system recovery aborted; the configuration changed, restart the application")
            return False
        try:
            self._session.controller.reopen_pre_fence(hold_requests=True, may_open=self._may_open)
        except maintenance.MaintenanceStateError as exc:
            logger.warning("system recovery aborted; a restart is needed to serve again: %s", exc)
            return False
        if not self._restart_jobs():
            return False
        logger.info("system recovery aborted; the previous state is served again")
        return True

    def _restart_jobs(self) -> bool:
        async def restart() -> bool:
            # Shutdown asks on this loop, so a stop is either seen here or finds the jobs running.
            return not self._stopping.is_set() and background_jobs.restart_background_jobs(self._app)

        try:
            started = self._on_loop(restart(), _LOOP_MARGIN_SECONDS)
        except Exception as exc:  # noqa: BLE001 - the data is proven; missing jobs are reported
            logger.error("background jobs were not restarted: %s", reason_of(exc))
            return False
        if not started:
            logger.error("background jobs were not fully restarted; restart the application")
        return bool(started)

    def _on_loop(self, coroutine: Any, timeout: float, *, drain: bool = False) -> Any:
        """Run on the application loop; give up when it closes, so this thread can always end."""
        try:
            future = asyncio.run_coroutine_threadsafe(coroutine, self._loop)
        except BaseException:
            coroutine.close()
            raise
        deadline = time.monotonic() + timeout
        while True:
            try:
                return future.result(_LOOP_POLL_SECONDS)
            except concurrent.futures.TimeoutError:
                if future.done():
                    return future.result()
                if self._loop.is_closed() or time.monotonic() >= deadline or (drain and self._must_stop()):
                    future.cancel()
                    if drain:
                        # A drain that was cut off proves nothing.
                        self._session.controller.mark_blocked()
                    raise StartupRecoveryRefused("event_loop_unavailable") from None


class _Readiness:
    """Readiness for both directions; the target must keep the administrator proven before the fence."""

    def __init__(self, config: AppConfig, request_id: str) -> None:
        self._config = config
        self._request_id = request_id
        self._staged_digest: str | None = None

    def expect_staged_admin(self, proof: recovery_types.TargetAdminProof) -> None:
        staged = build_layout(self._config).db.artifact_path("stage", self._request_id)
        self._staged_digest = account_digest(staged, proof.target_user_id, proof.target_username)

    def __call__(self, context: RecoveryReadinessContext) -> RecoveryReadinessProof:
        if context.direction == "rollback":
            return rollback_readiness(self._config, context)
        proof = context.proof_metadata
        if (
            context.direction != "target"
            or context.request_id != self._request_id
            or not isinstance(proof, recovery_types.TargetAdminProof)
            or self._staged_digest is None
        ):
            raise StartupRecoveryRefused("target_proof_missing")
        live = account_digest(Path(context.database_path), proof.target_user_id, proof.target_username)
        if live != self._staged_digest:
            raise StartupRecoveryRefused("account_mismatch")
        return RecoveryReadinessProof(
            direction=context.direction,
            verified=True,
            binding_digest=context.binding_digest,
            state_digest=context.state_digest,
            principal_user_id=proof.target_user_id,
        )
