"""Closed DTOs for recycled-project quick-history pre-cleanup."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field, field_validator, model_validator

from src.schemas.design_baseline import ClosedModel, OpaqueId

PurgeBlockReason = Literal["history_bytes", "history_rows"]


class RecycledHistoryBatch(ClosedModel):
    snapshot_ids: list[OpaqueId]
    count: int
    stored_bytes: int
    scheduled_count: int
    protection_count: int
    first_capture_seq: int | None
    last_capture_seq: int | None


class RecycledQuickHistoryView(ClosedModel):
    project_id: int
    project_name: str
    stored_bytes: int
    snapshots: int
    reviews: int
    receipts: int
    scheduled_count: int
    protection_count: int
    last_capture_seq: int | None
    limit_bytes: int
    limit_rows: int
    purge_block_reason: PurgeBlockReason | None
    pinned_count: int
    batch: RecycledHistoryBatch


class RecycledHistoryCleanupRequest(ClosedModel):
    snapshot_ids: Annotated[list[OpaqueId], Field(min_length=1, max_length=500)]
    confirm_history_loss: Literal[True]

    @field_validator("confirm_history_loss", mode="before")
    @classmethod
    def explicit_confirmation(cls, value: Any) -> bool:
        if value is not True:
            raise ValueError("必须明确确认删除这些快速历史")
        return True

    @model_validator(mode="after")
    def unique_ids(self) -> "RecycledHistoryCleanupRequest":
        if len(set(self.snapshot_ids)) != len(self.snapshot_ids):
            raise ValueError("快照编号不能重复")
        return self


class RecycledHistoryCleanupResponse(ClosedModel):
    deleted_count: int
    deleted_bytes: int
    purge_block_reason: PurgeBlockReason | None
