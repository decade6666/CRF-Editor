"""A2b-I3 coherent bounded control-metadata reader behavior tests."""

from __future__ import annotations

import dataclasses
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, get_type_hints

import pytest

from src.services import system_recovery_control as recovery_control
from src.services import system_recovery_generation as generation
from src.services import system_recovery_types as recovery_types
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_errors import SystemRecoveryError
from src.services.system_recovery_types import (
    MAX_PROJECTION_PAGE,
    MAX_RETENTION_PAIRS,
    MAX_STORED_PAIRS,
    FenceObservation,
    GenerationSnapshot,
    ProtectionArtifactPage,
    RecoveryActor,
    RecoveryArtifactControlMetadata,
    RetainedPair,
    RetainedPairPage,
    TargetAdminProof,
    derive_protection_id,
    recovery_contract_digest,
)
from tests.recovery_control_helpers import (
    FakeClock,
    direct_control_connect,
    make_config,
    prepare_private_dir,
    write_sentinel_db,
)

HISTORY_UNAVAILABLE = "SYSTEM_RECOVERY_HISTORY_UNAVAILABLE"
STORAGE_INVALID = "SYSTEM_RECOVERY_STORAGE_INVALID"
OUTCOME_UNKNOWN = "SYSTEM_RECOVERY_OUTCOME_UNKNOWN"
NOT_FOUND = "SYSTEM_RECOVERY_NOT_FOUND"
NOT_INITIALIZED = "SYSTEM_RECOVERY_NOT_INITIALIZED"
INVALID_INPUT = "SYSTEM_RECOVERY_INVALID_INPUT"
MAX_FENCE_COUNTER = 9223372036854775806
NOW = "2026-12-17T12:00:00Z"


@contextmanager
def _raw(config: Any) -> Iterator[sqlite3.Connection]:
    connection = direct_control_connect(config)
    try:
        yield connection
    finally:
        connection.close()


def _initialized(tmp_path: Path):
    clock = FakeClock()
    config = make_config(tmp_path)
    write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    snapshot = provider.initialize()
    provider.close()
    control = SystemRecoveryControl(config, clock=clock)
    return config, clock, snapshot, control


def _actor(generation_id: str) -> RecoveryActor:
    return RecoveryActor(user_id=1, username="admin", auth_version=3, generation=generation_id)


def _proof() -> TargetAdminProof:
    return TargetAdminProof(
        target_user_id=7,
        target_username="backup-admin",
        verified_at=NOW,
    )


def _publish(control: SystemRecoveryControl, actor: RecoveryActor, *, request_id: str, contract_digest: str = "f" * 64):
    from tests.recovery_lifecycle_helpers import seed_full_set_review_metadata

    seed_full_set_review_metadata(control._config, request_id)
    return control.publish_review(
        actor,
        target_kind="full_set",
        target_id=request_id,
        expected_manifest_sha256="d" * 64,
        compatibility_digest="e" * 64,
        contract_digest=contract_digest,
        proof=_proof(),
    )


def _accept_kwargs(publication: Any, *, request_id: str, contract_digest: str = "f" * 64) -> dict[str, Any]:
    return {
        "request_id": request_id,
        "review_id": publication.review.review_id,
        "token": publication.token,
        "target_kind": "full_set",
        "target_id": request_id,
        "expected_manifest_sha256": "d" * 64,
        "compatibility_digest": "e" * 64,
        "contract_digest": contract_digest,
    }


def _accept(control: SystemRecoveryControl, actor: RecoveryActor, *, request_id: str, contract_digest: str = "f" * 64):
    publication = _publish(control, actor, request_id=request_id, contract_digest=contract_digest)
    return control.accept_request(
        actor, **_accept_kwargs(publication, request_id=request_id, contract_digest=contract_digest)
    )


def _quiescent_request(
    control: SystemRecoveryControl, actor: RecoveryActor, request_id: str, *, contract_digest: str = "f" * 64
):
    accepted = _accept(control, actor, request_id=request_id, contract_digest=contract_digest)
    for phase in ("admission_closed", "quiescent"):
        control.transition_request(request_id, to_phase=phase)
    return accepted


def _aborted_pair_request(
    control: SystemRecoveryControl, actor: RecoveryActor, request_id: str, *, contract_digest: str = "f" * 64
):
    _accept(control, actor, request_id=request_id, contract_digest=contract_digest)
    pair = control.record_retained_pair(request_id)
    control.transition_request(request_id, to_phase="aborted_before_switch")
    return pair


def _intent_and_abort(
    control: SystemRecoveryControl, actor: RecoveryActor, request_id: str, *, contract_digest: str = "f" * 64
):
    _quiescent_request(control, actor, request_id, contract_digest=contract_digest)
    artifact = control.register_protection_intent(request_id)
    control.transition_request(request_id, to_phase="aborted_before_switch")
    return artifact


def _plan(kind: str, plan_id: str) -> recovery_types.ActivationPlanDescriptor:
    return recovery_types.ActivationPlanDescriptor(
        plan_kind=kind,
        plan_id=plan_id,
        plan_sha256="a" * 64,
        byte_length=1024,
        binding_digest="b" * 64,
    )


def _stage_request(control: SystemRecoveryControl, actor: RecoveryActor, request_id: str) -> None:
    _accept(control, actor, request_id=request_id)
    for phase in ("admission_closed", "quiescent", "protection_verified", "staged_verified"):
        control.transition_request(request_id, to_phase=phase)
    control.record_activation_plan(request_id, _plan("target", "a" * 24 + request_id[:8]))
    control.record_activation_plan(request_id, _plan("rollback", "b" * 24 + request_id[:8]))


def _fence_with_provider(config: Any, clock: Any, request_id: str) -> GenerationSnapshot:
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    try:
        provider.load()
        return provider.fence(request_id=request_id)
    finally:
        provider.close()


def _complete_request(control: SystemRecoveryControl, request_id: str) -> None:
    for phase in ("switching", "verifying", "completed"):
        control.transition_request(request_id, to_phase=phase)


def _protection_id(snapshot: GenerationSnapshot, request_id: str) -> str:
    return derive_protection_id(
        request_id=request_id,
        installation_id=snapshot.installation_id,
        control_id=snapshot.control_id,
        generation=snapshot.generation,
        counter=snapshot.counter,
    )


def _schema_rows(config: Any) -> list[tuple]:
    with _raw(config) as raw:
        rows = raw.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name")
        return [tuple(row) for row in rows]


def _insert_valid_pair_row(
    config: Any, snapshot: GenerationSnapshot, *, request_id: str, pair_id: str, with_artifact: bool = False
) -> None:
    with _raw(config) as raw:
        columns = [row[1] for row in raw.execute("PRAGMA table_info(recovery_request)")]
        template = dict(
            zip(
                columns,
                raw.execute("SELECT * FROM recovery_request ORDER BY request_id LIMIT 1").fetchone(),
                strict=True,
            )
        )
        row = dict(template, request_id=request_id, phase="aborted_before_switch", outcome="aborted_before_switch")
        placeholders = ",".join("?" for _ in columns)
        raw.execute(
            f"INSERT INTO recovery_request({','.join(columns)}) VALUES({placeholders})",
            [row[column] for column in columns],
        )
        raw.execute(
            "INSERT INTO recovery_retained_pair(pair_id,request_id,state,protection_id,"
            "old_generation_id,created_at,activated_at) VALUES(?,?,'incomplete',NULL,NULL,?,NULL)",
            (pair_id, request_id, NOW),
        )
        if with_artifact:
            protection_id = derive_protection_id(
                request_id=request_id,
                installation_id=snapshot.installation_id,
                control_id=snapshot.control_id,
                generation=snapshot.generation,
                counter=0,
            )
            raw.execute(
                "INSERT INTO recovery_protection_artifact(protection_id,request_id,pair_id,state,"
                "installation_id,control_id,pre_counter,pre_generation,manifest_sha256,"
                "database_bytes,file_count,total_bytes,stored_bytes,created_at,verified_at)"
                " VALUES(?,?,?,'intent',?,?,?,?,NULL,NULL,NULL,NULL,NULL,?,NULL)",
                (
                    protection_id,
                    request_id,
                    pair_id,
                    snapshot.installation_id,
                    snapshot.control_id,
                    0,
                    snapshot.generation,
                    NOW,
                ),
            )


@contextmanager
def _connect_spy(monkeypatch: pytest.MonkeyPatch, target: Any = None) -> Iterator[list[bool]]:
    calls: list[bool] = []
    real_connect = SystemRecoveryControl._connect

    def capture(self: SystemRecoveryControl, *, write: bool):
        if target is None or self is target:
            calls.append(write)
        return real_connect(self, write=write)

    monkeypatch.setattr(SystemRecoveryControl, "_connect", capture)
    try:
        yield calls
    finally:
        monkeypatch.setattr(SystemRecoveryControl, "_connect", real_connect)


@contextmanager
def _tracked(monkeypatch: pytest.MonkeyPatch, handler: Any) -> Iterator[None]:
    real_connect = recovery_control.sqlite3.connect

    def capture(*args, **kwargs):
        return handler(real_connect(*args, **kwargs))

    monkeypatch.setattr(recovery_control.sqlite3, "connect", capture)
    try:
        yield
    finally:
        monkeypatch.setattr(recovery_control.sqlite3, "connect", real_connect)


class _TrackedConnection:
    """Minimal proxy that intercepts execute calls while preserving SQLite behavior."""

    def __init__(self, inner: sqlite3.Connection, intercept: Any) -> None:
        object.__setattr__(self, "_inner", inner)
        object.__setattr__(self, "_intercept", intercept)

    def execute(self, sql: str, *args, **kwargs):
        replacement = self._intercept(sql, args, kwargs)
        if replacement is not None:
            return replacement
        return self._inner.execute(sql, *args, **kwargs)

    def __getattr__(self, name: str):
        return getattr(self._inner, name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self._inner, name, value)


class _ShortRows:
    def fetchall(self) -> list:
        return []


# --- DTO / basic shape ------------------------------------------------------


def test_should_expose_plain_frozen_five_field_control_metadata_dto() -> None:
    assert dataclasses.is_dataclass(RecoveryArtifactControlMetadata)
    assert RecoveryArtifactControlMetadata.__dataclass_params__.frozen is True
    fields = dataclasses.fields(RecoveryArtifactControlMetadata)
    assert [field.name for field in fields] == [
        "snapshot",
        "registry_present",
        "protections",
        "pairs",
        "fences",
    ]
    for field in fields:
        assert field.default is dataclasses.MISSING
        assert field.default_factory is dataclasses.MISSING
    hints = get_type_hints(RecoveryArtifactControlMetadata)
    assert hints == {
        "snapshot": GenerationSnapshot,
        "registry_present": bool,
        "protections": ProtectionArtifactPage,
        "pairs": RetainedPairPage,
        "fences": tuple[FenceObservation, ...],
    }
    snapshot = GenerationSnapshot("1" * 32, "2" * 32, 0, "3" * 64)
    bundle = RecoveryArtifactControlMetadata(
        snapshot=snapshot,
        registry_present=False,
        protections=ProtectionArtifactPage((), 0, MAX_PROJECTION_PAGE),
        pairs=RetainedPairPage((), 0, MAX_PROJECTION_PAGE),
        fences=(),
    )
    assert bundle.snapshot == snapshot
    assert bundle.registry_present is False
    with pytest.raises(dataclasses.FrozenInstanceError):
        bundle.registry_present = True  # type: ignore[misc]


# --- single read transaction / absent vs present-empty ---------------------


@pytest.mark.integration
def test_should_read_fresh_empty_control_metadata_in_one_read_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    schema_before = _schema_rows(config)
    with _connect_spy(monkeypatch) as calls:
        result = control.read_artifact_metadata()
    assert calls == [False]
    assert result == RecoveryArtifactControlMetadata(
        snapshot=snapshot,
        registry_present=False,
        protections=ProtectionArtifactPage((), 0, MAX_PROJECTION_PAGE),
        pairs=RetainedPairPage((), 0, MAX_PROJECTION_PAGE),
        fences=(),
    )
    assert _schema_rows(config) == schema_before
    control.close()


@pytest.mark.integration
def test_should_issue_one_read_transaction_and_select_only_statements(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = "2" * 32
    _quiescent_request(control, actor, request_id)
    control.register_protection_intent(request_id)
    statements: list[str] = []
    real_connect = recovery_control.sqlite3.connect

    def capture(database, *args, **kwargs):
        connection = real_connect(database, *args, **kwargs)
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(recovery_control.sqlite3, "connect", capture)
    result = control.read_artifact_metadata()
    assert result.registry_present is True
    assert result.protections.total == 1 and result.pairs.total == 1
    upper = [statement.strip().rstrip(";").upper() for statement in statements if statement.strip()]
    assert upper.count("BEGIN") == 1
    assert upper.count("COMMIT") == 1
    data = [
        statement
        for statement in upper
        if statement and not statement.startswith(("PRAGMA", "BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT", "RELEASE"))
    ]
    assert data and all(statement.startswith("SELECT") for statement in data)
    control.close()


@pytest.mark.integration
def test_should_treat_present_registry_with_empty_rows_as_present_empty(
    tmp_path: Path,
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = "3" * 32
    _quiescent_request(control, actor, request_id)
    control.register_protection_intent(request_id)
    with _raw(config) as raw:
        raw.execute("DELETE FROM recovery_protection_artifact")
    after_artifact_delete = control.read_artifact_metadata()
    assert after_artifact_delete.registry_present is True
    assert after_artifact_delete.protections == ProtectionArtifactPage((), 0, MAX_PROJECTION_PAGE)
    assert after_artifact_delete.pairs.total == 1
    assert after_artifact_delete.fences == (FenceObservation(request_id=request_id, evidence=None),)
    with _raw(config) as raw:
        raw.execute("DELETE FROM recovery_retained_pair")
    present_empty = control.read_artifact_metadata()
    assert present_empty.registry_present is True
    assert present_empty.protections == ProtectionArtifactPage((), 0, MAX_PROJECTION_PAGE)
    assert present_empty.pairs == RetainedPairPage((), 0, MAX_PROJECTION_PAGE)
    assert present_empty.fences == ()
    control.close()


@pytest.mark.integration
def test_should_include_orphan_pair_request_in_fence_union_when_registry_absent(
    tmp_path: Path,
) -> None:
    _config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    pair_request = "4" * 32
    pair = _aborted_pair_request(control, actor, pair_request)
    result = control.read_artifact_metadata()
    assert result.registry_present is False
    assert result.protections == ProtectionArtifactPage((), 0, MAX_PROJECTION_PAGE)
    assert result.pairs == RetainedPairPage((pair,), 1, MAX_PROJECTION_PAGE)
    assert result.fences == (FenceObservation(request_id=pair_request, evidence=None),)
    control.close()


@pytest.mark.integration
def test_should_preserve_all_protection_pair_rows_and_sorted_fence_union(
    tmp_path: Path,
) -> None:
    _config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    first_protection = "f" * 32
    _quiescent_request(control, actor, first_protection)
    first_artifact = control.register_protection_intent(first_protection)
    control.transition_request(first_protection, to_phase="aborted_before_switch")
    clock.advance(5)
    second_protection = "1" * 32
    second_artifact = _intent_and_abort(control, actor, second_protection)
    clock.advance(5)
    third_pair = _aborted_pair_request(control, actor, "5" * 32)
    result = control.read_artifact_metadata()
    assert result.registry_present is True
    assert result.protections.total == 2
    assert [item.protection_id for item in result.protections.items] == [
        first_artifact.protection_id,
        second_artifact.protection_id,
    ]
    assert result.pairs.total == 3
    expected_pairs = sorted(
        [
            (first_artifact.created_at, first_artifact.pair_id),
            (second_artifact.created_at, second_artifact.pair_id),
            (third_pair.created_at, third_pair.pair_id),
        ]
    )
    assert [(item.created_at, item.pair_id) for item in result.pairs.items] == expected_pairs
    assert [item.pair_id for item in result.pairs.items] == [
        first_artifact.pair_id,
        second_artifact.pair_id,
        third_pair.pair_id,
    ]
    assert [observation.request_id for observation in result.fences] == sorted(
        [first_protection, second_protection, "5" * 32]
    )
    assert all(observation.evidence is None for observation in result.fences)
    controls = {item.pair_id for item in result.pairs.items}
    assert controls == {first_artifact.pair_id, second_artifact.pair_id, third_pair.pair_id}
    control.close()


@pytest.mark.integration
def test_should_return_intent_pair_none_and_match_public_fence_getter(
    tmp_path: Path,
) -> None:
    _config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = "6" * 32
    _quiescent_request(control, actor, request_id)
    intent = control.register_protection_intent(request_id)
    assert intent.state == "intent"
    result = control.read_artifact_metadata()
    assert result.snapshot == snapshot
    assert result.protections.items == (intent,)
    assert result.pairs.total == 1 and result.pairs.items[0].request_id == request_id
    assert result.fences == (FenceObservation(request_id=request_id, evidence=None),)
    assert control.get_request_fence(request_id) is None
    assert control.get_protection_artifact(request_id) == intent
    control.close()


@pytest.mark.integration
def test_should_expose_historical_committed_fence_evidence_through_metadata_reader(
    tmp_path: Path,
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = "7" * 32
    _accept(control, actor, request_id=request_id)
    for phase in ("admission_closed", "quiescent"):
        control.transition_request(request_id, to_phase=phase)
    intent = control.register_protection_intent(request_id)
    control.complete_protection(
        request_id,
        protection_id=intent.protection_id,
        manifest_sha256="9" * 64,
        database_bytes=1024,
        file_count=2,
        total_bytes=4096,
        stored_bytes=4608,
    )
    control.transition_request(request_id, to_phase="staged_verified")
    control.record_activation_plan(request_id, _plan("target", "c" * 24 + request_id[:8]))
    control.record_activation_plan(request_id, _plan("rollback", "d" * 24 + request_id[:8]))
    fenced = _fence_with_provider(config, clock, request_id)
    _complete_request(control, request_id)
    result = control.read_artifact_metadata()
    evidence = control.get_request_fence(request_id)
    assert evidence is not None
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    try:
        provider.load()
        provider_snapshot = provider.snapshot()
    finally:
        provider.close()
    assert result.snapshot == provider_snapshot
    assert result.snapshot.counter == 1
    assert result.snapshot.generation == fenced.generation
    assert result.protections.total == 1 and result.protections.items[0].state == "verified"
    assert result.pairs.total == 1 and result.pairs.items[0].state == "incomplete"
    assert result.fences == (FenceObservation(request_id=request_id, evidence=evidence),)
    assert evidence.pre_generation == snapshot.generation
    assert evidence.post_generation == fenced.generation
    control.close()


# --- global prepared state / counter bounds --------------------------------


@pytest.mark.integration
def test_should_refuse_none_owner_and_unreferenced_owner_prepared_generation(
    tmp_path: Path,
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    control.prepare_generation_fence(request_id=None)
    with pytest.raises(SystemRecoveryError) as none_owner:
        control.read_artifact_metadata()
    assert none_owner.value.code == OUTCOME_UNKNOWN
    control.abort_generation_fence()
    control.prepare_generation_fence(request_id=None)
    with _raw(config) as raw:
        raw.execute("UPDATE recovery_generation SET prepared_request_id = ? WHERE id = 1", ("8" * 32,))
    with pytest.raises(SystemRecoveryError) as unreferenced:
        control.read_artifact_metadata()
    assert unreferenced.value.code == OUTCOME_UNKNOWN
    with _raw(config) as raw:
        raw.execute(
            "UPDATE recovery_generation SET prepared_generation = NULL, prepared_counter = NULL,"
            " prepared_at = NULL, prepared_request_id = NULL WHERE id = 1"
        )
    assert control.read_artifact_metadata().snapshot == snapshot
    control.close()


@pytest.mark.integration
def test_should_refuse_own_pending_prepared_request_and_keep_public_getter_outcome_unknown(
    tmp_path: Path,
) -> None:
    _config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = "a" * 32
    _stage_request(control, actor, request_id)
    control.prepare_generation_fence(request_id=request_id)
    with pytest.raises(SystemRecoveryError) as pending:
        control.read_artifact_metadata()
    assert pending.value.code == OUTCOME_UNKNOWN
    with pytest.raises(SystemRecoveryError) as getter_pending:
        control.get_request_fence(request_id)
    assert getter_pending.value.code == OUTCOME_UNKNOWN
    control.close()


@pytest.mark.integration
@pytest.mark.parametrize(
    "prepared_generation,prepared_counter,prepared_at",
    [
        ("e" * 64, 7, NOW),
        ("NOTHEX", 1, NOW),
        ("e" * 64, 1, "not-a-time"),
    ],
)
def test_should_refuse_malformed_prepared_tuple_as_storage_invalid(
    tmp_path: Path,
    prepared_generation: str,
    prepared_counter: int,
    prepared_at: str,
) -> None:
    config, _clock, _snapshot, control = _initialized(tmp_path)
    with _raw(config) as raw:
        raw.execute(
            "UPDATE recovery_generation SET prepared_generation = ?, prepared_counter = ?,"
            " prepared_at = ?, prepared_request_id = NULL WHERE id = 1",
            (prepared_generation, prepared_counter, prepared_at),
        )
    with pytest.raises(SystemRecoveryError) as malformed:
        control.read_artifact_metadata()
    assert malformed.value.code == STORAGE_INVALID
    control.close()


@pytest.mark.integration
def test_should_accept_maximum_active_counter_without_references_and_refuse_overbound(
    tmp_path: Path,
) -> None:
    config, _clock, _snapshot, control = _initialized(tmp_path)
    with _raw(config) as raw:
        raw.execute("UPDATE recovery_generation SET active_counter = ? WHERE id = 1", (MAX_FENCE_COUNTER,))
    result = control.read_artifact_metadata()
    assert result.snapshot.counter == MAX_FENCE_COUNTER
    assert result.registry_present is False
    assert result.protections == ProtectionArtifactPage((), 0, MAX_PROJECTION_PAGE)
    assert result.pairs == RetainedPairPage((), 0, MAX_PROJECTION_PAGE)
    assert result.fences == ()
    with _raw(config) as raw:
        raw.execute("UPDATE recovery_generation SET active_counter = ? WHERE id = 1", (MAX_FENCE_COUNTER + 1,))
    with pytest.raises(SystemRecoveryError) as overbound:
        control.read_artifact_metadata()
    assert overbound.value.code == STORAGE_INVALID
    control.close()


# --- pairs / artifacts cap, links, malformed rows --------------------------


@pytest.mark.integration
def test_should_cap_stored_retained_pairs_at_five_independently_when_registry_absent(
    tmp_path: Path,
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    pairs = []
    for index in range(1, MAX_STORED_PAIRS + 1):
        request_id = f"{index:032x}"
        digest = recovery_contract_digest(pairs[0].pair_id) if len(pairs) == MAX_RETENTION_PAIRS else "f" * 64
        pairs.append(_aborted_pair_request(control, actor, request_id, contract_digest=digest))
    full = control.read_artifact_metadata()
    assert full.registry_present is False
    assert full.pairs.total == MAX_STORED_PAIRS
    assert len(full.pairs.items) == MAX_STORED_PAIRS
    assert len(full.fences) == MAX_STORED_PAIRS
    _insert_valid_pair_row(config, snapshot, request_id="f" * 31 + "a", pair_id="f" * 32)
    with pytest.raises(SystemRecoveryError) as over_cap:
        control.read_artifact_metadata()
    assert over_cap.value.code == STORAGE_INVALID
    control.close()


@pytest.mark.integration
def test_should_cap_protection_artifacts_at_five_and_fail_closed_over_cap(
    tmp_path: Path,
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    artifacts = []
    for index in range(1, MAX_STORED_PAIRS + 1):
        request_id = f"{index:032x}"
        digest = recovery_contract_digest(artifacts[0].pair_id) if len(artifacts) == MAX_RETENTION_PAIRS else "f" * 64
        artifacts.append(_intent_and_abort(control, actor, request_id, contract_digest=digest))
    full = control.read_artifact_metadata()
    assert full.registry_present is True
    assert full.protections.total == MAX_STORED_PAIRS
    assert full.pairs.total == MAX_STORED_PAIRS
    _insert_valid_pair_row(config, snapshot, request_id="e" * 31 + "0", pair_id="e" * 31 + "1", with_artifact=True)
    with pytest.raises(SystemRecoveryError) as artifact_over_cap:
        control.read_artifact_metadata()
    assert artifact_over_cap.value.code == STORAGE_INVALID
    control.close()


@pytest.mark.integration
def test_should_fail_closed_over_present_pair_cap(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    artifacts = []
    for index in range(1, MAX_STORED_PAIRS + 1):
        request_id = f"{index:032x}"
        digest = recovery_contract_digest(artifacts[0].pair_id) if len(artifacts) == MAX_RETENTION_PAIRS else "f" * 64
        artifacts.append(_intent_and_abort(control, actor, request_id, contract_digest=digest))
    _insert_valid_pair_row(config, snapshot, request_id="f" * 31 + "b", pair_id="f" * 32)
    with pytest.raises(SystemRecoveryError) as pair_over_cap:
        control.read_artifact_metadata()
    assert pair_over_cap.value.code == STORAGE_INVALID
    control.close()


@pytest.mark.integration
def test_should_reject_dangling_pair_request_artifact_pair_and_artifact_request(
    tmp_path: Path,
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    pair_request = "b" * 32
    pair = _aborted_pair_request(control, actor, pair_request)
    with _raw(config) as raw:
        raw.execute(
            "UPDATE recovery_retained_pair SET request_id = ? WHERE pair_id = ?",
            ("d" * 32, pair.pair_id),
        )
    with pytest.raises(SystemRecoveryError) as dangling_pair:
        control.read_artifact_metadata()
    assert dangling_pair.value.code == STORAGE_INVALID

    config2, _clock2, snapshot2, control2 = _initialized(tmp_path / "second")
    actor2 = _actor(snapshot2.generation)
    request_id = "c" * 32
    _quiescent_request(control2, actor2, request_id)
    artifact = control2.register_protection_intent(request_id)
    with _raw(config2) as raw:
        raw.execute("PRAGMA foreign_keys = OFF")
        raw.execute("DELETE FROM recovery_retained_pair WHERE pair_id = ?", (artifact.pair_id,))
        raw.execute("PRAGMA foreign_keys = ON")
    with pytest.raises(SystemRecoveryError) as dangling_artifact_pair:
        control2.read_artifact_metadata()
    assert dangling_artifact_pair.value.code == STORAGE_INVALID
    control2.close()

    config3, _clock3, snapshot3, control3 = _initialized(tmp_path / "third")
    actor3 = _actor(snapshot3.generation)
    request3 = "e" * 32
    _quiescent_request(control3, actor3, request3)
    control3.register_protection_intent(request3)
    with _raw(config3) as raw:
        raw.execute("PRAGMA foreign_keys = OFF")
        raw.execute("DELETE FROM recovery_request WHERE request_id = ?", (request3,))
        raw.execute("PRAGMA foreign_keys = ON")
    with pytest.raises(SystemRecoveryError) as dangling_artifact_request:
        control3.read_artifact_metadata()
    assert dangling_artifact_request.value.code == STORAGE_INVALID
    control3.close()
    control.close()


@pytest.mark.integration
@pytest.mark.parametrize(
    "update_sql,params",
    [
        ("UPDATE recovery_retained_pair SET pair_id = 'NOTHEX' WHERE pair_id = ?", None),
        ("UPDATE recovery_retained_pair SET request_id = 'NOTHEX' WHERE pair_id = ?", None),
        ("UPDATE recovery_retained_pair SET created_at = 'bad-time' WHERE pair_id = ?", None),
        ("UPDATE recovery_retained_pair SET state = 'active' WHERE pair_id = ?", None),
        (
            (
                "UPDATE recovery_retained_pair SET state = 'active', protection_id = 'BAD',"
                " old_generation_id = 'BAD', activated_at = ? WHERE pair_id = ?"
            ),
            NOW,
        ),
    ],
)
def test_should_reject_malformed_pair_shapes_as_storage_invalid(tmp_path: Path, update_sql: str, params: Any) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    pair = _aborted_pair_request(control, actor, "f" * 31 + "0")
    with _raw(config) as raw:
        raw.execute("PRAGMA ignore_check_constraints = ON")
        if params is None:
            raw.execute(update_sql, (pair.pair_id,))
        else:
            raw.execute(update_sql, (params, pair.pair_id))
        raw.execute("PRAGMA ignore_check_constraints = OFF")
    with pytest.raises(SystemRecoveryError) as malformed:
        control.read_artifact_metadata()
    assert malformed.value.code == STORAGE_INVALID
    control.close()


@pytest.mark.integration
def test_should_reject_corrupt_registry_schema_without_healing(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = "1" * 31 + "1"
    _quiescent_request(control, actor, request_id)
    control.register_protection_intent(request_id)
    with _raw(config) as raw:
        raw.execute("DROP TABLE recovery_protection_artifact")
        raw.execute("CREATE VIEW recovery_protection_artifact AS SELECT 1 AS synthetic")
    schema_before = _schema_rows(config)
    with pytest.raises(SystemRecoveryError) as corrupt:
        control.read_artifact_metadata()
    assert corrupt.value.code == STORAGE_INVALID
    assert _schema_rows(config) == schema_before
    control.close()


@pytest.mark.integration
def test_should_refuse_pair_count_and_row_count_mismatch_via_fault_injection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    _aborted_pair_request(control, actor, "1" * 31 + "2")

    def intercept(sql: str, _args: Any, _kwargs: Any) -> Any:
        if "FROM recovery_retained_pair ORDER BY created_at, pair_id LIMIT" in sql:
            return _ShortRows()
        return None

    with (
        _tracked(monkeypatch, lambda connection: _TrackedConnection(connection, intercept)),
        pytest.raises(SystemRecoveryError) as mismatch,
    ):
        control.read_artifact_metadata()
    assert mismatch.value.code == STORAGE_INVALID
    control.close()


@pytest.mark.integration
def test_should_validate_request_ids_before_sorting_in_fence_collector_helper(
    tmp_path: Path,
) -> None:
    _config, _clock, _snapshot, control = _initialized(tmp_path)
    malformed_pair = RetainedPair(
        pair_id="d" * 32,
        request_id="NOTHEX",
        state="incomplete",
        protection_id=None,
        old_generation_id=None,
        created_at=NOW,
        activated_at=None,
    )
    with control._connect(write=False) as connection, pytest.raises(SystemRecoveryError) as malformed:
        control._artifact_metadata_fences_in(connection, (), (malformed_pair,))
    assert malformed.value.code == STORAGE_INVALID
    malformed_artifact = recovery_types.ProtectionArtifact(
        protection_id="e" * 32,
        request_id="NOTHEX",
        pair_id="d" * 32,
        state="intent",
        installation_id="a" * 32,
        control_id="b" * 32,
        pre_counter=0,
        pre_generation="1" * 64,
        manifest_sha256=None,
        database_bytes=None,
        file_count=None,
        total_bytes=None,
        stored_bytes=None,
        created_at=NOW,
        verified_at=None,
    )
    with control._connect(write=False) as connection, pytest.raises(SystemRecoveryError) as bad_artifact:
        control._artifact_metadata_fences_in(connection, (malformed_artifact,), ())
    assert bad_artifact.value.code == STORAGE_INVALID
    missing_request_pair = RetainedPair(
        pair_id="d" * 32,
        request_id="e" * 32,
        state="incomplete",
        protection_id=None,
        old_generation_id=None,
        created_at=NOW,
        activated_at=None,
    )
    with control._connect(write=False) as connection, pytest.raises(SystemRecoveryError) as missing_request:
        control._artifact_metadata_fences_in(connection, (), (missing_request_pair,))
    assert missing_request.value.code == STORAGE_INVALID
    control.close()


# --- bounded history / fence helper errors ---------------------------------


@pytest.mark.integration
def test_should_accept_hundred_journal_rows_refuse_one_hundred_one_but_keep_legacy_getter(
    tmp_path: Path,
) -> None:
    _config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = "1" * 31 + "3"
    _quiescent_request(control, actor, request_id)
    control.register_protection_intent(request_id)
    for _ in range(96):
        control.append_journal(request_id, "protection_started")
    page = control.list_journal(request_id, limit=100)
    assert page.total == 100
    result = control.read_artifact_metadata()
    assert result.fences == (FenceObservation(request_id=request_id, evidence=None),)
    assert control.get_request_fence(request_id) is None
    control.append_journal(request_id, "protection_started")
    assert control.list_journal(request_id, limit=100).total == 101
    with pytest.raises(SystemRecoveryError) as too_long:
        control.read_artifact_metadata()
    assert too_long.value.code == HISTORY_UNAVAILABLE
    assert control.get_request_fence(request_id) is None
    assert control.get_request_fence(request_id) is None
    control.close()


@pytest.mark.integration
def test_should_propagate_fence_helper_history_and_storage_errors_not_none(
    tmp_path: Path,
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = "1" * 31 + "4"
    _quiescent_request(control, actor, request_id)
    artifact = control.register_protection_intent(request_id)
    with _raw(config) as raw:
        raw.execute("UPDATE recovery_request SET phase = 'not-a-phase' WHERE request_id = ?", (request_id,))
    with pytest.raises(SystemRecoveryError) as bad_phase:
        control.read_artifact_metadata()
    assert bad_phase.value.code == HISTORY_UNAVAILABLE
    with _raw(config) as raw:
        raw.execute("UPDATE recovery_request SET phase = 'quiescent' WHERE request_id = ?", (request_id,))
        raw.execute(
            "INSERT INTO recovery_request_fence(request_id,installation_id,control_id,pre_counter,"
            "pre_generation,post_counter,post_generation,committed_at) VALUES(?,?,?,?,?,?,?,?)",
            (
                request_id,
                snapshot.installation_id,
                snapshot.control_id,
                0,
                snapshot.generation,
                1,
                "9" * 64,
                NOW,
            ),
        )
    with pytest.raises(SystemRecoveryError) as inconsistent_pre:
        control.read_artifact_metadata()
    assert inconsistent_pre.value.code == STORAGE_INVALID
    assert control.get_protection_artifact(request_id) == artifact
    control.close()


# --- closed / missing control / determinism / commit failure ---------------


@pytest.mark.integration
def test_should_refuse_missing_root_and_control_file_without_create_and_keep_closed_refusal(
    tmp_path: Path,
) -> None:
    clock = FakeClock()
    config = make_config(tmp_path)
    write_sentinel_db(config)
    control = SystemRecoveryControl(config, clock=clock)
    root = Path(config.system_backup_root)
    assert not root.exists()
    with pytest.raises(SystemRecoveryError) as missing_root:
        control.read_artifact_metadata()
    assert missing_root.value.code == STORAGE_INVALID
    assert not root.exists()
    prepare_private_dir(root)
    assert list(root.iterdir()) == []
    with pytest.raises(SystemRecoveryError) as missing_file:
        control.read_artifact_metadata()
    assert missing_file.value.code == STORAGE_INVALID
    assert list(root.iterdir()) == []
    pin_calls: list[Any] = []
    real_pinned = recovery_control.storage.pinned_control_database

    def spy_pinned(*args: Any, **kwargs: Any):
        pin_calls.append((args, kwargs))
        return real_pinned(*args, **kwargs)

    control.close()
    recovery_control.storage.pinned_control_database = spy_pinned
    try:
        with pytest.raises(SystemRecoveryError) as closed:
            control.read_artifact_metadata()
    finally:
        recovery_control.storage.pinned_control_database = real_pinned
    assert closed.value.code == STORAGE_INVALID
    assert pin_calls == []


@pytest.mark.integration
def test_should_keep_repeated_reads_deterministic_and_propagate_commit_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _config, _clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    request_id = "1" * 31 + "5"
    _quiescent_request(control, actor, request_id)
    control.register_protection_intent(request_id)
    first = control.read_artifact_metadata()
    second = control.read_artifact_metadata()
    assert first == second
    real_commit = recovery_control._commit

    def fail_commit(connection: sqlite3.Connection) -> None:
        raise sqlite3.OperationalError("synthetic commit failure")

    monkeypatch.setattr(recovery_control, "_commit", fail_commit)
    with pytest.raises(SystemRecoveryError) as commit_failure:
        control.read_artifact_metadata()
    assert commit_failure.value.code == OUTCOME_UNKNOWN
    monkeypatch.setattr(recovery_control, "_commit", real_commit)
    assert control.read_artifact_metadata() == first
    control.close()


# --- real two-connection WAL snapshot interleaving -------------------------


@pytest.mark.integration
def test_should_keep_old_snapshot_across_concurrent_wal_writer_and_see_new_state_next_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    actor = _actor(snapshot.generation)
    first_request = "1" * 31 + "6"
    _accept(control, actor, request_id=first_request)
    for phase in ("admission_closed", "quiescent"):
        control.transition_request(first_request, to_phase=phase)
    first_intent = control.register_protection_intent(first_request)
    control.complete_protection(
        first_request,
        protection_id=first_intent.protection_id,
        manifest_sha256="9" * 64,
        database_bytes=1024,
        file_count=2,
        total_bytes=4096,
        stored_bytes=4608,
    )
    control.transition_request(first_request, to_phase="staged_verified")
    control.record_activation_plan(first_request, _plan("target", "e" * 24 + first_request[:8]))
    control.record_activation_plan(first_request, _plan("rollback", "f" * 24 + first_request[:8]))
    fenced = _fence_with_provider(config, clock, first_request)
    _complete_request(control, first_request)
    old_bundle = control.read_artifact_metadata()
    assert old_bundle.snapshot.generation == fenced.generation
    assert old_bundle.registry_present is True
    assert old_bundle.protections.total == 1
    assert old_bundle.pairs.total == 1
    assert len(old_bundle.fences) == 1 and old_bundle.fences[0].evidence is not None
    second_control = SystemRecoveryControl(config, clock=clock)
    second_request = "1" * 31 + "7"
    second_actor = _actor(fenced.generation)
    real_registry = SystemRecoveryControl._protection_registry_in
    state = {"done": False, "errors": []}

    def publish_second() -> None:
        try:
            _quiescent_request(second_control, second_actor, second_request)
            second_control.register_protection_intent(second_request)
        except SystemRecoveryError as exc:  # pragma: no cover - asserted below
            state["errors"].append(exc)

    def wrapped_registry(self: SystemRecoveryControl, connection: sqlite3.Connection, install_row: sqlite3.Row):
        result = real_registry(self, connection, install_row)
        if self is control and not state["done"]:
            state["done"] = True
            publisher = threading.Thread(target=publish_second)
            publisher.start()
            publisher.join(timeout=10.0)
            assert not publisher.is_alive()
        return result

    monkeypatch.setattr(SystemRecoveryControl, "_protection_registry_in", wrapped_registry)
    try:
        with _connect_spy(monkeypatch, target=control) as calls:
            current = control.read_artifact_metadata()
    finally:
        monkeypatch.setattr(SystemRecoveryControl, "_protection_registry_in", real_registry)
    assert state["done"] is True
    assert state["errors"] == []
    assert calls == [False]
    assert current == old_bundle
    assert current.snapshot == old_bundle.snapshot
    assert current.protections.items == old_bundle.protections.items
    assert current.pairs.items == old_bundle.pairs.items
    assert current.fences == old_bundle.fences
    second_control.close()
    next_bundle = control.read_artifact_metadata()
    assert next_bundle.snapshot == old_bundle.snapshot
    assert next_bundle.registry_present is True
    assert next_bundle.protections.total == 2
    assert next_bundle.pairs.total == 2
    assert [observation.request_id for observation in next_bundle.fences] == sorted([first_request, second_request])
    old_observation = next(observation for observation in next_bundle.fences if observation.request_id == first_request)
    new_observation = next(
        observation for observation in next_bundle.fences if observation.request_id == second_request
    )
    assert old_observation.evidence is not None
    assert new_observation.evidence is None
    control.close()
