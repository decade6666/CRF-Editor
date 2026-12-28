"""Exercise the separate recheck and switch budgets through the real coordinator."""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.services import system_recovery_coordinator as coordinator
from src.services import system_recovery_service as recovery
from src.services.system_recovery_generation import SystemRecoveryGenerationProvider
from tests import test_system_recovery_api as api_tests

pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    ("prior", "recheck", "plan", "fence", "stop", "stop_after_fence", "outcome"),
    [
        pytest.param(0, 299, 0, 59, False, False, "completed", id="slow-recheck-full-switch-window"),
        pytest.param(0, 61, 0, 0, False, False, "completed", id="recheck-over-60-completes"),
        pytest.param(0, 301, 0, 0, False, False, "aborted_before_switch", id="recheck-timeout"),
        pytest.param(0, 0, 61, 0, False, False, "aborted_before_switch", id="switch-plan-timeout"),
        pytest.param(0, 0, 0, 61, False, False, "rolled_back", id="fence-timeout"),
        pytest.param(0, 299, 0, 61, False, False, "rolled_back", id="slow-recheck-then-fence-timeout"),
        pytest.param(1400, 41, 0, 0, False, False, "aborted_before_switch", id="overall-reserves-switch-and-verify"),
        pytest.param(0, 10, 0, 0, True, False, "aborted_before_switch", id="stop-during-recheck"),
        pytest.param(0, 0, 0, 0, False, True, "completed", id="stop-after-fence-finishes"),
    ],
)
def test_switch_window(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    prior: int,
    recheck: int,
    plan: int,
    fence: int,
    stop: bool,
    stop_after_fence: bool,
    outcome: str,
) -> None:
    with api_tests._application(tmp_path, monkeypatch) as api:
        before = api_tests._project_rows(api)
        live_logo = Path(api.case.config.upload_path) / "logos" / "logo-a.png"
        logo_bytes = live_logo.read_bytes()
        generation = api.app.state.recovery_session.provider.snapshot()
        clock = SimpleNamespace(now=time.monotonic())
        clock.monotonic = lambda: clock.now
        monkeypatch.setattr(coordinator, "time", clock)
        monkeypatch.setattr(recovery, "time", clock)
        service = recovery.SystemRecoveryService
        apply = service.apply_recovery
        trees = service._pre_trees_for
        write_plan = service._write_switch_plan
        commit = SystemRecoveryGenerationProvider.fence
        events = []

        def begin(self: Any, *args: Any, **kwargs: Any) -> Any:
            clock.now += prior
            return apply(self, *args, **kwargs)

        def snapshot(self: Any, *args: Any, **kwargs: Any) -> Any:
            previous = trees(self, *args, **kwargs)
            events.append("recheck")
            clock.now += recheck
            if stop:
                api.app.state.recovery_coordinator.request_stop()
            return previous

        def persist(self: Any, *args: Any, **kwargs: Any) -> None:
            write_plan(self, *args, **kwargs)
            clock.now += plan

        def advance(self: Any, **kwargs: Any) -> Any:
            result = commit(self, **kwargs)
            events.append("fence")
            clock.now += fence
            if stop_after_fence:
                api.app.state.recovery_coordinator.request_stop()
            return result

        monkeypatch.setattr(service, "apply_recovery", begin)
        monkeypatch.setattr(service, "_pre_trees_for", snapshot)
        monkeypatch.setattr(service, "_write_switch_plan", persist)
        monkeypatch.setattr(SystemRecoveryGenerationProvider, "fence", advance)
        body = api_tests._confirm_body(api_tests._previewed(api))
        assert api_tests._call(api, "POST", "/confirm", json=body).status_code == 202
        assert api.app.state.recovery_coordinator.join(90)
        assert api_tests._phase(api) == outcome
        if outcome == "aborted_before_switch":
            assert events == ["recheck"]
            assert api.app.state.recovery_session.provider.snapshot() == generation
        else:
            assert events == ["recheck", "fence"]
        assert (api_tests._project_rows(api) != before) == (outcome == "completed")
        if outcome != "completed":
            assert live_logo.read_bytes() == logo_bytes
