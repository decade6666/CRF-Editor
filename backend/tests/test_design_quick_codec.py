"""Quick storage must preserve canonical design without trusting compressed metadata."""

from __future__ import annotations

import hashlib
import json
import zlib
from dataclasses import FrozenInstanceError, replace
from typing import Any

import pytest

from src.services import design_quick_codec as quick
from src.services.design_snapshot_service import (
    MAX_SNAPSHOT_BYTES,
    FrozenProjectDesign,
    SnapshotError,
    decode_project_design,
)

pytestmark = pytest.mark.unit


@pytest.fixture
def design_payload() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "project": {
            "id": 7,
            "name": '保留大小写 [ ] { } " 与换行\n',
            "version": "Legacy-v1",
            "db_type": "其他",
            "order_index": 3,
            "trial_name": None,
            "crf_version": "mixed",
            "crf_version_date": "2026-11-20",
            "protocol_number": None,
            "screening_number_format": None,
            "sponsor": None,
            "data_management_unit": None,
        },
        "tables": {
            "unit": [{"id": 11, "project_id": 7, "symbol": "岁", "code": "legacy.u", "order_index": None}],
            "codelist": [],
            "codelist_option": [],
            "field_definition": [],
            "form": [],
            "form_field": [],
            "field": [],
            "visit": [],
            "visit_form": [],
        },
        "asset_references": {"company_logo": None},
    }


def _snapshot(payload: dict[str, Any]) -> FrozenProjectDesign:
    return decode_project_design(json.dumps(payload, ensure_ascii=False))


def _raw_record(raw: bytes) -> Any:
    payload = zlib.compress(raw)
    return quick.EncodedQuickDesign(
        codec="quick-zlib-v1",
        snapshot_schema=1,
        restorable_version=1,
        stored_bytes=len(payload),
        expanded_bytes=len(raw),
        stored_hash=hashlib.sha256(payload).hexdigest(),
        content_hash=hashlib.sha256(raw).hexdigest(),
        restorable_hash="b" * 64,
        payload=payload,
    )


def _replace_stream(record: Any, payload: bytes) -> Any:
    return replace(record, payload=payload, stored_bytes=len(payload), stored_hash=hashlib.sha256(payload).hexdigest())


def test_should_round_trip_the_exact_canonical_design(design_payload: dict[str, Any]) -> None:
    original = _snapshot(design_payload)
    encoded = quick.encode_quick_design(original)

    restored = quick.decode_quick_design(encoded)

    assert restored == original
    assert restored.to_dict() == design_payload
    assert zlib.decompress(encoded.payload) == original.payload_json.encode("utf-8")


def test_should_bind_stored_and_expanded_integrity_separately(design_payload: dict[str, Any]) -> None:
    original = _snapshot(design_payload)

    encoded = quick.encode_quick_design(original)

    assert encoded.codec == "quick-zlib-v1"
    assert encoded.snapshot_schema == encoded.restorable_version == 1
    assert encoded.stored_bytes == len(encoded.payload)
    assert encoded.expanded_bytes == len(original.payload_json.encode("utf-8"))
    assert encoded.stored_hash == hashlib.sha256(encoded.payload).hexdigest()
    assert encoded.content_hash == original.content_hash
    assert encoded.restorable_hash == quick.restorable_design_hash(original)


def test_should_encode_deterministically_and_freeze_the_result(design_payload: dict[str, Any]) -> None:
    original = _snapshot(design_payload)
    encoded = quick.encode_quick_design(original)

    assert quick.encode_quick_design(original) == encoded
    with pytest.raises(FrozenInstanceError):
        encoded.stored_bytes = 0


@pytest.mark.parametrize("excluded", ["list_order", "asset_reference"])
def test_should_ignore_only_nonrestorable_provenance_in_dedup_hash(
    design_payload: dict[str, Any], excluded: str
) -> None:
    before = _snapshot(design_payload)
    if excluded == "list_order":
        design_payload["project"]["order_index"] = 19
    else:
        design_payload["asset_references"]["company_logo"] = "a" * 64
    after = _snapshot(design_payload)

    assert before.content_hash != after.content_hash
    assert quick.restorable_design_hash(before) == quick.restorable_design_hash(after)
    assert quick.decode_quick_design(quick.encode_quick_design(after)) == after


@pytest.mark.parametrize(
    "attribute",
    [
        "name",
        "version",
        "db_type",
        "trial_name",
        "crf_version",
        "protocol_number",
        "screening_number_format",
        "sponsor",
        "data_management_unit",
    ],
)
def test_should_include_restorable_project_attributes_in_dedup_hash(
    design_payload: dict[str, Any], attribute: str
) -> None:
    before = _snapshot(design_payload)
    design_payload["project"][attribute] = "Changed"
    after = _snapshot(design_payload)

    assert quick.restorable_design_hash(before) != quick.restorable_design_hash(after)


@pytest.mark.parametrize("attribute,value", [("code", "LEGACY.U"), ("symbol", "年"), ("order_index", 2)])
def test_should_include_library_case_values_and_order_in_dedup_hash(
    design_payload: dict[str, Any], attribute: str, value: Any
) -> None:
    before = _snapshot(design_payload)
    design_payload["tables"]["unit"][0][attribute] = value
    after = _snapshot(design_payload)

    assert quick.restorable_design_hash(before) != quick.restorable_design_hash(after)


@pytest.mark.parametrize(
    "field,value",
    [
        ("stored_hash", "a" * 64),
        ("content_hash", "a" * 64),
        ("restorable_hash", "a" * 64),
        ("stored_bytes", 1),
        ("expanded_bytes", 1),
    ],
)
def test_should_reject_integrity_metadata_mismatch(design_payload: dict[str, Any], field: str, value: Any) -> None:
    record = quick.encode_quick_design(_snapshot(design_payload))

    with pytest.raises(SnapshotError) as error:
        quick.decode_quick_design(replace(record, **{field: value}))

    assert error.value.code == "SNAPSHOT_INVALID"


@pytest.mark.parametrize("field,value", [("codec", "quick-zlib-v2"), ("snapshot_schema", 2), ("restorable_version", 2)])
def test_should_refuse_unsupported_codec_or_schema_without_conversion(
    design_payload: dict[str, Any], field: str, value: Any
) -> None:
    record = quick.encode_quick_design(_snapshot(design_payload))

    with pytest.raises(SnapshotError) as error:
        quick.decode_quick_design(replace(record, **{field: value}))

    assert error.value.code == "SNAPSHOT_SCHEMA_UNSUPPORTED"


@pytest.mark.parametrize("damage", ["truncated", "trailing", "concatenated", "invalid"])
def test_should_reject_incomplete_or_extra_compressed_streams(design_payload: dict[str, Any], damage: str) -> None:
    record = quick.encode_quick_design(_snapshot(design_payload))
    streams = {
        "truncated": record.payload[:-1],
        "trailing": record.payload + b"trailing",
        "concatenated": record.payload + record.payload,
        "invalid": b"not a zlib stream",
    }

    with pytest.raises(SnapshotError) as error:
        quick.decode_quick_design(_replace_stream(record, streams[damage]))

    assert error.value.code == "SNAPSHOT_INVALID"


@pytest.mark.parametrize("raw", [b"\xff", b"{", b"NaN", b"null"])
def test_should_reject_invalid_utf8_or_json_with_safe_errors(raw: bytes) -> None:
    record = _raw_record(raw)

    with pytest.raises(SnapshotError) as error:
        quick.decode_quick_design(record)

    assert error.value.code == "SNAPSHOT_INVALID"
    assert raw.hex() not in str(error.value)


def test_should_check_content_integrity_before_schema_parsing() -> None:
    record = replace(_raw_record(b'{"schema_version":2}'), content_hash="a" * 64)

    with pytest.raises(SnapshotError) as error:
        quick.decode_quick_design(record)

    assert error.value.code == "SNAPSHOT_INVALID"


def test_should_reject_forged_canonical_input_before_encoding(design_payload: dict[str, Any]) -> None:
    original = _snapshot(design_payload)

    with pytest.raises(SnapshotError) as error:
        quick.encode_quick_design(replace(original, content_hash="a" * 64))

    assert error.value.code == "SNAPSHOT_INVALID"


def test_should_not_silently_rewrite_noncanonical_stored_json(design_payload: dict[str, Any]) -> None:
    original = _snapshot(design_payload)
    raw = json.dumps(design_payload, ensure_ascii=False, indent=2).encode("utf-8")
    record = replace(_raw_record(raw), restorable_hash=quick.restorable_design_hash(original))

    with pytest.raises(SnapshotError) as error:
        quick.decode_quick_design(record)

    assert error.value.code == "SNAPSHOT_INVALID"


@pytest.mark.parametrize("field", ["stored_bytes", "expanded_bytes"])
def test_should_refuse_oversize_metadata_before_decompression(design_payload: dict[str, Any], field: str) -> None:
    record = quick.encode_quick_design(_snapshot(design_payload))

    with pytest.raises(SnapshotError) as error:
        quick.decode_quick_design(replace(record, **{field: MAX_SNAPSHOT_BYTES + 1}))

    assert error.value.code == "SNAPSHOT_LIMIT_EXCEEDED"
    assert error.value.status_code == 413


def test_should_bound_actual_expansion_even_when_declared_length_lies(monkeypatch: pytest.MonkeyPatch) -> None:
    record = replace(_raw_record(b" " * 4096), expanded_bytes=1)
    monkeypatch.setattr(quick, "MAX_QUICK_BYTES", 128)

    with pytest.raises(SnapshotError) as error:
        quick.decode_quick_design(record)

    assert error.value.code == "SNAPSHOT_LIMIT_EXCEEDED"


@pytest.mark.parametrize("depth,code", [(64, "SNAPSHOT_INVALID"), (65, "SNAPSHOT_LIMIT_EXCEEDED")])
def test_should_enforce_json_container_depth_before_semantic_parsing(depth: int, code: str) -> None:
    record = _raw_record(("[" * depth + "0" + "]" * depth).encode())

    with pytest.raises(SnapshotError) as error:
        quick.decode_quick_design(record)

    assert error.value.code == code


def test_should_not_count_escaped_json_string_brackets_as_containers(design_payload: dict[str, Any]) -> None:
    design_payload["project"]["name"] = '"\\' + "[]{}" * 100
    original = _snapshot(design_payload)

    assert quick.decode_quick_design(quick.encode_quick_design(original)) == original


def test_should_keep_the_existing_expanded_budget_instead_of_relaxing_it() -> None:
    assert quick.MAX_QUICK_BYTES == MAX_SNAPSHOT_BYTES == 32 * 1024 * 1024


@pytest.mark.parametrize(
    "field,value",
    [
        ("stored_bytes", True),
        ("expanded_bytes", -1),
        ("expanded_bytes", "1"),
        ("stored_hash", None),
        ("content_hash", "invalid"),
        ("restorable_hash", "A" * 64),
        ("payload", bytearray(b"not immutable")),
    ],
)
def test_should_refuse_invalid_stored_metadata_types(design_payload: dict[str, Any], field: str, value: Any) -> None:
    record = quick.encode_quick_design(_snapshot(design_payload))

    with pytest.raises(SnapshotError) as error:
        quick.decode_quick_design(replace(record, **{field: value}))

    assert error.value.code == "SNAPSHOT_INVALID"


@pytest.mark.parametrize(
    "operation", [quick.encode_quick_design, quick.decode_quick_design, quick.restorable_design_hash]
)
def test_should_reject_an_untyped_input_without_leaking_an_attribute_error(operation: Any) -> None:
    with pytest.raises(SnapshotError) as error:
        operation(None)

    assert error.value.code == "SNAPSHOT_INVALID"


def test_should_reject_a_stream_over_the_actual_stored_budget(
    design_payload: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    record = quick.encode_quick_design(_snapshot(design_payload))
    monkeypatch.setattr(quick, "MAX_QUICK_BYTES", len(record.payload) - 1)
    forged = replace(record, stored_bytes=1, expanded_bytes=1)

    with pytest.raises(SnapshotError) as error:
        quick.decode_quick_design(forged)

    assert error.value.code == "SNAPSHOT_LIMIT_EXCEEDED"


def test_should_reject_encoding_beyond_the_stored_budget(
    design_payload: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    original = _snapshot(design_payload)
    monkeypatch.setattr(quick, "MAX_QUICK_BYTES", 1)

    with pytest.raises(SnapshotError) as error:
        quick.encode_quick_design(original)

    assert error.value.code == "SNAPSHOT_LIMIT_EXCEEDED"


@pytest.mark.parametrize("operation", ["encode", "decode"])
def test_should_keep_c2_cumulative_row_validation(
    design_payload: dict[str, Any], monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    from src.services import design_snapshot_service as snapshots

    design_payload["tables"]["unit"].append({"id": 12, "project_id": 7, "symbol": "天", "code": None, "order_index": 2})
    original = _snapshot(design_payload)
    encoded = quick.encode_quick_design(original)
    monkeypatch.setattr(snapshots, "MAX_SNAPSHOT_ROWS", 2)

    with pytest.raises(SnapshotError) as error:
        if operation == "encode":
            quick.encode_quick_design(original)
        else:
            quick.decode_quick_design(encoded)

    assert error.value.code == "SNAPSHOT_LIMIT_EXCEEDED"
