"""C8 A2b P2: opening and verifying a retained protection as a later restore source.

Every refusal asserts the exact code and status beside a positive control in the
same test. Producers are real captured protections driven through real control
calls; only synthetic temporary roots and synthetic credentials are used.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from src.services import system_recovery_auth as auth
from src.services import system_recovery_control as recovery_control
from src.services import system_recovery_protection as protection_module
from src.services import system_recovery_types as recovery_types
from src.services import system_recovery_verify as verify
from src.services.auth_service import hash_password
from src.services.system_backup_errors import SystemBackupError
from src.services.system_backup_storage import set_removal_lease
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_errors import (
    SYSTEM_RECOVERY_GENERATION_MISMATCH,
    SYSTEM_RECOVERY_INTEGRITY_FAILED,
    SYSTEM_RECOVERY_NOT_FOUND,
    SYSTEM_RECOVERY_STORAGE_INVALID,
    SYSTEM_RECOVERY_UNSUPPORTED,
    SystemRecoveryError,
)
from src.services.system_recovery_generation import SystemRecoveryGenerationProvider
from src.services.system_recovery_storage import build_layout
from src.services.system_recovery_types import (
    ActivationPlanDescriptor,
    GenerationSnapshot,
    ProtectionSourceBinding,
    RecoveryActor,
    TargetAdminProof,
    canonical_bytes,
)
from tests.recovery_control_helpers import direct_control_connect
from tests.recovery_lifecycle_helpers import (
    admit_registered_full_set,
    enable_synthetic_production,
    initialize_installation,
    run_application,
)
from tests.recovery_storage_helpers import (
    configured_installation_id,
    make_config,
    manifest_sha256,
    seed_business_database,
    set_h2_budget,
    write_sealed_full_set,
)
from tests.test_system_recovery_auth_helpers import registered_binding

MANIFEST = "d" * 64
COMPAT = "e" * 64
CONTRACT = "f" * 64
ADMIN_PASSWORD = "synthetic-admin-" + "password-0001"


# --- local helpers ---------------------------------------------------------


def _actor(generation_id: str, *, user_id: int = 1, username: str = "admin") -> RecoveryActor:
    return RecoveryActor(user_id=user_id, username=username, auth_version=3, generation=generation_id)


def _proof() -> TargetAdminProof:
    return TargetAdminProof(target_user_id=2, target_username="backup-admin", verified_at="2026-12-17T12:00:00Z")


def _plan(kind: str, request_id: str) -> ActivationPlanDescriptor:
    return ActivationPlanDescriptor(
        plan_kind=kind,
        plan_id=("a" if kind == "target" else "b") + request_id[1:],
        plan_sha256="a" * 64,
        byte_length=1024,
        binding_digest="b" * 64,
    )


def _expect(call, code: str, status: int) -> SystemRecoveryError:
    with pytest.raises(SystemRecoveryError) as caught:
        call()
    assert caught.value.code == code, (caught.value.code, caught.value.detail)
    assert caught.value.status == status, (caught.value.status, caught.value.detail)
    return caught.value


def _patch_kinds(monkeypatch) -> None:
    monkeypatch.setattr(recovery_control, "TARGET_KINDS", frozenset({"full_set", "protection"}))


@contextmanager
def _scoped_kinds(value: frozenset[str]) -> Iterator[None]:
    previous = recovery_control.TARGET_KINDS
    recovery_control.TARGET_KINDS = value
    try:
        yield
    finally:
        recovery_control.TARGET_KINDS = previous


def _manifest_path(config, protection_id: str) -> Path:
    layout = build_layout(config)
    return protection_module.protection_artifact_paths(config, layout, protection_id)[0]


def _control_rows(config) -> dict[str, list[str]]:
    connection = direct_control_connect(config)
    try:
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        snapshot: dict[str, list[str]] = {}
        for table in tables:
            rows = connection.execute(f'SELECT * FROM "{table}"').fetchall()
            snapshot[table] = sorted(repr(tuple(row)) for row in rows)
        return snapshot
    finally:
        connection.close()


def _exec(config, sql: str, params: tuple = ()) -> None:
    connection = direct_control_connect(config)
    try:
        connection.execute(sql, params)
    finally:
        connection.close()


def _authority(control: SystemRecoveryControl, request_id: str):
    return control.read_request_source_authority(request_id)


def _lease_is_free(directory: Path, set_id: str) -> bool:
    try:
        with set_removal_lease(directory.parent, set_id, timeout=0):
            pass
        return True
    except SystemBackupError as exc:
        if exc.code == "SYSTEM_BACKUP_BUSY":
            return False
        raise


def _full_set_request(control: SystemRecoveryControl, config, actor: RecoveryActor, request_id: str) -> None:
    from tests.recovery_lifecycle_helpers import seed_full_set_review_metadata

    seed_full_set_review_metadata(config, request_id, manifest_sha256=MANIFEST)
    publication = control.publish_review(
        actor,
        target_kind="full_set",
        target_id=request_id,
        expected_manifest_sha256=MANIFEST,
        compatibility_digest=COMPAT,
        contract_digest=CONTRACT,
        proof=_proof(),
    )
    control.accept_request(
        actor,
        request_id=request_id,
        review_id=publication.review.review_id,
        token=publication.token,
        target_kind="full_set",
        target_id=request_id,
        expected_manifest_sha256=MANIFEST,
        compatibility_digest=COMPAT,
        contract_digest=CONTRACT,
    )
    for phase in ("admission_closed", "quiescent"):
        control.transition_request(request_id, to_phase=phase)


def _capture_protection(config, snapshot: GenerationSnapshot, request_id: str) -> Any:
    from src.services.system_recovery_protection import capture_protection

    registering = _active_control(config)
    try:
        intent = registering.register_protection_intent(request_id)
    finally:
        registering.close()
    descriptor = capture_protection(
        config,
        request_id=request_id,
        protection_id=intent.protection_id,
        snapshot=snapshot,
    )
    control = _active_control(config)
    try:
        control.complete_protection(
            request_id,
            protection_id=descriptor.protection_id,
            manifest_sha256=descriptor.manifest_sha256,
            database_bytes=descriptor.database_bytes,
            file_count=descriptor.file_count,
            total_bytes=descriptor.total_bytes,
            stored_bytes=descriptor.stored_bytes,
        )
    finally:
        control.close()
    return descriptor


def _active_control(config) -> SystemRecoveryControl:
    return SystemRecoveryControl(config)


def _drive_producer(
    control: SystemRecoveryControl,
    config,
    snapshot: GenerationSnapshot,
    provider: SystemRecoveryGenerationProvider,
    request_id: str,
    *,
    outcome: str,
):
    """Drive one real protection producer to ``completed`` or ``rolled_back``."""
    actor = _actor(snapshot.generation)
    _full_set_request(control, config, actor, request_id)
    descriptor = _capture_protection(config, snapshot, request_id)
    control.transition_request(request_id, to_phase="staged_verified")
    control.record_activation_plan(request_id, _plan("target", request_id))
    control.record_activation_plan(request_id, _plan("rollback", request_id))
    provider.fence(request_id=request_id)
    control.transition_request(request_id, to_phase="switching")
    control.transition_request(request_id, to_phase="verifying")
    artifact = control.get_protection_artifact(request_id)
    assert artifact is not None
    control.activate_retained_pair(
        artifact.pair_id,
        protection_id=artifact.protection_id,
        old_generation_id=actor.generation[:32],
    )
    if outcome == "completed":
        control.transition_request(request_id, to_phase="completed")
    else:
        assert outcome == "rolled_back"
        attempt = control.begin_rollback_attempt(request_id)
        control.complete_rollback_attempt(request_id, attempt.attempt_no)
    return descriptor


def _consumer_to_protection_verified(
    control: SystemRecoveryControl,
    protection_id: str,
    expected_manifest_sha256: str,
    request_id: str,
    generation: str,
) -> None:
    actor = _actor(generation)
    publication = control.publish_review(
        actor,
        target_kind="protection",
        target_id=protection_id,
        expected_manifest_sha256=expected_manifest_sha256,
        compatibility_digest=COMPAT,
        contract_digest=CONTRACT,
        proof=_proof(),
    )
    control.accept_request(
        actor,
        request_id=request_id,
        review_id=publication.review.review_id,
        token=publication.token,
        target_kind="protection",
        target_id=protection_id,
        expected_manifest_sha256=expected_manifest_sha256,
        compatibility_digest=COMPAT,
        contract_digest=CONTRACT,
    )
    for phase in ("admission_closed", "quiescent", "protection_verified"):
        control.transition_request(request_id, to_phase=phase)


@contextmanager
def _production_case(
    root: Path, monkeypatch
) -> Iterator[tuple[Any, Any, Any, SystemRecoveryControl, SystemRecoveryGenerationProvider]]:
    config = make_config(root)
    seed_business_database(config, project_revisions={1: 5})
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    _patch_kinds(monkeypatch)
    control = SystemRecoveryControl(config)
    provider = SystemRecoveryGenerationProvider(config)
    provider.load()
    try:
        yield config, snapshot, control, provider
    finally:
        control.close()
        provider.close()


# --- resolve for both outcomes and the disabled kind -----------------------


@pytest.mark.parametrize("outcome", ["completed", "rolled_back"])
def test_should_resolve_protection_source_for_both_producer_outcomes(tmp_path: Path, monkeypatch, outcome: str) -> None:
    with _production_case(tmp_path, monkeypatch) as (config, snapshot, control, provider):
        producer_request = "1" * 32
        descriptor = _drive_producer(control, config, snapshot, provider, producer_request, outcome=outcome)
        consumer_request = "2" * 32
        generation = provider.snapshot().generation
        _consumer_to_protection_verified(
            control, descriptor.protection_id, descriptor.manifest_sha256, consumer_request, generation
        )
        authority = _authority(control, consumer_request)
        assert authority.target_kind == "protection"
        assert type(authority.protection_binding) is ProtectionSourceBinding
        assert authority.protection_binding.producer_request_id == producer_request

        source = verify.resolve_request_source(config, authority, control=control, snapshot=provider.snapshot())
        try:
            assert source.kind == "protection"
            assert source.source_id == descriptor.protection_id
            assert source.manifest_sha256 == descriptor.manifest_sha256
            assert "database/main.sqlite3" in source.files
        finally:
            source.close()

        # With the control vocabulary narrowed the first read refuses and no load runs.
        def forbidden_load(*_args: Any, **_kwargs: Any) -> Any:
            raise AssertionError("load_protection must not run when the first control read refuses")

        monkeypatch.setattr(protection_module, "load_protection", forbidden_load)
        with _scoped_kinds(frozenset({"full_set"})):
            _expect(
                lambda: verify.resolve_request_source(config, authority, control=control, snapshot=provider.snapshot()),
                SYSTEM_RECOVERY_STORAGE_INVALID,
                500,
            )


# --- producer binding ------------------------------------------------------


def _mutate_provenance_generation(config, protection_id: str, manifest_path: Path) -> str:
    original = manifest_path.read_bytes()
    document = json.loads(original.decode("utf-8"))
    document["provenance"]["generation"] = "f" * 64
    mutated = canonical_bytes(document)
    manifest_path.write_bytes(mutated)
    new_sha = hashlib.sha256(mutated).hexdigest()
    _exec(
        config,
        "UPDATE recovery_protection_artifact SET manifest_sha256 = ? WHERE protection_id = ?",
        (new_sha, protection_id),
    )
    return new_sha


def test_should_refuse_changed_provenance_generation_in_both_resolvers(tmp_path: Path, monkeypatch) -> None:
    with _production_case(tmp_path, monkeypatch) as (config, snapshot, control, provider):
        producer_request = "3" * 32
        descriptor = _drive_producer(control, config, snapshot, provider, producer_request, outcome="completed")
        manifest_path = _manifest_path(config, descriptor.protection_id)
        new_sha = _mutate_provenance_generation(config, descriptor.protection_id, manifest_path)

        # load_protection alone still accepts the rewritten manifest: its counter is
        # behind the post-fence trusted snapshot, so only the generation differs.
        trusted = provider.snapshot()
        loaded = protection_module.load_protection(config, descriptor.protection_id, new_sha, snapshot=trusted)
        loaded.close()

        generation = provider.snapshot().generation
        _expect(
            lambda: verify.resolve_review_source(
                config,
                control=control,
                target_kind="protection",
                target_id=descriptor.protection_id,
                expected_manifest_sha256=new_sha,
                snapshot=provider.snapshot(),
            ),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
        )
        consumer_request = "4" * 32
        _consumer_to_protection_verified(control, descriptor.protection_id, new_sha, consumer_request, generation)
        authority = _authority(control, consumer_request)
        _expect(
            lambda: verify.resolve_request_source(config, authority, control=control, snapshot=provider.snapshot()),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
        )


# --- content mutations -----------------------------------------------------


def test_should_refuse_protection_content_mutations_with_positive_control(tmp_path: Path, monkeypatch) -> None:
    with _production_case(tmp_path, monkeypatch) as (config, snapshot, control, provider):
        producer_request = "5" * 32
        descriptor = _drive_producer(control, config, snapshot, provider, producer_request, outcome="completed")
        consumer_request = "6" * 32
        generation = provider.snapshot().generation
        _consumer_to_protection_verified(
            control, descriptor.protection_id, descriptor.manifest_sha256, consumer_request, generation
        )
        authority = _authority(control, consumer_request)

        def _resolve():
            return verify.resolve_request_source(config, authority, control=control, snapshot=provider.snapshot())

        genuine = _resolve()
        try:
            assert genuine.source_id == descriptor.protection_id
        finally:
            genuine.close()

        layout = build_layout(config)
        db_path = layout.db.artifact_path("protection", descriptor.protection_id)
        logos_dir = layout.spec("logos").artifact_path("protection", descriptor.protection_id)
        manifest_path = _manifest_path(config, descriptor.protection_id)
        manifest_bytes = manifest_path.read_bytes()
        logo_file = next(logos_dir.iterdir())
        logo_bytes = logo_file.read_bytes()
        companion = layout.db.artifact_path("protection", descriptor.protection_id, companion="-wal")

        # changed database
        db_bytes = db_path.read_bytes()
        db_path.write_bytes(db_bytes[:-1] + bytes([db_bytes[-1] ^ 0xFF]))
        _expect(_resolve, SYSTEM_RECOVERY_INTEGRITY_FAILED, 422)
        db_path.write_bytes(db_bytes)

        # changed file
        logo_file.write_bytes(bytes([logo_bytes[0] ^ 0xFF]) + logo_bytes[1:])
        _expect(_resolve, SYSTEM_RECOVERY_INTEGRITY_FAILED, 422)
        logo_file.write_bytes(logo_bytes)

        # extra file
        extra = logos_dir / "extra.png"
        extra.write_bytes(b"synthetic")
        _expect(_resolve, SYSTEM_RECOVERY_INTEGRITY_FAILED, 422)
        extra.unlink()

        # missing file
        backup = logos_dir.parent / "moved-logo.bin"
        os.replace(logo_file, backup)
        _expect(_resolve, SYSTEM_RECOVERY_INTEGRITY_FAILED, 422)
        os.replace(backup, logo_file)

        # companion file
        companion.write_bytes(b"synthetic")
        _expect(_resolve, SYSTEM_RECOVERY_INTEGRITY_FAILED, 422)
        companion.unlink()

        # changed manifest
        manifest_path.write_bytes(manifest_bytes[:-1] + b" ")
        _expect(_resolve, SYSTEM_RECOVERY_INTEGRITY_FAILED, 422)
        manifest_path.write_bytes(manifest_bytes)

        # missing manifest
        os.replace(manifest_path, manifest_path.parent / "moved-manifest.json")
        _expect(_resolve, SYSTEM_RECOVERY_NOT_FOUND, 404)
        os.replace(manifest_path.parent / "moved-manifest.json", manifest_path)

        # restored: positive again
        again = _resolve()
        try:
            assert again.source_id == descriptor.protection_id
        finally:
            again.close()
        assert db_path.is_file()


# --- eligibility lost during the read --------------------------------------


def test_should_report_lost_eligibility_and_close_source_once(tmp_path: Path, monkeypatch) -> None:
    with _production_case(tmp_path, monkeypatch) as (config, snapshot, control, provider):
        producer_request = "7" * 32
        descriptor = _drive_producer(control, config, snapshot, provider, producer_request, outcome="completed")
        consumer_request = "8" * 32
        generation = provider.snapshot().generation
        _consumer_to_protection_verified(
            control, descriptor.protection_id, descriptor.manifest_sha256, consumer_request, generation
        )
        authority = _authority(control, consumer_request)
        artifact_row = _row(config, "recovery_protection_artifact", descriptor.protection_id)
        real_load = protection_module.load_protection

        request_closes: list[str] = []

        def _freeing_load(*args: Any, **kwargs: Any):
            source = dataclasses.replace(real_load(*args, **kwargs), close=lambda: request_closes.append("closed"))
            _exec(
                config,
                "DELETE FROM recovery_protection_artifact WHERE protection_id = ?",
                (descriptor.protection_id,),
            )
            return source

        # Positive control first: the unchanged source resolves.
        source = verify.resolve_request_source(config, authority, control=control, snapshot=provider.snapshot())
        source.close()

        monkeypatch.setattr(protection_module, "load_protection", _freeing_load)
        _expect(
            lambda: verify.resolve_request_source(config, authority, control=control, snapshot=provider.snapshot()),
            SYSTEM_RECOVERY_UNSUPPORTED,
            422,
        )
        assert request_closes == ["closed"]
        _restore_row(config, "recovery_protection_artifact", artifact_row)

        # The review resolver reports NOT_FOUND when the listing loses the source mid-read.
        close_calls = {"n": 0}

        def _freeing_listing_load(*args: Any, **kwargs: Any):
            source = real_load(*args, **kwargs)
            real_close = source.close

            def counting_close() -> None:
                close_calls["n"] += 1
                real_close()

            return dataclasses.replace(source, close=counting_close)

        monkeypatch.setattr(protection_module, "load_protection", _freeing_listing_load)
        real_listing = control.list_protection_sources
        listing_calls = {"n": 0}

        def losing_listing():
            listing_calls["n"] += 1
            if listing_calls["n"] >= 2:
                return ()
            return real_listing()

        monkeypatch.setattr(control, "list_protection_sources", losing_listing)
        _expect(
            lambda: verify.resolve_review_source(
                config,
                control=control,
                target_kind="protection",
                target_id=descriptor.protection_id,
                expected_manifest_sha256=descriptor.manifest_sha256,
                snapshot=provider.snapshot(),
            ),
            SYSTEM_RECOVERY_NOT_FOUND,
            404,
        )
        assert close_calls["n"] == 1


def _row(config, table: str, protection_id: str) -> dict:
    connection = direct_control_connect(config)
    try:
        row = connection.execute(f'SELECT * FROM "{table}" WHERE protection_id = ?', (protection_id,)).fetchone()
        assert row is not None
        return dict(row)
    finally:
        connection.close()


def _restore_row(config, table: str, row: dict) -> None:
    columns = ",".join(row.keys())
    placeholders = ",".join("?" for _ in row)
    _exec(config, f'INSERT INTO "{table}"({columns}) VALUES({placeholders})', tuple(row.values()))


# --- receipt binding shape -------------------------------------------------


def test_should_refuse_invalid_protection_receipt_binding_without_read_or_load(tmp_path: Path, monkeypatch) -> None:
    with _production_case(tmp_path, monkeypatch) as (config, snapshot, control, provider):
        producer_request = "9" * 32
        descriptor = _drive_producer(control, config, snapshot, provider, producer_request, outcome="completed")
        consumer_request = "a" * 32
        generation = provider.snapshot().generation
        _consumer_to_protection_verified(
            control, descriptor.protection_id, descriptor.manifest_sha256, consumer_request, generation
        )
        genuine = _authority(control, consumer_request)

        reads = {"n": 0}
        real_read = control.read_request_source_authority

        def counting_read(request_id, *, expected=None):
            reads["n"] += 1
            return real_read(request_id, expected=expected)

        def forbidden_load(*_args: Any, **_kwargs: Any) -> Any:
            raise AssertionError("load_protection must not run for an invalid receipt")

        binding = genuine.protection_binding
        assert type(binding) is ProtectionSourceBinding

        class SubBinding(ProtectionSourceBinding):
            pass

        def _bad_binding(**overrides) -> ProtectionSourceBinding:
            return dataclasses.replace(binding, **overrides)

        bad_authorities = [
            dataclasses.replace(genuine, protection_binding=None),
            dataclasses.replace(genuine, target_kind="full_set"),
            dataclasses.replace(
                genuine,
                protection_binding=SubBinding(
                    **{f.name: getattr(binding, f.name) for f in dataclasses.fields(binding)}
                ),
            ),
            dataclasses.replace(genuine, protection_binding=_bad_binding(producer_request_id=b"x" * 32)),
            dataclasses.replace(genuine, protection_binding=_bad_binding(producer_request_id="bad")),
            dataclasses.replace(genuine, protection_binding=_bad_binding(pair_id=123)),
            dataclasses.replace(genuine, protection_binding=_bad_binding(pair_id="bad")),
            dataclasses.replace(
                genuine, protection_binding=_bad_binding(producer_request_id=_LooseString(binding.producer_request_id))
            ),
            dataclasses.replace(genuine, protection_binding=_bad_binding(pair_id=_LooseString(binding.pair_id))),
            dataclasses.replace(
                genuine, protection_binding=_bad_binding(pre_generation=_LooseString(binding.pre_generation))
            ),
            dataclasses.replace(genuine, protection_binding=_bad_binding(pre_generation="bad")),
            dataclasses.replace(genuine, protection_binding=_bad_binding(pre_counter=False)),
            dataclasses.replace(genuine, protection_binding=_bad_binding(pre_counter=-1)),
            dataclasses.replace(genuine, protection_binding=_bad_binding(pre_counter=genuine.snapshot.counter)),
        ]

        # Positive control: the genuine receipt resolves before the spies are installed.
        control_source = verify.resolve_request_source(config, genuine, control=control, snapshot=provider.snapshot())
        control_source.close()

        monkeypatch.setattr(control, "read_request_source_authority", counting_read)
        monkeypatch.setattr(protection_module, "load_protection", forbidden_load)
        for bad in bad_authorities:
            reads_before = reads["n"]
            _expect(
                lambda bad=bad: verify.resolve_request_source(
                    config, bad, control=control, snapshot=provider.snapshot()
                ),
                SYSTEM_RECOVERY_INTEGRITY_FAILED,
                422,
            )
            assert reads["n"] == reads_before


# --- review resolver: unpinned full_set -----------------------------------


def test_should_resolve_unpinned_full_set_for_review_and_hold_lease(tmp_path: Path, monkeypatch) -> None:
    config = make_config(tmp_path / "app")
    seed_business_database(config, project_revisions={1: 5})
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    source_config = make_config(tmp_path / "source")
    source = seed_business_database(source_config, project_revisions={1: 9})
    set_id = "b" * 32
    directory = write_sealed_full_set(
        config,
        source,
        set_id=set_id,
        installation_id_override=configured_installation_id(config),
    )
    admit_registered_full_set(config, set_id)
    digest = manifest_sha256(directory)
    _exec(config, "DELETE FROM pin")
    connection = direct_control_connect(config)
    try:
        assert connection.execute("SELECT COUNT(*) FROM pin").fetchone()[0] == 0
    finally:
        connection.close()

    opened = verify.resolve_review_source(
        config,
        control=SystemRecoveryControl(config),
        target_kind="full_set",
        target_id=set_id,
        expected_manifest_sha256=digest,
        snapshot=snapshot,
    )
    try:
        assert opened.kind == "full_set"
        assert opened.source_id == set_id
        assert not _lease_is_free(directory, set_id)
        control = SystemRecoveryControl(config)
        try:
            publication = control.publish_review(
                _actor(snapshot.generation),
                target_kind="full_set",
                target_id=set_id,
                expected_manifest_sha256=digest,
                compatibility_digest=COMPAT,
                contract_digest=CONTRACT,
                proof=_proof(),
            )
            assert publication.review.target_id == set_id
        finally:
            control.close()
    finally:
        opened.close()

    assert _lease_is_free(directory, set_id)
    control = SystemRecoveryControl(config)
    try:
        from src.services.system_backup_control import ControlStore

        with pytest.raises(SystemBackupError) as caught:
            store = ControlStore(config)
            try:
                store.tombstone_set(set_id)
            finally:
                store.close()
        assert caught.value.code == "SYSTEM_BACKUP_PROTECTED"
    finally:
        control.close()

    # An error path also frees the lease.
    _expect(
        lambda: verify.resolve_review_source(
            config,
            control=SystemRecoveryControl(config),
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256="0" * 64,
            snapshot=snapshot,
        ),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        422,
    )
    assert _lease_is_free(directory, set_id)


class _LooseString(str):
    """A str subclass that claims to equal anything."""

    __hash__ = str.__hash__

    def __eq__(self, other: object) -> bool:
        return True

    def __ne__(self, other: object) -> bool:
        return False


@pytest.mark.parametrize("outcome", ["completed", "rolled_back"])
def test_should_resolve_protection_for_review_without_changing_control(
    tmp_path: Path, monkeypatch, outcome: str
) -> None:
    with _production_case(tmp_path, monkeypatch) as (config, snapshot, control, provider):
        descriptor = _drive_producer(control, config, snapshot, provider, "1" * 32, outcome=outcome)
        trusted = provider.snapshot()
        selector = {
            "target_kind": "protection",
            "target_id": descriptor.protection_id,
            "expected_manifest_sha256": descriptor.manifest_sha256,
            "snapshot": trusted,
        }
        before = _control_rows(config)
        opened = verify.resolve_review_source(config, control=control, **selector)
        try:
            assert (opened.kind, opened.source_id) == ("protection", descriptor.protection_id)
            assert opened.manifest_sha256 == descriptor.manifest_sha256
            assert opened.database_bytes == descriptor.database_bytes
            assert len(opened.files) == descriptor.file_count + 1
        finally:
            opened.close()

        # Neither an unknown id nor another hash is listed, so no content is read.
        def forbidden_load(*_args: Any, **_kwargs: Any) -> Any:
            raise AssertionError("load_protection must not run for an unlisted source")

        with monkeypatch.context() as patched:
            patched.setattr(protection_module, "load_protection", forbidden_load)
            for change in ({"target_id": "0" * 32}, {"expected_manifest_sha256": "0" * 64}):
                _expect(
                    lambda change=change: verify.resolve_review_source(
                        config, control=control, **{**selector, **change}
                    ),
                    SYSTEM_RECOVERY_NOT_FOUND,
                    404,
                )
            loose = _LooseString("0" * 32)
            _expect(
                lambda: verify.resolve_review_source(config, control=control, **{**selector, "target_id": loose}),
                SYSTEM_RECOVERY_INTEGRITY_FAILED,
                422,
            )
        assert _control_rows(config) == before


def test_should_refuse_protection_review_when_generation_changes_during_read(tmp_path: Path, monkeypatch) -> None:
    with _production_case(tmp_path, monkeypatch) as (config, snapshot, control, provider):
        descriptor = _drive_producer(control, config, snapshot, provider, "1" * 32, outcome="completed")
        real_load = protection_module.load_protection
        real_trusted = protection_module.current_trusted_snapshot
        closed: list[str] = []
        state = {"changed": False}

        # Retained artifacts forbid a fence without its own request, so the trusted
        # reading is switched instead, exactly once the content has been read.
        def switching_trusted(*args: Any, **kwargs: Any) -> GenerationSnapshot:
            trusted = real_trusted(*args, **kwargs)
            return dataclasses.replace(trusted, generation="f" * 64) if state["changed"] else trusted

        def switching_load(*args: Any, **kwargs: Any) -> Any:
            source = real_load(*args, **kwargs)
            state["changed"] = True
            return dataclasses.replace(source, close=lambda: closed.append("closed"))

        monkeypatch.setattr(protection_module, "current_trusted_snapshot", switching_trusted)
        monkeypatch.setattr(protection_module, "load_protection", switching_load)

        def resolve() -> Any:
            return verify.resolve_review_source(
                config,
                control=control,
                target_kind="protection",
                target_id=descriptor.protection_id,
                expected_manifest_sha256=descriptor.manifest_sha256,
                snapshot=provider.snapshot(),
            )

        _expect(resolve, SYSTEM_RECOVERY_GENERATION_MISMATCH, 409)
        assert closed == ["closed"]
        monkeypatch.setattr(protection_module, "load_protection", real_load)
        state["changed"] = False
        resolve().close()


def test_should_release_full_set_lease_when_review_fails_after_open(tmp_path: Path, monkeypatch) -> None:
    config, _fixture, snapshot, set_id, directory = _sealed_source_case(tmp_path, monkeypatch)
    _exec(config, "DELETE FROM pin")
    digest = manifest_sha256(directory)
    provider = SystemRecoveryGenerationProvider(config)
    provider.load()
    control = SystemRecoveryControl(config)
    real_open = verify._open_full_set_package
    lease_while_open: list[bool] = []

    def fencing_open(*args: Any, **kwargs: Any) -> Any:
        opened = real_open(*args, **kwargs)
        lease_while_open.append(_lease_is_free(directory, set_id))
        provider.fence()
        return opened

    def resolve(trusted: GenerationSnapshot) -> Any:
        return verify.resolve_review_source(
            config,
            control=control,
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256=digest,
            snapshot=trusted,
        )

    try:
        with monkeypatch.context() as patched:
            patched.setattr(verify, "_open_full_set_package", fencing_open)
            _expect(lambda: resolve(snapshot), SYSTEM_RECOVERY_GENERATION_MISMATCH, 409)
        assert lease_while_open == [False]
        assert _lease_is_free(directory, set_id)
        resolve(provider.snapshot()).close()
        assert _lease_is_free(directory, set_id)
    finally:
        control.close()
        provider.close()


# --- review resolver: shape / snapshot ------------------------------------


def test_should_refuse_review_source_shape_and_snapshot_before_opening(tmp_path: Path, monkeypatch) -> None:
    config = make_config(tmp_path / "app")
    seed_business_database(config, project_revisions={1: 5})
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    source_config = make_config(tmp_path / "source")
    source = seed_business_database(source_config, project_revisions={1: 9})
    set_id = "b" * 32
    directory = write_sealed_full_set(
        config,
        source,
        set_id=set_id,
        installation_id_override=configured_installation_id(config),
    )
    admit_registered_full_set(config, set_id)
    digest = manifest_sha256(directory)
    # full_set never consults the control argument; any access would fail here.
    control = object()
    before = _control_rows(config)
    opens: list[str] = []
    real_open = verify._open_full_set_package

    def counting_open(*args: Any, **kwargs: Any) -> Any:
        opens.append("open")
        return real_open(*args, **kwargs)

    monkeypatch.setattr(verify, "_open_full_set_package", counting_open)
    for bad in (
        {"target_kind": None},
        {"target_kind": _LooseString("full_set")},
        {"target_id": _LooseString(set_id)},
        {"expected_manifest_sha256": _LooseString(digest)},
        {"target_id": "bad"},
        {"expected_manifest_sha256": "bad"},
        {"snapshot": "bad"},
        {"snapshot": dataclasses.replace(snapshot, generation="bad")},
    ):
        kwargs = {
            "target_kind": "full_set",
            "target_id": set_id,
            "expected_manifest_sha256": digest,
            "snapshot": snapshot,
        }
        kwargs.update(bad)
        _expect(
            lambda kwargs=kwargs: verify.resolve_review_source(config, control=control, **kwargs),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
        )
    _expect(
        lambda: verify.resolve_review_source(
            config,
            control=control,
            target_kind="other",
            target_id=set_id,
            expected_manifest_sha256=digest,
            snapshot=snapshot,
        ),
        SYSTEM_RECOVERY_UNSUPPORTED,
        422,
    )
    _expect(
        lambda: verify.resolve_review_source(
            config,
            control=control,
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256=digest,
            snapshot=dataclasses.replace(snapshot, generation="f" * 64),
        ),
        SYSTEM_RECOVERY_GENERATION_MISMATCH,
        409,
    )
    assert opens == []
    # Positive control: TARGET_KINDS is not consulted for the review resolver.
    monkeypatch.setattr(recovery_control, "TARGET_KINDS", frozenset())
    monkeypatch.setattr(recovery_types, "TARGET_KINDS", frozenset())
    opened = verify.resolve_review_source(
        config,
        control=control,
        target_kind="full_set",
        target_id=set_id,
        expected_manifest_sha256=digest,
        snapshot=snapshot,
    )
    opened.close()
    assert opens == ["open"]
    assert _control_rows(config) == before


def test_should_keep_default_full_set_source_pin_requirement(tmp_path: Path, monkeypatch) -> None:
    config = make_config(tmp_path / "app")
    seed_business_database(config, project_revisions={1: 5})
    enable_synthetic_production(monkeypatch)
    initialize_installation(config)
    source_config = make_config(tmp_path / "source")
    source = seed_business_database(source_config, project_revisions={1: 9})
    set_id = "c" * 32
    directory = write_sealed_full_set(
        config,
        source,
        set_id=set_id,
        installation_id_override=configured_installation_id(config),
    )
    digest = manifest_sha256(directory)
    _exec(config, "DELETE FROM pin")
    _expect(
        lambda: verify._full_set_source(config, set_id, digest),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        422,
    )
    from src.services.system_backup_control import ControlStore

    store = ControlStore(config)
    try:
        store.pin_set(set_id, purpose="recovery_request")
    finally:
        store.close()
    source_open = verify._full_set_source(config, set_id, digest)
    source_open.close()


# --- inspect callback ------------------------------------------------------


def _sealed_source_case(root: Path, monkeypatch):
    config = make_config(root / "app")
    fixture = seed_business_database(config, project_revisions={1: 5})
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    source_config = make_config(root / "source")
    source = seed_business_database(source_config, project_revisions={1: 9})
    set_id = "d" * 32
    directory = write_sealed_full_set(
        config,
        source,
        set_id=set_id,
        installation_id_override=configured_installation_id(config),
    )
    return config, fixture, snapshot, set_id, directory


def test_should_call_inspect_once_over_readonly_copy_and_clean_scratch(tmp_path: Path, monkeypatch) -> None:
    config, _fixture, snapshot, set_id, directory = _sealed_source_case(tmp_path, monkeypatch)
    digest = manifest_sha256(directory)
    calls = {"n": 0, "write_failed": False}
    holder: dict[str, Any] = {}

    def inspect(connection: sqlite3.Connection) -> None:
        calls["n"] += 1
        holder["connection"] = connection
        try:
            connection.execute("CREATE TABLE probe(a)")
        except sqlite3.Error:
            calls["write_failed"] = True

    result = verify.preview_recovery_source(
        config,
        target_kind="full_set",
        target_id=set_id,
        expected_manifest_sha256=digest,
        snapshot=snapshot,
        inspect=inspect,
    )
    assert result.source_id == set_id
    assert calls == {"n": 1, "write_failed": True}
    with pytest.raises(sqlite3.ProgrammingError):
        holder["connection"].execute("SELECT 1")
    scratch = Path(config.system_backup_root) / "recovery" / "scratch"
    assert not scratch.exists() or list(scratch.iterdir()) == []

    # Not called for an incompatible source.
    calls["n"] = 0
    _expect(
        lambda: verify.preview_recovery_source(
            config,
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256=digest,
            snapshot=snapshot,
            runtime_fingerprint="0" * 64,
            inspect=inspect,
        ),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        422,
    )
    assert calls["n"] == 0

    # A callback exception propagates unchanged and still cleans scratch.
    class _Sentinel(RuntimeError):
        pass

    def raising(connection: sqlite3.Connection) -> None:
        holder["exception_connection"] = connection
        raise _Sentinel("synthetic")

    with pytest.raises(_Sentinel):
        verify.preview_recovery_source(
            config,
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256=digest,
            snapshot=snapshot,
            inspect=raising,
        )
    with pytest.raises(sqlite3.ProgrammingError):
        holder["exception_connection"].execute("SELECT 1")
    assert not scratch.exists() or list(scratch.iterdir()) == []


def test_should_not_inspect_a_copy_that_fails_verification(tmp_path: Path, monkeypatch) -> None:
    config = make_config(tmp_path / "app")
    seed_business_database(config, project_revisions={1: 5})
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    copies: list[Path] = []
    inspected: list[str] = []
    real_verify = verify.verify_candidate_database

    def recording_verify(database: Path, **kwargs: Any) -> Any:
        copies.append(database)
        return real_verify(database, **kwargs)

    monkeypatch.setattr(verify, "verify_candidate_database", recording_verify)

    def preview(set_id: str, *, damaged: bool) -> Any:
        source = seed_business_database(make_config(tmp_path / set_id[:4]), project_revisions={1: 9})
        if damaged:
            set_h2_budget(source.db_path, scheduled_limit=1, protection_limit=None, break_pair=True)
        directory = write_sealed_full_set(
            config, source, set_id=set_id, installation_id_override=configured_installation_id(config)
        )
        return verify.preview_recovery_source(
            config,
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256=manifest_sha256(directory),
            snapshot=snapshot,
            inspect=lambda _connection: inspected.append(set_id),
        )

    error = _expect(lambda: preview("a" * 32, damaged=True), SYSTEM_RECOVERY_INTEGRITY_FAILED, 422)
    assert "H2" in error.detail
    assert len(copies) == 1 and not copies[0].exists()
    assert inspected == []
    assert preview("b" * 32, damaged=False).source_id == "b" * 32
    assert inspected == ["b" * 32]


def test_should_report_integrity_failure_when_the_copy_cannot_be_opened(tmp_path: Path, monkeypatch) -> None:
    config, _fixture, snapshot, set_id, directory = _sealed_source_case(tmp_path, monkeypatch)
    digest = manifest_sha256(directory)
    inspected: list[str] = []
    real_verify = verify.verify_candidate_database

    def removing_verify(database: Path, **kwargs: Any) -> Any:
        report = real_verify(database, **kwargs)
        os.unlink(database)
        return report

    def preview() -> Any:
        return verify.preview_recovery_source(
            config,
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256=digest,
            snapshot=snapshot,
            inspect=lambda _connection: inspected.append("called"),
        )

    with monkeypatch.context() as patched:
        patched.setattr(verify, "verify_candidate_database", removing_verify)
        _expect(preview, SYSTEM_RECOVERY_INTEGRITY_FAILED, 422)
    assert inspected == []
    assert preview().source_id == set_id
    assert inspected == ["called"]


def test_should_not_inspect_after_cancellation(tmp_path: Path, monkeypatch) -> None:
    config, _fixture, snapshot, set_id, directory = _sealed_source_case(tmp_path, monkeypatch)
    digest = manifest_sha256(directory)
    state = {"stopped": False}
    inspected: list[str] = []
    real_verify = verify.verify_candidate_database

    def cancelling_verify(*args: Any, **kwargs: Any) -> Any:
        report = real_verify(*args, **kwargs)
        state["stopped"] = True
        return report

    def preview() -> Any:
        return verify.preview_recovery_source(
            config,
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256=digest,
            snapshot=snapshot,
            stop=lambda: state["stopped"],
            inspect=lambda _connection: inspected.append("called"),
        )

    with monkeypatch.context() as patched:
        patched.setattr(verify, "verify_candidate_database", cancelling_verify)
        _expect(preview, SYSTEM_RECOVERY_INTEGRITY_FAILED, 409)
    assert inspected == []
    state["stopped"] = False
    assert preview().source_id == set_id
    assert inspected == ["called"]


def test_should_not_inspect_a_copy_that_differs_from_its_source(tmp_path: Path, monkeypatch) -> None:
    config, _fixture, snapshot, set_id, directory = _sealed_source_case(tmp_path, monkeypatch)
    digest = manifest_sha256(directory)
    inspected: list[str] = []
    real_copy = verify.copy_file_verified

    def altering_copy(source: Path, target: Path, **kwargs: Any) -> Any:
        result = real_copy(source, target, **kwargs)
        # Still a valid database with the same schema, so only its hash differs.
        connection = sqlite3.connect(str(target), isolation_level=None)
        try:
            connection.execute("UPDATE user SET username = 'altered' WHERE id = 1")
        finally:
            connection.close()
        return result

    def preview() -> Any:
        return verify.preview_recovery_source(
            config,
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256=digest,
            snapshot=snapshot,
            inspect=lambda _connection: inspected.append("called"),
        )

    with monkeypatch.context() as patched:
        patched.setattr(verify, "copy_file_verified", altering_copy)
        _expect(preview, SYSTEM_RECOVERY_INTEGRITY_FAILED, 422)
    assert inspected == []
    assert preview().source_id == set_id
    assert inspected == ["called"]


# --- inspect running the real target-admin proof --------------------------


def _proof_context(snapshot: GenerationSnapshot, *, target_kind: str, target_id: str, digest: str):
    return auth.TargetProofSourceContext(
        actor=_actor(snapshot.generation, user_id=1, username="current-admin"),
        expected_generation=snapshot,
        target_kind=target_kind,
        target_id=target_id,
        expected_manifest_sha256=digest,
        reserved_admin_username="backup-admin",
    )


def test_should_verify_target_admin_proof_inside_inspect_for_both_kinds(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(recovery_types, "TARGET_KINDS", frozenset({"full_set", "protection"}))
    config = make_config(tmp_path / "app")
    fixture = seed_business_database(config, project_revisions={1: 5}, target_admin=True)
    _set_admin_password(fixture.db_path, 2, "backup-admin", ADMIN_PASSWORD)
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    session = run_application(config)
    assert session.mode == "normal", session.reason_code

    source_config = make_config(tmp_path / "source")
    source = seed_business_database(source_config, project_revisions={1: 9}, target_admin=True)
    _set_admin_password(source.db_path, 2, "backup-admin", ADMIN_PASSWORD)
    set_id = "e" * 32
    directory = write_sealed_full_set(
        config,
        source,
        set_id=set_id,
        installation_id_override=configured_installation_id(config),
    )
    set_digest = manifest_sha256(directory)
    descriptor = protection_module.capture_protection(
        config,
        request_id="f" * 32,
        protection_id="1" * 32,
        snapshot=snapshot,
    )
    control = SystemRecoveryControl(config)
    try:
        with registered_binding(session, validate_lifecycle=session.lock.verify, close_admission=lambda: None):
            proofs: dict[str, Any] = {}

            def _inspect_for(context):
                def inspect(connection: sqlite3.Connection) -> None:
                    proofs["last"] = auth.verify_target_admin_proof(
                        connection,
                        username="backup-admin",
                        password=ADMIN_PASSWORD,
                        context=context,
                        control=control,
                    )

                return inspect

            verify.preview_recovery_source(
                config,
                target_kind="full_set",
                target_id=set_id,
                expected_manifest_sha256=set_digest,
                snapshot=session.snapshot,
                inspect=_inspect_for(
                    _proof_context(session.snapshot, target_kind="full_set", target_id=set_id, digest=set_digest)
                ),
            )
            assert proofs["last"].target_user_id == 2
            assert proofs["last"].target_username == "backup-admin"

            verify.preview_recovery_source(
                config,
                target_kind="protection",
                target_id=descriptor.protection_id,
                expected_manifest_sha256=descriptor.manifest_sha256,
                snapshot=session.snapshot,
                inspect=_inspect_for(
                    _proof_context(
                        session.snapshot,
                        target_kind="protection",
                        target_id=descriptor.protection_id,
                        digest=descriptor.manifest_sha256,
                    )
                ),
            )
            assert proofs["last"].target_username == "backup-admin"

            def _wrong_inspect(context):
                def inspect(connection: sqlite3.Connection) -> None:
                    auth.verify_target_admin_proof(
                        connection,
                        username="backup-admin",
                        password="synthetic-wrong-" + "password-0002",
                        context=context,
                        control=control,
                    )

                return inspect

            with pytest.raises(auth.RecoveryAuthError) as caught:
                verify.preview_recovery_source(
                    config,
                    target_kind="protection",
                    target_id=descriptor.protection_id,
                    expected_manifest_sha256=descriptor.manifest_sha256,
                    snapshot=session.snapshot,
                    inspect=_wrong_inspect(
                        _proof_context(
                            session.snapshot,
                            target_kind="protection",
                            target_id=descriptor.protection_id,
                            digest=descriptor.manifest_sha256,
                        )
                    ),
                )
            assert caught.value.code == auth.RECOVERY_AUTH_PROOF_DENIED
            connection = direct_control_connect(config)
            try:
                states = [row[0] for row in connection.execute("SELECT state FROM recovery_proof_attempt ORDER BY id")]
            finally:
                connection.close()
            assert states == ["failed"]
            scratch = Path(config.system_backup_root) / "recovery" / "scratch"
            assert not scratch.exists() or list(scratch.iterdir()) == []
    finally:
        control.close()
        session.shutdown()


def _set_admin_password(db_path: Path, user_id: int, username: str, password: str) -> None:
    connection = sqlite3.connect(str(db_path), isolation_level=None)
    try:
        connection.execute(
            "UPDATE user SET username = ?, hashed_password = ? WHERE id = ?",
            (username, hash_password(password), user_id),
        )
    finally:
        connection.close()


# --- a fence changes the generation; the old auth binding does not follow ---


def test_should_require_a_rebound_binding_after_a_generation_fence(tmp_path: Path, monkeypatch) -> None:
    """A fence changes ``provider.snapshot()``; the pre-fence binding cannot follow it.

    Stands in for the B-final rebind: leave the first binding, mirror the new
    provider snapshot onto the session (test-only) and register a fresh one.
    """
    monkeypatch.setattr(recovery_types, "TARGET_KINDS", frozenset({"full_set", "protection"}))
    config = make_config(tmp_path / "app")
    seed_business_database(config, project_revisions={1: 5}, target_admin=True)
    enable_synthetic_production(monkeypatch)
    initialize_installation(config)
    session = run_application(config)
    assert session.mode == "normal", session.reason_code
    provider = session.provider
    try:
        before = provider.snapshot()
        # The binding is valid while the generation is unchanged.
        stale = registered_binding(session, validate_lifecycle=session.lock.verify, close_admission=lambda: None)
        stale.__enter__()
        try:
            assert auth.current_recovery_auth_context().snapshot == before

            fenced = provider.fence()
            assert fenced != before
            # The still-open pre-fence binding no longer follows the new generation.
            with pytest.raises(auth.RecoveryAuthError) as caught:
                auth.current_recovery_auth_context()
            assert caught.value.code == auth.RECOVERY_AUTH_GENERATION_CHANGED
        finally:
            stale.__exit__(None, None, None)

        # Rebind onto the new generation (test-only stand-in for the B-final rebind).
        session.snapshot = provider.snapshot()
        fresh = registered_binding(session, validate_lifecycle=session.lock.verify, close_admission=lambda: None)
        with fresh:
            assert auth.current_recovery_auth_context().snapshot == session.snapshot
    finally:
        session.shutdown()


# --- guard cancel / deadline and the unchanged hash-cancel result ----------


def test_should_report_guard_cancel_deadline_and_hash_cancel_results(tmp_path: Path, monkeypatch) -> None:
    with _production_case(tmp_path, monkeypatch) as (config, snapshot, control, _provider):
        descriptor = protection_module.capture_protection(
            config,
            request_id="2" * 32,
            protection_id="3" * 32,
            snapshot=snapshot,
        )
        _expect(
            lambda: verify.resolve_review_source(
                config,
                control=control,
                target_kind="protection",
                target_id=descriptor.protection_id,
                expected_manifest_sha256=descriptor.manifest_sha256,
                snapshot=snapshot,
                stop=lambda: True,
            ),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            409,
        )
        _expect(
            lambda: verify.resolve_review_source(
                config,
                control=control,
                target_kind="protection",
                target_id=descriptor.protection_id,
                expected_manifest_sha256=descriptor.manifest_sha256,
                snapshot=snapshot,
                deadline=1.0,
                clock=lambda: 1000.0,
            ),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            409,
        )

        real_hash = protection_module.hash_file_verified
        entered = {"active": False}

        def stopping_hash(path, **kwargs):
            entered["active"] = True
            try:
                return real_hash(path, **kwargs)
            finally:
                entered["active"] = False

        monkeypatch.setattr(protection_module, "hash_file_verified", stopping_hash)
        error = _expect(
            lambda: verify.preview_recovery_source(
                config,
                target_kind="protection",
                target_id=descriptor.protection_id,
                expected_manifest_sha256=descriptor.manifest_sha256,
                snapshot=snapshot,
                stop=lambda: entered["active"],
            ),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
        )
        # The cause proves this 422 is the cancellation, not a content mismatch.
        assert isinstance(error.__cause__, SystemRecoveryError)
        assert error.__cause__.status == 409
        result = verify.preview_recovery_source(
            config,
            target_kind="protection",
            target_id=descriptor.protection_id,
            expected_manifest_sha256=descriptor.manifest_sha256,
            snapshot=snapshot,
        )
        assert result.source_id == descriptor.protection_id


@pytest.mark.parametrize("resolver", ["request", "review"])
@pytest.mark.parametrize("change", ["cancelled", "expired", "root_moved"])
def test_should_refuse_and_close_when_conditions_change_after_the_content_read(
    tmp_path: Path, monkeypatch, resolver: str, change: str
) -> None:
    if (resolver, change) == ("review", "root_moved"):
        # The review resolver re-reads the trusted anchors, whose control part the moved root lacks.
        expected = (SYSTEM_RECOVERY_INTEGRITY_FAILED, 422)
    elif change == "root_moved":
        expected = (SYSTEM_RECOVERY_STORAGE_INVALID, 500)
    else:
        expected = (SYSTEM_RECOVERY_INTEGRITY_FAILED, 409)
    with _production_case(tmp_path, monkeypatch) as (config, snapshot, control, provider):
        descriptor = _drive_producer(control, config, snapshot, provider, "1" * 32, outcome="completed")
        trusted = provider.snapshot()
        _consumer_to_protection_verified(
            control, descriptor.protection_id, descriptor.manifest_sha256, "2" * 32, trusted.generation
        )
        authority = _authority(control, "2" * 32)
        original_root = config.storage.system_backup_path
        state = {"changed": False}
        closed: list[str] = []
        real_load = protection_module.load_protection
        guard = {
            "stop": lambda: state["changed"] and change == "cancelled",
            "deadline": 10.0,
            "clock": lambda: 11.0 if state["changed"] and change == "expired" else 1.0,
        }

        def changing_load(*args: Any, **kwargs: Any) -> Any:
            source = real_load(*args, **kwargs)
            state["changed"] = True
            if change == "root_moved":
                config.storage.system_backup_path = str(tmp_path / "moved-root")
            return dataclasses.replace(source, close=lambda: closed.append("closed"))

        def resolve() -> Any:
            if resolver == "request":
                return verify.resolve_request_source(config, authority, control=control, snapshot=trusted, **guard)
            return verify.resolve_review_source(
                config,
                control=control,
                target_kind="protection",
                target_id=descriptor.protection_id,
                expected_manifest_sha256=descriptor.manifest_sha256,
                snapshot=trusted,
                **guard,
            )

        with monkeypatch.context() as patched:
            patched.setattr(protection_module, "load_protection", changing_load)
            _expect(resolve, *expected)
        assert closed == ["closed"]
        state["changed"] = False
        config.storage.system_backup_path = original_root
        resolve().close()


@pytest.mark.parametrize(
    ("resolver", "change", "code", "status"),
    [
        ("request", "root_moved", SYSTEM_RECOVERY_STORAGE_INVALID, 500),
        ("request", "cancelled", SYSTEM_RECOVERY_INTEGRITY_FAILED, 409),
        ("review", "cancelled", SYSTEM_RECOVERY_INTEGRITY_FAILED, 409),
    ],
)
def test_should_refuse_and_close_when_conditions_change_after_the_last_control_read(
    tmp_path: Path, monkeypatch, resolver: str, change: str, code: str, status: int
) -> None:
    with _production_case(tmp_path, monkeypatch) as (config, snapshot, control, provider):
        descriptor = _drive_producer(control, config, snapshot, provider, "1" * 32, outcome="completed")
        trusted = provider.snapshot()
        _consumer_to_protection_verified(
            control, descriptor.protection_id, descriptor.manifest_sha256, "2" * 32, trusted.generation
        )
        authority = _authority(control, "2" * 32)
        original_root = config.storage.system_backup_path
        state = {"reads": 0, "stopped": False}
        closed: list[str] = []
        real_load = protection_module.load_protection
        read_name = "read_request_source_authority" if resolver == "request" else "list_protection_sources"
        real_read = getattr(control, read_name)

        def counting_load(*args: Any, **kwargs: Any) -> Any:
            return dataclasses.replace(real_load(*args, **kwargs), close=lambda: closed.append("closed"))

        def changing_read(*args: Any, **kwargs: Any) -> Any:
            result = real_read(*args, **kwargs)
            state["reads"] += 1
            if state["reads"] == 2:
                if change == "root_moved":
                    config.storage.system_backup_path = str(tmp_path / "moved-root")
                else:
                    state["stopped"] = True
            return result

        def resolve() -> Any:
            if resolver == "request":
                return verify.resolve_request_source(
                    config, authority, control=control, snapshot=trusted, stop=lambda: state["stopped"]
                )
            return verify.resolve_review_source(
                config,
                control=control,
                target_kind="protection",
                target_id=descriptor.protection_id,
                expected_manifest_sha256=descriptor.manifest_sha256,
                snapshot=trusted,
                stop=lambda: state["stopped"],
            )

        with monkeypatch.context() as patched:
            patched.setattr(protection_module, "load_protection", counting_load)
            patched.setattr(control, read_name, changing_read)
            _expect(resolve, code, status)
        assert state["reads"] == 2
        assert closed == ["closed"]
        state["stopped"] = False
        config.storage.system_backup_path = original_root
        resolve().close()
