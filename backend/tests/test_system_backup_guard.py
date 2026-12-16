"""C7-B managed-removal gate: real-thread ordering, bounds and release semantics."""

from __future__ import annotations

import threading
import time

import pytest

from src.services import system_backup_guard as guard


@pytest.mark.unit
def test_should_wait_for_admitted_removal_before_capture_runs() -> None:
    admitted = threading.Event()
    release_removal = threading.Event()
    capture_entered = threading.Event()

    def remover() -> None:
        with guard.removal_slot(timeout=2.0):
            admitted.set()
            release_removal.wait(2.0)

    def capturer() -> None:
        with guard.capture_protection(timeout=5.0):
            capture_entered.set()

    t_remove = threading.Thread(target=remover)
    t_capture = threading.Thread(target=capturer)
    t_remove.start()
    assert admitted.wait(2.0)
    t_capture.start()
    # The capture must not enter its body while an admitted removal is running.
    assert not capture_entered.wait(0.2)
    release_removal.set()
    t_remove.join(2.0)
    assert capture_entered.wait(2.0)
    t_capture.join(2.0)


@pytest.mark.unit
def test_should_block_new_removal_while_capture_holds() -> None:
    entered = threading.Event()
    release_capture = threading.Event()

    def capturer() -> None:
        with guard.capture_protection(timeout=2.0):
            entered.set()
            release_capture.wait(2.0)

    t = threading.Thread(target=capturer)
    t.start()
    assert entered.wait(2.0)
    with pytest.raises(guard.RemovalBlocked):
        with guard.removal_slot(timeout=0.1):
            pytest.fail("removal entered during capture")
    release_capture.set()
    t.join(2.0)
    # Once the capture releases, removal is admitted again.
    with guard.removal_slot(timeout=0.5):
        pass


@pytest.mark.unit
def test_should_fail_bounded_wait_when_capture_outlasts_removal_timeout() -> None:
    entered = threading.Event()
    release_capture = threading.Event()

    def capturer() -> None:
        with guard.capture_protection(timeout=2.0):
            entered.set()
            release_capture.wait(2.0)

    t = threading.Thread(target=capturer)
    t.start()
    assert entered.wait(2.0)
    started = time.monotonic()
    with pytest.raises(guard.RemovalBlocked):
        with guard.removal_slot(timeout=0.2):
            pytest.fail("removal entered during capture")
    assert time.monotonic() - started >= 0.15
    release_capture.set()
    t.join(2.0)


@pytest.mark.unit
def test_should_allow_multiple_safe_removers_without_capture_overlap() -> None:
    barrier = threading.Barrier(4)  # 3 removers + the coordinating test thread
    inside = threading.Semaphore(0)

    def remover() -> None:
        with guard.removal_slot(timeout=2.0):
            inside.release()
            barrier.wait(2.0)

    threads = [threading.Thread(target=remover) for _ in range(3)]
    for t in threads:
        t.start()
    # All three removers admit concurrently.
    for _ in range(3):
        assert inside.acquire(timeout=2.0)
    barrier.wait(2.0)
    for t in threads:
        t.join(2.0)


@pytest.mark.unit
def test_should_never_overlap_two_captures() -> None:
    first_entered = threading.Event()
    second_entered = threading.Event()
    release_first = threading.Event()

    def first() -> None:
        with guard.capture_protection(timeout=5.0):
            first_entered.set()
            release_first.wait(2.0)

    def second() -> None:
        with guard.capture_protection(timeout=5.0):
            second_entered.set()

    t1 = threading.Thread(target=first)
    t2 = threading.Thread(target=second)
    t1.start()
    assert first_entered.wait(2.0)
    t2.start()
    assert not second_entered.wait(0.2)
    release_first.set()
    t1.join(2.0)
    assert second_entered.wait(2.0)
    t2.join(2.0)


@pytest.mark.unit
def test_should_release_capture_on_exception() -> None:
    with pytest.raises(RuntimeError):
        with guard.capture_protection(timeout=1.0):
            raise RuntimeError("capture failed")
    with guard.removal_slot(timeout=0.5):
        pass


@pytest.mark.unit
def test_should_release_removal_on_exception() -> None:
    with pytest.raises(RuntimeError):
        with guard.removal_slot(timeout=1.0):
            raise RuntimeError("removal failed")
    entered = threading.Event()
    release = threading.Event()

    def capturer() -> None:
        with guard.capture_protection(timeout=1.0):
            entered.set()
            release.wait(1.0)

    t = threading.Thread(target=capturer)
    t.start()
    assert entered.wait(1.0)
    release.set()
    t.join(1.0)


@pytest.mark.unit
def test_should_abort_capture_admission_when_stop_requested() -> None:
    stop = threading.Event()
    stop.set()
    with pytest.raises(guard.CaptureBlocked):
        with guard.capture_protection(timeout=5.0, stop=stop.is_set):
            pytest.fail("capture admitted despite stop")


@pytest.mark.unit
def test_should_drain_before_capture_or_stop_during_wait() -> None:
    release_removal = threading.Event()
    admitted = threading.Event()
    stop = threading.Event()

    def remover() -> None:
        with guard.removal_slot(timeout=2.0):
            admitted.set()
            release_removal.wait(2.0)

    t = threading.Thread(target=remover)
    t.start()
    assert admitted.wait(2.0)
    # Capture waiting on the remover observes the stop flag and aborts.
    threading.Timer(0.1, stop.set).start()
    with pytest.raises(guard.CaptureBlocked):
        with guard.capture_protection(timeout=5.0, stop=stop.is_set):
            pytest.fail("capture admitted while remover active")
    release_removal.set()
    t.join(2.0)


@pytest.mark.unit
def test_should_refuse_managed_removal_from_capture_thread_without_deadlock() -> None:
    with guard.capture_protection(timeout=1.0):
        with pytest.raises(guard.RemovalBlocked):
            with guard.removal_slot(timeout=0.2):
                pytest.fail("removal admitted on capture thread")


@pytest.mark.unit
def test_should_allow_reentrant_nested_known_cleanup() -> None:
    with guard.capture_protection(timeout=1.0):
        with guard.capture_protection(timeout=1.0):
            pass
    with guard.removal_slot(timeout=1.0):
        with guard.removal_slot(timeout=1.0):
            pass


@pytest.mark.unit
def test_should_not_leak_lock_after_bound_expiry() -> None:
    entered = threading.Event()
    release = threading.Event()

    def capturer() -> None:
        with guard.capture_protection(timeout=2.0):
            entered.set()
            release.wait(2.0)

    t = threading.Thread(target=capturer)
    t.start()
    assert entered.wait(2.0)
    with pytest.raises(guard.RemovalBlocked):
        with guard.removal_slot(timeout=0.05):
            pass
    release.set()
    t.join(2.0)
    # The timed-out removal must not have left itself registered.
    with guard.removal_slot(timeout=0.5):
        pass


@pytest.mark.unit
def test_gate_waits_unbounded_when_timeout_is_none_and_capture_stop_times_out() -> None:
    gate = guard._Gate()
    release_removal = threading.Event()
    admitted = threading.Event()
    entered = threading.Event()

    def remover() -> None:
        with gate.removal(timeout=5.0):
            admitted.set()
            release_removal.wait(2.0)

    def capturer() -> None:
        with gate.capture(timeout=None, stop=None):
            entered.set()

    t_remove = threading.Thread(target=remover)
    t_remove.start()
    assert admitted.wait(2.0)
    t_capture = threading.Thread(target=capturer)
    t_capture.start()
    assert not entered.wait(0.1)
    release_removal.set()
    t_remove.join(2.0)
    assert entered.wait(2.0)
    t_capture.join(2.0)

    hold_capture = threading.Event()
    release_capture = threading.Event()
    removal_entered = threading.Event()

    def capturer2() -> None:
        with gate.capture(timeout=2.0, stop=None):
            hold_capture.set()
            release_capture.wait(2.0)

    def remover2() -> None:
        with gate.removal(timeout=None):
            removal_entered.set()

    t1 = threading.Thread(target=capturer2)
    t1.start()
    assert hold_capture.wait(2.0)
    t2 = threading.Thread(target=remover2)
    t2.start()
    assert not removal_entered.wait(0.1)
    release_capture.set()
    t1.join(2.0)
    assert removal_entered.wait(2.0)
    t2.join(2.0)


@pytest.mark.unit
def test_should_raise_capture_blocked_when_timeout_already_expired_without_stop() -> None:
    gate = guard._Gate()
    entered = threading.Event()
    release = threading.Event()

    def remover() -> None:
        with gate.removal(timeout=5.0):
            entered.set()
            release.wait(2.0)

    t = threading.Thread(target=remover)
    t.start()
    assert entered.wait(2.0)
    with pytest.raises(guard.CaptureBlocked):
        with gate.capture(timeout=0.0, stop=None):
            pytest.fail("capture admitted after expiry")
    release.set()
    t.join(2.0)


@pytest.mark.unit
def test_gate_capture_with_no_timeout_and_no_stop_waits_for_running_removal() -> None:
    gate = guard._Gate()
    admitted = threading.Event()
    release = threading.Event()
    entered = threading.Event()

    def remover() -> None:
        with gate.removal(timeout=5.0):
            admitted.set()
            release.wait(2.0)

    def capturer() -> None:
        with gate.capture(timeout=None, stop=None):
            entered.set()

    t1 = threading.Thread(target=remover)
    t1.start()
    assert admitted.wait(2.0)
    t2 = threading.Thread(target=capturer)
    t2.start()
    assert not entered.wait(0.15)
    release.set()
    t1.join(2.0)
    assert entered.wait(2.0)
    t2.join(2.0)

    # Now capture holds the gate; a no-timeout removal waits on the condition.
    hold = threading.Event()
    release2 = threading.Event()
    removal_entered = threading.Event()

    def capturer2() -> None:
        with gate.capture(timeout=2.0, stop=None):
            hold.set()
            release2.wait(2.0)

    def remover2() -> None:
        with gate.removal(timeout=None):
            removal_entered.set()

    t3 = threading.Thread(target=capturer2)
    t3.start()
    assert hold.wait(2.0)
    t4 = threading.Thread(target=remover2)
    t4.start()
    assert not removal_entered.wait(0.15)
    release2.set()
    t3.join(2.0)
    assert removal_entered.wait(2.0)
    t4.join(2.0)
