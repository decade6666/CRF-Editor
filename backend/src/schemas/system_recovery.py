"""C8-E closed request DTOs for the current-admin system-recovery API."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from src.schemas.system_backup import Hex32, Hex64, _Closed


MAX_REQUEST_BYTES = 64 * 1024


class RecoveryTarget(_Closed):
    target_kind: Literal["full_set", "protection"]
    target_id: Hex32
    expected_manifest_sha256: Hex64


class RecoveryPreviewRequest(RecoveryTarget):
    admin_username: Annotated[str, Field(min_length=1, max_length=255)]
    # Never part of a repr; the route answers validation errors with a fixed detail.
    admin_password: Annotated[str, Field(min_length=1, max_length=1024, repr=False)]


class RecoveryConfirmRequest(RecoveryTarget):
    request_id: Hex32
    review_id: Hex32
    token: Annotated[str, Field(min_length=1, max_length=256, repr=False)]
    compatibility_digest: Hex64
    contract_digest: Hex64
    confirmed: Literal[True]
