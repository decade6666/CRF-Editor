"""Closed C6 restore DTOs.

A preview pins one short review, apply commits one receipt and retirement rejects long-expired proposals.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from src.schemas.design_baseline import ClosedModel, OpaqueId
from src.schemas.design_comparison import DesignDifference, DifferenceCounts, Digest, FormDifferenceGroup

ReviewToken = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$", min_length=64, max_length=64)]
RestoreOrigin = Literal["scheduled", "restore_protection"]
RestoreTable = Literal[
    "unit",
    "codelist",
    "codelist_option",
    "field_definition",
    "form",
    "form_field",
    "field",
    "visit",
    "visit_form",
]
RestoreExclusion = Literal[
    "list_position",
    "logo_and_files",
    "owner_and_lifecycle",
    "browser_local_layout_and_drafts",
    "online_state",
]


class RestorePreviewRequest(ClosedModel):
    """The target comes from the path; any body field is refused."""


class RestoreTarget(ClosedModel):
    id: OpaqueId
    origin: RestoreOrigin
    capture_seq: int
    created_at: str
    source_revision: str
    content_hash: Digest


class RestoreTableCounts(ClosedModel):
    table: RestoreTable
    survivors: int = Field(ge=0)
    targets: int = Field(ge=0)
    obsolete: int = Field(ge=0)
    rebound: int = Field(ge=0)


class ReboundKey(ClosedModel):
    table: RestoreTable
    key: int


class RestoreRoles(ClosedModel):
    before: Literal["current"]
    after: Literal["planned"]


class RestoreComparison(ClosedModel):
    """C3 differences current -> planned without C3 record metadata or its display hash."""

    roles: RestoreRoles
    summary: DifferenceCounts
    overall_summary: DifferenceCounts
    changes: list[DesignDifference]
    forms: list[FormDifferenceGroup]
    warnings: list[str]


class RestoreReview(ClosedModel):
    id: OpaqueId
    token: ReviewToken
    expires_at: str


class RestorePreviewResponse(ClosedModel):
    restore_contract_version: Literal[1]
    project_id: int
    target: RestoreTarget
    logical_result_hash: Digest
    tables: list[RestoreTableCounts]
    rebound: list[ReboundKey]
    retirement_count: int = Field(ge=0, le=5000)
    exclusions: list[RestoreExclusion]
    advisories: list[Literal["duplicate_project_name"]]
    comparison: RestoreComparison
    review: RestoreReview


class ProposalRetirementRequest(ClosedModel):
    """The step takes no parameters; any body field is refused."""


class ProposalRetirementResponse(ClosedModel):
    """Both counts are read through LIMIT 5001, so 5001 means "more than 5000"."""

    retired: int = Field(ge=0, le=5000)
    remaining: int = Field(ge=0, le=5001)
    proposal_count: int = Field(ge=0, le=5001)


class RestoreApplyRequest(ClosedModel):
    """The pinned review and its one-time token, plus the administrator's own idempotency key."""

    review_id: OpaqueId
    token: ReviewToken
    request_id: OpaqueId


class ReceiptTarget(ClosedModel):
    id: OpaqueId
    origin: RestoreOrigin
    content_hash: Digest


class ReceiptProtection(ClosedModel):
    id: OpaqueId
    content_hash: Digest


class ReceiptTableCounts(ClosedModel):
    survivors: int = Field(ge=0)
    targets: int = Field(ge=0)
    obsolete: int = Field(ge=0)
    rebound: int = Field(ge=0)


class ReceiptDetail(ClosedModel):
    """The stored ``receipt_json``: identifiers, hashes and counts only, never design values."""

    receipt_version: Literal[1]
    restore_contract_version: Literal[1]
    review_id: OpaqueId
    source_revision: str
    protection_capture_seq: int = Field(ge=1)
    logical_result_hash: Digest
    detached_pointers: int = Field(ge=0)
    tables: Annotated[dict[RestoreTable, ReceiptTableCounts], Field(min_length=9, max_length=9)]


class RestoreReceipt(ClosedModel):
    """The immutable committed outcome; apply, its replay and lookup return the same document."""

    request_id: OpaqueId
    committed_at: str
    actor_username: str
    target: ReceiptTarget
    protection: ReceiptProtection
    resulting_revision: str
    retired_proposals: int = Field(ge=0, le=5000)
    detail: ReceiptDetail


class ReceiptProtectionState(ClosedModel):
    """``retained`` is false once the protection snapshot was deleted; the receipt keeps its id."""

    id: OpaqueId
    retained: bool


class RestoreReceiptItem(ClosedModel):
    request_id: OpaqueId
    committed_at: str
    actor_username: str
    target: ReceiptTarget
    protection: ReceiptProtectionState
    resulting_revision: str
    retired_proposals: int = Field(ge=0, le=5000)


class RestoreReceiptList(ClosedModel):
    """Newest commit first; pass ``next_before`` as ``before`` for the next page, null on the last."""

    items: list[RestoreReceiptItem]
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    next_before: int | None
