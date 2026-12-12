"""Bounded, file-free quick storage over the unchanged canonical C2 design codec."""

from __future__ import annotations

import hashlib
import json
import re
import zlib
from dataclasses import dataclass

from src.services.design_snapshot_service import (
    MAX_SNAPSHOT_BYTES,
    SNAPSHOT_SCHEMA_VERSION,
    FrozenProjectDesign,
    SnapshotError,
    decode_project_design,
)

QUICK_CODEC = "quick-zlib-v1"
RESTORABLE_VERSION = 1
MAX_QUICK_BYTES = MAX_SNAPSHOT_BYTES
MAX_JSON_DEPTH = 64
_HASH = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class EncodedQuickDesign:
    codec: str
    snapshot_schema: int
    restorable_version: int
    stored_bytes: int
    expanded_bytes: int
    stored_hash: str
    content_hash: str
    restorable_hash: str
    payload: bytes


def _invalid() -> SnapshotError:
    return SnapshotError("快速快照内容损坏或不兼容，未读取任何设计")


def _limit() -> SnapshotError:
    return SnapshotError("快速快照超出处理上限，未读取任何设计", "SNAPSHOT_LIMIT_EXCEEDED", 413)


def _validated_design(design: FrozenProjectDesign) -> FrozenProjectDesign:
    if not isinstance(design, FrozenProjectDesign):
        raise _invalid()
    validated = decode_project_design(design.payload_json)
    if validated != design:
        raise _invalid()
    return validated


def _restorable_hash(design: FrozenProjectDesign) -> str:
    projection = design.to_dict()
    projection["project"].pop("order_index")
    projection.pop("asset_references")
    encoded = json.dumps(
        {"restorable_version": RESTORABLE_VERSION, "design": projection},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def restorable_design_hash(design: FrozenProjectDesign) -> str:
    """Exclude only list position and file-reference provenance, not graph values."""
    return _restorable_hash(_validated_design(design))


def encode_quick_design(design: FrozenProjectDesign) -> EncodedQuickDesign:
    validated = _validated_design(design)
    raw = validated.payload_json.encode("utf-8")
    _check_depth(raw)
    payload = zlib.compress(raw)
    if len(payload) > MAX_QUICK_BYTES or len(raw) > MAX_QUICK_BYTES:
        raise _limit()
    return EncodedQuickDesign(
        codec=QUICK_CODEC,
        snapshot_schema=SNAPSHOT_SCHEMA_VERSION,
        restorable_version=RESTORABLE_VERSION,
        stored_bytes=len(payload),
        expanded_bytes=len(raw),
        stored_hash=hashlib.sha256(payload).hexdigest(),
        content_hash=validated.content_hash,
        restorable_hash=_restorable_hash(validated),
        payload=payload,
    )


def _validate_record(record: EncodedQuickDesign) -> None:
    if not isinstance(record, EncodedQuickDesign):
        raise _invalid()
    if (
        record.codec != QUICK_CODEC
        or type(record.snapshot_schema) is not int
        or record.snapshot_schema != SNAPSHOT_SCHEMA_VERSION
        or type(record.restorable_version) is not int
        or record.restorable_version != RESTORABLE_VERSION
    ):
        raise SnapshotError("不支持此快速快照版本，请使用兼容版本", "SNAPSHOT_SCHEMA_UNSUPPORTED", 409)
    for count in (record.stored_bytes, record.expanded_bytes):
        if type(count) is not int or count < 0:
            raise _invalid()
        if count > MAX_QUICK_BYTES:
            raise _limit()
    if not isinstance(record.payload, bytes):
        raise _invalid()
    if len(record.payload) > MAX_QUICK_BYTES:
        raise _limit()
    if record.stored_bytes != len(record.payload):
        raise _invalid()
    for value in (record.stored_hash, record.content_hash, record.restorable_hash):
        if not isinstance(value, str) or _HASH.fullmatch(value) is None:
            raise _invalid()
    if hashlib.sha256(record.payload).hexdigest() != record.stored_hash:
        raise _invalid()


def _expand(record: EncodedQuickDesign) -> bytes:
    decompressor = zlib.decompressobj()
    try:
        raw = decompressor.decompress(record.payload, MAX_QUICK_BYTES + 1)
    except zlib.error as exc:
        raise _invalid() from exc
    if len(raw) > MAX_QUICK_BYTES:
        raise _limit()
    if not decompressor.eof or decompressor.unused_data or decompressor.unconsumed_tail:
        raise _invalid()
    if len(raw) != record.expanded_bytes or hashlib.sha256(raw).hexdigest() != record.content_hash:
        raise _invalid()
    return raw


def _check_depth(raw: bytes) -> None:
    """Bound JSON containers before parsing, ignoring escaped string punctuation."""
    depth = 0
    quoted = False
    escaped = False
    for char in raw:
        if quoted:
            if escaped:
                escaped = False
            elif char == 92:
                escaped = True
            elif char == 34:
                quoted = False
        elif char == 34:
            quoted = True
        elif char in (91, 123):
            depth += 1
            if depth > MAX_JSON_DEPTH:
                raise _limit()
        elif char in (93, 125):
            depth -= 1


def decode_quick_design(record: EncodedQuickDesign) -> FrozenProjectDesign:
    """Verify bounded stream/hash/UTF-8 before semantic decoding; never repair it."""
    _validate_record(record)
    raw = _expand(record)
    _check_depth(raw)
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise _invalid() from exc
    design = decode_project_design(text)
    if design.payload_json != text or design.content_hash != record.content_hash:
        raise _invalid()
    if _restorable_hash(design) != record.restorable_hash:
        raise _invalid()
    return design
