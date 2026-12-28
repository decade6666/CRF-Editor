"""A2b-I2 pure supplied-metadata ownership projection behavior tests."""

from __future__ import annotations

import ast
import itertools
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from typing import Any

import pytest

from src.services import system_recovery_generation as generation
from src.services import system_recovery_types as recovery_types
from src.services.system_recovery_artifact_projection import (
    PROJECTION_REASONS,
    project_recovery_artifact_metadata,
)
from src.services.system_recovery_errors import (
    SYSTEM_RECOVERY_INVALID_INPUT,
    SystemRecoveryError,
    invalid_input,
)
from src.services.system_recovery_types import (
    MAX_PROJECTION_PAGE,
    MAX_STORED_PAIRS,
    PAIR_STATES,
    PROTECTION_ARTIFACT_STATES,
    RESOURCE_KINDS,
    ArtifactPairProjection,
    ArtifactProtectionProjection,
    FenceObservation,
    GenerationSnapshot,
    ProjectedArtifactEntry,
    ProtectionArtifact,
    ProtectionArtifactPage,
    RecoveryActor,
    RecoveryArtifactEntry,
    RecoveryArtifactInventory,
    RecoveryArtifactMetadataProjection,
    RecoveryArtifactScope,
    RequestFenceEvidence,
    RetainedPair,
    RetainedPairPage,
    TargetAdminProof,
    derive_protection_id,
)
from tests.recovery_control_helpers import (
    FakeClock,
    make_config,
    prepare_private_dir,
    write_sentinel_db,
)

NOW = "2026-12-19T12:00:00Z"
INSTALL = "a" * 32
CONTROL = "b" * 32
REQUEST = "c" * 32
PAIR = "d" * 32
PRE_GEN = "1" * 64
POST_GEN = "2" * 64
SNAP_GEN = "3" * 64
MANIFEST = "4" * 64
INV_DIGEST = "5" * 64
MAX_FENCE_COUNTER = (1 << 63) - 2
MAX_INT = (1 << 63) - 1
MAX_UINT64 = (1 << 64) - 1
DEFAULT_PID = derive_protection_id(
    request_id=REQUEST,
    installation_id=INSTALL,
    control_id=CONTROL,
    generation=PRE_GEN,
    counter=3,
)
ALLOWED_CLASSIFICATIONS = {"metadata_verified_retained", "owned_incomplete", "unknown"}
ROLE_INODES = {"database": 101, "logos": 201, "organization_logos": 202, "history_objects": 301}
ROLE_DEVICES = {"database": 1, "logos": 2, "organization_logos": 2, "history_objects": 3}


def _snapshot(**overrides: Any) -> GenerationSnapshot:
    values: dict[str, Any] = {
        "installation_id": INSTALL,
        "control_id": CONTROL,
        "counter": 8,
        "generation": SNAP_GEN,
    }
    values.update(overrides)
    return GenerationSnapshot(**values)


def _artifact(**overrides: Any) -> ProtectionArtifact:
    values: dict[str, Any] = {
        "protection_id": DEFAULT_PID,
        "request_id": REQUEST,
        "pair_id": PAIR,
        "state": "verified",
        "installation_id": INSTALL,
        "control_id": CONTROL,
        "pre_counter": 3,
        "pre_generation": PRE_GEN,
        "manifest_sha256": MANIFEST,
        "database_bytes": 4096,
        "file_count": 0,
        "total_bytes": 4096,
        "stored_bytes": 4200,
        "created_at": NOW,
        "verified_at": NOW,
    }
    values.update(overrides)
    return ProtectionArtifact(**values)


def _incomplete_artifact(**overrides: Any) -> ProtectionArtifact:
    values: dict[str, Any] = {
        "state": "intent",
        "manifest_sha256": None,
        "database_bytes": None,
        "file_count": None,
        "total_bytes": None,
        "stored_bytes": None,
        "verified_at": None,
    }
    values.update(overrides)
    return _artifact(**values)


def _pair(**overrides: Any) -> RetainedPair:
    values: dict[str, Any] = {
        "pair_id": PAIR,
        "request_id": REQUEST,
        "state": "active",
        "protection_id": DEFAULT_PID,
        "old_generation_id": PRE_GEN[:32],
        "created_at": NOW,
        "activated_at": NOW,
    }
    values.update(overrides)
    return RetainedPair(**values)


def _incomplete_pair(**overrides: Any) -> RetainedPair:
    values: dict[str, Any] = {
        "state": "incomplete",
        "protection_id": None,
        "old_generation_id": None,
        "activated_at": None,
    }
    values.update(overrides)
    return _pair(**values)


def _evidence(**overrides: Any) -> RequestFenceEvidence:
    values: dict[str, Any] = {
        "request_id": REQUEST,
        "installation_id": INSTALL,
        "control_id": CONTROL,
        "pre_counter": 3,
        "pre_generation": PRE_GEN,
        "post_counter": 4,
        "post_generation": POST_GEN,
        "committed_at": NOW,
    }
    values.update(overrides)
    return RequestFenceEvidence(**values)


def _scopes() -> tuple[RecoveryArtifactScope, ...]:
    return (
        RecoveryArtifactScope(("database", "marker_temp"), "complete", 1, 100),
        RecoveryArtifactScope(("logos", "organization_logos"), "complete", 2, 200),
        RecoveryArtifactScope(("history_objects",), "complete", 3, 300),
    )


def _entry(role: str, token: str = DEFAULT_PID, **overrides: Any) -> RecoveryArtifactEntry:
    values: dict[str, Any] = {
        "role": role,
        "kind": "protection",
        "token": token,
        "companion": None,
        "newline_alias": False,
        "file_type": "regular" if role == "database" else "directory",
        "nlink": 1 if role == "database" else 3,
        "device": ROLE_DEVICES.get(role, 1),
        "inode": ROLE_INODES.get(role, 999),
        "service_owned": True,
    }
    values.update(overrides)
    return RecoveryArtifactEntry(**values)


def _entries(token: str = DEFAULT_PID) -> tuple[RecoveryArtifactEntry, ...]:
    return tuple(_entry(role, token) for role in ("database", "logos", "organization_logos", "history_objects"))


def _inventory(**overrides: Any) -> RecoveryArtifactInventory:
    values: dict[str, Any] = {
        "status": "complete",
        "scopes": _scopes(),
        "entries": _entries(),
        "unknown_reserved_count": 0,
        "digest": INV_DIGEST,
    }
    values.update(overrides)
    return RecoveryArtifactInventory(**values)


def _prot_page(items: tuple[ProtectionArtifact, ...] | None = None, **overrides: Any) -> ProtectionArtifactPage:
    rows = (_artifact(),) if items is None else items
    values: dict[str, Any] = {"items": rows, "total": len(rows), "limit": MAX_PROJECTION_PAGE}
    values.update(overrides)
    return ProtectionArtifactPage(**values)


def _pair_page(items: tuple[RetainedPair, ...] | None = None, **overrides: Any) -> RetainedPairPage:
    rows = (_pair(),) if items is None else items
    values: dict[str, Any] = {"items": rows, "total": len(rows), "limit": MAX_PROJECTION_PAGE}
    values.update(overrides)
    return RetainedPairPage(**values)


def _frame(**overrides: Any) -> dict[str, Any]:
    frame: dict[str, Any] = {
        "snapshot": _snapshot(),
        "inventory": _inventory(),
        "protections": _prot_page(),
        "pairs": _pair_page(),
        "fences": (FenceObservation(REQUEST, _evidence()),),
    }
    frame.update(overrides)
    return frame


def _intent_frame(**overrides: Any) -> dict[str, Any]:
    frame = _frame(
        inventory=_inventory(entries=()),
        protections=_prot_page((_incomplete_artifact(),)),
        pairs=_pair_page((_incomplete_pair(),)),
        fences=(FenceObservation(REQUEST, None),),
    )
    frame.update(overrides)
    return frame


def _project(frame: dict[str, Any]) -> RecoveryArtifactMetadataProjection:
    return project_recovery_artifact_metadata(**frame)


def _assert_reasons_valid(reasons: tuple[str, ...]) -> None:
    assert list(reasons) == sorted(set(reasons))
    assert set(reasons) <= set(PROJECTION_REASONS)


def _assert_clean_projection(result: RecoveryArtifactMetadataProjection) -> None:
    assert result.coverage in {"complete", "partial"}
    assert isinstance(result.digest, str) and len(result.digest) == 64
    for entry in result.entries:
        assert entry.classification in ALLOWED_CLASSIFICATIONS
        _assert_reasons_valid(entry.reasons)
    for protection in result.protections:
        assert protection.classification in ALLOWED_CLASSIFICATIONS
        _assert_reasons_valid(protection.reasons)
        role_groups = (
            set(protection.present_roles),
            set(protection.missing_roles),
            set(protection.unobserved_roles),
            set(protection.invalid_roles),
        )
        assert sum(len(group) for group in role_groups) == len(RESOURCE_KINDS)
        assert set().union(*role_groups) == set(RESOURCE_KINDS)
        assert all(left.isdisjoint(right) for left, right in itertools.pairwise(role_groups))
    for pair in result.pairs:
        assert pair.classification in ALLOWED_CLASSIFICATIONS
        _assert_reasons_valid(pair.reasons)
    assert sum(1 for _ in result.entries) == len(result.entries)


def _raises_invalid_input(callable_obj: Any) -> SystemRecoveryError:
    with pytest.raises(SystemRecoveryError) as exc_info:
        callable_obj()
    exc = exc_info.value
    assert exc.code == SYSTEM_RECOVERY_INVALID_INPUT
    assert exc.status == 400
    assert exc.detail == invalid_input().detail
    assert exc.__cause__ is None
    return exc


# --- classification / historical binding -----------------------------------


@pytest.mark.unit
def test_should_classify_complete_verified_active_as_retained_metadata() -> None:
    result = _project(_frame())

    _assert_clean_projection(result)
    assert result.coverage == "complete"
    assert result.coverage_reasons == ()
    assert result.protection_total == 1 and result.pair_total == 1
    assert len(result.entries) == 4
    assert {entry.classification for entry in result.entries} == {"metadata_verified_retained"}
    assert {pair.classification for pair in result.pairs} == {"metadata_verified_retained"}
    protection = result.protections[0]
    assert protection.classification == "metadata_verified_retained"
    assert protection.reasons == ("retained_metadata",)
    assert protection.metadata_state == "verified"
    assert set(protection.present_roles) == set(RESOURCE_KINDS)
    assert all(entry.reasons == ("retained_metadata",) for entry in result.entries)


@pytest.mark.unit
def test_should_accept_historical_generation_when_pre_counter_below_current() -> None:
    result = _project(_frame())

    assert result.coverage == "complete"
    assert result.protections[0].classification == "metadata_verified_retained"
    assert PRE_GEN != SNAP_GEN


@pytest.mark.unit
@pytest.mark.parametrize(
    ("snapshot_counter", "pre_generation", "pre_counter", "expected_class", "expected_reason"),
    [
        (3, SNAP_GEN, 3, "owned_incomplete", "verified_incomplete"),
        (3, PRE_GEN, 3, "unknown", "generation_mismatch"),
        (2, PRE_GEN, 3, "unknown", "counter_ahead"),
    ],
)
def test_should_apply_equal_counter_generation_and_counter_ahead_rules(
    snapshot_counter: int,
    pre_generation: str,
    pre_counter: int,
    expected_class: str,
    expected_reason: str,
) -> None:
    pregen = pre_generation
    pid = derive_protection_id(
        request_id=REQUEST,
        installation_id=INSTALL,
        control_id=CONTROL,
        generation=pregen,
        counter=pre_counter,
    )
    frame = _frame(
        snapshot=_snapshot(counter=snapshot_counter),
        protections=_prot_page((_artifact(protection_id=pid, pre_counter=pre_counter, pre_generation=pregen),)),
        pairs=_pair_page((_incomplete_pair(),)),
        inventory=_inventory(entries=_entries(pid)),
        fences=(FenceObservation(REQUEST, None),),
    )
    result = _project(frame)
    protection = result.protections[0]
    assert protection.classification == expected_class
    if expected_class == "owned_incomplete":
        assert "verified_incomplete" in protection.reasons
        assert result.coverage == "complete"
    else:
        assert expected_reason in protection.reasons
        assert {entry.classification for entry in result.entries} == {"unknown"}


@pytest.mark.unit
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("installation_id", "f" * 32),
        ("control_id", "e" * 32),
        ("pre_counter", 4),
        ("pre_generation", "9" * 64),
    ],
)
def test_should_flag_artifact_anchor_counter_and_generation_mismatches(field: str, value: Any) -> None:
    artifact = _artifact(**{field: value})
    result = _project(_frame(protections=_prot_page((artifact,))))

    protection = result.protections[0]
    assert protection.classification == "unknown"
    assert {entry.classification for entry in result.entries} == {"unknown"}
    expected = {
        "installation_id": "anchor_mismatch",
        "control_id": "anchor_mismatch",
        "pre_counter": "anchor_mismatch",
        "pre_generation": "anchor_mismatch",
    }[field]
    assert expected in protection.reasons


@pytest.mark.unit
def test_should_verify_protection_id_is_derived_from_request_and_anchor() -> None:
    result = _project(_frame(protections=_prot_page((_artifact(protection_id="f" * 32),))))

    protection = result.protections[0]
    assert protection.classification == "unknown"
    assert "anchor_mismatch" in protection.reasons
    assert {entry.classification for entry in result.entries} == {"unknown"}


@pytest.mark.unit
def test_should_require_verified_metrics_and_intent_none_fields() -> None:
    invalid_metrics = [
        {"manifest_sha256": "abc"},
        {"database_bytes": 0},
        {"database_bytes": 8 * 1024 * 1024 * 1024 + 1},
        {"file_count": 100001},
        {"total_bytes": 4095},
        {"total_bytes": 16 * 1024 * 1024 * 1024 + 1},
        {"stored_bytes": 4096},
        {"stored_bytes": 4096 + 16 * 1024 * 1024 + 1},
        {"file_count": 0, "total_bytes": 4097, "stored_bytes": 4100},
        {"verified_at": "not-a-time"},
    ]
    for overrides in invalid_metrics:
        artifact = _artifact(**overrides)
        result = _project(_frame(protections=_prot_page((artifact,))))
        protection = result.protections[0]
        assert protection.classification == "unknown", overrides
        assert {"metrics_invalid", "row_shape"} & set(protection.reasons)

    intent_with_verified = _incomplete_artifact(manifest_sha256=MANIFEST)
    result = _project(_intent_frame(protections=_prot_page((intent_with_verified,))))
    assert result.protections[0].classification == "unknown"
    assert "state_mismatch" in result.protections[0].reasons


@pytest.mark.unit
def test_should_accept_verified_metric_boundaries() -> None:
    boundary = _artifact(
        database_bytes=8 * 1024 * 1024 * 1024,
        file_count=100000,
        total_bytes=16 * 1024 * 1024 * 1024,
        stored_bytes=16 * 1024 * 1024 * 1024 + 16 * 1024 * 1024,
    )
    result = _project(_frame(protections=_prot_page((boundary,))))
    assert result.protections[0].classification == "metadata_verified_retained"
    zero_files = _artifact(database_bytes=4096, file_count=0, total_bytes=4096, stored_bytes=4200)
    result = _project(_frame(protections=_prot_page((zero_files,))))
    assert result.protections[0].classification == "metadata_verified_retained"


# --- confirmed None vs unobserved, incomplete ownership --------------------


@pytest.mark.unit
def test_should_confirm_intent_incomplete_with_zero_members_and_none_fence() -> None:
    result = _project(_intent_frame())

    _assert_clean_projection(result)
    assert result.coverage == "complete"
    assert result.entries == ()
    protection = result.protections[0]
    assert protection.classification == "owned_incomplete"
    assert protection.reasons == ("intent_unfenced",)
    assert set(protection.missing_roles) == set(RESOURCE_KINDS)
    assert result.pairs[0].classification == "owned_incomplete"
    assert result.pairs[0].reasons == ("intent_unfenced",)


@pytest.mark.unit
def test_should_distinguish_confirmed_none_from_omitted_fence_without_entries() -> None:
    confirmed = _project(_intent_frame())
    omitted = _project(_intent_frame(fences=()))

    assert confirmed.entries == omitted.entries == ()
    assert confirmed.coverage == "complete"
    assert omitted.coverage == "partial"
    assert confirmed.protections[0].classification == "owned_incomplete"
    assert omitted.protections[0].classification == "unknown"
    assert omitted.pairs[0].classification == "unknown"
    assert omitted.protections[0].missing_roles == confirmed.protections[0].missing_roles
    assert confirmed.digest != omitted.digest
    assert "fence_unobserved" in omitted.coverage_reasons


@pytest.mark.unit
def test_should_confirm_intent_incomplete_with_partial_valid_members() -> None:
    database_only = (_entry("database"),)
    result = _project(_intent_frame(inventory=_inventory(entries=database_only)))

    protection = result.protections[0]
    assert result.coverage == "complete"
    assert protection.classification == "owned_incomplete"
    assert protection.present_roles == ("database",)
    assert set(protection.missing_roles) == set(RESOURCE_KINDS) - {"database"}
    assert len(result.entries) == 1
    assert result.entries[0].classification == "owned_incomplete"
    assert result.entries[0].protection_id == DEFAULT_PID
    assert "intent_unfenced" in result.entries[0].reasons


@pytest.mark.unit
def test_should_verify_incomplete_with_all_roles_present_none_or_own_fence() -> None:
    artifact = _artifact()
    pair = _incomplete_pair()
    frames = [
        _frame(
            protections=_prot_page((artifact,)), pairs=_pair_page((pair,)), fences=(FenceObservation(REQUEST, None),)
        ),
        _frame(protections=_prot_page((artifact,)), pairs=_pair_page((pair,))),
    ]
    for frame in frames:
        result = _project(frame)
        protection = result.protections[0]
        assert result.coverage == "complete"
        assert protection.classification == "owned_incomplete"
        assert protection.reasons == ("verified_incomplete",)
        assert set(protection.present_roles) == set(RESOURCE_KINDS)
        assert {entry.classification for entry in result.entries} == {"owned_incomplete"}
        assert result.pairs[0].classification == "owned_incomplete"


@pytest.mark.unit
def test_should_keep_verified_incomplete_unknown_when_role_missing() -> None:
    entries = _entries()[:-1]
    result = _project(
        _frame(
            inventory=_inventory(entries=entries),
            protections=_prot_page((_artifact(),)),
            pairs=_pair_page((_incomplete_pair(),)),
            fences=(FenceObservation(REQUEST, None),),
        )
    )
    protection = result.protections[0]
    assert result.coverage == "complete"
    assert protection.classification == "unknown"
    assert "history_objects" in protection.missing_roles
    assert {entry.classification for entry in result.entries} == {"unknown"}


@pytest.mark.unit
def test_should_treat_confirmed_none_on_active_pair_as_global_fence_conflict() -> None:
    result = _project(_frame(fences=(FenceObservation(REQUEST, None),)))

    assert result.coverage == "partial"
    assert "fence_conflict" in result.coverage_reasons
    assert result.protections[0].classification == "unknown"
    assert "fence_conflict" in result.protections[0].reasons
    assert {entry.classification for entry in result.entries} == {"unknown"}


@pytest.mark.unit
def test_should_keep_intent_with_present_fence_unknown() -> None:
    frame = _intent_frame(fences=(FenceObservation(REQUEST, _evidence()),))
    result = _project(frame)
    assert result.protections[0].classification == "unknown"
    assert result.entries == ()


# --- fence observations ----------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize(
    "overrides",
    [
        {"request_id": "e" * 32},
        {"installation_id": "e" * 32},
        {"control_id": "e" * 32},
        {"pre_counter": 2},
        {"pre_generation": "9" * 64},
        {"post_counter": 5},
        {"post_generation": PRE_GEN},
        {"post_counter": 9},
        {"committed_at": "bad-time"},
        {"post_counter": 8, "post_generation": "9" * 64},
    ],
)
def test_should_require_every_present_fence_field_to_bind_artifact_and_snapshot(overrides: dict[str, Any]) -> None:
    result = _project(_frame(fences=(FenceObservation(REQUEST, _evidence(**overrides)),)))

    protection = result.protections[0]
    assert protection.classification == "unknown"
    assert "fence_conflict" in protection.reasons
    assert {entry.classification for entry in result.entries} == {"unknown"}


@pytest.mark.unit
def test_should_keep_request_id_mismatched_evidence_global_fence_conflict() -> None:
    evidence = _evidence(request_id="e" * 32)
    result = _project(_frame(fences=(FenceObservation(REQUEST, evidence),)))

    assert result.coverage == "partial"
    assert "fence_conflict" in result.coverage_reasons
    assert result.protections[0].classification == "unknown"


@pytest.mark.unit
def test_should_accept_post_counter_equal_to_snapshot_with_matching_generation() -> None:
    artifact = _artifact(pre_counter=7)
    pid = derive_protection_id(
        request_id=REQUEST,
        installation_id=INSTALL,
        control_id=CONTROL,
        generation=PRE_GEN,
        counter=7,
    )
    artifact = replace(artifact, protection_id=pid)
    evidence = _evidence(pre_counter=7, post_counter=8, post_generation=SNAP_GEN)
    result = _project(
        _frame(
            protections=_prot_page((artifact,)),
            pairs=_pair_page((_pair(protection_id=pid),)),
            inventory=_inventory(entries=_entries(pid)),
            fences=(FenceObservation(REQUEST, evidence),),
        )
    )
    assert result.coverage == "complete"
    assert result.protections[0].classification == "metadata_verified_retained"


@pytest.mark.unit
def test_should_retain_unreferenced_observations_without_granting_coverage_effect() -> None:
    base = _project(_frame())
    extra = _project(
        _frame(
            fences=(
                FenceObservation(REQUEST, _evidence()),
                FenceObservation("e" * 32, None),
            )
        )
    )
    assert extra.coverage == "complete"
    assert {entry.classification for entry in extra.entries} == {"metadata_verified_retained"}
    assert extra.digest != base.digest


@pytest.mark.unit
def test_should_flag_duplicate_observation_request_id_even_when_unreferenced() -> None:
    fences = (
        FenceObservation(REQUEST, _evidence()),
        FenceObservation("e" * 32, None),
        FenceObservation("e" * 32, _evidence(request_id="e" * 32)),
    )
    result = _project(_frame(fences=fences))
    assert result.coverage == "partial"
    assert "fence_conflict" in result.coverage_reasons
    assert result.protections[0].classification == "unknown"


@pytest.mark.unit
def test_should_flag_malformed_observation_request_id_and_digest_structure() -> None:
    result = _project(_frame(fences=(FenceObservation("not-hex", None),)))
    assert result.coverage == "partial"
    assert "fence_unobserved" in result.coverage_reasons or "fence_conflict" in result.coverage_reasons


# --- pair binding / row shape ---------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize(
    "overrides",
    [
        {"protection_id": "e" * 32},
        {"old_generation_id": "e" * 32},
        {"request_id": "e" * 32},
        {"pair_id": "e" * 32},
    ],
)
def test_should_bind_active_pair_identity_and_old_generation(overrides: dict[str, Any]) -> None:
    frame = _frame(pairs=_pair_page((_pair(**overrides),)))
    if "request_id" in overrides or "pair_id" in overrides:
        frame["fences"] = (
            FenceObservation(REQUEST, _evidence()),
            FenceObservation("e" * 32, _evidence(request_id="e" * 32)),
        )
    result = _project(frame)
    assert result.protections[0].classification == "unknown"
    assert {entry.classification for entry in result.entries} == {"unknown"}


@pytest.mark.unit
def test_should_require_incomplete_pair_optional_fields_none_and_active_fields_valid() -> None:
    bad_incomplete = _incomplete_pair(protection_id=DEFAULT_PID)
    result = _project(_intent_frame(pairs=_pair_page((bad_incomplete,))))
    assert "pair_shape" in result.pairs[0].reasons
    assert result.protections[0].classification == "unknown"
    assert set(result.protections[0].missing_roles) == set(RESOURCE_KINDS)

    bad_active = _pair(activated_at=None)
    result = _project(_frame(pairs=_pair_page((bad_active,))))
    assert "pair_shape" in result.pairs[0].reasons
    assert result.protections[0].classification == "unknown"


@pytest.mark.unit
@pytest.mark.parametrize(
    "overrides",
    [
        {"state": "weird"},
        {"pair_id": "not-hex"},
        {"request_id": "not-hex"},
        {"created_at": "bad-time"},
        {"state": "active", "protection_id": "bad"},
        {"state": "active", "old_generation_id": "bad"},
        {"state": "active", "activated_at": "bad-time"},
        {"state": "incomplete", "activated_at": NOW},
        {"state": "incomplete", "old_generation_id": "1" * 32},
    ],
)
def test_should_classify_strict_pair_shape_failures(overrides: dict[str, Any]) -> None:
    pair = _incomplete_pair(**overrides)
    if "state" in overrides and overrides["state"] == "active":
        pair = _pair(**overrides)
    frame = _frame(pairs=_pair_page((pair,)), fences=(FenceObservation(REQUEST, None),))
    result = _project(frame)
    assert result.pairs[0].classification == "unknown"
    assert "pair_shape" in result.pairs[0].reasons


@pytest.mark.unit
def test_should_leave_pair_without_registry_row_explicit_and_preserve_zero_fs_entries() -> None:
    result = _project(
        _frame(
            inventory=_inventory(entries=()),
            protections=_prot_page((), total=0),
            pairs=_pair_page((_incomplete_pair(),)),
            fences=(FenceObservation(REQUEST, None),),
        )
    )
    assert result.entries == () and result.protections == ()
    assert result.protection_total == 0 and result.pair_total == 1
    assert len(result.pairs) == 1
    assert result.pairs[0].classification == "unknown"
    assert "protection_missing" in result.pairs[0].reasons
    assert result.coverage == "complete"


# --- pages, coverage and conflict axes ------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize(
    ("page_overrides", "reason"),
    [
        ({"total": 2}, "page_partial"),
        ({"total": 0}, "page_inconsistent"),
        ({"limit": 1, "items": (_artifact(), _artifact()), "total": 2}, "page_inconsistent"),
    ],
)
def test_should_force_all_positive_labels_unknown_on_partial_or_inconsistent_pages(
    page_overrides: dict[str, Any], reason: str
) -> None:
    frame = _frame(protections=_prot_page(**page_overrides))
    result = _project(frame)
    assert result.coverage == "partial"
    assert reason in result.coverage_reasons
    assert result.protection_total == frame["protections"].total
    assert result.protection_total >= 0
    assert {entry.classification for entry in result.entries} == {"unknown"}
    assert result.protections[0].classification == "unknown"
    assert "global_blocked" in result.protections[0].reasons
    assert all("global_blocked" in entry.reasons for entry in result.entries)
    assert result.pairs[0].classification == "unknown"


@pytest.mark.unit
def test_should_preserve_all_rows_and_flag_over_retention_capacity_inconsistent() -> None:
    protections = tuple(
        _artifact(
            protection_id=derive_protection_id(
                request_id=f"{index:032x}",
                installation_id=INSTALL,
                control_id=CONTROL,
                generation=PRE_GEN,
                counter=3,
            ),
            request_id=f"{index:032x}",
            pair_id=f"{100 + index:032x}",
        )
        for index in range(MAX_STORED_PAIRS + 1)
    )
    pairs = tuple(_incomplete_pair(pair_id=f"{100 + index:032x}", request_id=f"{index:032x}") for index in range(6))
    fences = tuple(FenceObservation(f"{index:032x}", None) for index in range(MAX_STORED_PAIRS + 1))
    result = _project(
        _frame(
            inventory=_inventory(entries=()),
            protections=_prot_page(protections),
            pairs=_pair_page(pairs),
            fences=fences,
        )
    )
    assert result.protection_total == 6 and result.pair_total == 6
    assert len(result.protections) == 6 and len(result.pairs) == 6
    assert "metadata_inconsistent" in result.coverage_reasons
    assert all(row.classification == "unknown" for row in result.protections)
    assert all(row.classification == "unknown" for row in result.pairs)


@pytest.mark.unit
@pytest.mark.parametrize("axis", ["protection_id", "request_id", "pair_id"])
def test_should_flag_repeated_protection_metadata_conflict(axis: str) -> None:
    first = _artifact()
    second = _artifact()
    if axis == "protection_id":
        second = replace(second, pair_id="e" * 32)
    elif axis == "request_id":
        second = replace(second, protection_id="e" * 32, pair_id="e" * 32)
    else:
        second = replace(
            second,
            protection_id=derive_protection_id(
                request_id="e" * 32,
                installation_id=INSTALL,
                control_id=CONTROL,
                generation=PRE_GEN,
                counter=3,
            ),
            request_id="e" * 32,
        )
    result = _project(
        _frame(
            protections=_prot_page((first, second)),
            fences=(
                FenceObservation(REQUEST, _evidence()),
                FenceObservation("e" * 32, _evidence(request_id="e" * 32)),
            ),
        )
    )
    assert result.coverage == "partial"
    assert "metadata_conflict" in result.coverage_reasons
    assert len(result.protections) == 2
    assert all(row.classification == "unknown" for row in result.protections)
    assert all(entry.classification == "unknown" for entry in result.entries)


@pytest.mark.unit
@pytest.mark.parametrize("axis", ["pair_id", "request_id", "active_protection_id"])
def test_should_flag_repeated_pair_metadata_conflict(axis: str) -> None:
    if axis == "pair_id":
        pairs = (_pair(), _pair())
    elif axis == "request_id":
        pairs = (_pair(), _pair(pair_id="e" * 32))
    else:
        pairs = (_pair(), _pair(pair_id="e" * 32, request_id="e" * 32, protection_id=DEFAULT_PID))
    result = _project(
        _frame(
            pairs=_pair_page(pairs),
            fences=(
                FenceObservation(REQUEST, _evidence()),
                FenceObservation("e" * 32, _evidence(request_id="e" * 32)),
            ),
        )
    )
    assert result.coverage == "partial"
    assert "metadata_conflict" in result.coverage_reasons
    assert all(row.classification == "unknown" for row in result.pairs)


@pytest.mark.unit
def test_should_flag_duplicate_scope_coverage_and_scope_contradictions_as_inventory_inconsistent() -> None:
    cases = [
        (
            RecoveryArtifactScope(("database", "database", "marker_temp"), "complete", 1, 100),
            RecoveryArtifactScope(("logos", "organization_logos"), "complete", 2, 200),
            RecoveryArtifactScope(("history_objects",), "complete", 3, 300),
        ),
        (
            RecoveryArtifactScope((), "complete", 1, 100),
            RecoveryArtifactScope(("database", "logos", "organization_logos", "marker_temp"), "complete", 2, 200),
            RecoveryArtifactScope(("history_objects",), "complete", 3, 300),
        ),
        (
            RecoveryArtifactScope(("database", "marker_temp"), "complete", 1, 100),
            RecoveryArtifactScope(("logos", "organization_logos"), "complete", 2, 200),
            RecoveryArtifactScope(("database", "history_objects"), "complete", 3, 300),
        ),
        (
            RecoveryArtifactScope(("marker_temp",), "complete", 1, 100),
            RecoveryArtifactScope(("database", "logos", "organization_logos"), "complete", 2, 200),
            RecoveryArtifactScope(("history_objects",), "complete", 3, 300),
        ),
        (
            RecoveryArtifactScope(("database", "marker_temp"), "complete", None, 100),
            RecoveryArtifactScope(("logos", "organization_logos"), "complete", 2, 200),
            RecoveryArtifactScope(("history_objects",), "complete", 3, 300),
        ),
        (
            RecoveryArtifactScope(("database", "marker_temp"), "complete", 1, 100),
            RecoveryArtifactScope(("logos", "organization_logos"), "complete", 1, 100),
            RecoveryArtifactScope(("history_objects",), "complete", 3, 300),
        ),
    ]
    for scopes in cases:
        result = _project(_frame(inventory=_inventory(status="complete", scopes=scopes)))
        assert result.coverage == "partial"
        assert "inventory_inconsistent" in result.coverage_reasons
        assert "global_blocked" in result.protections[0].reasons


@pytest.mark.unit
def test_should_flag_impossible_duplicate_and_inode_conflicting_entries_globally() -> None:
    duplicate = (_entry("database"), _entry("database"))
    result = _project(_frame(inventory=_inventory(entries=duplicate)))
    assert "metadata_conflict" in result.coverage_reasons
    assert len(result.entries) == 2
    assert {entry.classification for entry in result.entries} == {"unknown"}

    same_inode = (
        _entry("database"),
        _entry("logos", device=1, inode=ROLE_INODES["database"]),
        _entry("organization_logos"),
        _entry("history_objects"),
    )
    result = _project(_frame(inventory=_inventory(entries=same_inode)))
    assert "inode_conflict" in result.coverage_reasons
    assert {entry.classification for entry in result.entries} == {"unknown"}

    absent_scopes = (
        RecoveryArtifactScope(("database", "marker_temp", "logos", "organization_logos"), "complete", 1, 100),
        RecoveryArtifactScope(("history_objects",), "absent", None, None),
    )
    result = _project(
        _frame(
            inventory=_inventory(scopes=absent_scopes),
            protections=_prot_page((_artifact(),)),
            pairs=_pair_page((_pair(),)),
        )
    )
    assert "metadata_conflict" in result.coverage_reasons
    assert {entry.classification for entry in result.entries} == {"unknown"}


@pytest.mark.unit
def test_should_keep_malformed_claimed_inventory_digest_as_metadata_inconsistent() -> None:
    result = _project(_frame(inventory=_inventory(digest="not-a-valid-sha")))
    assert result.coverage == "partial"
    assert "inventory_inconsistent" in result.coverage_reasons
    assert result.inventory.digest == "not-a-valid-sha"
    assert result.protections[0].classification == "unknown"


# --- scope coverage and role membership -----------------------------------


@pytest.mark.unit
def test_should_treat_absent_scope_as_known_missing_not_unobserved() -> None:
    scopes = (
        RecoveryArtifactScope(("database", "marker_temp"), "complete", 1, 100),
        RecoveryArtifactScope(("logos", "organization_logos"), "absent", None, None),
        RecoveryArtifactScope(("history_objects",), "complete", 3, 300),
    )
    result = _project(
        _intent_frame(
            inventory=_inventory(scopes=scopes, entries=()),
        )
    )
    protection = result.protections[0]
    assert result.coverage == "complete"
    assert protection.classification == "owned_incomplete"
    assert set(protection.missing_roles) == set(RESOURCE_KINDS)
    assert protection.unobserved_roles == ()


@pytest.mark.unit
@pytest.mark.parametrize("status", ["unsafe", "error", "overflow", "aliased"])
def test_should_treat_noncomplete_scope_as_unobserved_and_global_partial(status: str) -> None:
    scopes = (
        RecoveryArtifactScope(("database", "marker_temp"), "complete", 1, 100),
        RecoveryArtifactScope(("logos", "organization_logos"), status, 2, 200),
        RecoveryArtifactScope(("history_objects",), "complete", 3, 300),
    )
    entries = tuple(entry for entry in _entries() if entry.role not in {"logos", "organization_logos"})
    result = _project(_intent_frame(inventory=_inventory(status="incomplete", scopes=scopes, entries=entries)))
    protection = result.protections[0]
    assert result.coverage == "partial"
    assert "inventory_incomplete" in result.coverage_reasons
    assert "scope_unobserved" in result.coverage_reasons
    assert set(protection.unobserved_roles) == {"logos", "organization_logos"}
    assert protection.classification == "unknown"


@pytest.mark.unit
def test_should_accept_merged_scope_roles_and_role_tuple_permutations() -> None:
    scope = RecoveryArtifactScope(
        ("marker_temp", "database", "logos", "history_objects", "organization_logos"),
        "complete",
        1,
        100,
    )
    entries = tuple(_entry(role, device=1) for role in ("database", "logos", "organization_logos", "history_objects"))
    result = _project(
        _frame(
            inventory=_inventory(scopes=(scope,), entries=entries),
        )
    )
    assert result.coverage == "complete"
    assert result.protections[0].classification == "metadata_verified_retained"

    permuted = RecoveryArtifactScope(
        ("organization_logos", "history_objects", "database", "marker_temp", "logos"),
        "complete",
        1,
        100,
    )
    other = _project(_frame(inventory=_inventory(scopes=(permuted,), entries=entries)))
    assert other.digest == result.digest


# --- member accounting -----------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize(
    ("role", "overrides", "reason"),
    [
        ("database", {"file_type": "directory"}, "member_invalid"),
        ("logos", {"file_type": "regular"}, "member_invalid"),
        ("database", {"nlink": 2}, "member_invalid"),
        ("logos", {"nlink": 0}, "member_invalid"),
        ("database", {"service_owned": False}, "member_invalid"),
        ("logos", {"device": 3}, "member_invalid"),
        ("database", {"companion": "-wal"}, "companion_present"),
        ("logos", {"newline_alias": True}, "alias_present"),
    ],
)
def test_should_force_candidate_unknown_for_invalid_canonical_members(
    role: str, overrides: dict[str, Any], reason: str
) -> None:
    entries = tuple(
        _entry("database", **overrides) if role == "database" and index == 0 else entry
        for index, entry in enumerate(_entries())
    )
    if role != "database":
        entries = tuple(_entry(role, **overrides) if entry.role == role else entry for entry in _entries())
    result = _project(_frame(inventory=_inventory(entries=entries)))
    protection = result.protections[0]
    assert protection.classification == "unknown"
    assert set(protection.invalid_roles) == {role}
    assert reason in protection.reasons
    assert {entry.classification for entry in result.entries} == {"unknown"}


@pytest.mark.unit
def test_should_treat_canonical_plus_alias_or_duplicate_role_as_invalid_role() -> None:
    duplicate = (_entry("database"), _entry("database"), *_entries()[1:])
    result = _project(_frame(inventory=_inventory(entries=duplicate)))
    protection = result.protections[0]
    assert protection.classification == "unknown"
    assert set(protection.invalid_roles) == {"database"}
    assert len(result.entries) == 5
    assert {entry.classification for entry in result.entries} == {"unknown"}

    alias = (*_entries(), _entry("database", newline_alias=True, inode=999))
    result = _project(_frame(inventory=_inventory(entries=alias)))
    assert result.protections[0].classification == "unknown"
    assert "database" in result.protections[0].invalid_roles


@pytest.mark.unit
def test_should_keep_stage_old_marker_temp_and_unbound_protection_entries_unknown() -> None:
    special_entries = (
        _entry("database", kind="stage", token="6" * 32, inode=501),
        _entry("logos", kind="old", token="7" * 32, inode=502),
        _entry("marker_temp", kind=None, token="8" * 32, file_type="regular", nlink=1, device=1, inode=503),
        _entry("history_objects", kind="protection", token="9" * 32, inode=504),
        *tuple(_entry(role) for role in ("database", "logos", "organization_logos", "history_objects")),
    )
    result = _project(_frame(inventory=_inventory(entries=special_entries)))
    assert result.coverage == "complete"
    assert result.protections[0].classification == "metadata_verified_retained"
    special = [entry for entry in result.entries if entry.entry.token != DEFAULT_PID]
    assert len(special) == 4
    assert {entry.classification for entry in special} == {"unknown"}
    for entry in special[:3]:
        assert "kind_unclassified" in entry.reasons
        assert entry.protection_id is None
    assert "protection_missing" in special[3].reasons
    assert special[3].protection_id is None


# --- determinism, digest, immutability, purity ------------------------------


@pytest.mark.unit
def test_should_be_deterministic_and_invariant_under_input_permutations() -> None:
    base = _project(_frame())
    reordered = _project(
        _frame(
            inventory=_inventory(
                scopes=tuple(reversed(_scopes())),
                entries=tuple(reversed(_entries())),
            ),
        )
    )
    assert reordered.digest == base.digest
    assert reordered.entries == base.entries
    assert reordered.protections == base.protections

    changed_inode = _entries()
    first = replace(changed_inode[0], inode=changed_inode[0].inode + 77)
    changed = _project(_frame(inventory=_inventory(entries=(first, *changed_inode[1:]))))
    assert changed.inventory.digest == base.inventory.digest
    assert changed.digest != base.digest

    changed_claim = _project(_frame(inventory=_inventory(digest="6" * 64)))
    assert changed_claim.digest != base.digest

    changed_observation = _project(
        _frame(fences=(FenceObservation(REQUEST, _evidence(committed_at="2026-12-19T12:00:01Z")),))
    )
    assert changed_observation.digest != base.digest
    assert changed_observation.protections[0].classification == "metadata_verified_retained"


@pytest.mark.unit
def test_should_keep_duplicate_rows_and_preserve_immutability() -> None:
    frame = _frame(protections=_prot_page((_artifact(), _artifact())))
    before = (frame["snapshot"], frame["inventory"], frame["protections"], frame["pairs"], frame["fences"])
    first = _project(frame)
    second = _project(frame)
    assert first == second
    assert (frame["snapshot"], frame["inventory"], frame["protections"], frame["pairs"], frame["fences"]) == before
    assert len(first.protections) == 2
    assert len(first.entries) == 4
    with pytest.raises(FrozenInstanceError):
        first.coverage = "complete"  # type: ignore[misc]
    assert isinstance(first.entries[0], ProjectedArtifactEntry)
    assert isinstance(first.protections[0], ArtifactProtectionProjection)
    assert isinstance(first.pairs[0], ArtifactPairProjection)
    assert isinstance(first, RecoveryArtifactMetadataProjection)


@pytest.mark.unit
def test_should_expose_closed_reason_vocabulary_and_import_only_pure_dependencies() -> None:
    assert len(PROJECTION_REASONS) == len(set(PROJECTION_REASONS))
    assert set(PROJECTION_REASONS) >= {
        "inventory_incomplete",
        "scope_unobserved",
        "inventory_inconsistent",
        "page_partial",
        "page_inconsistent",
        "metadata_conflict",
        "metadata_inconsistent",
        "fence_unobserved",
        "fence_conflict",
        "global_blocked",
        "retained_metadata",
        "intent_unfenced",
        "verified_incomplete",
    }
    source_path = Path(__file__).resolve().parents[1] / "src" / "services" / "system_recovery_artifact_projection.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    allowed = {
        "__future__",
        "hashlib",
        "re",
        "datetime",
        "typing",
        "src.services.system_recovery_types",
        "src.services.system_recovery_errors",
        "src.services.system_backup_types",
    }
    assert imported <= allowed
    forbidden_prefixes = ("os", "pathlib", "sqlite3", "subprocess", "socket", "http", "urllib")
    assert not any(name.split(".")[0] in forbidden_prefixes for name in imported)
    assert "src.config" not in imported
    assert "src.services.system_recovery_control" not in imported
    assert "src.services.system_recovery_storage" not in imported
    assert "src.services.system_recovery_artifact_inventory" not in imported


# --- strict primitive / structural validation ------------------------------


@pytest.mark.unit
def test_should_reject_mutable_containers_and_wrong_root_or_item_classes() -> None:
    base = _frame()
    cases: list[dict[str, Any]] = []
    cases.append(dict(base, snapshot=[]))
    cases.append(dict(base, snapshot=replace(base["snapshot"], counter=True)))
    cases.append(dict(base, inventory=replace(base["inventory"], scopes=list(_scopes()))))
    cases.append(dict(base, inventory=replace(base["inventory"], entries=list(_entries()))))
    cases.append(dict(base, inventory=replace(base["inventory"], scopes=("bad",))))
    cases.append(dict(base, inventory=replace(base["inventory"], entries=("bad",))))
    cases.append(dict(base, protections=replace(base["protections"], items=list(base["protections"].items))))
    cases.append(dict(base, pairs=replace(base["pairs"], items=list(base["pairs"].items))))
    cases.append(dict(base, fences=[*base["fences"]]))
    cases.append(dict(base, fences=("bad",)))
    for case in cases:
        _raises_invalid_input(lambda case=case: project_recovery_artifact_metadata(**case))


@pytest.mark.unit
@pytest.mark.parametrize(
    "mutator",
    [
        lambda f: {**f, "snapshot": replace(f["snapshot"], installation_id="A" * 32)},
        lambda f: {**f, "snapshot": replace(f["snapshot"], control_id="b" * 31)},
        lambda f: {**f, "snapshot": replace(f["snapshot"], generation="3" * 63)},
        lambda f: {**f, "snapshot": replace(f["snapshot"], counter=-1)},
        lambda f: {**f, "snapshot": replace(f["snapshot"], counter=MAX_FENCE_COUNTER + 1)},
        lambda f: {**f, "inventory": replace(f["inventory"], status="unknown-status")},
        lambda f: {
            **f,
            "inventory": replace(f["inventory"], scopes=(RecoveryArtifactScope(("bad",), "complete", 1, 100),)),
        },
        lambda f: {
            **f,
            "inventory": replace(
                f["inventory"],
                scopes=(RecoveryArtifactScope(("database",), "nonsense", 1, 100),),
            ),
        },
        lambda f: {
            **f,
            "inventory": replace(
                f["inventory"],
                entries=(RecoveryArtifactEntry("bad", "protection", "1" * 32, None, False, "regular", 1, 1, 1, True),),
            ),
        },
        lambda f: {
            **f,
            "inventory": replace(
                f["inventory"],
                entries=(RecoveryArtifactEntry("database", None, "1" * 32, None, False, "regular", 1, 1, 1, True),),
            ),
        },
        lambda f: {
            **f,
            "inventory": replace(
                f["inventory"],
                entries=(
                    RecoveryArtifactEntry("database", "protection", "1" * 32, None, False, "socket", 1, 1, 1, True),
                ),
            ),
        },
        lambda f: {
            **f,
            "inventory": replace(f["inventory"], entries=(replace(_entry("database"), nlink=True),)),
        },
        lambda f: {
            **f,
            "inventory": replace(f["inventory"], entries=(replace(_entry("database"), device=None),)),
        },
        lambda f: {
            **f,
            "inventory": replace(f["inventory"], entries=(replace(_entry("database"), inode=-1),)),
        },
        lambda f: {
            **f,
            "inventory": replace(f["inventory"], entries=(replace(_entry("database"), token="a/b"),)),
        },
        lambda f: {
            **f,
            "inventory": replace(f["inventory"], entries=(replace(_entry("database"), token="x" * 65),)),
        },
        lambda f: {**f, "inventory": replace(f["inventory"], digest="a/b")},
        lambda f: {**f, "inventory": replace(f["inventory"], digest="a" * 65)},
        lambda f: {**f, "inventory": replace(f["inventory"], unknown_reserved_count=-1)},
        lambda f: {**f, "protections": replace(f["protections"], total=MAX_INT + 1)},
        lambda f: {**f, "protections": replace(f["protections"], limit=0)},
        lambda f: {**f, "protections": replace(f["protections"], limit=MAX_PROJECTION_PAGE + 1)},
        lambda f: {
            **f,
            "protections": replace(f["protections"], items=(replace(_artifact(), pre_counter=MAX_FENCE_COUNTER),)),
        },
        lambda f: {**f, "protections": replace(f["protections"], items=(replace(_artifact(), pre_counter=True),))},
        lambda f: {**f, "protections": replace(f["protections"], items=(replace(_artifact(), state=123),))},
        lambda f: {**f, "pairs": replace(f["pairs"], items=(replace(_pair(), activated_at=5),))},
        lambda f: {**f, "fences": (FenceObservation(REQUEST, replace(_evidence(), pre_counter=-1)),)},
        lambda f: {**f, "fences": (FenceObservation(REQUEST, replace(_evidence(), post_counter=True)),)},
    ],
)
def test_should_reject_structural_type_and_bound_violations_with_fixed_safe_error(mutator: Any) -> None:
    frame = _frame()
    mutated = mutator(frame)
    _raises_invalid_input(lambda: project_recovery_artifact_metadata(**mutated))


@pytest.mark.unit
def test_should_reject_excess_collection_caps_before_processing() -> None:
    base = _frame()
    too_many_scopes = tuple(RecoveryArtifactScope(("database",), "complete", 1, index) for index in range(4))
    _raises_invalid_input(
        lambda: project_recovery_artifact_metadata(
            **{**base, "inventory": replace(base["inventory"], scopes=too_many_scopes)}
        )
    )
    too_many_roles = tuple(["database"] * 6)
    _raises_invalid_input(
        lambda: project_recovery_artifact_metadata(
            **{
                **base,
                "inventory": replace(
                    base["inventory"],
                    scopes=(RecoveryArtifactScope(too_many_roles, "complete", 1, 100),),
                ),
            }
        )
    )
    too_many_entries = tuple(_entry("database") for _ in range(3 * 10000 + 1))
    _raises_invalid_input(
        lambda: project_recovery_artifact_metadata(
            **{**base, "inventory": replace(base["inventory"], entries=too_many_entries)}
        )
    )
    many_pages = tuple(_artifact() for _ in range(MAX_PROJECTION_PAGE + 1))
    _raises_invalid_input(
        lambda: project_recovery_artifact_metadata(
            **{**base, "protections": replace(base["protections"], items=many_pages)}
        )
    )
    too_many_fences = tuple(FenceObservation(REQUEST, None) for _ in range(2 * MAX_PROJECTION_PAGE + 1))
    _raises_invalid_input(lambda: project_recovery_artifact_metadata(**{**base, "fences": too_many_fences}))


@pytest.mark.unit
def test_should_accept_maximum_structural_boundaries() -> None:
    assert recovery_types.PARENT_SCAN_LIMIT == 10000
    assert MAX_PROJECTION_PAGE == 100
    snapshot = _snapshot(counter=MAX_FENCE_COUNTER)
    frame = _frame(snapshot=snapshot)
    result = _project(frame)
    assert result.coverage == "complete"
    assert result.protections[0].classification == "metadata_verified_retained"


@pytest.mark.unit
def test_should_reject_subclasses_and_control_characters_without_echoing_values() -> None:
    class MyStr(str):
        pass

    class MyInt(int):
        pass

    base = _frame()
    for case in [
        {**base, "snapshot": replace(base["snapshot"], installation_id=MyStr(INSTALL))},
        {**base, "snapshot": replace(base["snapshot"], counter=MyInt(8))},
        {
            **base,
            "inventory": replace(base["inventory"], entries=(replace(_entry("database"), token=MyStr(DEFAULT_PID)),)),
        },
        {**base, "inventory": replace(base["inventory"], entries=(replace(_entry("database"), token="abc\n"),))},
        {**base, "inventory": replace(base["inventory"], digest="abc def")},
    ]:
        exc = _raises_invalid_input(lambda case=case: project_recovery_artifact_metadata(**case))
        assert "abc" not in exc.detail
        assert "/" not in exc.detail


# --- integration: real I1 inventory and public control APIs ----------------


def _write_protection_layout(config: Any, token: str) -> None:
    data = prepare_private_dir(Path(config.db_path).parent)
    uploads = prepare_private_dir(Path(config.upload_path))
    history = prepare_private_dir(Path(config.design_history_path))
    (data / f"crf_editor.db.crf-recovery-protection-{token}").write_bytes(b"db-artifact")
    (uploads / f"logos.crf-recovery-protection-{token}").mkdir()
    (uploads / f"organization-logos.crf-recovery-protection-{token}").mkdir()
    (history / f"objects.crf-recovery-protection-{token}").mkdir()


@pytest.mark.integration
def test_should_project_real_inventory_from_synthetic_canonical_roots(tmp_path: Path) -> None:
    from src.services.system_recovery_artifact_inventory import inventory_recovery_artifacts
    from src.services.system_recovery_control import SystemRecoveryControl

    clock = FakeClock()
    config = make_config(tmp_path)
    write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    snapshot = provider.initialize()
    provider.close()
    control = SystemRecoveryControl(config, clock=clock)
    try:
        request_id = "c" * 32
        actor = RecoveryActor(user_id=1, username="admin", auth_version=3, generation=snapshot.generation)
        from tests.recovery_lifecycle_helpers import seed_full_set_review_metadata

        seed_full_set_review_metadata(config, request_id)
        publication = control.publish_review(
            actor,
            target_kind="full_set",
            target_id=request_id,
            expected_manifest_sha256="d" * 64,
            compatibility_digest="e" * 64,
            contract_digest="f" * 64,
            proof=TargetAdminProof(
                target_user_id=7,
                target_username="backup-admin",
                verified_at="2026-12-17T12:00:00Z",
            ),
        )
        control.accept_request(
            actor,
            request_id=request_id,
            review_id=publication.review.review_id,
            token=publication.token,
            target_kind="full_set",
            target_id=request_id,
            expected_manifest_sha256="d" * 64,
            compatibility_digest="e" * 64,
            contract_digest="f" * 64,
        )
        for phase in ("admission_closed", "quiescent"):
            control.transition_request(request_id, to_phase=phase)
        artifact = control.register_protection_intent(request_id)
        pair_page = control.list_retained_pairs()
        pair = pair_page.items[0]
        pid = artifact.protection_id
        _write_protection_layout(config, pid)
        inventory = inventory_recovery_artifacts(config)
        fence = control.get_request_fence(request_id)
        protections = control.list_protection_artifacts()
    finally:
        control.close()

    assert inventory.status == "complete"
    assert {entry.role for entry in inventory.entries} == set(RESOURCE_KINDS)
    assert fence is None
    result = project_recovery_artifact_metadata(
        snapshot=snapshot,
        inventory=inventory,
        protections=protections,
        pairs=replace(pair_page, items=(pair,)),
        fences=(FenceObservation(request_id, fence),),
    )
    protection = result.protections[0]
    assert result.coverage == "complete"
    assert protection.classification == "owned_incomplete"
    assert protection.reasons == ("verified_incomplete",) or protection.reasons == ("intent_unfenced",)
    assert result.pairs[0].classification == "owned_incomplete"
    assert set(protection.present_roles) == set(RESOURCE_KINDS)
    assert {entry.classification for entry in result.entries} == {"owned_incomplete"}

    # Canonical entry set plus a final-newline alias makes the role invalid and
    # conservatively blocks the positive label while retaining all rows.
    uploads = Path(config.upload_path)
    (uploads / f"logos.crf-recovery-protection-{pid}\n").mkdir()
    alias_inventory = inventory_recovery_artifacts(config)
    alias_result = project_recovery_artifact_metadata(
        snapshot=snapshot,
        inventory=alias_inventory,
        protections=protections,
        pairs=replace(pair_page, items=(pair,)),
        fences=(FenceObservation(request_id, fence),),
    )
    assert alias_result.protections[0].classification == "unknown"
    assert "logos" in alias_result.protections[0].invalid_roles
    assert {entry.classification for entry in alias_result.entries} == {"unknown"}
    assert len(alias_result.entries) == len(alias_inventory.entries)


@pytest.mark.integration
def test_should_project_public_control_intent_with_successful_none_and_zero_files(tmp_path: Path) -> None:
    from src.services.system_recovery_control import SystemRecoveryControl

    clock = FakeClock()
    config = make_config(tmp_path)
    write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    snapshot = provider.initialize()
    provider.close()
    control = SystemRecoveryControl(config, clock=clock)
    try:
        request_id = "c" * 32
        actor = RecoveryActor(user_id=1, username="admin", auth_version=3, generation=snapshot.generation)
        from tests.recovery_lifecycle_helpers import seed_full_set_review_metadata

        seed_full_set_review_metadata(config, request_id)
        publication = control.publish_review(
            actor,
            target_kind="full_set",
            target_id=request_id,
            expected_manifest_sha256="d" * 64,
            compatibility_digest="e" * 64,
            contract_digest="f" * 64,
            proof=TargetAdminProof(
                target_user_id=7,
                target_username="backup-admin",
                verified_at="2026-12-17T12:00:00Z",
            ),
        )
        control.accept_request(
            actor,
            request_id=request_id,
            review_id=publication.review.review_id,
            token=publication.token,
            target_kind="full_set",
            target_id=request_id,
            expected_manifest_sha256="d" * 64,
            compatibility_digest="e" * 64,
            contract_digest="f" * 64,
        )
        for phase in ("admission_closed", "quiescent"):
            control.transition_request(request_id, to_phase=phase)
        artifact = control.register_protection_intent(request_id)
        protections = control.list_protection_artifacts()
        pairs = control.list_retained_pairs()
        fence = control.get_request_fence(request_id)
    finally:
        control.close()

    from src.services.system_recovery_artifact_inventory import inventory_recovery_artifacts

    inventory = inventory_recovery_artifacts(config)
    assert inventory.entries == ()
    assert fence is None
    assert artifact.state == "intent"
    result = project_recovery_artifact_metadata(
        snapshot=snapshot,
        inventory=inventory,
        protections=protections,
        pairs=pairs,
        fences=(FenceObservation(request_id, fence),),
    )
    assert result.coverage == "complete"
    assert result.entries == ()
    protection = result.protections[0]
    assert protection.classification == "owned_incomplete"
    assert protection.metadata_state == "intent"
    assert protection.reasons == ("intent_unfenced",)
    assert set(protection.missing_roles) == set(RESOURCE_KINDS)
    assert protection.present_roles == ()
    assert result.pairs[0].classification == "owned_incomplete"
    assert result.pairs[0].reasons == ("intent_unfenced",)


@pytest.mark.unit
def test_should_match_control_counter_constant_and_public_vocabularies() -> None:
    from src.services.system_recovery_control import _MAX_FENCE_COUNTER

    assert _MAX_FENCE_COUNTER == MAX_FENCE_COUNTER
    assert PAIR_STATES == {"incomplete", "active"}
    assert PROTECTION_ARTIFACT_STATES == {"intent", "verified"}
    assert RESOURCE_KINDS == {"database", "logos", "organization_logos", "history_objects"}


# --- A2b-I2-R1 determinism and normalized inventory ------------------------


def _entry_signature(entry: RecoveryArtifactEntry) -> tuple[Any, ...]:
    return (
        entry.role,
        entry.kind,
        entry.token,
        entry.companion,
        entry.newline_alias,
        entry.file_type,
        entry.nlink,
        entry.device,
        entry.inode,
        entry.service_owned,
    )


def _scope_signature(scope: RecoveryArtifactScope) -> tuple[Any, ...]:
    return (tuple(sorted(scope.roles)), scope.status, scope.device, scope.inode)


def _entry_set(entries: tuple[RecoveryArtifactEntry, ...]) -> list[tuple[Any, ...]]:
    return sorted(_entry_signature(entry) for entry in entries)


def _scope_set(scopes: tuple[RecoveryArtifactScope, ...]) -> list[tuple[Any, ...]]:
    return sorted(_scope_signature(scope) for scope in scopes)


def _assert_permutations_equal(
    results: list[RecoveryArtifactMetadataProjection],
) -> RecoveryArtifactMetadataProjection:
    canonical = results[0]
    for result in results[1:]:
        assert result == canonical
        assert result.digest == canonical.digest
    return canonical


SECOND_REQUEST = "e" * 32
SECOND_PAIR = "f" * 32
SECOND_PID = derive_protection_id(
    request_id=SECOND_REQUEST,
    installation_id=INSTALL,
    control_id=CONTROL,
    generation=PRE_GEN,
    counter=3,
)


def _second_artifact() -> ProtectionArtifact:
    return _artifact(protection_id=SECOND_PID, request_id=SECOND_REQUEST, pair_id=SECOND_PAIR)


def _second_pair() -> RetainedPair:
    return _pair(pair_id=SECOND_PAIR, request_id=SECOND_REQUEST, protection_id=SECOND_PID)


def _second_entries() -> tuple[RecoveryArtifactEntry, ...]:
    return tuple(
        _entry(role, token=SECOND_PID, inode=ROLE_INODES[role] + 100)
        for role in ("database", "logos", "organization_logos", "history_objects")
    )


def _two_row_frame() -> dict[str, Any]:
    return _frame(
        inventory=_inventory(entries=(*_entries(), *_second_entries())),
        protections=_prot_page((_artifact(), _second_artifact())),
        pairs=_pair_page((_pair(), _second_pair())),
        fences=(
            FenceObservation(REQUEST, _evidence()),
            FenceObservation(SECOND_REQUEST, _evidence(request_id=SECOND_REQUEST)),
            FenceObservation("9" * 32, None),
        ),
    )


@pytest.mark.unit
def test_should_return_identical_whole_dto_under_two_row_protection_pair_fence_permutations() -> None:
    base = _two_row_frame()
    base_result = _project(base)
    assert base_result.coverage == "complete"
    assert base_result.coverage_reasons == ()
    assert {row.classification for row in base_result.protections} == {"metadata_verified_retained"}
    assert {row.classification for row in base_result.pairs} == {"metadata_verified_retained"}
    assert {row.classification for row in base_result.entries} == {"metadata_verified_retained"}
    assert len(base_result.protections) == 2
    assert len(base_result.pairs) == 2
    assert len(base_result.entries) == 8

    results = [base_result]
    for prot_perm in itertools.permutations(base["protections"].items):
        for pair_perm in itertools.permutations(base["pairs"].items):
            for fence_perm in itertools.permutations(base["fences"]):
                frame = {
                    **base,
                    "protections": replace(base["protections"], items=prot_perm),
                    "pairs": replace(base["pairs"], items=pair_perm),
                    "fences": fence_perm,
                }
                result = _project(frame)
                assert _scope_set(result.inventory.scopes) == _scope_set(base["inventory"].scopes)
                assert _entry_set(result.inventory.entries) == _entry_set(base["inventory"].entries)
                assert result.inventory.digest == base["inventory"].digest
                results.append(result)
    _assert_permutations_equal(results)


@pytest.mark.unit
def test_should_union_all_matching_duplicate_protection_reasons_for_duplicate_entries() -> None:
    rows = (
        _artifact(),
        _artifact(pair_id="e" * 32),
        _artifact(pair_id="f" * 32, manifest_sha256=None),
    )
    results: list[RecoveryArtifactMetadataProjection] = []
    for perm in itertools.permutations(rows):
        frame = _frame(
            protections=_prot_page(perm),
            fences=(FenceObservation(REQUEST, _evidence()),),
        )
        result = _project(frame)
        results.append(result)
        assert result.coverage == "partial"
        assert "metadata_conflict" in result.coverage_reasons
        assert len(result.protections) == 3
        assert all(row.classification == "unknown" for row in result.protections)
        assert all("global_blocked" in row.reasons for row in result.protections)
        assert len(result.entries) == 4
        assert all(entry.classification == "unknown" for entry in result.entries)
        for entry in result.entries:
            assert entry.entry.token == DEFAULT_PID and entry.entry.kind == "protection"
            assert {
                "retained_metadata",
                "pair_missing",
                "metrics_invalid",
                "metadata_conflict",
                "global_blocked",
            } <= set(entry.reasons)
    canonical = _assert_permutations_equal(results)
    assert len(canonical.protections) == 3 and len(canonical.entries) == 4


@pytest.mark.unit
def test_should_union_all_matching_duplicate_protection_reasons_for_duplicate_pairs() -> None:
    alt_gen_b = "6" * 64
    alt_gen_c = "7" * 64
    pid_b = derive_protection_id(
        request_id=REQUEST,
        installation_id=INSTALL,
        control_id=CONTROL,
        generation=alt_gen_b,
        counter=3,
    )
    pid_c = derive_protection_id(
        request_id=REQUEST,
        installation_id=INSTALL,
        control_id=CONTROL,
        generation=alt_gen_c,
        counter=3,
    )
    assert len({DEFAULT_PID, pid_b, pid_c}) == 3
    rows = (
        _artifact(),
        _artifact(protection_id=pid_b, pre_generation=alt_gen_b),
        _artifact(protection_id=pid_c, pre_generation=alt_gen_c, manifest_sha256=None),
    )
    results: list[RecoveryArtifactMetadataProjection] = []
    for perm in itertools.permutations(rows):
        frame = _frame(protections=_prot_page(perm))
        result = _project(frame)
        results.append(result)
        assert result.coverage == "partial"
        assert "metadata_conflict" in result.coverage_reasons
        assert len(result.protections) == 3 and len(result.pairs) == 1 and len(result.entries) == 4
        assert all(row.classification == "unknown" for row in result.protections)
        assert result.pairs[0].classification == "unknown"
        assert {
            "retained_metadata",
            "pair_binding",
            "fence_conflict",
            "metrics_invalid",
            "role_missing",
            "metadata_conflict",
            "global_blocked",
        } <= set(result.pairs[0].reasons)
        assert all(entry.classification == "unknown" for entry in result.entries)
    _assert_permutations_equal(results)


@pytest.mark.unit
def test_should_normalize_inventory_scopes_and_roles_under_small_permutations() -> None:
    merged_roles = ("marker_temp", "database", "logos")
    scopes = (
        RecoveryArtifactScope(merged_roles, "complete", 1, 100),
        RecoveryArtifactScope(("organization_logos",), "complete", 2, 200),
        RecoveryArtifactScope(("history_objects",), "complete", 3, 300),
    )
    entries = (
        _entry("database"),
        _entry("logos", device=1, inode=102),
        _entry("organization_logos"),
        _entry("history_objects"),
    )
    results: list[RecoveryArtifactMetadataProjection] = []
    for scope_perm in itertools.permutations(scopes):
        for role_order in itertools.permutations(merged_roles):
            scopes_perm = tuple(
                replace(scope, roles=role_order) if scope.device == 1 else scope for scope in scope_perm
            )
            frame = _frame(inventory=_inventory(scopes=scopes_perm, entries=entries))
            result = _project(frame)
            results.append(result)
            assert result.coverage == "complete"
            assert result.coverage_reasons == ()
            assert result.protections[0].classification == "metadata_verified_retained"
            assert result.pairs[0].classification == "metadata_verified_retained"
            assert {row.classification for row in result.entries} == {"metadata_verified_retained"}
            assert all(scope.roles == tuple(sorted(scope.roles)) for scope in result.inventory.scopes)
            assert _scope_set(result.inventory.scopes) == _scope_set(scopes)
            assert _entry_set(result.inventory.entries) == _entry_set(entries)
            assert result.inventory.digest == INV_DIGEST
    _assert_permutations_equal(results)


@pytest.mark.unit
def test_should_normalize_inventory_entries_under_small_permutations() -> None:
    entries = (
        _entry("database"),
        _entry("logos"),
        _entry("history_objects"),
    )

    def build(entry_order: tuple[RecoveryArtifactEntry, ...]) -> dict[str, Any]:
        return _frame(
            inventory=_inventory(entries=entry_order),
            pairs=_pair_page((_incomplete_pair(),)),
            fences=(FenceObservation(REQUEST, None),),
        )

    results: list[RecoveryArtifactMetadataProjection] = []
    for entry_order in itertools.permutations(entries):
        result = _project(build(entry_order))
        results.append(result)
        assert result.coverage == "complete"
        assert result.coverage_reasons == ()
        assert len(result.entries) == 3 and len(result.inventory.entries) == 3
        assert _entry_set(result.inventory.entries) == _entry_set(entries)
        assert result.inventory.digest == INV_DIGEST
        assert all(entry.classification == "unknown" for entry in result.entries)
    canonical = _assert_permutations_equal(results)
    assert canonical.inventory.entries == _project(build(entries)).inventory.entries


@pytest.mark.unit
def test_should_normalize_orphan_frame_inventory_and_preserve_unknown_rows() -> None:
    orphan_entries = (
        _entry("marker_temp", kind=None, token="7" * 32, file_type="regular", nlink=1, device=1, inode=883),
        _entry("logos", token="9" * 32, inode=882),
        _entry("database", token="8" * 32, inode=881),
    )
    scopes = (
        RecoveryArtifactScope(("marker_temp", "database"), "complete", 1, 100),
        RecoveryArtifactScope(("organization_logos", "logos"), "complete", 2, 200),
        RecoveryArtifactScope(("history_objects",), "complete", 3, 300),
    )
    role_variants = (
        (("marker_temp", "database"), ("organization_logos", "logos")),
        (("marker_temp", "database"), ("logos", "organization_logos")),
        (("database", "marker_temp"), ("organization_logos", "logos")),
        (("database", "marker_temp"), ("logos", "organization_logos")),
    )
    results: list[RecoveryArtifactMetadataProjection] = []
    for scope_perm in itertools.permutations(scopes):
        for first_roles, second_roles in role_variants:
            scopes_variant = tuple(
                RecoveryArtifactScope(
                    first_roles if scope.device == 1 else second_roles if scope.device == 2 else scope.roles,
                    scope.status,
                    scope.device,
                    scope.inode,
                )
                for scope in scope_perm
            )
            for entry_perm in itertools.permutations(orphan_entries):
                frame = _intent_frame(inventory=_inventory(scopes=scopes_variant, entries=entry_perm))
                result = _project(frame)
                results.append(result)
                assert result.coverage == "complete"
                assert result.coverage_reasons == ()
                assert result.protections[0].classification == "owned_incomplete"
                assert result.protections[0].reasons == ("intent_unfenced",)
                assert result.pairs[0].classification == "owned_incomplete"
                assert result.pairs[0].reasons == ("intent_unfenced",)
                assert len(result.entries) == 3
                assert all(entry.classification == "unknown" for entry in result.entries)
                by_role = {entry.entry.role: entry for entry in result.entries}
                assert by_role["database"].reasons == ("protection_missing",)
                assert by_role["logos"].reasons == ("protection_missing",)
                assert by_role["marker_temp"].reasons == ("kind_unclassified",)
                assert all(scope.roles == tuple(sorted(scope.roles)) for scope in result.inventory.scopes)
                assert _scope_set(result.inventory.scopes) == _scope_set(scopes)
                assert _entry_set(result.inventory.entries) == _entry_set(orphan_entries)
                assert result.inventory.digest == INV_DIGEST
    _assert_permutations_equal(results)


@pytest.mark.unit
def test_should_normalize_conflicting_frame_inventory_under_small_permutations() -> None:
    scopes = (
        RecoveryArtifactScope(("marker_temp", "database"), "complete", 1, 100),
        RecoveryArtifactScope(("organization_logos", "logos"), "complete", 2, 200),
        RecoveryArtifactScope(("database", "history_objects"), "complete", 3, 300),
    )
    conflict_entries = (
        _entry("database"),
        _entry("database"),
        _entry("logos", device=1, inode=ROLE_INODES["database"]),
    )
    pair_rows = (
        _pair(),
        _incomplete_pair(pair_id="6" * 32, request_id="6" * 32),
        _incomplete_pair(pair_id="7" * 32, request_id="7" * 32),
    )
    base_frame = _frame(
        inventory=_inventory(scopes=scopes, entries=conflict_entries),
        pairs=_pair_page(pair_rows),
        fences=(FenceObservation(REQUEST, _evidence()),),
    )
    frames: list[dict[str, Any]] = []
    role_products = tuple(itertools.permutations(scope.roles) for scope in scopes)
    for scope_perm in itertools.permutations(scopes):
        for role_combo in itertools.product(*role_products):
            role_map = dict(zip((scope.device for scope in scopes), role_combo))
            scopes_variant = tuple(
                RecoveryArtifactScope(role_map[scope.device], scope.status, scope.device, scope.inode)
                for scope in scope_perm
            )
            frames.append(
                {
                    **base_frame,
                    "inventory": _inventory(scopes=scopes_variant, entries=conflict_entries),
                }
            )
    for entry_perm in itertools.permutations(conflict_entries):
        frames.append({**base_frame, "inventory": _inventory(scopes=scopes, entries=entry_perm)})
    for pair_perm in itertools.permutations(pair_rows):
        frames.append({**base_frame, "pairs": _pair_page(pair_perm)})
    reversed_scopes = tuple(
        RecoveryArtifactScope(tuple(reversed(scope.roles)), scope.status, scope.device, scope.inode)
        for scope in reversed(scopes)
    )
    frames.append(
        {
            **base_frame,
            "inventory": _inventory(scopes=reversed_scopes, entries=tuple(reversed(conflict_entries))),
            "pairs": _pair_page(tuple(reversed(pair_rows))),
        }
    )
    results: list[RecoveryArtifactMetadataProjection] = []
    for frame in frames:
        result = _project(frame)
        results.append(result)
        assert result.coverage == "partial"
        assert result.coverage_reasons == (
            "fence_unobserved",
            "inode_conflict",
            "inventory_inconsistent",
            "metadata_conflict",
        )
        assert len(result.protections) == 1 and len(result.pairs) == 3 and len(result.entries) == 3
        assert all(row.classification == "unknown" for row in result.protections)
        assert all(row.classification == "unknown" for row in result.pairs)
        assert all(row.classification == "unknown" for row in result.entries)
        assert all("global_blocked" in row.reasons for row in (*result.protections, *result.pairs, *result.entries))
        assert all(scope.roles == tuple(sorted(scope.roles)) for scope in result.inventory.scopes)
        assert _scope_set(result.inventory.scopes) == _scope_set(scopes)
        assert _entry_set(result.inventory.entries) == _entry_set(conflict_entries)
        assert result.inventory.digest == INV_DIGEST
    _assert_permutations_equal(results)


@pytest.mark.unit
def test_should_preserve_caller_inventory_claim_and_idempotent_normalization() -> None:
    claimed_digest = "9" * 64
    original_scopes = (
        RecoveryArtifactScope(("marker_temp", "database"), "complete", 1, 100),
        RecoveryArtifactScope(("organization_logos", "logos"), "complete", 2, 200),
        RecoveryArtifactScope(("history_objects",), "complete", 3, 300),
    )
    original_entries = tuple(reversed(_entries()))
    inventory = _inventory(
        scopes=original_scopes,
        entries=original_entries,
        unknown_reserved_count=7,
        digest=claimed_digest,
    )
    frame = _frame(inventory=inventory)
    caller_scopes = inventory.scopes
    caller_entries = inventory.entries
    caller_scope_roles = tuple(scope.roles for scope in caller_scopes)
    caller_scope_ids = tuple(id(scope) for scope in caller_scopes)
    caller_entry_ids = tuple(id(entry) for entry in caller_entries)
    snapshot_before = (frame["snapshot"], frame["inventory"], frame["protections"], frame["pairs"], frame["fences"])

    first = _project(frame)
    second = _project(frame)
    assert first == second
    assert first.digest == second.digest
    assert frame["snapshot"] == snapshot_before[0]
    assert frame["protections"] == snapshot_before[2]
    assert frame["pairs"] == snapshot_before[3]
    assert frame["fences"] == snapshot_before[4]
    assert frame["inventory"] is inventory
    assert inventory.scopes is caller_scopes and inventory.entries is caller_entries
    assert tuple(id(scope) for scope in inventory.scopes) == caller_scope_ids
    assert tuple(id(entry) for entry in inventory.entries) == caller_entry_ids
    assert tuple(scope.roles for scope in inventory.scopes) == caller_scope_roles
    assert inventory.scopes == original_scopes
    assert inventory.entries == original_entries
    assert inventory.digest == claimed_digest
    assert inventory.unknown_reserved_count == 7

    assert first.inventory is not inventory
    assert first.inventory.scopes is not caller_scopes
    assert first.inventory.entries is not caller_entries
    assert first.inventory.digest == claimed_digest
    assert first.inventory.status == "complete"
    assert first.inventory.unknown_reserved_count == 7
    assert all(scope.roles == tuple(sorted(scope.roles)) for scope in first.inventory.scopes)
    assert _scope_set(first.inventory.scopes) == _scope_set(original_scopes)
    assert _entry_set(first.inventory.entries) == _entry_set(original_entries)
    assert first.coverage == "complete" and first.coverage_reasons == ()

    forward_result = _project(
        _frame(
            inventory=_inventory(
                scopes=_scopes(),
                entries=_entries(),
                unknown_reserved_count=7,
                digest=claimed_digest,
            )
        )
    )
    assert first == forward_result
    replayed = project_recovery_artifact_metadata(
        snapshot=frame["snapshot"],
        inventory=first.inventory,
        protections=frame["protections"],
        pairs=frame["pairs"],
        fences=frame["fences"],
    )
    assert replayed == first
    assert replayed.digest == first.digest

    changed_entries = tuple(
        replace(entry, inode=entry.inode + 1000) if entry.role == "database" else entry for entry in original_entries
    )
    changed_frame = {
        **frame,
        "inventory": _inventory(
            scopes=original_scopes,
            entries=changed_entries,
            unknown_reserved_count=7,
            digest=claimed_digest,
        ),
    }
    changed = _project(changed_frame)
    assert changed != first
    assert changed.digest != first.digest
    assert changed.inventory.digest == claimed_digest
    assert changed.inventory.unknown_reserved_count == 7

    changed_claim = _project(
        _frame(
            inventory=_inventory(
                scopes=original_scopes,
                entries=original_entries,
                unknown_reserved_count=7,
                digest="8" * 64,
            )
        )
    )
    assert changed_claim.inventory.digest == "8" * 64
    assert changed_claim.digest != first.digest
