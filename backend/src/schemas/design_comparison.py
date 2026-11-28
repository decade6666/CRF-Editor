"""Closed read-only history-comparison contract shared by UI and Word reports."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, JsonValue, StrictInt

from src.schemas.design_baseline import ArtifactResponse, CapabilityResponse, ClosedModel, OpaqueId

DifferenceCategory = Literal["semantic", "layout", "order", "delivery"]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$", min_length=64, max_length=64)]


class ComparisonQuery(ClosedModel):
    before_id: OpaqueId
    after_id: OpaqueId
    form_id: Annotated[int, Field(gt=0, lt=2**63)] | None = None
    category: DifferenceCategory | None = None
    result_hash: Digest | None = None


class HistoryRecordInfo(ClosedModel):
    id: Annotated[str, Field(min_length=1, max_length=160)]
    label: Annotated[str, Field(max_length=200)]
    created_at: Annotated[str, Field(max_length=64)]
    content_hash: Digest
    kind: Literal["formal_pair", "data_only"]
    origin: Literal["manual", "scheduled", "restore_protection"]
    storage_source: Literal["live_history", "full_set"]
    capabilities: CapabilityResponse
    layout_hash: Digest | None = None
    layout_mode: Literal["server_automatic", "explicit", "uncaptured"]
    asset_hash: Digest | None = None
    artifacts: list[ArtifactResponse]


class ComparisonFilters(ClosedModel):
    form_id: StrictInt | None = None
    category: DifferenceCategory | None = None


class DifferenceCounts(ClosedModel):
    total: int = 0
    added: int = 0
    removed: int = 0
    changed: int = 0
    moved: int = 0
    semantic: int = 0
    layout: int = 0
    order: int = 0
    delivery: int = 0
    uncertain: int = 0


class DesignDifference(ClosedModel):
    id: str
    entity: str
    key: int | str
    label: str
    oid: str | None
    operation: Literal["added", "removed", "changed", "moved"]
    category: DifferenceCategory
    attribute: str | None
    attribute_label: str
    before: JsonValue
    after: JsonValue
    before_present: bool = True
    after_present: bool = True
    form_ids: list[int]
    matching_basis: Literal["row_key", "unmatched", "record_metadata"]
    confidence: Literal["unverified", "ambiguous", "not_applicable"]
    section: Literal["project", "visit", "library", "form", "delivery"]


class FormDifferenceGroup(ClosedModel):
    id: int
    name: str
    code: str | None
    change_ids: list[str]


class ComparisonResult(ClosedModel):
    contract_version: Literal[1] = 1
    project_id: int
    before: HistoryRecordInfo
    after: HistoryRecordInfo
    filters: ComparisonFilters
    summary: DifferenceCounts
    overall_summary: DifferenceCounts
    changes: list[DesignDifference]
    forms: list[FormDifferenceGroup]
    warnings: list[str]
    result_hash: Digest
