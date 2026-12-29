"""A2c-3 binding: backup requests and previews are bound to the recovery generation.

Contract (``research/A2c-backup-drain-plan.md`` "A2c-3 binding"):

* ``ControlStore`` reads the active generation from the control database itself:
  ``None`` without the ``recovery_generation`` table or while its fence counter is 0,
  otherwise the active generation; a missing row, malformed generation or bad counter is
  the store's existing invalid-storage error.
* ``claim_manual`` binds the stored input digest to the generation inside its write
  transaction, so a request id from before a fence conflicts (409
  ``SYSTEM_BACKUP_REQUEST_CONFLICT``) without creating a run or owner row, while
  ``find_by_request`` still returns the old run.
* Stored cleanup/delete/policy previews carry the generation read before the build and
  are refused at confirmation (409 ``SYSTEM_BACKUP_PREVIEW_MISMATCH``) after a fence,
  before any pin, tombstone or policy write. Preview hashes and payloads do not change.
"""

from __future__ import annotations

import dataclasses
import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.services import system_backup_admin as admin
from src.services import system_backup_control as control
from src.services import system_backup_manifest as manifest_module
from src.services import system_backup_retention as retention
from src.services import system_backup_storage as storage
from src.services.system_backup_errors import (
    SYSTEM_BACKUP_PREVIEW_EXPIRED,
    SYSTEM_BACKUP_PREVIEW_MISMATCH,
    SYSTEM_BACKUP_REQUEST_CONFLICT,
    SYSTEM_BACKUP_STORAGE_INVALID,
    SystemBackupError,
)
from src.services.system_backup_types import SetDescriptor
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_generation import SystemRecoveryGenerationProvider
from tests.recovery_control_helpers import direct_control_connect
from tests.recovery_lifecycle_helpers import initialize_installation, make_lifecycle_config

pytestmark = pytest.mark.integration

ACTOR = control.Principal(user_id=1, username="synthetic-admin", auth_version=3)
NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
CLEANUP_PREVIEW_HASH = "3c82630601cebfa6b465cfbf6f45f9a4d78b98b32b13258dd4aa4e3bf147b1b9"
DELETE_PREVIEW_HASH = "e3cc1797a0419b0fc28f9e5a15b007e21a45c0e279308638e9202eaf51fb5e02"
POLICY_PREVIEW_HASH = "93664f26e2a31a8964286822546b389b64e58abee2b2ee9e0f9e001399ca8a5d"
POLICY_BODY = {
    "schedule": {"enabled": True, "time": "02:00"},
    "age": {"enabled": True, "days": 30},
    "size": {"enabled": False, "bytes": None},
}
POLICY_BODY_CHANGED = {
    "schedule": {"enabled": True, "time": "02:00"},
    "age": {"enabled": True, "days": 10},
    "size": {"enabled": False, "bytes": None},
}
POLICY_BODY_OTHER = {
    "schedule": {"enabled": True, "time": "03:00"},
    "age": {"enabled": True, "days": 20},
    "size": {"enabled": False, "bytes": None},
}
TAMPER_CASES = [
    pytest.param(("missing-row", None), id="missing-row"),
    pytest.param(("set", ("A" * 64, 1)), id="uppercase-generation"),
    pytest.param(("set", ("a" * 63, 1)), id="short-generation"),
    pytest.param(("set", ("g" * 64, 1)), id="nonhex-generation"),
    pytest.param(("set", ("A" * 64, 0)), id="malformed-generation-counter-zero"),
    pytest.param(("set", ("a" * 64, -1)), id="negative-counter"),
    pytest.param(("set", ("a" * 64, 1.5)), id="fractional-counter"),
    pytest.param(("set", ("a" * 64, "abc")), id="text-counter"),
]


@pytest.fixture(autouse=True)
def _reset_previews() -> Iterator[None]:
    retention.reset_previews()
    admin.reset_policy_previews()
    yield
    retention.reset_previews()
    admin.reset_policy_previews()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _days_ago(days: int) -> str:
    return (NOW - timedelta(days=days)).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _write_set(config: AppConfig, set_id: str, *, captured: str, byte_count: int) -> SetDescriptor:
    """Create one real sealed set on disk (manifest + member) for ``set_id``."""
    run_id = ("a" * 31) + str(int(set_id[0], 16) % 10)
    target = storage.backup_root(config) / "sets" / set_id
    target.mkdir(parents=True, mode=0o700)
    database = b"SQLite format 3\x00" + set_id.encode("ascii")
    (target / "database").mkdir(mode=0o700)
    (target / "database" / "main.sqlite3").write_bytes(database)
    entries = (
        manifest_module.ManifestEntry(
            logical_name="database/main.sqlite3", byte_count=len(database), sha256=_sha(database)
        ),
    )
    manifest = manifest_module.BackupManifest(
        set_id=set_id,
        run_id=run_id,
        origin="scheduled",
        captured_at=captured,
        completed_at=captured,
        app_version="0.1.0",
        schema_fingerprint="d" * 64,
        database_entry="database/main.sqlite3",
        database_sha256=_sha(database),
        database_bytes=len(database),
        entries=entries,
        records=(),
        provenance=manifest_module.Provenance(
            installation_id="install-1",
            renderer_version="frozen-word-v1",
            actor_kind="system",
            actor_user_id=None,
            actor_username=None,
            auth_version=None,
            schedule_local_date=captured[:10],
            schedule_time="02:00",
            schedule_zone="CST",
            schedule_offset_minutes=480,
            capture_started_at=captured,
            source_database_sha256="e" * 64,
            source_database_bytes=len(database),
            projects=(),
        ),
    )
    blob = manifest.to_bytes()
    (target / "manifest.json").write_bytes(blob)
    return SetDescriptor(
        set_id=set_id,
        run_id=run_id,
        origin="scheduled",
        captured_at=captured,
        completed_at=captured,
        byte_count=byte_count,
        project_count=1,
        active_project_count=1,
        manifest_sha256=_sha(blob),
        usable=True,
    )


def _register(config: AppConfig, store: control.ControlStore, *specs: tuple[str, int, int]) -> list[str]:
    """Write and catalog-register ``(set_id, age_days, byte_count)`` synthetic sets."""
    ids: list[str] = []
    for set_id, age_days, byte_count in specs:
        descriptor = _write_set(config, set_id, captured=_days_ago(age_days), byte_count=byte_count)
        store.register_set(descriptor)
        ids.append(set_id)
    return ids


@contextmanager
def _installation(
    tmp_path: Path,
) -> Iterator[tuple[AppConfig, SystemRecoveryGenerationProvider, control.ControlStore]]:
    """A real initialized installation with a real generation provider and control store."""
    config = make_lifecycle_config(tmp_path / "install", backup_root=tmp_path / "backups")
    initialize_installation(config)
    provider = SystemRecoveryGenerationProvider(config)
    provider.load()
    store = control.ControlStore(config)
    store.initialize()
    try:
        yield config, provider, store
    finally:
        store.close()
        provider.close()


def _rows(config: AppConfig, sql: str, params: tuple[Any, ...] = ()) -> list[Any]:
    connection = direct_control_connect(config)
    try:
        return connection.execute(sql, params).fetchall()
    finally:
        connection.close()


def _count(config: AppConfig, table: str) -> int:
    return int(_rows(config, f"SELECT COUNT(*) AS n FROM {table}")[0]["n"])


def _owner(config: AppConfig) -> tuple[str, str] | None:
    rows = _rows(config, "SELECT kind, run_id FROM owner WHERE id = 1")
    return None if not rows else (rows[0]["kind"], rows[0]["run_id"])


def _run_input_hash(config: AppConfig, run_id: str) -> str:
    return str(_rows(config, "SELECT input_hash FROM run WHERE run_id = ?", (run_id,))[0]["input_hash"])


def _catalog(config: AppConfig) -> list[tuple[Any, ...]]:
    return [tuple(row) for row in _rows(config, "SELECT * FROM set_catalog ORDER BY set_id")]


def _pins(config: AppConfig) -> list[tuple[Any, ...]]:
    return [tuple(row) for row in _rows(config, "SELECT pin_id, set_id, purpose FROM pin ORDER BY pin_id")]


def _record_pins(store: control.ControlStore, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record every pin taken from now on, including one released again before the check."""
    taken: list[str] = []
    real_pin = store.pin_set

    def recording(set_id: str, *, purpose: str) -> int:
        taken.append(purpose)
        return real_pin(set_id, purpose=purpose)

    monkeypatch.setattr(store, "pin_set", recording)
    return taken


def _tombstones(config: AppConfig) -> list[tuple[Any, ...]]:
    return [tuple(row) for row in _rows(config, "SELECT set_id, residual_bytes FROM tombstone ORDER BY set_id")]


def _expect_error(call: Any, code: str, status: int) -> SystemBackupError:
    with pytest.raises(SystemBackupError) as caught:
        call()
    assert caught.value.code == code, (caught.value.code, caught.value.detail)
    assert caught.value.status == status, (caught.value.status, caught.value.detail)
    return caught.value


def _tamper_generation(config: AppConfig, tamper: tuple[str, Any]) -> None:
    kind, value = tamper
    connection = direct_control_connect(config)
    try:
        if kind == "missing-row":
            connection.execute("DELETE FROM recovery_generation")
            return
        generation, counter = value
        if isinstance(counter, int) and counter < 0:
            connection.execute("PRAGMA ignore_check_constraints = ON")
            connection.execute(
                "UPDATE recovery_generation SET active_generation = ?, active_counter = ? WHERE id = 1",
                (generation, counter),
            )
            connection.execute("PRAGMA ignore_check_constraints = OFF")
        else:
            connection.execute(
                "UPDATE recovery_generation SET active_generation = ?, active_counter = ? WHERE id = 1",
                (generation, counter),
            )
    finally:
        connection.close()


def _epoch_reader(store: control.ControlStore) -> Any:
    reader = getattr(store, "recovery_epoch", None)
    assert callable(reader), "ControlStore.recovery_epoch is not implemented"
    return reader


# --- manual request binding ------------------------------------------------


def test_should_refuse_old_request_id_after_fence_for_run_stored_at_counter_zero(tmp_path: Path) -> None:
    with _installation(tmp_path) as (config, provider, store):
        initial = provider.snapshot()
        assert initial.counter == 0
        first = store.claim_manual(ACTOR, request_id="a" * 32, input_hash="b" * 64)
        assert first.replayed is False
        # Without the fence the same request id and input replay the existing run.
        replay = store.claim_manual(ACTOR, request_id="a" * 32, input_hash="b" * 64)
        assert replay.replayed is True and replay.run_id == first.run_id
        assert _run_input_hash(config, first.run_id) == "b" * 64

        fenced = provider.fence()
        assert fenced.counter == 1 and fenced.generation != initial.generation

        _expect_error(
            lambda: store.claim_manual(ACTOR, request_id="a" * 32, input_hash="b" * 64),
            SYSTEM_BACKUP_REQUEST_CONFLICT,
            409,
        )
        assert _count(config, "run") == 1
        assert _owner(config) == ("full", first.run_id)
        found = store.find_by_request(ACTOR, "a" * 32)
        assert found is not None and found.run_id == first.run_id


def test_should_refuse_old_request_id_after_fence_for_run_stored_between_two_fences(tmp_path: Path) -> None:
    with _installation(tmp_path) as (config, provider, store):
        first_fence = provider.fence()
        assert first_fence.counter == 1
        first = store.claim_manual(ACTOR, request_id="b" * 32, input_hash="c" * 64)
        assert first.replayed is False
        # Within the generation the run was stored in, the same input replays.
        replay = store.claim_manual(ACTOR, request_id="b" * 32, input_hash="c" * 64)
        assert replay.replayed is True and replay.run_id == first.run_id

        second_fence = provider.fence()
        assert second_fence.counter == 2 and second_fence.generation != first_fence.generation

        _expect_error(
            lambda: store.claim_manual(ACTOR, request_id="b" * 32, input_hash="c" * 64),
            SYSTEM_BACKUP_REQUEST_CONFLICT,
            409,
        )
        assert _count(config, "run") == 1
        assert _owner(config) == ("full", first.run_id)
        found = store.find_by_request(ACTOR, "b" * 32)
        assert found is not None and found.run_id == first.run_id
        stored = _run_input_hash(config, first.run_id)
        assert len(stored) == 64 and all(ch in "0123456789abcdef" for ch in stored)
        assert stored != "c" * 64


def test_should_replay_within_new_generation_and_conflict_on_changed_input(tmp_path: Path) -> None:
    with _installation(tmp_path) as (config, provider, store):
        fenced = provider.fence()
        assert fenced.counter == 1
        first = store.claim_manual(ACTOR, request_id="d" * 32, input_hash="e" * 64)
        assert first.replayed is False
        replay = store.claim_manual(ACTOR, request_id="d" * 32, input_hash="e" * 64)
        assert replay.replayed is True and replay.run_id == first.run_id
        _expect_error(
            lambda: store.claim_manual(ACTOR, request_id="d" * 32, input_hash="f" * 64),
            SYSTEM_BACKUP_REQUEST_CONFLICT,
            409,
        )
        assert _count(config, "run") == 1
        assert _owner(config) == ("full", first.run_id)
        found = store.find_by_request(ACTOR, "d" * 32)
        assert found is not None and found.run_id == first.run_id


def test_should_store_the_labelled_digest_of_the_active_generation(tmp_path: Path) -> None:
    with _installation(tmp_path) as (config, provider, store):
        fenced = provider.fence()
        assert store.recovery_epoch() == fenced.generation
        claim = store.claim_manual(ACTOR, request_id="a" * 32, input_hash="b" * 64)
        # Stored values outlive this process, so their exact form is fixed here.
        expected = _sha(b"system-backup-manual-v1\n" + fenced.generation.encode("ascii") + b"\n" + b"b" * 64)
        assert _run_input_hash(config, claim.run_id) == expected


def test_should_read_the_generation_inside_the_claiming_transaction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fence just before the write lock must already count for this claim."""
    with _installation(tmp_path) as (config, provider, store):
        first = store.claim_manual(ACTOR, request_id="a" * 32, input_hash="b" * 64)
        real_connect = store._connect
        fenced: list[Any] = []

        def fencing_connect(*, write: bool) -> Any:
            if write and not fenced:
                fenced.append(provider.fence())
            return real_connect(write=write)

        monkeypatch.setattr(store, "_connect", fencing_connect)
        _expect_error(
            lambda: store.claim_manual(ACTOR, request_id="a" * 32, input_hash="b" * 64),
            SYSTEM_BACKUP_REQUEST_CONFLICT,
            409,
        )
        assert [item.counter for item in fenced] == [1]
        assert _count(config, "run") == 1
        assert _owner(config) == ("full", first.run_id)


# --- cleanup / delete / policy preview binding -----------------------------


def test_should_refuse_cleanup_preview_from_before_fence_without_any_change(tmp_path: Path) -> None:
    with _installation(tmp_path) as (config, provider, store):
        ids = _register(
            config, store, ("1" * 32, 50, 100), ("2" * 32, 40, 200), ("3" * 32, 20, 300), ("4" * 32, 0, 400)
        )
        # Without a fence the same confirmation removes the age-eligible sets.
        baseline = retention.build_preview(
            store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW, clock=lambda: 1000.0
        )
        result = retention.cleanup(
            config,
            store,
            actor=ACTOR,
            preview_id=baseline.preview_id,
            preview_hash_value=baseline.preview_hash,
            clock=lambda: 1001.0,
        )
        assert result["removed_ids"] == [ids[0], ids[1]]
        assert result["cleanup_complete"] is True

        _register(config, store, ("5" * 32, 45, 500))
        preview = retention.build_preview(
            store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW, clock=lambda: 2000.0
        )
        assert [item["id"] for item in preview.eligible] == ["5" * 32]
        catalog_before = _catalog(config)
        pins_before = _pins(config)
        tombstones_before = _tombstones(config)
        policy_before = store.get_policy()

        fenced = provider.fence()
        assert fenced.counter == 1
        _expect_error(
            lambda: retention.cleanup(
                config,
                store,
                actor=ACTOR,
                preview_id=preview.preview_id,
                preview_hash_value=preview.preview_hash,
                clock=lambda: 2001.0,
            ),
            SYSTEM_BACKUP_PREVIEW_MISMATCH,
            409,
        )
        assert (storage.backup_root(config) / "sets" / ("5" * 32)).exists()
        assert _catalog(config) == catalog_before
        assert _pins(config) == pins_before
        assert _tombstones(config) == tombstones_before
        assert store.get_policy() == policy_before
        assert preview.preview_id in retention._PREVIEWS


def test_should_refuse_delete_preview_from_before_fence_without_any_change(tmp_path: Path) -> None:
    with _installation(tmp_path) as (config, provider, store):
        ids = _register(
            config, store, ("1" * 32, 50, 100), ("2" * 32, 40, 200), ("3" * 32, 20, 300), ("4" * 32, 0, 400)
        )
        # Without a fence the same delete confirmation removes the reviewed set.
        baseline = retention.build_preview(
            store,
            retention.CleanupPolicy(),
            actor=ACTOR,
            operation="delete",
            target_set_id=ids[0],
            now=NOW,
            clock=lambda: 1000.0,
        )
        result = retention.cleanup(
            config,
            store,
            actor=ACTOR,
            preview_id=baseline.preview_id,
            preview_hash_value=baseline.preview_hash,
            operation="delete",
            target_set_id=ids[0],
            clock=lambda: 1001.0,
        )
        assert result["removed_ids"] == [ids[0]]
        assert result["cleanup_complete"] is True

        _register(config, store, ("5" * 32, 45, 500))
        preview = retention.build_preview(
            store,
            retention.CleanupPolicy(),
            actor=ACTOR,
            operation="delete",
            target_set_id="5" * 32,
            now=NOW,
            clock=lambda: 2000.0,
        )
        assert [item["id"] for item in preview.eligible] == ["5" * 32]
        catalog_before = _catalog(config)
        pins_before = _pins(config)
        tombstones_before = _tombstones(config)
        policy_before = store.get_policy()

        fenced = provider.fence()
        assert fenced.counter == 1
        _expect_error(
            lambda: retention.cleanup(
                config,
                store,
                actor=ACTOR,
                preview_id=preview.preview_id,
                preview_hash_value=preview.preview_hash,
                operation="delete",
                target_set_id="5" * 32,
                clock=lambda: 2001.0,
            ),
            SYSTEM_BACKUP_PREVIEW_MISMATCH,
            409,
        )
        assert (storage.backup_root(config) / "sets" / ("5" * 32)).exists()
        assert _catalog(config) == catalog_before
        assert _pins(config) == pins_before
        assert _tombstones(config) == tombstones_before
        assert store.get_policy() == policy_before
        assert preview.preview_id in retention._PREVIEWS


def test_should_refuse_policy_preview_from_before_fence_without_changing_policy(tmp_path: Path) -> None:
    with _installation(tmp_path) as (config, provider, store):
        # Without a fence the same policy preview is consumed and saved.
        first_preview = admin.build_policy_preview(
            store, actor=ACTOR, expected_generation=0, policy_body=POLICY_BODY_CHANGED, clock=lambda: 100.0
        )
        saved = admin.consume_policy_preview(
            store,
            actor=ACTOR,
            preview_id=first_preview["preview_id"],
            preview_hash=first_preview["preview_hash"],
            expected_generation=0,
            policy_body=POLICY_BODY_CHANGED,
            clock=lambda: 101.0,
        )
        assert saved.generation == 1 and saved.policy.age_days == 10

        preview = admin.build_policy_preview(
            store, actor=ACTOR, expected_generation=1, policy_body=POLICY_BODY_OTHER, clock=lambda: 200.0
        )
        policy_before = store.get_policy()
        catalog_before = _catalog(config)
        pins_before = _pins(config)
        tombstones_before = _tombstones(config)

        fenced = provider.fence()
        assert fenced.counter == 1
        _expect_error(
            lambda: admin.consume_policy_preview(
                store,
                actor=ACTOR,
                preview_id=preview["preview_id"],
                preview_hash=preview["preview_hash"],
                expected_generation=1,
                policy_body=POLICY_BODY_OTHER,
                clock=lambda: 201.0,
            ),
            SYSTEM_BACKUP_PREVIEW_MISMATCH,
            409,
        )
        policy_after = store.get_policy()
        assert policy_after == policy_before
        assert policy_after.generation == 1 and policy_after.policy.age_days == 10
        assert _catalog(config) == catalog_before
        assert _pins(config) == pins_before
        assert _tombstones(config) == tombstones_before
        assert preview["preview_id"] in admin._POLICY_PREVIEWS


def test_should_make_a_preview_unusable_when_a_fence_happens_while_it_is_built(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _installation(tmp_path) as (config, provider, store):
        ids = _register(
            config, store, ("1" * 32, 50, 100), ("2" * 32, 40, 200), ("3" * 32, 20, 300), ("4" * 32, 0, 400)
        )
        # Without a fence the same confirmation removes the age-eligible sets.
        baseline = retention.build_preview(
            store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW, clock=lambda: 1000.0
        )
        result = retention.cleanup(
            config,
            store,
            actor=ACTOR,
            preview_id=baseline.preview_id,
            preview_hash_value=baseline.preview_hash,
            clock=lambda: 1001.0,
        )
        assert result["removed_ids"] == [ids[0], ids[1]]

        _register(config, store, ("5" * 32, 45, 500))
        real_open = retention.reader.open_package
        fenced: list[Any] = []

        def fencing_open(directory: Path, **kwargs: Any) -> Any:
            if not fenced:
                fenced.append(provider.fence())
            return real_open(directory, **kwargs)

        monkeypatch.setattr(retention.reader, "open_package", fencing_open)
        preview = retention.build_preview(
            store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW, clock=lambda: 2000.0
        )
        assert fenced and fenced[0].counter == 1
        assert [item["id"] for item in preview.eligible] == ["5" * 32]
        catalog_before = _catalog(config)
        pins_before = _pins(config)
        tombstones_before = _tombstones(config)

        _expect_error(
            lambda: retention.cleanup(
                config,
                store,
                actor=ACTOR,
                preview_id=preview.preview_id,
                preview_hash_value=preview.preview_hash,
                clock=lambda: 2001.0,
            ),
            SYSTEM_BACKUP_PREVIEW_MISMATCH,
            409,
        )
        assert (storage.backup_root(config) / "sets" / ("5" * 32)).exists()
        assert _catalog(config) == catalog_before
        assert _pins(config) == pins_before
        assert _tombstones(config) == tombstones_before


def test_should_make_a_policy_preview_unusable_when_a_fence_happens_while_it_is_built(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _installation(tmp_path) as (config, provider, store):
        # Without a fence the same policy preview is consumed and saved.
        baseline = admin.build_policy_preview(
            store, actor=ACTOR, expected_generation=0, policy_body=POLICY_BODY_CHANGED, clock=lambda: 100.0
        )
        saved = admin.consume_policy_preview(
            store,
            actor=ACTOR,
            preview_id=baseline["preview_id"],
            preview_hash=baseline["preview_hash"],
            expected_generation=0,
            policy_body=POLICY_BODY_CHANGED,
            clock=lambda: 101.0,
        )
        assert saved.generation == 1 and saved.policy.age_days == 10

        real_candidates = admin.retention.build_candidates
        fenced: list[Any] = []

        def fencing_candidates(control_store: control.ControlStore) -> Any:
            if not fenced:
                fenced.append(provider.fence())
            return real_candidates(control_store)

        monkeypatch.setattr(admin.retention, "build_candidates", fencing_candidates)
        preview = admin.build_policy_preview(
            store, actor=ACTOR, expected_generation=1, policy_body=POLICY_BODY_OTHER, clock=lambda: 200.0
        )
        assert fenced and fenced[0].counter == 1
        policy_before = store.get_policy()
        catalog_before = _catalog(config)
        pins_before = _pins(config)
        tombstones_before = _tombstones(config)

        _expect_error(
            lambda: admin.consume_policy_preview(
                store,
                actor=ACTOR,
                preview_id=preview["preview_id"],
                preview_hash=preview["preview_hash"],
                expected_generation=1,
                policy_body=POLICY_BODY_OTHER,
                clock=lambda: 201.0,
            ),
            SYSTEM_BACKUP_PREVIEW_MISMATCH,
            409,
        )
        assert store.get_policy() == policy_before
        assert store.get_policy().generation == 1
        assert _catalog(config) == catalog_before
        assert _pins(config) == pins_before
        assert _tombstones(config) == tombstones_before
        assert preview["preview_id"] in admin._POLICY_PREVIEWS


def test_should_check_the_generation_after_expiry_and_before_the_policy_generation(tmp_path: Path) -> None:
    with _installation(tmp_path) as (config, provider, store):
        _register(config, store, ("1" * 32, 40, 100), ("2" * 32, 0, 300))

        def cleanup_preview() -> retention.CleanupPreview:
            return retention.build_preview(
                store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW, clock=lambda: 1000.0
            )

        def policy_preview() -> dict[str, Any]:
            return admin.build_policy_preview(
                store, actor=ACTOR, expected_generation=0, policy_body=POLICY_BODY, clock=lambda: 1000.0, moment=NOW
            )

        def confirm_cleanup(preview: retention.CleanupPreview, at: float) -> Any:
            return retention.cleanup(
                config,
                store,
                actor=ACTOR,
                preview_id=preview.preview_id,
                preview_hash_value=preview.preview_hash,
                clock=lambda: at,
            )

        def confirm_policy(preview: dict[str, Any], at: float) -> Any:
            return admin.consume_policy_preview(
                store,
                actor=ACTOR,
                preview_id=preview["preview_id"],
                preview_hash=preview["preview_hash"],
                expected_generation=0,
                policy_body=POLICY_BODY,
                clock=lambda: at,
            )

        cleanups, policies = [cleanup_preview(), cleanup_preview()], [policy_preview(), policy_preview()]
        provider.fence()
        state = store.get_policy()
        store.save_policy(expected_generation=state.generation, policy=state.policy)
        assert store.get_policy().generation == 1

        # Both the policy and the recovery generation changed: the recovery generation is reported.
        _expect_error(lambda: confirm_cleanup(cleanups[0], 1001.0), SYSTEM_BACKUP_PREVIEW_MISMATCH, 409)
        _expect_error(lambda: confirm_policy(policies[0], 1001.0), SYSTEM_BACKUP_PREVIEW_MISMATCH, 409)
        # An expired preview is reported as expired and dropped, whatever the generation.
        _expect_error(lambda: confirm_cleanup(cleanups[1], 9000.0), SYSTEM_BACKUP_PREVIEW_EXPIRED, 409)
        _expect_error(lambda: confirm_policy(policies[1], 9000.0), SYSTEM_BACKUP_PREVIEW_EXPIRED, 409)
        assert set(retention._PREVIEWS) == {cleanups[0].preview_id}
        assert set(admin._POLICY_PREVIEWS) == {policies[0]["preview_id"]}

        # A wrong hash is refused before the generation is read at all.
        _tamper_generation(config, ("missing-row", None))
        _expect_error(lambda: confirm_cleanup(cleanups[0], 1001.0), SYSTEM_BACKUP_STORAGE_INVALID, 500)
        _expect_error(lambda: confirm_policy(policies[0], 1001.0), SYSTEM_BACKUP_STORAGE_INVALID, 500)
        wrong_cleanup = dataclasses.replace(cleanups[0], preview_hash="0" * 64)
        wrong_policy = {**policies[0], "preview_hash": "0" * 64}
        _expect_error(lambda: confirm_cleanup(wrong_cleanup, 1001.0), SYSTEM_BACKUP_PREVIEW_MISMATCH, 409)
        _expect_error(lambda: confirm_policy(wrong_policy, 1001.0), SYSTEM_BACKUP_PREVIEW_MISMATCH, 409)


def test_should_refuse_previews_from_between_two_fences_without_any_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _installation(tmp_path) as (config, provider, store):
        ids = _register(config, store, ("1" * 32, 50, 100), ("2" * 32, 40, 200), ("3" * 32, 0, 400))
        provider.fence()

        def build(operation: str, target: str | None) -> retention.CleanupPreview:
            return retention.build_preview(
                store,
                retention.CleanupPolicy(),
                actor=ACTOR,
                operation=operation,
                target_set_id=target,
                now=NOW,
                clock=lambda: 1000.0,
            )

        def confirm(preview: retention.CleanupPreview, operation: str, target: str | None) -> Any:
            return retention.cleanup(
                config,
                store,
                actor=ACTOR,
                preview_id=preview.preview_id,
                preview_hash_value=preview.preview_hash,
                operation=operation,
                target_set_id=target,
                clock=lambda: 1001.0,
            )

        taken = _record_pins(store, monkeypatch)
        # Without another fence the same kind of preview is executed, and pins are recorded.
        assert confirm(build("delete", ids[1]), "delete", ids[1])["removed_ids"] == [ids[1]]
        assert taken
        taken.clear()

        cleanup_preview, delete_preview = build("cleanup", None), build("delete", ids[0])
        policy_preview = admin.build_policy_preview(
            store, actor=ACTOR, expected_generation=0, policy_body=POLICY_BODY, clock=lambda: 1000.0, moment=NOW
        )
        catalog_before, tombstones_before, policy_before = _catalog(config), _tombstones(config), store.get_policy()
        assert provider.fence().counter == 2

        for call in (
            lambda: confirm(cleanup_preview, "cleanup", None),
            lambda: confirm(delete_preview, "delete", ids[0]),
            lambda: admin.consume_policy_preview(
                store,
                actor=ACTOR,
                preview_id=policy_preview["preview_id"],
                preview_hash=policy_preview["preview_hash"],
                expected_generation=0,
                policy_body=POLICY_BODY,
                clock=lambda: 1001.0,
            ),
        ):
            _expect_error(call, SYSTEM_BACKUP_PREVIEW_MISMATCH, 409)
        assert taken == []
        assert (storage.backup_root(config) / "sets" / ids[0]).exists()
        assert _catalog(config) == catalog_before
        assert _tombstones(config) == tombstones_before
        assert store.get_policy() == policy_before


def test_should_keep_previews_usable_when_a_prepared_fence_is_aborted(tmp_path: Path) -> None:
    with _installation(tmp_path) as (config, provider, store):
        ids = _register(config, store, ("1" * 32, 40, 100), ("2" * 32, 0, 300))
        generation = provider.fence().generation
        preview = retention.build_preview(
            store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW, clock=lambda: 1000.0
        )
        recovery = SystemRecoveryControl(config)
        try:
            assert recovery.prepare_generation_fence().generation != generation
            assert store.recovery_epoch() == generation
            recovery.abort_generation_fence()
        finally:
            recovery.close()
        assert store.recovery_epoch() == generation
        result = retention.cleanup(
            config,
            store,
            actor=ACTOR,
            preview_id=preview.preview_id,
            preview_hash_value=preview.preview_hash,
            clock=lambda: 1001.0,
        )
        assert result["removed_ids"] == [ids[0]]


def test_should_allow_previews_built_after_a_fence(tmp_path: Path) -> None:
    with _installation(tmp_path) as (config, provider, store):
        ids = _register(
            config, store, ("1" * 32, 50, 100), ("2" * 32, 40, 200), ("3" * 32, 20, 300), ("4" * 32, 0, 400)
        )
        fenced = provider.fence()
        assert fenced.counter == 1

        cleanup_preview = retention.build_preview(
            store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW, clock=lambda: 1000.0
        )
        assert [item["id"] for item in cleanup_preview.eligible] == [ids[0], ids[1]]
        result = retention.cleanup(
            config,
            store,
            actor=ACTOR,
            preview_id=cleanup_preview.preview_id,
            preview_hash_value=cleanup_preview.preview_hash,
            clock=lambda: 1001.0,
        )
        assert result["removed_ids"] == [ids[0], ids[1]]

        delete_preview = retention.build_preview(
            store,
            retention.CleanupPolicy(),
            actor=ACTOR,
            operation="delete",
            target_set_id=ids[2],
            now=NOW,
            clock=lambda: 2000.0,
        )
        deleted = retention.cleanup(
            config,
            store,
            actor=ACTOR,
            preview_id=delete_preview.preview_id,
            preview_hash_value=delete_preview.preview_hash,
            operation="delete",
            target_set_id=ids[2],
            clock=lambda: 2001.0,
        )
        assert deleted["removed_ids"] == [ids[2]]
        assert (storage.backup_root(config) / "sets" / ids[3]).exists()

        policy_preview = admin.build_policy_preview(
            store, actor=ACTOR, expected_generation=0, policy_body=POLICY_BODY, clock=lambda: 300.0, moment=NOW
        )
        saved = admin.consume_policy_preview(
            store,
            actor=ACTOR,
            preview_id=policy_preview["preview_id"],
            preview_hash=policy_preview["preview_hash"],
            expected_generation=0,
            policy_body=POLICY_BODY,
            clock=lambda: 301.0,
        )
        assert saved.generation == 1


# --- no epoch at counter 0 / without recovery tables -----------------------


@pytest.mark.parametrize("recovery_tables", [False, True], ids=["no-recovery-tables", "counter-zero"])
def test_should_keep_no_epoch_and_exact_input_hash_without_recovery_tables_and_at_counter_zero(
    tmp_path: Path, recovery_tables: bool
) -> None:
    if recovery_tables:
        config = make_lifecycle_config(tmp_path / "install", backup_root=tmp_path / "backups")
        initialize_installation(config)
    else:
        config = AppConfig(
            database=DatabaseConfig(path=str(tmp_path / "plain" / "data" / "crf_editor.db")),
            storage=StorageConfig(
                upload_path=str(tmp_path / "plain" / "uploads"),
                system_backup_path=str(tmp_path / "plain" / "backups"),
            ),
        )
    store = control.ControlStore(config)
    store.initialize()
    try:
        reader = _epoch_reader(store)
        assert reader() is None
        claim = store.claim_manual(ACTOR, request_id="a" * 32, input_hash="b" * 64)
        assert claim.replayed is False
        assert _run_input_hash(config, claim.run_id) == "b" * 64
        replay = store.claim_manual(ACTOR, request_id="a" * 32, input_hash="b" * 64)
        assert replay.replayed is True and replay.run_id == claim.run_id
        _expect_error(
            lambda: store.claim_manual(ACTOR, request_id="a" * 32, input_hash="c" * 64),
            SYSTEM_BACKUP_REQUEST_CONFLICT,
            409,
        )

        ids = _register(config, store, ("1" * 32, 40, 100), ("2" * 32, 20, 200), ("3" * 32, 0, 300))
        cleanup_preview = retention.build_preview(
            store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW, clock=lambda: 1000.0
        )
        assert cleanup_preview.preview_hash == CLEANUP_PREVIEW_HASH
        policy_preview = admin.build_policy_preview(
            store, actor=ACTOR, expected_generation=0, policy_body=POLICY_BODY, clock=lambda: 100.0, moment=NOW
        )
        assert policy_preview["preview_hash"] == POLICY_PREVIEW_HASH
        result = retention.cleanup(
            config,
            store,
            actor=ACTOR,
            preview_id=cleanup_preview.preview_id,
            preview_hash_value=cleanup_preview.preview_hash,
            clock=lambda: 1001.0,
        )
        assert result["removed_ids"] == [ids[0]]
        saved = admin.consume_policy_preview(
            store,
            actor=ACTOR,
            preview_id=policy_preview["preview_id"],
            preview_hash=policy_preview["preview_hash"],
            expected_generation=0,
            policy_body=POLICY_BODY,
            clock=lambda: 101.0,
        )
        assert saved.generation == 1
    finally:
        store.close()


# --- invalid recovery storage ---------------------------------------------


@pytest.mark.parametrize("tamper", TAMPER_CASES)
def test_should_report_invalid_storage_for_missing_row_malformed_generation_and_bad_counter(
    tmp_path: Path, tamper: tuple[str, Any]
) -> None:
    with _installation(tmp_path) as (config, _provider, store):
        _register(config, store, ("1" * 32, 40, 100), ("2" * 32, 20, 200), ("3" * 32, 0, 300))
        # Positive control: before tampering the same calls succeed.
        reader = _epoch_reader(store)
        assert reader() is None
        store.claim_manual(ACTOR, request_id="a" * 32, input_hash="b" * 64)
        kept = retention.build_preview(
            store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW, clock=lambda: 1000.0
        )
        kept_policy = admin.build_policy_preview(
            store, actor=ACTOR, expected_generation=0, policy_body=POLICY_BODY, clock=lambda: 100.0, moment=NOW
        )
        runs_before = _count(config, "run")
        owner_before = _owner(config)
        catalog_before = _catalog(config)
        pins_before = _pins(config)
        tombstones_before = _tombstones(config)
        policy_before = store.get_policy()

        _tamper_generation(config, tamper)

        _expect_error(reader, SYSTEM_BACKUP_STORAGE_INVALID, 500)
        _expect_error(
            lambda: store.claim_manual(ACTOR, request_id="b" * 32, input_hash="c" * 64),
            SYSTEM_BACKUP_STORAGE_INVALID,
            500,
        )
        _expect_error(
            lambda: retention.build_preview(
                store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW
            ),
            SYSTEM_BACKUP_STORAGE_INVALID,
            500,
        )
        _expect_error(
            lambda: admin.build_policy_preview(
                store, actor=ACTOR, expected_generation=0, policy_body=POLICY_BODY, moment=NOW
            ),
            SYSTEM_BACKUP_STORAGE_INVALID,
            500,
        )
        _expect_error(
            lambda: retention.cleanup(
                config,
                store,
                actor=ACTOR,
                preview_id=kept.preview_id,
                preview_hash_value=kept.preview_hash,
                clock=lambda: 1001.0,
            ),
            SYSTEM_BACKUP_STORAGE_INVALID,
            500,
        )
        _expect_error(
            lambda: admin.consume_policy_preview(
                store,
                actor=ACTOR,
                preview_id=kept_policy["preview_id"],
                preview_hash=kept_policy["preview_hash"],
                expected_generation=0,
                policy_body=POLICY_BODY,
                clock=lambda: 101.0,
            ),
            SYSTEM_BACKUP_STORAGE_INVALID,
            500,
        )
        assert _count(config, "run") == runs_before
        assert _owner(config) == owner_before
        assert _catalog(config) == catalog_before
        assert _pins(config) == pins_before
        assert _tombstones(config) == tombstones_before
        assert store.get_policy() == policy_before
        assert set(retention._PREVIEWS) == {kept.preview_id}
        assert set(admin._POLICY_PREVIEWS) == {kept_policy["preview_id"]}


# --- unchanged preview hashes and response fields --------------------------


def test_should_keep_preview_hashes_and_response_fields_unchanged(tmp_path: Path) -> None:
    with _installation(tmp_path) as (config, provider, store):
        ids = _register(config, store, ("1" * 32, 40, 100), ("2" * 32, 20, 200), ("3" * 32, 0, 300))
        cleanup = retention.build_preview(
            store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW, clock=lambda: 1000.0
        )
        payload = cleanup.to_payload()
        assert set(payload) == {
            "preview_id",
            "preview_hash",
            "expires_at",
            "catalog_generation",
            "eligible",
            "protected",
            "eligible_bytes",
            "projected_retained_bytes",
            "warnings",
        }
        assert cleanup.preview_hash == CLEANUP_PREVIEW_HASH
        assert payload["catalog_generation"] == 0
        assert payload["eligible"] == [{"id": ids[0], "byte_count": 100}]
        assert payload["protected"] == [{"id": ids[2], "reasons": ["最近可用备份"]}]
        assert payload["eligible_bytes"] == 100
        assert payload["projected_retained_bytes"] == 500
        assert payload["warnings"] == []
        assert payload["expires_at"] == "1970-01-01T00:26:40Z"

        delete = retention.build_preview(
            store,
            retention.CleanupPolicy(),
            actor=ACTOR,
            operation="delete",
            target_set_id=ids[0],
            now=NOW,
            clock=lambda: 1000.0,
        )
        assert delete.preview_hash == DELETE_PREVIEW_HASH
        assert set(delete.to_payload()) == set(payload)

        policy = admin.build_policy_preview(
            store, actor=ACTOR, expected_generation=0, policy_body=POLICY_BODY, clock=lambda: 100.0, moment=NOW
        )
        assert set(policy) == {"preview_id", "preview_hash", "expires_at", "current_generation", "policy", "cleanup"}
        assert policy["preview_hash"] == POLICY_PREVIEW_HASH
        assert policy["expires_at"] == "1970-01-01T00:11:40Z"
        assert policy["current_generation"] == 0
        assert policy["cleanup"] == {
            "eligible": 1,
            "protected": 1,
            "eligible_bytes": 100,
            "projected_retained_bytes": 500,
            "warnings": [],
        }

        provider.fence()
        after_cleanup = retention.build_preview(
            store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW, clock=lambda: 1000.0
        )
        assert after_cleanup.preview_hash == CLEANUP_PREVIEW_HASH
        assert set(after_cleanup.to_payload()) == set(payload)
        after_policy = admin.build_policy_preview(
            store, actor=ACTOR, expected_generation=0, policy_body=POLICY_BODY, clock=lambda: 100.0, moment=NOW
        )
        assert after_policy["preview_hash"] == POLICY_PREVIEW_HASH
        assert set(after_policy) == set(policy)
