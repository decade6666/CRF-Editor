"""C7-D closed request DTOs for the current-admin system-backup API.

Every model forbids unknown keys. The route layer additionally rejects duplicate or
unknown query keys, so a request is either fully understood or refused with the fixed
``SYSTEM_BACKUP_INVALID_INPUT`` 400 (never the generic 422).
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

Hex32 = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$", min_length=32, max_length=32)]
Hex64 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$", min_length=64, max_length=64)]
ScheduleTime = Annotated[str, Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$", min_length=5, max_length=5)]
PositiveInt = Annotated[StrictInt, Field(gt=0, lt=2**63)]
NonNegativeInt = Annotated[StrictInt, Field(ge=0, lt=2**63)]


class _Closed(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ScheduleRule(_Closed):
    enabled: StrictBool
    time: ScheduleTime


class AgeRule(_Closed):
    enabled: StrictBool
    days: PositiveInt


class SizeRule(_Closed):
    enabled: StrictBool
    bytes: PositiveInt | None = None


class PolicyBody(_Closed):
    schedule: ScheduleRule
    age: AgeRule
    size: SizeRule


class PolicyPreviewRequest(_Closed):
    expected_generation: NonNegativeInt
    policy: PolicyBody


class PolicySaveRequest(_Closed):
    expected_generation: NonNegativeInt
    policy: PolicyBody
    preview_id: Hex32
    preview_hash: Hex64
    confirmed: Literal[True]


class ManualRunRequest(_Closed):
    request_id: Hex32
    confirmed: Literal[True]


class CleanupConfirmRequest(_Closed):
    preview_id: Hex32
    preview_hash: Hex64
    confirmed: Literal[True]


class DeleteConfirmRequest(_Closed):
    preview_id: Hex32
    preview_hash: Hex64
    confirmed: Literal[True]


class EmptyRequest(_Closed):
    """The cleanup/delete preview requests carry no selectors and reject any body key."""


# Fixed request-size caps for the closed control endpoints.
MAX_REQUEST_BYTES = 256 * 1024
MAX_CONTROL_REQUEST_BYTES = 64 * 1024


def policy_to_control(body: PolicyBody):
    """Map the closed HTTP body onto A's control policy dataclass (validation stays in control)."""
    from src.services.system_backup_control import Policy

    return Policy(
        schedule_enabled=body.schedule.enabled,
        schedule_time=body.schedule.time,
        age_enabled=body.age.enabled,
        age_days=body.age.days,
        size_enabled=body.size.enabled,
        size_bytes=body.size.bytes,
    )


def policy_from_control(policy) -> dict:
    """Serialize A's policy exactly into the frozen ``{schedule, age, size}`` shape."""
    return {
        "schedule": {"enabled": bool(policy.schedule_enabled), "time": policy.schedule_time},
        "age": {"enabled": bool(policy.age_enabled), "days": int(policy.age_days)},
        "size": {"enabled": bool(policy.size_enabled), "bytes": policy.size_bytes},
    }
