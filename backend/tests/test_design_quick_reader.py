"""Pure file-policy and UTC calculation boundaries for the S1b read chain."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

pytestmark = pytest.mark.unit
MAX_SAFE_INTEGER = 2**53 - 1


def _policy(value: dict[str, Any]) -> Any:
    from src.config import DesignHistoryConfig

    return DesignHistoryConfig.model_validate({"quick": value}).quick


def test_should_default_to_seven_day_age_without_a_capacity_cap() -> None:
    policy = _policy({})
    assert policy.model_dump() == {
        "age": {"enabled": True, "days": 7},
        "size": {"enabled": False, "bytes": None},
    }


@pytest.mark.parametrize("value", [True, False, 1.5, "7", 0, -1, MAX_SAFE_INTEGER + 1])
def test_should_reject_noninteger_or_unrepresentable_age_days(value: Any) -> None:
    with pytest.raises(ValidationError):
        _policy({"age": {"days": value}})


@pytest.mark.parametrize("value", [True, 1.5, "8", 0, -1, MAX_SAFE_INTEGER + 1])
def test_should_reject_noninteger_or_unrepresentable_capacity(value: Any) -> None:
    with pytest.raises(ValidationError):
        _policy({"size": {"enabled": True, "bytes": value}})


def test_should_require_capacity_only_when_the_rule_is_enabled() -> None:
    with pytest.raises(ValidationError):
        _policy({"size": {"enabled": True}})
    assert _policy({"size": {"enabled": False, "bytes": 1}}).size.bytes == 1


@pytest.mark.parametrize("value", [0, 1, "true", None])
def test_should_not_coerce_rule_enable_flags(value: Any) -> None:
    with pytest.raises(ValidationError):
        _policy({"age": {"enabled": value}})


@pytest.mark.parametrize("value", [{"interval": 1}, {"age": {"unknown": True}}, {"size": {"limit": 100}}])
def test_should_reject_unknown_file_policy_keys(value: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _policy(value)


def test_should_accept_the_exact_browser_integer_boundary_without_a_storage_claim() -> None:
    policy = _policy({"age": {"days": MAX_SAFE_INTEGER}, "size": {"enabled": True, "bytes": MAX_SAFE_INTEGER}})
    assert policy.age.days == policy.size.bytes == MAX_SAFE_INTEGER


def test_should_calculate_age_cutoff_from_the_injected_naive_utc_time() -> None:
    from src.services.design_quick_reader import age_cutoff

    now = datetime(2026, 12, 1, 12, 3, 4, 500)
    assert age_cutoff(_policy({}), now) == now - timedelta(days=7)


@pytest.mark.parametrize("days", [800000, 10**12, MAX_SAFE_INTEGER])
def test_should_retain_all_possible_instants_when_age_cutoff_underflows(days: int) -> None:
    from src.services.design_quick_reader import age_cutoff

    assert age_cutoff(_policy({"age": {"days": days}}), datetime(2026, 12, 1)) is None


def test_should_not_calculate_age_cutoff_for_a_disabled_rule() -> None:
    from src.services.design_quick_reader import age_cutoff

    assert age_cutoff(_policy({"age": {"enabled": False}}), datetime(2026, 12, 1)) is None


def test_should_not_add_environment_override_or_configurable_interval() -> None:
    from src.config import _ENV_OVERRIDE_MAP

    assert not any(
        value[0] == "design_history" or key.startswith("CRF_DESIGN_HISTORY_")
        for key, value in _ENV_OVERRIDE_MAP.items()
    )
    with pytest.raises(ValidationError):
        _policy({"interval_seconds": 300})


def test_should_load_policy_only_from_the_isolated_file_not_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src import config

    config_file = tmp_path / "policy.yaml"
    config_file.write_text("design_history:\n  quick:\n    age:\n      days: 9\n", encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_FILE", config_file)
    monkeypatch.setenv("CRF_DESIGN_HISTORY_QUICK_AGE_DAYS", "1")
    assert config.load_config().design_history.quick.age.days == 9


def test_should_not_share_policy_defaults_between_config_instances() -> None:
    from src.config import DesignHistoryConfig

    first, second = DesignHistoryConfig(), DesignHistoryConfig()
    first.quick.age.days = 1
    assert second.quick.age.days == 7
