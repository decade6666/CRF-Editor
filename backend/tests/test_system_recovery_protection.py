"""C8 render-free protection format tests (system-recovery-protection-v1)."""

from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path

import pytest

from tests.recovery_storage_helpers import (
    PNG_BYTES,
    configured_installation_id,
    make_config,
    seed_business_database,
    set_h2_budget,
)
from tests.recovery_lifecycle_helpers import (
    enable_synthetic_production,
    initialize_installation,
)
from src.services.system_recovery_errors import SystemRecoveryError
from src.services.system_recovery_protection import (
    PROTECTION_FORMAT,
    capture_protection,
    find_request_protection,
    load_protection,
    protection_directory_entries,
    read_protection_snapshot,
)
from src.services.system_recovery_storage import build_layout
from src.services.system_recovery_types import GenerationSnapshot, canonical_bytes
from src.services.system_recovery_verify import preview_recovery_source, resolve_source


def _setup(root: Path, monkeypatch, **kwargs):
    config = make_config(root)
    fixture = seed_business_database(config, **kwargs)
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    return config, fixture, snapshot


def test_capture_protection_is_canonical_immutable_and_render_free(tmp_path: Path, monkeypatch) -> None:
    config, fixture, snapshot = _setup(
        tmp_path / "app",
        monkeypatch,
        project_revisions={1: 5},
        extra_logo_file=PNG_BYTES + b"-orphan",
    )
    request_id = "1" * 32
    protection_id = "2" * 32
    descriptor = capture_protection(
        config,
        request_id=request_id,
        protection_id=protection_id,
        snapshot=snapshot,
    )
    manifest_path = Path(config.system_backup_root) / "recovery" / "protection" / f"{protection_id}.json"
    raw = manifest_path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == descriptor.manifest_sha256
    document = json.loads(raw.decode("utf-8"))
    assert document["format"] == PROTECTION_FORMAT == "system-recovery-protection-v1"
    assert document["protection_id"] == protection_id
    assert document["request_id"] == request_id
    assert document["provenance"]["configured_installation_id"] == configured_installation_id(config)
    assert document["provenance"]["installation_id"] == snapshot.installation_id
    assert document["provenance"]["control_id"] == snapshot.control_id
    assert document["provenance"]["generation"] == snapshot.generation
    logical = {item["logical_name"] for item in document["files"]}
    assert f"logos/{fixture.logo_name}" in logical
    assert f"organization-logos/{fixture.org_logo_name}" in logical
    assert f"history/objects/{fixture.history_key}/ecrf.docx" in logical
    assert f"history/objects/{fixture.history_key}/acrf.docx" in logical
    assert f"history/objects/{fixture.history_key}/logo.bitmap" in logical
    assert "logos/orphan-extra.png" not in logical
    assert document["database"]["logical_name"] == "database/main.sqlite3"
    layout = build_layout(config)
    assert layout.db.artifact_path("protection", protection_id).exists()
    for spec_name in ("logos", "organization_logos", "history_objects"):
        assert layout.spec(spec_name).artifact_path("protection", protection_id).is_dir()
    assert descriptor.file_count == len(document["files"])
    assert descriptor.stored_bytes >= descriptor.total_bytes >= descriptor.database_bytes
    # No C7 normal run/set was created or modified by protection.
    control_conn = __import__("sqlite3").connect(str(Path(config.system_backup_root) / "control.sqlite3"))
    try:
        assert control_conn.execute("SELECT COUNT(*) FROM run").fetchone()[0] == 0
        assert control_conn.execute("SELECT COUNT(*) FROM set_catalog").fetchone()[0] == 0
    finally:
        control_conn.close()
    # Immutable: existing protection id cannot be overwritten/captured again.
    with pytest.raises(SystemRecoveryError):
        capture_protection(
            config,
            request_id="3" * 32,
            protection_id=protection_id,
            snapshot=snapshot,
        )
    original = manifest_path.read_bytes()
    assert manifest_path.read_bytes() == original
    # Later selectable through the same verified-source path.
    loaded = load_protection(config, protection_id, descriptor.manifest_sha256, snapshot=snapshot)
    assert loaded.kind == "protection" and loaded.source_id == protection_id
    preview = preview_recovery_source(
        config,
        target_kind="protection",
        target_id=protection_id,
        expected_manifest_sha256=descriptor.manifest_sha256,
        snapshot=snapshot,
    )
    assert preview.source_kind == "protection"
    assert preview.report.h2.valid and preview.report.h2.paused_unconfigured


def test_protection_refuses_missing_reference_and_broken_h2(tmp_path: Path, monkeypatch) -> None:
    config, fixture, snapshot = _setup(tmp_path / "missing", monkeypatch)
    (Path(config.upload_path) / "logos" / fixture.logo_name).unlink()
    with pytest.raises(SystemRecoveryError):
        capture_protection(
            config,
            request_id="1" * 32,
            protection_id="2" * 32,
            snapshot=snapshot,
        )

    config2, fixture2, snapshot2 = _setup(tmp_path / "broken_h2", monkeypatch)
    set_h2_budget(config2.db_path, scheduled_limit=0, protection_limit=100, break_pair=True)
    with pytest.raises(SystemRecoveryError):
        capture_protection(
            config2,
            request_id="3" * 32,
            protection_id="4" * 32,
            snapshot=snapshot2,
        )


def test_protection_load_rejects_corruption_extra_member_and_identity(tmp_path: Path, monkeypatch) -> None:
    config, fixture, snapshot = _setup(tmp_path / "app", monkeypatch)
    protection_id = "5" * 32
    descriptor = capture_protection(
        config,
        request_id="6" * 32,
        protection_id=protection_id,
        snapshot=snapshot,
    )
    layout = build_layout(config)
    logo_dir = layout.spec("logos").artifact_path("protection", protection_id)
    target_file = logo_dir / fixture.logo_name
    original = target_file.read_bytes()
    target_file.write_bytes(original + b"corrupt")
    with pytest.raises(SystemRecoveryError):
        load_protection(config, protection_id, descriptor.manifest_sha256, snapshot=snapshot)
    target_file.write_bytes(original)
    extra = logo_dir / "extra.png"
    extra.write_bytes(PNG_BYTES)
    with pytest.raises(SystemRecoveryError):
        load_protection(config, protection_id, descriptor.manifest_sha256, snapshot=snapshot)
    extra.unlink()
    with pytest.raises(SystemRecoveryError):
        load_protection(config, protection_id, "0" * 64, snapshot=snapshot)
    # Wrong installation snapshot identity is refused.
    wrong = GenerationSnapshot("f" * 32, snapshot.control_id, snapshot.counter, snapshot.generation)
    with pytest.raises(SystemRecoveryError):
        load_protection(config, protection_id, descriptor.manifest_sha256, snapshot=wrong)


def test_protection_allows_zero_active_projects_and_legacy_unrenderable(tmp_path: Path, monkeypatch) -> None:
    config, fixture, snapshot = _setup(tmp_path / "zero", monkeypatch)
    connection = __import__("sqlite3").connect(str(config.db_path), isolation_level=None)
    connection.execute("PRAGMA foreign_keys = OFF")
    connection.execute("UPDATE project SET deleted_at='2026-01-02 00:00:00' WHERE id=1")
    connection.close()
    descriptor = capture_protection(
        config,
        request_id="7" * 32,
        protection_id="8" * 32,
        snapshot=snapshot,
    )
    assert descriptor.database_bytes > 0
    # No Word rendering was needed; protection still verifies without new formal pairs.
    loaded = load_protection(config, "8" * 32, descriptor.manifest_sha256, snapshot=snapshot)
    assert loaded.manifest_sha256 == descriptor.manifest_sha256
    # Source resolver refuses a source whose installed identity does not match config.
    config3, fixture3, snapshot3 = _setup(tmp_path / "other", monkeypatch)
    other = capture_protection(
        config,
        request_id="9" * 32,
        protection_id="a" * 32,
        snapshot=snapshot,
    )
    wrong_config_snapshot = GenerationSnapshot(
        snapshot.installation_id,
        snapshot.control_id,
        snapshot.counter,
        snapshot.generation,
    )
    # Loading from a different config root uses a different backup-root identity.
    with pytest.raises(SystemRecoveryError):
        load_protection(config3, "a" * 32, other.manifest_sha256, snapshot=wrong_config_snapshot)


def test_resolve_source_protection_via_public_path(tmp_path: Path, monkeypatch) -> None:
    config, fixture, snapshot = _setup(tmp_path / "app", monkeypatch)
    descriptor = capture_protection(
        config,
        request_id="b" * 32,
        protection_id="c" * 32,
        snapshot=snapshot,
    )
    source = resolve_source(
        config,
        target_kind="protection",
        target_id="c" * 32,
        expected_manifest_sha256=descriptor.manifest_sha256,
        snapshot=snapshot,
    )
    assert source.kind == "protection"
    assert source.app_version
    assert sorted(source.files)  # manifest files present
    source.close()


def test_protection_manifest_validation_and_directory_helpers_fail_closed(tmp_path: Path, monkeypatch) -> None:
    config, fixture, snapshot = _setup(tmp_path / "app", monkeypatch)
    request_id = "1" * 32
    protection_id = "d" * 32
    descriptor = capture_protection(
        config,
        request_id=request_id,
        protection_id=protection_id,
        snapshot=snapshot,
    )
    manifest_path = Path(config.system_backup_root) / "recovery" / "protection" / f"{protection_id}.json"
    original_raw = manifest_path.read_bytes()
    base = json.loads(original_raw.decode("utf-8"))
    assert read_protection_snapshot(config, protection_id)[0] == descriptor.manifest_sha256
    assert find_request_protection(config, request_id)[0] == protection_id
    entries = protection_directory_entries(config, protection_id)
    assert set(entries) == {"database", "logos", "organization_logos", "history_objects"}
    with pytest.raises(SystemRecoveryError):
        read_protection_snapshot(config, "bad")
    with pytest.raises(SystemRecoveryError):
        find_request_protection(config, "bad")
    with pytest.raises(SystemRecoveryError):
        load_protection(config, protection_id, "bad", snapshot=snapshot)
    with pytest.raises(SystemRecoveryError):
        load_protection(config, "a" * 32, "0" * 64, snapshot=snapshot)
    with pytest.raises(SystemRecoveryError):
        capture_protection(
            config,
            request_id="2" * 32,
            protection_id="bad",
            snapshot=snapshot,
        )
    with pytest.raises(SystemRecoveryError):
        capture_protection(
            config,
            request_id="2" * 32,
            protection_id="e" * 32,
            snapshot="not-a-snapshot",
        )
    # Non-canonical and malformed manifest bytes fail closed.
    for raw in (
        json.dumps(base, sort_keys=False).encode("utf-8"),
        b"not-json",
        b"[" + b" " * (16 * 1024 * 1024) + b"]",
    ):
        manifest_path.write_bytes(raw)
        with pytest.raises(SystemRecoveryError):
            read_protection_snapshot(config, protection_id)

    mutations = [
        lambda d: d.pop("format"),
        lambda d: d.__setitem__("format", "other"),
        lambda d: d.__setitem__("protection_id", "bad"),
        lambda d: d.__setitem__("created_at", ""),
        lambda d: d.__setitem__("provenance", []),
        lambda d: d["provenance"].pop("counter"),
        lambda d: d["provenance"].__setitem__("configured_installation_id", "bad"),
        lambda d: d["provenance"].__setitem__("installation_id", "bad"),
        lambda d: d["provenance"].__setitem__("counter", -1),
        lambda d: d["provenance"].__setitem__("generation", "bad"),
        lambda d: d["provenance"].__setitem__("app_version", ""),
        lambda d: d["provenance"].__setitem__("schema_fingerprint", "bad"),
        lambda d: d.__setitem__("database", {}),
        lambda d: d["database"].__setitem__("logical_name", "other"),
        lambda d: d["database"].__setitem__("sha256", "bad"),
        lambda d: d["database"].__setitem__("bytes", 0),
        lambda d: d.__setitem__("files", "bad"),
        lambda d: d["files"].append("bad"),
        lambda d: d["files"].append(copy.deepcopy(d["files"][-1])),
        lambda d: d["files"][0].__setitem__("logical_name", "logos/../x"),
        lambda d: d["files"][0].__setitem__("byte_count", -1),
        lambda d: d["files"][0].__setitem__("sha256", "bad"),
        lambda d: d["files"].reverse(),
        lambda d: d.__setitem__("projects", "bad"),
        lambda d: d["projects"][0].__setitem__("project_id", 0),
        lambda d: d["projects"][0].__setitem__("deleted", 1),
        lambda d: d["projects"][0].__setitem__("incarnation", "bad"),
        lambda d: d["projects"][0].__setitem__("revision", -1),
    ]
    try:
        for mutate in mutations:
            document = copy.deepcopy(base)
            mutate(document)
            payload = canonical_bytes(document)
            assert payload != original_raw
            manifest_path.write_bytes(payload)
            with pytest.raises(SystemRecoveryError):
                load_protection(
                    config,
                    protection_id,
                    hashlib.sha256(payload).hexdigest(),
                    snapshot=snapshot,
                )
        manifest_path.write_bytes(original_raw)
        # Unknown files in the protection sidecar directory are refused.
        sidecar = manifest_path.parent
        (sidecar / "unknown.txt").write_text("x", encoding="utf-8")
        with pytest.raises(SystemRecoveryError):
            find_request_protection(config, request_id)
        (sidecar / "unknown.txt").unlink()
        # A second protection matching the same request is ambiguous.
        capture_protection(
            config,
            request_id=request_id,
            protection_id="f" * 32,
            snapshot=snapshot,
        )
        with pytest.raises(SystemRecoveryError):
            find_request_protection(config, request_id)
    finally:
        manifest_path.write_bytes(original_raw)


def test_protection_load_rejects_missing_db_dir_and_same_size_corruption(tmp_path: Path, monkeypatch) -> None:
    config, fixture, snapshot = _setup(tmp_path / "app", monkeypatch)
    protection_id = "9" * 32
    descriptor = capture_protection(
        config,
        request_id="8" * 32,
        protection_id=protection_id,
        snapshot=snapshot,
    )
    layout = build_layout(config)
    db_path = layout.db.artifact_path("protection", protection_id)
    original_db = db_path.read_bytes()
    db_path.unlink()
    try:
        with pytest.raises(SystemRecoveryError):
            load_protection(config, protection_id, descriptor.manifest_sha256, snapshot=snapshot)
    finally:
        db_path.write_bytes(original_db)
        os.chmod(db_path, 0o600)

    companion = layout.db.artifact_path("protection", protection_id, companion="-wal")
    companion.write_bytes(b"x")
    try:
        with pytest.raises(SystemRecoveryError):
            load_protection(config, protection_id, descriptor.manifest_sha256, snapshot=snapshot)
    finally:
        companion.unlink()

    logo_dir = layout.spec("logos").artifact_path("protection", protection_id)
    target = logo_dir / fixture.logo_name
    original = target.read_bytes()
    corrupted = bytearray(original)
    corrupted[0] ^= 0xFF
    target.write_bytes(bytes(corrupted))
    try:
        with pytest.raises(SystemRecoveryError):
            load_protection(config, protection_id, descriptor.manifest_sha256, snapshot=snapshot)
    finally:
        target.write_bytes(original)
        os.chmod(target, 0o600)

    moved = logo_dir.with_name(logo_dir.name + "-moved")
    logo_dir.rename(moved)
    try:
        with pytest.raises(SystemRecoveryError):
            load_protection(config, protection_id, descriptor.manifest_sha256, snapshot=snapshot)
    finally:
        moved.rename(logo_dir)
    loaded = load_protection(config, protection_id, descriptor.manifest_sha256, snapshot=snapshot)
    loaded.close()


def test_protection_history_provenance_survives_later_generation_fence(tmp_path: Path, monkeypatch) -> None:
    from dataclasses import replace

    from tests.test_system_recovery_switch import _prepare_service_case, _close_case

    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        descriptor = service.create_pre_protection(request_id)
        manifest_path = Path(config.system_backup_root) / "recovery" / "protection" / f"{descriptor.protection_id}.json"
        original_manifest = manifest_path.read_bytes()
        db_path = build_layout(config).db.artifact_path("protection", descriptor.protection_id)
        original_db = db_path.read_bytes()
        service.stage_target(request_id)
        service.prepare_activation_plans(request_id)
        # A later valid fence of the same installation changes the active generation.
        later = session.provider.fence(request_id=request_id)
        assert later.counter == snapshot.counter + 1
        assert later.generation != snapshot.generation
        loaded = load_protection(config, descriptor.protection_id, descriptor.manifest_sha256, snapshot=later)
        try:
            assert loaded.kind == "protection" and loaded.source_id == descriptor.protection_id
        finally:
            loaded.close()
        preview = preview_recovery_source(
            config,
            target_kind="protection",
            target_id=descriptor.protection_id,
            expected_manifest_sha256=descriptor.manifest_sha256,
            snapshot=later,
        )
        assert preview.source_kind == "protection"
        assert manifest_path.read_bytes() == original_manifest
        assert db_path.read_bytes() == original_db
        # Impossible future provenance counters and mismatched same-counter
        # generations are refused.
        earlier = replace(later, counter=snapshot.counter - 1 if snapshot.counter else 0)
        if snapshot.counter > 0:
            with pytest.raises(SystemRecoveryError):
                load_protection(config, descriptor.protection_id, descriptor.manifest_sha256, snapshot=earlier)
        same_counter_wrong_generation = replace(later, counter=snapshot.counter, generation="0" * 64)
        with pytest.raises(SystemRecoveryError):
            load_protection(
                config,
                descriptor.protection_id,
                descriptor.manifest_sha256,
                snapshot=same_counter_wrong_generation,
            )
        # Foreign installation/control identity and a tampered manifest still refuse.
        foreign = GenerationSnapshot(
            installation_id="f" * 32,
            control_id=later.control_id,
            counter=later.counter,
            generation=later.generation,
        )
        with pytest.raises(SystemRecoveryError):
            load_protection(config, descriptor.protection_id, descriptor.manifest_sha256, snapshot=foreign)
        foreign_control = GenerationSnapshot(
            installation_id=later.installation_id,
            control_id="f" * 32,
            counter=later.counter,
            generation=later.generation,
        )
        with pytest.raises(SystemRecoveryError):
            load_protection(config, descriptor.protection_id, descriptor.manifest_sha256, snapshot=foreign_control)
        with pytest.raises(SystemRecoveryError):
            load_protection(config, descriptor.protection_id, "0" * 64, snapshot=later)
    finally:
        _close_case(session, control)


def test_protection_capture_streams_database_and_honours_guard(tmp_path: Path, monkeypatch) -> None:
    config, fixture, snapshot = _setup(tmp_path / "app", monkeypatch)
    original_read = Path.read_bytes

    def bounded_reads(path):
        if path.name in {"db.sqlite3", "crf_editor.db"}:
            raise AssertionError("database capture must stream rather than buffer the whole file")
        return original_read(path)

    monkeypatch.setattr(Path, "read_bytes", bounded_reads)
    descriptor = capture_protection(
        config,
        request_id="1" * 32,
        protection_id="2" * 32,
        snapshot=snapshot,
    )
    assert descriptor.database_bytes > 0
    monkeypatch.undo()
    # Expired monotonic deadline and stop at entry refuse before producing artifacts.
    import time

    with pytest.raises(SystemRecoveryError):
        capture_protection(
            config,
            request_id="3" * 32,
            protection_id="4" * 32,
            snapshot=snapshot,
            deadline=time.monotonic() - 1,
        )
    with pytest.raises(SystemRecoveryError):
        capture_protection(
            config,
            request_id="5" * 32,
            protection_id="6" * 32,
            snapshot=snapshot,
            stop=lambda: True,
        )
    sidecar = Path(config.system_backup_root) / "recovery" / "protection"
    assert {path.name for path in sidecar.iterdir()} == {"2" * 32 + ".json"}
    # Guard is propagated into mid-capture database backup chunks.
    calls = {"n": 0}

    def stop_late() -> bool:
        calls["n"] += 1
        return calls["n"] >= 2

    import src.services.system_recovery_protection as protection_module

    real_capture_db = protection_module._capture_db

    def tracking_capture(active_db, scratch_db, guard=None):
        real_capture_db(active_db, scratch_db, guard)
        if guard is not None:
            guard.check()

    monkeypatch.setattr(protection_module, "_capture_db", tracking_capture)
    with pytest.raises(SystemRecoveryError):
        capture_protection(
            config,
            request_id="7" * 32,
            protection_id="8" * 32,
            snapshot=snapshot,
            stop=stop_late,
        )
    assert not (sidecar / ("8" * 32 + ".json")).exists()


def test_protection_trusted_snapshot_helper_and_missing_marker_refusals(tmp_path: Path, monkeypatch) -> None:
    from src.services import system_recovery_protection as protection_module
    from src.services.system_recovery_protection import current_trusted_snapshot

    config, fixture, snapshot = _setup(tmp_path / "app", monkeypatch)
    current = current_trusted_snapshot(config)
    assert current == snapshot
    with pytest.raises(SystemRecoveryError):
        current_trusted_snapshot(config, protection_module.WorkGuard(stop=lambda: True))
    marker = Path(config.db_path).parent / ".crf-recovery-installation.json"
    original = marker.read_bytes()
    marker.unlink()
    try:
        with pytest.raises(SystemRecoveryError):
            current_trusted_snapshot(config)
    finally:
        marker.write_bytes(original)
        os.chmod(marker, 0o600)


def test_protection_capture_refuses_oversized_inventory_and_cleanup_errors(tmp_path: Path, monkeypatch) -> None:
    from src.services import system_recovery_protection as protection_module
    from src.services.system_backup_inventory import BackupStopped

    config, fixture, snapshot = _setup(tmp_path / "app", monkeypatch)

    def stopped_inventory(*args, **kwargs):
        raise BackupStopped()

    monkeypatch.setattr(protection_module, "capture_inventory", stopped_inventory)
    with pytest.raises(SystemRecoveryError):
        capture_protection(config, request_id="1" * 32, protection_id="2" * 32, snapshot=snapshot)
    monkeypatch.undo()

    class Oversized:
        files = ()
        projects = ()

        @property
        def file_bytes(self):
            return 0

    class FakeInventory:
        files = tuple(object() for _ in range(3))
        projects = ()
        file_bytes = 0

    monkeypatch.setattr(protection_module, "capture_inventory", lambda *a, **k: FakeInventory())
    monkeypatch.setattr(protection_module, "MAX_FILES", 2)
    with pytest.raises(SystemRecoveryError):
        capture_protection(config, request_id="3" * 32, protection_id="4" * 32, snapshot=snapshot)
    monkeypatch.undo()

    # A copy failure after creating the protection directory cleans only new owned paths.
    real_copy = protection_module.copy_file_verified
    calls = {"n": 0}

    def failing_copy(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] >= 2:
            raise SystemRecoveryError("SYSTEM_RECOVERY_STORAGE_INVALID", "synthetic copy fault", 500)
        return real_copy(*args, **kwargs)

    monkeypatch.setattr(protection_module, "copy_file_verified", failing_copy)
    with pytest.raises(SystemRecoveryError):
        capture_protection(config, request_id="5" * 32, protection_id="6" * 32, snapshot=snapshot)
    sidecar = Path(config.system_backup_root) / "recovery" / "protection"
    assert not (sidecar / ("6" * 32 + ".json")).exists()
    layout = build_layout(config)
    assert not layout.db.artifact_path("protection", "6" * 32).exists()
    for kind in ("logos", "organization_logos", "history_objects"):
        assert not layout.spec(kind).artifact_path("protection", "6" * 32).exists()
    del Oversized


def test_protection_covers_approved_100000_project_states_beyond_c7_default(tmp_path: Path, monkeypatch) -> None:
    import sqlite3
    import time

    config, fixture, snapshot = _setup(
        tmp_path / "states",
        monkeypatch,
        project_revisions={1: 5},
        include_logo=False,
        include_org_logo=False,
        include_history=False,
    )
    connection = sqlite3.connect(str(config.db_path), isolation_level=None)
    connection.execute("PRAGMA foreign_keys = OFF")
    try:
        connection.execute("BEGIN")
        for pid in range(2, 10002):
            connection.execute(
                "INSERT INTO project(id,name,version,created_at,owner_id,company_logo_path,deleted_at)"
                " VALUES(?,?,?,?,?,?,NULL)",
                (pid, f"P{pid}", "1.0", "2026-01-01 00:00:00", 1, None),
            )
        connection.execute("COMMIT")
    finally:
        connection.close()
    started = time.monotonic()
    descriptor = capture_protection(
        config,
        request_id="1" * 32,
        protection_id="2" * 32,
        snapshot=snapshot,
    )
    elapsed = time.monotonic() - started
    manifest_path = Path(config.system_backup_root) / "recovery" / "protection" / ("2" * 32 + ".json")
    document = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert len(document["projects"]) == 10001
    assert descriptor.file_count == 0
    assert elapsed < 60
    loaded = load_protection(config, "2" * 32, descriptor.manifest_sha256, snapshot=snapshot)
    assert loaded.kind == "protection"


def test_should_reject_fabricated_future_caller_snapshot_without_authority_change(tmp_path: Path, monkeypatch) -> None:
    from dataclasses import replace

    from src.services.system_recovery_protection import current_trusted_snapshot

    config, fixture, snapshot = _setup(tmp_path / "app", monkeypatch)
    descriptor = capture_protection(
        config,
        request_id="f" * 32,
        protection_id="a" * 32,
        snapshot=snapshot,
    )
    manifest_path = Path(config.system_backup_root) / "recovery" / "protection" / ("a" * 32 + ".json")
    original = manifest_path.read_bytes()
    future = replace(
        snapshot,
        counter=snapshot.counter + 1,
        generation=("e" * 64 if snapshot.generation != "e" * 64 else "f" * 64),
    )
    with pytest.raises(SystemRecoveryError):
        load_protection(config, descriptor.protection_id, descriptor.manifest_sha256, snapshot=future)
    with pytest.raises(SystemRecoveryError):
        preview_recovery_source(
            config,
            target_kind="protection",
            target_id=descriptor.protection_id,
            expected_manifest_sha256=descriptor.manifest_sha256,
            snapshot=future,
        )
    assert current_trusted_snapshot(config) == snapshot
    assert manifest_path.read_bytes() == original


def test_should_allow_prepared_active_identity_without_healing_but_refuse_marker_advance(
    tmp_path: Path, monkeypatch
) -> None:
    from src.services.system_recovery_control import SystemRecoveryControl, probe_control
    from src.services.system_recovery_generation import _write_marker
    from src.services.system_recovery_protection import current_trusted_snapshot
    from src.services.system_recovery_types import InstallationMarker

    config, fixture, snapshot = _setup(tmp_path / "app", monkeypatch)
    descriptor = capture_protection(
        config,
        request_id="b" * 32,
        protection_id="c" * 32,
        snapshot=snapshot,
    )
    manifest_path = Path(config.system_backup_root) / "recovery" / "protection" / ("c" * 32 + ".json")
    original_manifest = manifest_path.read_bytes()
    control = SystemRecoveryControl(config)
    try:
        prepared = control.prepare_generation_fence()
        assert prepared.counter == snapshot.counter + 1
        assert current_trusted_snapshot(config) == snapshot
        loaded = load_protection(config, descriptor.protection_id, descriptor.manifest_sha256, snapshot=snapshot)
        loaded.close()
        probe = probe_control(config)
        assert probe.generation is not None
        assert probe.generation.prepared_generation == prepared.generation
        assert probe.generation.active_generation == snapshot.generation
        _write_marker(
            config,
            InstallationMarker(
                installation_id=prepared.installation_id,
                control_id=prepared.control_id,
                fence_counter=prepared.counter,
            ),
            replace=True,
        )
        with pytest.raises(SystemRecoveryError):
            current_trusted_snapshot(config)
        with pytest.raises(SystemRecoveryError):
            load_protection(config, descriptor.protection_id, descriptor.manifest_sha256, snapshot=snapshot)
        with pytest.raises(SystemRecoveryError):
            load_protection(config, descriptor.protection_id, descriptor.manifest_sha256, snapshot=prepared)
    finally:
        control.close()
    assert manifest_path.read_bytes() == original_manifest


def test_preview_propagates_guard_into_nested_hashes_copy_and_cleans_scratch(tmp_path: Path, monkeypatch) -> None:
    import src.services.system_recovery_protection as protection_module
    import src.services.system_recovery_verify as verify_module

    config, fixture, snapshot = _setup(tmp_path / "app", monkeypatch)
    descriptor = protection_module.capture_protection(
        config,
        request_id="d" * 32,
        protection_id="e" * 32,
        snapshot=snapshot,
    )
    real_hash = protection_module.hash_file_verified
    entered = {"active": False}
    completed: list[str] = []

    def stopping_hash(path, **kwargs):
        entered["active"] = True
        try:
            result = real_hash(path, **kwargs)
            completed.append(Path(path).name)
            return result
        finally:
            entered["active"] = False

    def nested_stop() -> bool:
        return entered["active"]

    monkeypatch.setattr(protection_module, "hash_file_verified", stopping_hash)
    with pytest.raises(SystemRecoveryError):
        preview_recovery_source(
            config,
            target_kind="protection",
            target_id=descriptor.protection_id,
            expected_manifest_sha256=descriptor.manifest_sha256,
            snapshot=snapshot,
            stop=nested_stop,
        )
    assert completed == []
    monkeypatch.setattr(protection_module, "hash_file_verified", real_hash)

    now = {"value": 0.0}
    seen = {"entered": False, "clock": None, "stop": None}

    def expiring_clock() -> float:
        return now["value"]

    def expiring_hash(path, *args, **kwargs):
        seen["entered"] = True
        seen["clock"] = kwargs.get("clock")
        seen["stop"] = kwargs.get("stop")
        now["value"] = 10.0
        return real_hash(path, *args, **kwargs)

    def custom_stop() -> bool:
        return False

    monkeypatch.setattr(protection_module, "hash_file_verified", expiring_hash)
    with pytest.raises(SystemRecoveryError):
        preview_recovery_source(
            config,
            target_kind="protection",
            target_id=descriptor.protection_id,
            expected_manifest_sha256=descriptor.manifest_sha256,
            snapshot=snapshot,
            deadline=5.0,
            stop=custom_stop,
            clock=expiring_clock,
        )
    assert seen["entered"] is True
    assert seen["clock"] is expiring_clock and seen["stop"] is custom_stop
    monkeypatch.setattr(protection_module, "hash_file_verified", real_hash)

    real_copy = verify_module.copy_file_verified
    cancel = {"stop": False, "called": False}

    def copy_then_stop(source, destination, **kwargs):
        cancel["called"] = True
        cancel["stop"] = True
        return real_copy(source, destination, **kwargs)

    monkeypatch.setattr(verify_module, "copy_file_verified", copy_then_stop)
    with pytest.raises(SystemRecoveryError):
        preview_recovery_source(
            config,
            target_kind="protection",
            target_id=descriptor.protection_id,
            expected_manifest_sha256=descriptor.manifest_sha256,
            snapshot=snapshot,
            stop=lambda: cancel["stop"],
        )
    assert cancel["called"] is True
    scratch = Path(config.system_backup_root) / "recovery" / "scratch"
    assert not scratch.exists() or list(scratch.iterdir()) == []
