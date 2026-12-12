"""Closed history DTOs; policy publication does not execute capture/cleanup/restore."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field, field_validator, model_validator

from src.config import QuickHistoryAgeRule, QuickHistorySizeRule
from src.schemas.design_baseline import BaselineDetail, BaselineResponse, CapabilityResponse, ClosedModel, OpaqueId
from src.schemas.design_comparison import Digest
from src.schemas.design_quick_restore import RestoreReceiptItem


class QuickHistoryItem(ClosedModel):
    id: OpaqueId
    project_id: int
    capture_seq: int
    created_at: str
    source_revision: str
    creator_user_id: int | None
    creator_name: str
    label: str
    remark: str
    kind: Literal["data_only"]
    origin: Literal["scheduled", "restore_protection"]
    storage_source: Literal["live_history"]
    codec: Literal["quick-zlib-v1"]
    snapshot_schema: Literal[1]
    restorable_version: Literal[1]
    stored_bytes: int
    expanded_bytes: int
    content_hash: Digest
    restorable_hash: Digest
    capabilities: CapabilityResponse


class QuickHistoryDetail(QuickHistoryItem):
    snapshot: dict[str, Any]
    restore_receipt: RestoreReceiptItem | None  # The apply that stored a protection; null otherwise.


HistoryItem = Annotated[BaselineResponse | QuickHistoryItem, Field(discriminator="kind")]
HistoryDetail = Annotated[BaselineDetail | QuickHistoryDetail, Field(discriminator="kind")]


class DesignHistoryList(ClosedModel):
    items: list[HistoryItem]
    total: int
    formal_total: int
    quick_total: int
    limit: int
    offset: int


class QuickHistoryDelete(ClosedModel):
    confirm_history_loss: Literal[True]

    @field_validator("confirm_history_loss", mode="before")
    @classmethod
    def explicit_confirmation(cls, value: Any) -> bool:
        if value is not True:
            raise ValueError("必须明确确认删除这条快速历史")
        return True


class QuickHistoryDeleteResponse(ClosedModel):
    deleted: Literal[True]
    id: OpaqueId
    capture_seq: int
    origin: Literal["scheduled", "restore_protection"]
    stored_bytes: int


class QuickHistoryPolicyUpdate(ClosedModel):
    age: QuickHistoryAgeRule
    size: QuickHistorySizeRule

    @model_validator(mode="after")
    def require_complete_rules(self) -> "QuickHistoryPolicyUpdate":
        for rule in (self.age, self.size):
            if rule.model_fields_set != set(type(rule).model_fields):
                raise ValueError("快速历史策略必须完整指定每项规则")
        return self


class QuickHistoryPolicyResponse(ClosedModel):
    age: QuickHistoryAgeRule
    size: QuickHistorySizeRule
    interval_seconds: Literal[300] = 300


class QuickOriginStats(ClosedModel):
    count: int
    stored_bytes: int
    expanded_bytes: int
    past_age_count: int | None


class QuickOriginTotals(ClosedModel):
    scheduled: QuickOriginStats
    restore_protection: QuickOriginStats


class QuickProjectStatus(ClosedModel):
    project_id: int
    project_name: str
    lifecycle: Literal["active", "recycled", "unowned"]
    recorded: bool  # Bookkeeping-row presence, possibly sequence-only; inspect outcome codes separately.
    last_capture_seq: int | None
    last_checked_revision: str | None
    checked_at: str | None
    last_captured_at: str | None
    capture_status: (
        Literal[
            "captured",
            "unchanged",
            "checked",
            "skipped_busy",
            "skipped_recycled",
            "skipped_unowned",
            "skipped_changed",
            "deadline_exceeded",
            "failed_limit",
            "failed_invalid",
            "failed_storage",
            "failed_internal",
        ]
        | None
    )
    cleanup_status: Literal["cleanup_complete", "cleanup_partial", "cleanup_suspended", "limits_unmet"] | None
    cleanup_reason: str | None
    active_pins: int
    origins: QuickOriginTotals


class QuickRoundStatus(ClosedModel):
    recorded: bool  # Persisted row presence, not proof that a round ran or succeeded.
    status: Literal["disabled", "completed", "stopped", "failed_internal"] | None
    checked_at: str | None


class QuickHistoryStatus(ClosedModel):
    automatic_capture_available: bool  # Live loop state of this process, not proof that a round ran.
    round: QuickRoundStatus
    policy: QuickHistoryPolicyResponse
    items: list[QuickProjectStatus]
    total: int
    limit: int
    offset: int


class RetentionSummary(ClosedModel):
    count: int = Field(ge=0)
    stored_bytes: int = Field(ge=0)


class RetentionNextBatch(RetentionSummary):
    count: int = Field(ge=0, le=500)
    stored_bytes: int = Field(ge=0, le=64 * 1024 * 1024)
    first_capture_seq: int | None
    last_capture_seq: int | None
    partial: bool


class RetentionLatest(ClosedModel):
    id: OpaqueId
    capture_seq: int
    verification: Literal["not_checked", "valid", "unusable"]


class RetentionUnmet(ClosedModel):
    age: bool | None
    size: bool | None


class QuickCleanupPreview(ClosedModel):
    project_id: int
    evaluated_at: str
    lifecycle: Literal["active", "unowned"]
    policy: QuickHistoryPolicyResponse
    automatic_cleanup_available: bool  # Same live loop state; the preview itself executes nothing.
    origins: QuickOriginTotals
    latest_scheduled: RetentionLatest | None
    exclusion_reason: Literal["disabled", "unowned", "safety_unconfigured", "accounting_unavailable"] | None
    projected_cleanup_status: Literal["cleanup_complete", "cleanup_partial", "cleanup_suspended", "limits_unmet"] | None
    projected_cleanup_reason: Literal["latest_unusable", "safety_unconfigured", "accounting_unavailable"] | None
    limits_unmet: RetentionUnmet
    scheduled_bytes_after_plan: int
    scheduled_bytes_after_batch: int
    full_plan: RetentionSummary
    next_batch: RetentionNextBatch


# H2 安全预算（全局）

CaptureAdmission = Literal[
    "advisory_ready",
    "unconfigured",
    "scheduled_limit",
    "protection_reserve",
    "storage_floor",
    "storage_unavailable",
    "accounting_unavailable",
    "observed_scheduled_limit",
    "observed_protection_reserve",
]
RestoreAdmission = Literal[
    "advisory_ready",
    "unconfigured",
    "protection_limit",
    "storage_floor",
    "storage_unavailable",
    "accounting_unavailable",
]
SafetyLimit = Annotated[int, Field(strict=True, ge=1, le=2**53 - 1)]


class ObservedCapturePauses(ClosedModel):
    scheduled_limit_count: int = Field(ge=0)
    protection_reserve_count: int = Field(ge=0)
    latest_checked_at: str | None


class QuickHistorySafetyView(ClosedModel):
    """全局安全预算：闭集；核算不可用时所有预算与用量均为 NULL，两个准入为 accounting_unavailable。"""

    accounting_state: Literal["valid", "unavailable"]
    configured: bool | None
    scheduled_limit_bytes: int | None
    protection_limit_bytes: int | None
    scheduled_stored_bytes: int | None
    protection_stored_bytes: int | None
    scheduled_snapshot_count: int | None
    protection_snapshot_count: int | None
    scheduled_headroom_bytes: int | None
    protection_headroom_bytes: int | None
    capture_admission: CaptureAdmission
    restore_admission: RestoreAdmission
    observed_capture_pauses: ObservedCapturePauses | None


class QuickHistorySafetyUpdate(ClosedModel):
    """完整闭集：两个严格正整数与必须严格为 true/false 的确认；不接受 NULL、0、字符串或浮点。"""

    scheduled_limit_bytes: SafetyLimit
    protection_limit_bytes: SafetyLimit
    confirm_over_usage_pause: bool

    @field_validator("confirm_over_usage_pause", mode="before")
    @classmethod
    def strict_boolean(cls, value: Any) -> bool:
        if value is not True and value is not False:
            raise ValueError("确认项必须是布尔值 true 或 false")
        return value
