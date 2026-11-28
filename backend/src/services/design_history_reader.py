"""Validated captured records; future quick/full-set readers need no live project.

Readers own current authorization, protected coherent access and original-file
verification. The pure DTO/factory and Protocol do not grant access or restore data.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Protocol, Sequence

from pydantic import ValidationError

from src.schemas.design_comparison import ComparisonResult, HistoryRecordInfo
from src.services.design_snapshot_service import (
    FrozenProjectDesign,
    SnapshotError,
    assert_formal_renderable,
    decode_project_design,
    describe_history,
)
from src.services.frozen_render_service import MAX_ORIGINAL_BYTES, _freeze_layout


@dataclass(frozen=True)
class CapturedDesignRecord:
    design: FrozenProjectDesign
    info: HistoryRecordInfo
    column_widths_json: str | None


class CapturedRecordReader(Protocol):
    """Read a validated usable record under the caller's current admin boundary."""

    def read(self, record_id: str) -> CapturedDesignRecord: ...


def _invalid_record() -> SnapshotError:
    return SnapshotError("历史记录不完整或不兼容，无法比较", "COMPARISON_RECORD_INVALID", 422)


def _validated_artifacts(artifacts: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(artifacts, (list, tuple)) or len(artifacts) > 2:
        raise _invalid_record()
    checked = []
    for artifact in artifacts:
        if (
            not isinstance(artifact, dict)
            or set(artifact) != {"kind", "byte_count", "sha256"}
            or not isinstance(artifact["kind"], str)
            or artifact["kind"] not in {"ecrf", "acrf"}
            or type(artifact["byte_count"]) is not int
            or not 0 < artifact["byte_count"] <= MAX_ORIGINAL_BYTES
            or not isinstance(artifact["sha256"], str)
            or re.fullmatch(r"[0-9a-f]{64}", artifact["sha256"]) is None
        ):
            raise _invalid_record()
        checked.append(dict(artifact))
    return sorted(checked, key=lambda item: item["kind"])


def make_captured_record(
    design: FrozenProjectDesign,
    *,
    record_id: str,
    label: str,
    created_at: str,
    kind: str,
    origin: str,
    storage_source: str,
    column_widths: dict[str, Any] | None = None,
    asset_hash: str | None = None,
    artifacts: Sequence[dict[str, Any]] = (),
) -> CapturedDesignRecord:
    """Normalize an immutable producer projection, never files or current DB state."""
    validated = decode_project_design(design.payload_json)
    if validated.content_hash != design.content_hash:
        raise _invalid_record()
    indexes = _validated_artifacts(artifacts)
    capabilities = describe_history(kind, origin, storage_source, [item["kind"] for item in indexes])
    layout_json = None
    if kind == "formal_pair":
        assert_formal_renderable(validated)
        if column_widths is None:
            raise _invalid_record()
        layout_json = _freeze_layout(validated, column_widths)
        has_logo_reference = validated.to_dict()["asset_references"]["company_logo"] is not None
        if (asset_hash is not None) != has_logo_reference:
            raise _invalid_record()
    elif column_widths is not None or asset_hash is not None:
        raise _invalid_record()
    try:
        info = HistoryRecordInfo(
            id=record_id,
            label=label,
            created_at=created_at,
            content_hash=validated.content_hash,
            kind=kind,
            origin=origin,
            storage_source=storage_source,
            capabilities=capabilities,
            layout_hash=hashlib.sha256(layout_json.encode()).hexdigest() if layout_json is not None else None,
            layout_mode="uncaptured" if layout_json is None else ("explicit" if column_widths else "server_automatic"),
            asset_hash=asset_hash,
            artifacts=indexes,
        )
        json.dumps(info.model_dump(), ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValidationError, UnicodeError, ValueError) as exc:
        raise _invalid_record() from exc
    return CapturedDesignRecord(validated, info, layout_json)


def compare_history_records(
    reader: CapturedRecordReader,
    before_id: str,
    after_id: str,
    *,
    project_id: int,
    form_id: int | None = None,
    category: str | None = None,
) -> ComparisonResult:
    """C7 can supply a sealed reader even after the original live project is gone."""
    from src.services.design_comparison_service import compare_design_records

    before = reader.read(before_id)
    if before.design.project_id != project_id:
        raise SnapshotError("历史记录不存在或不属于此项目", "COMPARISON_RECORD_NOT_FOUND", 404)
    after = reader.read(after_id)
    if after.design.project_id != project_id:
        raise SnapshotError("历史记录不存在或不属于此项目", "COMPARISON_RECORD_NOT_FOUND", 404)
    return compare_design_records(before, after, form_id=form_id, category=category)


class LiveBaselineReader:
    """C2 adapter. The route holds current-admin and project/file removal leases."""

    def __init__(self, scope: Any) -> None:
        self.scope = scope

    def read(self, record_id: str) -> CapturedDesignRecord:
        from src.services import design_baseline_access_service as access
        from src.services import design_baseline_storage_service as storage

        detail = access.baseline_detail(self.scope, record_id)
        row = access.find_baseline(self.scope, record_id)
        root = storage.history_root(self.scope.config)
        for artifact in detail["artifacts"]:
            storage.read_original(root, row.storage_key, artifact["kind"], artifact["sha256"], artifact["byte_count"])
        return make_captured_record(
            decode_project_design(row.snapshot_json),
            record_id=detail["id"],
            label=detail["label"],
            created_at=detail["created_at"],
            kind=detail["kind"],
            origin=detail["origin"],
            storage_source=detail["storage_source"],
            column_widths=detail["column_widths"],
            asset_hash=detail["asset_hash"],
            artifacts=detail["artifacts"],
        )
