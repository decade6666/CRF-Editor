"""Process-local managed-file removal protection (C7-B).

Two roles share one gate:

* ``capture_protection`` — exclusive. The backup engine holds it from before the
  coherent SQLite snapshot until every referenced file has been copied, so no
  managed file is removed while it is being captured. It waits for
  already-admitted removers to settle before its body runs and blocks new
  managed removals while held.
* ``removal_slot`` — shared. Wrapped around the managed-removal choke points. It
  waits boundedly for an in-progress/queued capture and then raises
  ``RemovalBlocked`` so callers can translate into their existing honest
  "cleanup incomplete / not reclaimed" result instead of a false success.

Design constraints:

* No global HTTP editing pause — only the two managed-removal choke points use
  the gate; ordinary browser/Agent DB writes continue.
* Multiple removers may run concurrently (shared). Two captures never overlap
  (exclusive). Both are re-entrant per thread so nested known cleanup cannot
  deadlock.
* No lock leaks past its ``with`` block; a cancelled or failing thread releases
  the slot but the gate never claims that a running OS operation was stopped.
* Bounded waits are truthful: an expired wait raises rather than silently
  dropping a removal into a deferred/unmanaged state.

The contract is intentionally standalone: it imports no other backup module.
"""

from __future__ import annotations

import threading
import time
from contextlib import AbstractContextManager, contextmanager
from typing import Callable, Iterator

# Approved ceilings: a capture may wait for one short removal drain; a removal
# may wait 2s for an in-progress/queued capture before reporting incompleteness.
DEFAULT_CAPTURE_TIMEOUT = 600.0
DEFAULT_REMOVAL_TIMEOUT = 2.0
# Poll granularity when an external stop flag must be observed promptly.
_STOP_POLL_SECONDS = 0.02


class RemovalBlocked(Exception):
    """A managed removal could not be admitted before its bound expired."""


class CaptureBlocked(Exception):
    """Capture protection could not be admitted (timeout or external stop)."""


class _Gate:
    """A one-way fair gate: captures exclude removers, removers are shared."""

    def __init__(self) -> None:
        self._cv = threading.Condition()
        # thread id -> re-entrant depth held
        self._captures: dict[int, int] = {}
        self._removers: dict[int, int] = {}
        # Waiting captures block new removals so a capture can drain and proceed.
        self._capture_waiters = 0

    def _remover_threads(self) -> int:
        return len(self._removers)

    @contextmanager
    def capture(self, *, timeout: float | None, stop: Callable[[], bool] | None) -> Iterator[None]:
        tid = threading.get_ident()
        with self._cv:
            if tid in self._captures:
                self._captures[tid] += 1
            else:
                if stop is not None and stop():
                    raise CaptureBlocked("capture stopped before admission")
                deadline = None if timeout is None else time.monotonic() + timeout
                self._capture_waiters += 1
                try:
                    while self._captures or self._remover_threads():
                        if stop is not None and stop():
                            raise CaptureBlocked("capture stopped before admission")
                        if deadline is None:
                            self._cv.wait(_STOP_POLL_SECONDS if stop is not None else None)
                            continue
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise CaptureBlocked("capture admission timed out")
                        self._cv.wait(min(remaining, _STOP_POLL_SECONDS) if stop is not None else remaining)
                    self._captures[tid] = 1
                finally:
                    self._capture_waiters -= 1
                    self._cv.notify_all()
        try:
            yield
        finally:
            with self._cv:
                depth = self._captures.get(tid, 0) - 1
                if depth <= 0:
                    self._captures.pop(tid, None)
                    self._cv.notify_all()
                else:
                    self._captures[tid] = depth

    @contextmanager
    def removal(self, *, timeout: float | None) -> Iterator[None]:
        tid = threading.get_ident()
        with self._cv:
            if tid in self._captures:
                # A managed removal from the capture's own thread would either
                # deadlock or slip inside the protected window. Refuse it; the
                # caller reports cleanup incomplete.
                raise RemovalBlocked("removal requested while this thread holds capture")
            if tid in self._removers:
                self._removers[tid] += 1
            else:
                deadline = None if timeout is None else time.monotonic() + timeout
                while self._captures or self._capture_waiters:
                    if deadline is None:
                        self._cv.wait()
                        continue
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise RemovalBlocked("removal not admitted within bound")
                    self._cv.wait(remaining)
                self._removers[tid] = 1
        try:
            yield
        finally:
            with self._cv:
                depth = self._removers.get(tid, 0) - 1
                if depth <= 0:
                    self._removers.pop(tid, None)
                else:
                    self._removers[tid] = depth
                self._cv.notify_all()


_GATE = _Gate()

_PREVIEW_ACTIVE = threading.Event()


@contextmanager
def recovery_preview_slot() -> Iterator[None]:
    """Mark the single running restore preview; new full backups and restores are refused meanwhile."""
    _PREVIEW_ACTIVE.set()
    try:
        yield
    finally:
        _PREVIEW_ACTIVE.clear()


def recovery_preview_active() -> bool:
    return _PREVIEW_ACTIVE.is_set()


def capture_protection(
    *, timeout: float | None = DEFAULT_CAPTURE_TIMEOUT, stop: Callable[[], bool] | None = None
) -> "AbstractContextManager[None]":
    """Exclude managed removals from before the source snapshot until exit."""
    return _GATE.capture(timeout=timeout, stop=stop)


def removal_slot(*, timeout: float | None = DEFAULT_REMOVAL_TIMEOUT) -> "AbstractContextManager[None]":
    """Admit one managed removal; raise ``RemovalBlocked`` if the bound expires."""
    return _GATE.removal(timeout=timeout)
