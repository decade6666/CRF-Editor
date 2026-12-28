"""C8 storage/layout/source verification tests (synthetic roots only)."""

from __future__ import annotations

import hashlib
import os
import sqlite3
from pathlib import Path

import pytest

from tests.recovery_storage_helpers import (
    PNG_BYTES,
    config_schema_fingerprint,
    configured_installation_id,
    manifest_sha256,
    make_config,
    seed_business_database,
    set_h2_budget,
    write_sealed_full_set,
)
from src.services.system_recovery_errors import SystemRecoveryError
from src.services.system_recovery_storage import (
    DeviceNeed,
    H2BudgetState,
    MIN_FREE_BYTES,
    artifact_name,
    build_layout,
    copy_file_verified,
    evaluate_space_admission,
    h2_admission_reserve,
)
from dataclasses import replace

from src.services.system_recovery_verify import (
    VerifiedSource,
    current_app_version,
    database_schema_fingerprint,
    ensure_source_compatible,
    preview_recovery_source,
    resolve_source,
    verify_candidate_database,
)
import src.services.system_recovery_storage as storage_module


def _setup_current(root: Path, monkeypatch, **seed_kwargs):
    from tests.recovery_lifecycle_helpers import enable_synthetic_production, initialize_installation

    config = make_config(root)
    fixture = seed_business_database(config, **seed_kwargs)
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    return config, fixture, snapshot, config_schema_fingerprint(fixture.db_path)


def _source_set(root: Path, config, *, source_kwargs=None, **overrides):
    set_id = overrides.pop("set_id", "a" * 32)
    source_config = make_config(root / "source_build" / set_id)
    source_kwargs = source_kwargs or {"project_revisions": {1: 9, 2: 3}}
    source = seed_business_database(source_config, **source_kwargs)
    overrides.setdefault("installation_id_override", configured_installation_id(config))
    directory = write_sealed_full_set(
        config,
        source,
        set_id=set_id,
        **overrides,
    )
    return source, set_id, directory, manifest_sha256(directory)


def test_fixed_artifact_names_and_fixed_map(tmp_path: Path, monkeypatch) -> None:
    config, fixture, snapshot, _ = _setup_current(tmp_path, monkeypatch)
    layout = build_layout(config)
    request_id = "1" * 32
    assert layout.db.active == fixture.db_path
    assert layout.spec("logos").active == Path(config.upload_path) / "logos"
    assert layout.spec("organization_logos").active == Path(config.upload_path) / "organization-logos"
    assert layout.spec("history_objects").active == Path(config.design_history_path) / "objects"
    assert artifact_name(layout.db, "stage", request_id) == f"crf_editor.db.crf-recovery-stage-{request_id}"
    assert artifact_name(layout.spec("logos"), "old", request_id) == (f"logos.crf-recovery-old-{request_id}")
    assert artifact_name(layout.spec("organization_logos"), "protection", request_id) == (
        f"organization-logos.crf-recovery-protection-{request_id}"
    )
    assert artifact_name(layout.spec("history_objects"), "stage", request_id) == (
        f"objects.crf-recovery-stage-{request_id}"
    )
    # Stage/old/protection siblings live beside each active namespace parent.
    assert layout.db.artifact_path("old", request_id).parent == fixture.db_path.parent
    assert layout.spec("logos").artifact_path("stage", request_id).parent == Path(config.upload_path)


def test_layout_rejects_symlinked_namespace_and_overlap(tmp_path: Path, monkeypatch) -> None:
    config = make_config(tmp_path)
    seed_business_database(config)
    logos = Path(config.upload_path) / "logos"
    for child in logos.iterdir():
        child.unlink()
    logos.rmdir()
    target = tmp_path / "outside"
    target.mkdir()
    logos.symlink_to(target, target_is_directory=True)
    with pytest.raises(SystemRecoveryError):
        build_layout(config)


def test_preview_full_set_verifies_and_cleans_scratch(tmp_path: Path, monkeypatch) -> None:
    config, current, snapshot, _ = _setup_current(tmp_path, monkeypatch)
    source, set_id, directory, sha = _source_set(tmp_path, config)
    preview = preview_recovery_source(
        config,
        target_kind="full_set",
        target_id=set_id,
        expected_manifest_sha256=sha,
        snapshot=snapshot,
    )
    assert preview.source_id == set_id
    assert preview.projects == {1: (source_inc := preview.projects[1]), 2: preview.projects[2]}
    assert sorted(preview.projects) == [1, 2]
    assert preview.report.h2.valid and preview.report.h2.paused_unconfigured
    assert preview.report.database_sha256 == hashlib.sha256(source.db_path.read_bytes()).hexdigest()
    assert preview.report.schema_fingerprint == config_schema_fingerprint(source.db_path)
    scratch = Path(config.system_backup_root) / "recovery" / "scratch"
    assert not scratch.exists() or list(scratch.iterdir()) == []
    del source_inc


def test_preview_rejects_uncataloged_unusable_and_tampered_sources(tmp_path: Path, monkeypatch) -> None:
    config, current, snapshot, _ = _setup_current(tmp_path, monkeypatch)
    source, set_id, directory, sha = _source_set(tmp_path, config)
    with pytest.raises(SystemRecoveryError) as missing:
        preview_recovery_source(
            config,
            target_kind="full_set",
            target_id="f" * 32,
            expected_manifest_sha256="0" * 64,
            snapshot=snapshot,
        )
    assert missing.value.code == "SYSTEM_RECOVERY_NOT_FOUND"

    source2, set_id2, directory2, sha2 = _source_set(tmp_path, config, set_id="b" * 32, usable=False)
    with pytest.raises(SystemRecoveryError):
        preview_recovery_source(
            config,
            target_kind="full_set",
            target_id=set_id2,
            expected_manifest_sha256=sha2,
            snapshot=snapshot,
        )

    # Changed manifest hash and added member are refused against the sealed tree.
    with pytest.raises(SystemRecoveryError):
        preview_recovery_source(
            config,
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256="9" * 64,
            snapshot=snapshot,
        )
    extra = directory / "logos" / "extra.png"
    extra.write_bytes(PNG_BYTES)
    with pytest.raises(SystemRecoveryError):
        preview_recovery_source(
            config,
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256=sha,
            snapshot=snapshot,
        )
    extra.unlink()

    # Tampered member bytes are refused.
    member = directory / "logos" / f"{source.logo_name}"
    original = member.read_bytes()
    member.write_bytes(original + b"tamper")
    with pytest.raises(SystemRecoveryError):
        preview_recovery_source(
            config,
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256=sha,
            snapshot=snapshot,
        )
    member.write_bytes(original)


def test_preview_refuses_version_identity_and_schema_mismatch(tmp_path: Path, monkeypatch) -> None:
    config, current, snapshot, _ = _setup_current(tmp_path, monkeypatch)
    for overrides in (
        {"app_version_override": "0.0.0-not-current"},
        {"installation_id_override": "1" * 32},
        {"schema_fingerprint_override": "2" * 64},
    ):
        source, set_id, directory, sha = _source_set(
            tmp_path, config, set_id=hashlib.md5(str(overrides).encode()).hexdigest(), **overrides
        )
        with pytest.raises(SystemRecoveryError):
            preview_recovery_source(
                config,
                target_kind="full_set",
                target_id=set_id,
                expected_manifest_sha256=sha,
                snapshot=snapshot,
            )


def test_preview_refuses_broken_reference_and_fk_and_h2(tmp_path: Path, monkeypatch) -> None:
    config, current, snapshot, _ = _setup_current(tmp_path, monkeypatch)
    # Missing referenced logo file in source build makes manifest creation fail; instead
    # create a source DB referencing a logo not declared in the manifest entries.
    source_config = make_config(tmp_path / "broken_source")
    source = seed_business_database(source_config)
    set_id = "c" * 32
    # Build manifest without the project logo entry (simulate missing reference member).
    from tests.recovery_storage_helpers import write_sealed_full_set as _write

    # Remove logo reference in the copied DB from the package after writing: rebuild DB.
    package = _write(
        config,
        source,
        set_id=set_id,
        installation_id_override=configured_installation_id(config),
        mutate_files={},
    )
    # Remove the logo member and its manifest entry by rewriting the sealed set.
    import shutil

    shutil.rmtree(package)
    connection = sqlite3.connect(str(source.db_path), isolation_level=None)
    connection.execute("PRAGMA foreign_keys = OFF")
    connection.execute("UPDATE project SET company_logo_path='missing-logo.png' WHERE id=1")
    connection.close()
    package = _write(
        config,
        source,
        set_id="d" * 32,
        installation_id_override=configured_installation_id(config),
        mutate_files={},
    )
    sha = manifest_sha256(package)
    # The package DB references missing-logo.png, while the sealed manifest holds logo-a.png.
    with pytest.raises(SystemRecoveryError):
        preview_recovery_source(
            config,
            target_kind="full_set",
            target_id="d" * 32,
            expected_manifest_sha256=sha,
            snapshot=snapshot,
        )

    # FK corruption.
    source_fk = seed_business_database(make_config(tmp_path / "fk_source"))
    fk_path = source_fk.db_path
    conn = sqlite3.connect(str(fk_path), isolation_level=None)
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("INSERT INTO form(project_id,name,code,paper_orientation) VALUES(999,'bad','BAD','auto')")
    conn.close()
    package_fk = write_sealed_full_set(
        config,
        source_fk,
        set_id="e" * 32,
        installation_id_override=configured_installation_id(config),
    )
    with pytest.raises(SystemRecoveryError):
        preview_recovery_source(
            config,
            target_kind="full_set",
            target_id="e" * 32,
            expected_manifest_sha256=manifest_sha256(package_fk),
            snapshot=snapshot,
        )

    # Broken H2 accounting in source DB.
    source_h2 = seed_business_database(make_config(tmp_path / "h2_source"))
    set_h2_budget(source_h2.db_path, scheduled_limit=0, protection_limit=100, break_pair=True)
    package_h2 = write_sealed_full_set(
        config,
        source_h2,
        set_id="1" * 32,
        installation_id_override=configured_installation_id(config),
    )
    with pytest.raises(SystemRecoveryError):
        preview_recovery_source(
            config,
            target_kind="full_set",
            target_id="1" * 32,
            expected_manifest_sha256=manifest_sha256(package_h2),
            snapshot=snapshot,
        )


def test_h2_null_is_paused_not_refused_and_reserve_is_max(tmp_path: Path) -> None:
    null = H2BudgetState(valid=True, configured=False)
    assert h2_admission_reserve(null, null).reserve_bytes == 0
    assert h2_admission_reserve(null, null).paused_unconfigured is True
    current = H2BudgetState(
        valid=True,
        configured=True,
        scheduled_limit=100,
        protection_limit=300,
        scheduled_stored_bytes=0,
        protection_stored_bytes=50,
    )
    target = H2BudgetState(
        valid=True,
        configured=True,
        scheduled_limit=100,
        protection_limit=300,
        scheduled_stored_bytes=0,
        protection_stored_bytes=10,
    )
    decision = h2_admission_reserve(current, target)
    assert decision.reserve_bytes == 290
    broken = H2BudgetState(valid=False)
    with pytest.raises(SystemRecoveryError):
        h2_admission_reserve(current, broken)


def test_space_admission_sums_per_device_floor_reserve_and_cap() -> None:
    need = {"db": DeviceNeed(device=1, additional_bytes=500), "logos": DeviceNeed(device=2, additional_bytes=700)}
    with pytest.raises(SystemRecoveryError):
        evaluate_space_admission(
            needs=need,
            free_bytes={1: MIN_FREE_BYTES + 400, 2: MIN_FREE_BYTES + 800},
            reserves={1: 0, 2: 0},
            retained_pairs=0,
        )
    with pytest.raises(SystemRecoveryError):
        evaluate_space_admission(
            needs=need,
            free_bytes={1: MIN_FREE_BYTES + 500, 2: MIN_FREE_BYTES + 700},
            reserves={1: 1, 2: 0},
            retained_pairs=0,
        )
    with pytest.raises(SystemRecoveryError):
        evaluate_space_admission(
            needs=need,
            free_bytes={1: MIN_FREE_BYTES + 500, 2: MIN_FREE_BYTES + 700},
            reserves={1: 0, 2: 0},
            retained_pairs=5,
        )
    ok = evaluate_space_admission(
        needs=need,
        free_bytes={1: MIN_FREE_BYTES + 500, 2: MIN_FREE_BYTES + 700},
        reserves={1: 0, 2: 0},
        retained_pairs=3,
    )
    assert ok.per_device[1].required_free == MIN_FREE_BYTES + 500
    assert ok.per_device[2].required_free == MIN_FREE_BYTES + 700


def test_copy_file_enospc_removes_partial(tmp_path: Path, monkeypatch) -> None:
    import src.services.system_recovery_storage as storage

    source = tmp_path / "source.bin"
    source.write_bytes(b"x" * 4096)
    destination = tmp_path / "dest.bin"
    calls = {"n": 0}
    real_write = os.write

    def failing_write(fd: int, data: bytes) -> int:
        calls["n"] += 1
        if calls["n"] >= 1:
            raise OSError(28, "No space left on device")
        return real_write(fd, data)

    monkeypatch.setattr(storage.os, "write", failing_write)
    with pytest.raises(SystemRecoveryError):
        copy_file_verified(
            source,
            destination,
            expected_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
            expected_bytes=len(source.read_bytes()),
        )
    assert not destination.exists()


def test_storage_helpers_validate_bounds_links_and_atomic_files(tmp_path: Path, monkeypatch) -> None:
    config, _fixture, _snapshot, _ = _setup_current(tmp_path, monkeypatch)
    layout = build_layout(config)
    with pytest.raises(KeyError):
        layout.spec("missing")
    with pytest.raises(SystemRecoveryError):
        artifact_name("not-spec", "stage", "1" * 32)
    with pytest.raises(SystemRecoveryError):
        artifact_name(layout.db, "unknown", "1" * 32)
    with pytest.raises(SystemRecoveryError):
        artifact_name(layout.db, "stage", "short")
    with pytest.raises(SystemRecoveryError):
        artifact_name(layout.db, "stage", "1" * 32, companion="-bad")
    with pytest.raises(SystemRecoveryError):
        artifact_name(layout.spec("logos"), "stage", "1" * 32, companion="-wal")

    with pytest.raises(SystemRecoveryError):
        storage_module.sidecar_directory(config, "unknown")
    with pytest.raises(SystemRecoveryError):
        h2_admission_reserve("bad", H2BudgetState(valid=True))
    with pytest.raises(SystemRecoveryError):
        h2_admission_reserve(H2BudgetState(valid=False), H2BudgetState(valid=True))
    with pytest.raises(SystemRecoveryError):
        evaluate_space_admission(needs={}, free_bytes={}, reserves={}, retained_pairs=-1)
    with pytest.raises(SystemRecoveryError):
        evaluate_space_admission(needs={}, free_bytes={}, reserves={}, retained_pairs=5)
    with pytest.raises(SystemRecoveryError):
        evaluate_space_admission(needs={"x": object()}, free_bytes={}, reserves={}, retained_pairs=0)
    with pytest.raises(SystemRecoveryError):
        evaluate_space_admission(
            needs={"x": DeviceNeed(device=1, additional_bytes=-1)},
            free_bytes={1: MIN_FREE_BYTES},
            reserves={},
            retained_pairs=0,
        )
    with pytest.raises(SystemRecoveryError):
        evaluate_space_admission(
            needs={"x": DeviceNeed(device=1, additional_bytes=0)},
            free_bytes={1: MIN_FREE_BYTES},
            reserves={},
            retained_pairs=0,
            overhead_bytes=-1,
        )
    with pytest.raises(SystemRecoveryError):
        evaluate_space_admission(
            needs={"x": DeviceNeed(device=1, additional_bytes=0)},
            free_bytes={1: MIN_FREE_BYTES},
            reserves={1: -1},
            retained_pairs=0,
        )
    with pytest.raises(SystemRecoveryError):
        evaluate_space_admission(
            needs={"x": DeviceNeed(device=1, additional_bytes=0)},
            free_bytes={},
            reserves={},
            retained_pairs=0,
        )
    with pytest.raises(SystemRecoveryError):
        evaluate_space_admission(
            needs={"x": DeviceNeed(device=1, additional_bytes=0)},
            free_bytes={1: MIN_FREE_BYTES - 1},
            reserves={},
            retained_pairs=0,
        )

    with pytest.raises(SystemRecoveryError):
        storage_module.fsync_directory(tmp_path / "missing-dir")
    with pytest.raises(SystemRecoveryError):
        storage_module.read_private_bytes(tmp_path / "missing-file", max_bytes=10)
    with pytest.raises(SystemRecoveryError):
        storage_module.directory_free_bytes(tmp_path / "missing-dir")
    assert storage_module.bounded_overhead_bytes([3, -2, 4]) == 7
    with pytest.raises(SystemRecoveryError):
        storage_module.write_immutable_file(tmp_path / "bad.bin", "not-bytes")
    immutable = tmp_path / "private" / "evidence.json"
    storage_module.write_immutable_file(immutable, b"first")
    assert storage_module.read_private_bytes(immutable, max_bytes=100) == b"first"
    with pytest.raises(SystemRecoveryError):
        storage_module.write_immutable_file(immutable, b"second")
    storage_module.write_atomic_file(immutable, b"replaced")
    assert immutable.read_bytes() == b"replaced"

    plain = tmp_path / "plain"
    plain.write_bytes(b"abc")
    with pytest.raises(SystemRecoveryError):
        storage_module.hash_file_verified(plain, expected_bytes=-1, expected_sha256="0" * 64)
    with pytest.raises(SystemRecoveryError):
        storage_module.hash_file_verified(plain, expected_bytes=4, expected_sha256="0" * 64)
    with pytest.raises(SystemRecoveryError):
        storage_module.hash_file_verified(plain, expected_bytes=3, expected_sha256="0" * 64)
    with pytest.raises(SystemRecoveryError):
        storage_module.read_file_verified(plain, expected_bytes=-1, expected_sha256="0" * 64)
    with pytest.raises(SystemRecoveryError):
        storage_module.read_file_verified(plain, expected_bytes=4, expected_sha256="0" * 64)
    with pytest.raises(SystemRecoveryError):
        storage_module.copy_file_verified(
            tmp_path / "missing-source", tmp_path / "dest", expected_sha256="0" * 64, expected_bytes=1
        )
    with pytest.raises(SystemRecoveryError):
        storage_module.copy_file_verified(plain, tmp_path / "dest", expected_sha256="0" * 64, expected_bytes=-1)
    with pytest.raises(SystemRecoveryError):
        storage_module.copy_file_verified(
            plain, tmp_path / "dest", expected_sha256="0" * 64, expected_bytes=3, max_bytes=2
        )
    with pytest.raises(SystemRecoveryError):
        storage_module.copy_file_verified(plain, tmp_path / "dest", expected_sha256="0" * 64, expected_bytes=4)
    dest = tmp_path / "dest"
    dest.write_bytes(b"existing")
    with pytest.raises(SystemRecoveryError):
        storage_module.copy_file_verified(
            plain,
            dest,
            expected_sha256=hashlib.sha256(b"abc").hexdigest(),
            expected_bytes=3,
        )
    with pytest.raises(SystemRecoveryError):
        storage_module.copy_file_verified(
            plain,
            tmp_path / "dest-badhash",
            expected_sha256="0" * 64,
            expected_bytes=3,
        )
    with pytest.raises(SystemRecoveryError):
        storage_module.rename_durable(tmp_path / "missing", dest)
    with pytest.raises(SystemRecoveryError):
        storage_module.rename_durable(plain, dest)
    with pytest.raises(SystemRecoveryError):
        storage_module.path_identity(tmp_path / "missing")
    link = tmp_path / "link"
    link.symlink_to(plain)
    with pytest.raises(SystemRecoveryError):
        storage_module.path_identity(link)
    with pytest.raises(SystemRecoveryError):
        storage_module.scan_tree(plain)
    bad_dir = tmp_path / "bad-dir"
    bad_dir.mkdir()
    (bad_dir / "link").symlink_to(plain)
    with pytest.raises(SystemRecoveryError):
        storage_module.scan_tree(bad_dir)
    limited = tmp_path / "limited"
    limited.mkdir()
    (limited / "one").write_bytes(b"1234")
    with pytest.raises(SystemRecoveryError):
        storage_module.scan_tree(limited, max_bytes=3)
    with pytest.raises(SystemRecoveryError):
        storage_module.scan_tree(limited, max_files=0)


def test_verify_source_selector_compatibility_and_candidate_inputs_fail_closed(tmp_path: Path, monkeypatch) -> None:
    config, _fixture, snapshot, _ = _setup_current(tmp_path, monkeypatch)
    plain = tmp_path / "plain-file"
    plain.write_bytes(b"not a sqlite database")
    with pytest.raises(SystemRecoveryError):
        database_schema_fingerprint(plain)
    with pytest.raises(SystemRecoveryError):
        resolve_source(
            config,
            target_kind="full_set",
            target_id="a" * 32,
            expected_manifest_sha256="0" * 64,
            snapshot="bad",  # type: ignore[arg-type]
        )
    with pytest.raises(SystemRecoveryError):
        resolve_source(
            config,
            target_kind="unexpected",
            target_id="a" * 32,
            expected_manifest_sha256="0" * 64,
            snapshot=snapshot,
        )
    with pytest.raises(SystemRecoveryError):
        resolve_source(
            config,
            target_kind="protection",
            target_id="a" * 32,
            expected_manifest_sha256="0" * 64,
            snapshot=snapshot,
        )

    source = VerifiedSource(
        kind="full_set",
        source_id="a" * 32,
        manifest_sha256="0" * 64,
        app_version=current_app_version(),
        schema_fingerprint="1" * 64,
        database_logical_name="database/main.sqlite3",
        database_sha256="0" * 64,
        database_bytes=1,
        files={},
        provenance={},
        configured_installation_id=configured_installation_id(config),
        installation_id="",
        control_id="",
        generation="",
        close=lambda: None,
    )
    with pytest.raises(SystemRecoveryError):
        ensure_source_compatible(config, "bad")  # type: ignore[arg-type]
    with pytest.raises(SystemRecoveryError):
        ensure_source_compatible(config, replace(source, kind="other"))
    with pytest.raises(SystemRecoveryError):
        ensure_source_compatible(config, replace(source, configured_installation_id="f" * 32))
    with pytest.raises(SystemRecoveryError):
        ensure_source_compatible(
            config,
            replace(source, kind="protection", configured_installation_id="f" * 32),
        )
    with pytest.raises(SystemRecoveryError):
        ensure_source_compatible(config, replace(source, app_version="wrong-version"))
    with pytest.raises(SystemRecoveryError):
        ensure_source_compatible(config, source, runtime_fingerprint="0" * 64)

    with pytest.raises(SystemRecoveryError):
        verify_candidate_database(tmp_path / "missing.sqlite3")
    with pytest.raises(SystemRecoveryError):
        verify_candidate_database(plain)
    link = tmp_path / "link.sqlite3"
    link.symlink_to(plain)
    with pytest.raises(SystemRecoveryError):
        verify_candidate_database(link)


def test_h2_reserve_keeps_defined_side_when_other_side_unconfigured() -> None:
    configured = H2BudgetState(
        valid=True,
        configured=True,
        scheduled_limit=20 * 1024**3,
        protection_limit=10 * 1024**3,
        scheduled_stored_bytes=1,
        protection_stored_bytes=2 * 1024**3,
    )
    paused = H2BudgetState(valid=True, configured=False)
    for current, target in ((configured, paused), (paused, configured)):
        decision = h2_admission_reserve(current, target)
        assert decision.reserve_bytes == 8 * 1024**3
        assert decision.paused_unconfigured is True
    both_null = h2_admission_reserve(paused, paused)
    assert both_null.reserve_bytes == 0 and both_null.paused_unconfigured is True
    other = H2BudgetState(
        valid=True,
        configured=True,
        scheduled_limit=20 * 1024**3,
        protection_limit=12 * 1024**3,
        scheduled_stored_bytes=0,
        protection_stored_bytes=0,
    )
    both_configured = h2_admission_reserve(configured, other)
    assert both_configured.reserve_bytes == 12 * 1024**3
    assert both_configured.paused_unconfigured is False
    # Broken/unknown/half-NULL/out-of-range sides refuse.
    for bad in (
        H2BudgetState(valid=False),
        H2BudgetState(valid=True, configured=True, scheduled_limit=10, protection_limit=None),
        H2BudgetState(valid=True, configured=True, scheduled_limit=0, protection_limit=10),
        H2BudgetState(valid=True, configured=False, protection_limit=10),
        H2BudgetState(valid=True, configured=True, scheduled_limit=10, protection_limit=10, protection_stored_bytes=-1),
    ):
        for left, right in ((bad, configured), (configured, bad)):
            with pytest.raises(SystemRecoveryError):
                h2_admission_reserve(left, right)


def test_copy_deadline_and_stop_use_real_monotonic_clock_and_mid_chunks(tmp_path: Path, monkeypatch) -> None:
    import time

    source = tmp_path / "source.bin"
    payload = b"x" * (3 * 1024 * 1024 + 17)
    source.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    with pytest.raises(SystemRecoveryError):
        storage_module.copy_file_verified(
            source,
            tmp_path / "expired.bin",
            expected_sha256=digest,
            expected_bytes=len(payload),
            deadline=time.monotonic() - 1,
        )
    assert not (tmp_path / "expired.bin").exists()

    real_read = os.read
    calls = {"n": 0}

    def counting_read(fd: int, size: int) -> bytes:
        calls["n"] += 1
        if calls["n"] == 3:
            raise AssertionError("stop was not observed between chunks")
        return real_read(fd, size)

    monkeypatch.setattr(storage_module.os, "read", counting_read)
    with pytest.raises(SystemRecoveryError):
        storage_module.copy_file_verified(
            source,
            tmp_path / "stopped.bin",
            expected_sha256=digest,
            expected_bytes=len(payload),
            stop=lambda: calls["n"] >= 2,
        )
    assert not (tmp_path / "stopped.bin").exists()
    # Hash and scan also observe guard checks between chunks.
    with pytest.raises(SystemRecoveryError):
        storage_module.hash_file_verified(
            source,
            expected_bytes=len(payload),
            expected_sha256=digest,
            stop=lambda: calls["n"] >= 1,
        )
    directory = tmp_path / "tree"
    directory.mkdir()
    (directory / "one.bin").write_bytes(payload)
    with pytest.raises(SystemRecoveryError):
        storage_module.scan_tree(directory, stop=lambda: True)
    with pytest.raises(SystemRecoveryError):
        storage_module.scan_tree(directory, deadline=time.monotonic() - 1)


def test_layout_refuses_sibling_device_mismatch_and_mount_boundaries(tmp_path: Path, monkeypatch) -> None:
    config, _fixture, _snapshot, _ = _setup_current(tmp_path, monkeypatch)
    import src.services.system_recovery_bootstrap as bootstrap

    actual_lstat = os.lstat
    report_devices = storage_module._trusted_report(config)
    parent = Path(config.upload_path)
    active = parent / "logos"
    parent_dev = actual_lstat(parent).st_dev
    foreign_dev = parent_dev + 7

    def mounted_lstat(path, *args, **kwargs):
        info = actual_lstat(path, *args, **kwargs)
        if Path(path) == active:
            values = list(info)
            values[2] = foreign_dev
            return os.stat_result(values)
        return info

    monkeypatch.setattr(storage_module, "_trusted_report", lambda supplied: {**report_devices, "logos": foreign_dev})
    monkeypatch.setattr(storage_module.os, "lstat", mounted_lstat)
    with pytest.raises(SystemRecoveryError):
        build_layout(config)
    monkeypatch.setattr(storage_module.os, "lstat", actual_lstat)

    # Distinct namespaces may live on different devices as long as each active
    # namespace shares its own parent/stage/old sibling device.
    db_active = Path(config.db_path)
    db_parent = db_active.parent

    def split_lstat(path, *args, **kwargs):
        info = actual_lstat(path, *args, **kwargs)
        if Path(path) in {db_active, db_parent}:
            values = list(info)
            values[2] = foreign_dev
            return os.stat_result(values)
        return info

    monkeypatch.setattr(
        storage_module,
        "_trusted_report",
        lambda supplied: {**report_devices, "database": foreign_dev},
    )
    monkeypatch.setattr(storage_module.os, "lstat", split_lstat)
    layout = build_layout(config)
    assert layout.db.device == foreign_dev
    assert layout.spec("logos").device == parent_dev
    monkeypatch.setattr(storage_module.os, "lstat", actual_lstat)

    # Same-device bind mount boundary is refused before any destructive probe.
    monkeypatch.setattr(
        storage_module,
        "_mount_point_for",
        lambda path: "/mounted" if Path(path) == active else "/parent",
    )
    with pytest.raises(SystemRecoveryError):
        build_layout(config)
    monkeypatch.undo()
    # Missing active directory with an otherwise valid parent layout is accepted.
    logos = Path(config.upload_path) / "logos"
    for child in logos.iterdir():
        child.unlink()
    logos.rmdir()
    assert build_layout(config).spec("logos").active == logos
    del bootstrap


def test_scan_tree_fails_closed_on_directory_scan_errors(tmp_path: Path, monkeypatch) -> None:
    base = tmp_path / "tree"
    base.mkdir()
    (base / "ok.bin").write_bytes(b"data")

    def failing_walk(top, *args, onerror=None, **kwargs):
        if onerror is not None:
            onerror(OSError("synthetic unreadable directory"))
        return iter(())

    monkeypatch.setattr(storage_module.os, "walk", failing_walk)
    with pytest.raises(SystemRecoveryError):
        storage_module.scan_tree(base)


def test_phase_guard_and_streaming_hash_bounds(tmp_path: Path) -> None:
    import time

    guard = storage_module.phase_guard("verify")
    assert guard.remaining() is not None and guard.remaining() > 0
    guard.check()
    with pytest.raises(SystemRecoveryError):
        storage_module.phase_guard("unknown-phase")
    expired = storage_module.phase_guard("verify", clock=lambda: 0.0, overall_deadline=-1.0)
    with pytest.raises(SystemRecoveryError):
        expired.check()
    stopped = storage_module.phase_guard("verify", stop=lambda: True)
    with pytest.raises(SystemRecoveryError):
        stopped.check()

    payload = b"y" * 4096
    path = tmp_path / "hash.bin"
    path.write_bytes(payload)
    digest, size = storage_module.hash_file_stream(path, max_bytes=8192)
    assert size == len(payload) and digest == hashlib.sha256(payload).hexdigest()
    with pytest.raises(SystemRecoveryError):
        storage_module.hash_file_stream(path, max_bytes=100)
    with pytest.raises(SystemRecoveryError):
        storage_module.hash_file_stream(path, max_bytes=-1)
    with pytest.raises(SystemRecoveryError):
        storage_module.hash_file_stream(path, max_bytes=8192, deadline=time.monotonic() - 1)
    with pytest.raises(SystemRecoveryError):
        storage_module.hash_file_stream(tmp_path / "missing.bin", max_bytes=8192)
    # read_file_verified enforces an explicit cap for metadata reads.
    with pytest.raises(SystemRecoveryError):
        storage_module.read_file_verified(
            path,
            expected_bytes=len(payload),
            expected_sha256=digest,
            max_bytes=100,
        )
    assert (
        storage_module.read_file_verified(
            path,
            expected_bytes=len(payload),
            expected_sha256=digest,
            max_bytes=len(payload),
        )
        == payload
    )


def test_candidate_verification_guard_and_schema_before_integrity(tmp_path: Path, monkeypatch) -> None:
    import time

    config, fixture, snapshot, _ = _setup_current(tmp_path, monkeypatch)
    with pytest.raises(SystemRecoveryError):
        verify_candidate_database(fixture.db_path, stop=lambda: True)
    with pytest.raises(SystemRecoveryError):
        verify_candidate_database(fixture.db_path, deadline=time.monotonic() - 1)
    # Schema mismatch is detected before the expensive integrity/FK checks.
    import sqlite3

    calls = {"integrity": 0}
    real_connect = sqlite3.connect

    class GuardedConnection:
        def __init__(self, inner):
            self._inner = inner

        def set_authorizer(self, fn):
            return self._inner.set_authorizer(fn)

        def set_progress_handler(self, fn, n):
            return self._inner.set_progress_handler(fn, n)

        def execute(self, sql, *args, **kwargs):
            if "integrity_check" in sql:
                calls["integrity"] += 1
            return self._inner.execute(sql, *args, **kwargs)

        def close(self):
            return self._inner.close()

    monkeypatch.setattr(
        "src.services.system_recovery_verify.sqlite3.connect",
        lambda *a, **k: GuardedConnection(real_connect(*a, **k)),
    )
    with pytest.raises(SystemRecoveryError):
        verify_candidate_database(fixture.db_path, expected_schema_fingerprint="0" * 64)
    assert calls["integrity"] == 0
    monkeypatch.undo()
    # A non-regular database path is refused.
    plain = tmp_path / "notdb.bin"
    plain.write_bytes(b"x")
    with pytest.raises(SystemRecoveryError):
        verify_candidate_database(plain)
    # Stopping during progress interrupts an expensive SQLite operation.
    import src.services.system_recovery_verify as verify_module

    def immediate_progress_stop(*, stop=None):
        return True

    with pytest.raises(SystemRecoveryError):
        verify_module.verify_candidate_database(
            fixture.db_path,
            stop=immediate_progress_stop,
        )


# --- Rg1 cooperative C7 reading through C8 source resolution (RED-first) -------


def _rg1_tree_snapshot(directory: Path) -> dict[str, tuple]:
    import stat as stat_module

    snapshot: dict[str, tuple] = {}
    for path in sorted(directory.rglob("*")):
        info = path.lstat()
        relative = path.relative_to(directory).as_posix()
        if stat_module.S_ISLNK(info.st_mode):
            snapshot[relative] = ("link", info.st_ino, info.st_mode, os.readlink(path))
        elif stat_module.S_ISDIR(info.st_mode):
            snapshot[relative] = ("dir", info.st_ino, info.st_mode)
        else:
            snapshot[relative] = (
                "file",
                info.st_ino,
                info.st_nlink,
                info.st_mode,
                info.st_size,
                hashlib.sha256(path.read_bytes()).hexdigest(),
            )
    return snapshot


def _rg1_scratch_snapshot(config) -> tuple[bool, tuple[str, ...]]:
    scratch = Path(config.system_backup_root) / "recovery" / "scratch"
    if not scratch.exists():
        return False, ()
    return True, tuple(sorted(item.name for item in scratch.iterdir()))


def _rg1_assert_full_set_clean(config, directory: Path, before_tree: dict, before_scratch: tuple) -> None:
    from src.services import system_backup_storage as backup_storage

    assert _rg1_tree_snapshot(directory) == before_tree
    assert _rg1_scratch_snapshot(config) == before_scratch
    with backup_storage.set_removal_lease(directory.parent, directory.name, timeout=0):
        pass


def _rg1_tracking_os(monkeypatch, directory: Path, wanted_logical: str | None = None):
    """Track real descriptor lifetimes without replacing ``os.open``.

    Replacing ``os.open`` would break the existing ``supports_dir_fd`` capability
    probe; instead intercept the product's regular-file opener and member opener plus
    ``os.close``/``os.read``. ``os.fstat`` EBADF checks remain the primary assertion;
    ``/proc/self/fd`` counts are optional corroboration only.
    """
    from src.services import system_backup_reader as reader_module
    from src.services import system_backup_storage as backup_storage

    real_close = os.close
    real_read = os.read
    real_open_regular = backup_storage._open_regular_nofollow
    real_open_member = reader_module._open_member
    state: dict[str, object] = {
        "acquired": [],
        "active": set(),
        "closed": set(),
        "wanted_fds": set(),
        "wanted_chunks": [],
        "regular_names": [],
        "member_names": [],
    }
    acquired: list[int] = []
    active: set[int] = set()
    closed: set[int] = set()
    wanted_fds: set[int] = set()
    wanted_chunks: list[tuple[int, int]] = []
    regular_names: list[str] = []
    member_names: list[str] = []

    def tracking_open_regular(path):
        descriptor, info = real_open_regular(path)
        acquired.append(descriptor)
        active.add(descriptor)
        regular_names.append(Path(path).name)
        return descriptor, info

    def tracking_open_member(base: Path, logical_name: str) -> int:
        descriptor = real_open_member(base, logical_name)
        acquired.append(descriptor)
        active.add(descriptor)
        member_names.append(logical_name)
        if wanted_logical is not None and logical_name == wanted_logical:
            wanted_fds.add(descriptor)
        return descriptor

    def tracking_close(descriptor: int) -> None:
        real_close(descriptor)
        active.discard(descriptor)
        closed.add(descriptor)

    def tracking_read(descriptor: int, size: int) -> bytes:
        chunk = real_read(descriptor, size)
        if descriptor in wanted_fds:
            wanted_chunks.append((len(chunk), size))
        return chunk

    monkeypatch.setattr(backup_storage, "_open_regular_nofollow", tracking_open_regular)
    monkeypatch.setattr(reader_module, "_open_member", tracking_open_member)
    monkeypatch.setattr(os, "close", tracking_close)
    monkeypatch.setattr(os, "read", tracking_read)
    state["acquired"] = acquired
    state["active"] = active
    state["closed"] = closed
    state["wanted_fds"] = wanted_fds
    state["wanted_chunks"] = wanted_chunks
    state["regular_names"] = regular_names
    state["member_names"] = member_names
    del directory
    return state


def _rg1_assert_descriptors_closed(tracker: dict) -> None:
    active = tracker["active"]
    assert isinstance(active, set)
    assert active == set()
    acquired = tracker["acquired"]
    assert isinstance(acquired, list)
    assert acquired
    for descriptor in set(acquired):
        with pytest.raises(OSError):
            os.fstat(descriptor)


def test_rg1_resolve_full_set_stop_after_real_database_chunk_should_cancel_and_clean(
    tmp_path: Path, monkeypatch
) -> None:
    import src.services.system_backup_reader as reader_module

    config, _fixture, snapshot, _ = _setup_current(tmp_path, monkeypatch)
    _source, set_id, directory, sha = _source_set(tmp_path, config)
    before_tree = _rg1_tree_snapshot(directory)
    before_scratch = _rg1_scratch_snapshot(config)
    stop = {"value": False}
    with monkeypatch.context() as scoped:
        scoped.setattr(reader_module, "_STREAM_CHUNK", 4)
        tracker = _rg1_tracking_os(scoped, directory, wanted_logical="database/main.sqlite3")
        chunks = tracker["wanted_chunks"]
        assert isinstance(chunks, list)

        def stop_after_chunk() -> bool:
            if chunks:
                stop["value"] = True
            return stop["value"]

        with pytest.raises(SystemRecoveryError) as error:
            resolve_source(
                config,
                target_kind="full_set",
                target_id=set_id,
                expected_manifest_sha256=sha,
                snapshot=snapshot,
                stop=stop_after_chunk,
            )
        assert error.value.detail == "恢复操作已取消"
        assert error.value.status == 409
        assert error.value.code == "SYSTEM_RECOVERY_INTEGRITY_FAILED"
        # The refusal must stop member reads immediately: exactly the observed first chunk.
        assert chunks == [(4, 4)]
        _rg1_assert_descriptors_closed(tracker)
        member_names = tracker["member_names"]
        assert isinstance(member_names, list) and "database/main.sqlite3" in member_names
    _rg1_assert_full_set_clean(config, directory, before_tree, before_scratch)


def test_rg1_resolve_full_set_fake_clock_should_cross_absolute_deadline_at_real_chunk(
    tmp_path: Path, monkeypatch
) -> None:
    import src.services.system_backup_reader as reader_module

    config, _fixture, snapshot, _ = _setup_current(tmp_path, monkeypatch)
    _source, set_id, directory, sha = _source_set(tmp_path, config)
    before_tree = _rg1_tree_snapshot(directory)
    before_scratch = _rg1_scratch_snapshot(config)
    clock = {"now": 0.0}
    real_read = os.read
    with monkeypatch.context() as scoped:
        scoped.setattr(reader_module, "_STREAM_CHUNK", 4)
        tracker = _rg1_tracking_os(scoped, directory, wanted_logical="database/main.sqlite3")
        chunks = tracker["wanted_chunks"]
        assert isinstance(chunks, list)

        def advancing_read(descriptor: int, size: int) -> bytes:
            chunk = real_read(descriptor, size)
            wanted = tracker["wanted_fds"]
            assert isinstance(wanted, set)
            if descriptor in wanted:
                chunks.append((len(chunk), size))
                clock["now"] = 101.0
            return chunk

        scoped.setattr(os, "read", advancing_read)
        with pytest.raises(SystemRecoveryError) as error:
            resolve_source(
                config,
                target_kind="full_set",
                target_id=set_id,
                expected_manifest_sha256=sha,
                snapshot=snapshot,
                deadline=100.0,
                clock=lambda: clock["now"],
            )
        assert error.value.detail == "恢复操作已超时"
        assert error.value.status == 409
        assert error.value.code == "SYSTEM_RECOVERY_INTEGRITY_FAILED"
        assert chunks == [(4, 4)]
        assert clock["now"] == 101.0
        _rg1_assert_descriptors_closed(tracker)
    _rg1_assert_full_set_clean(config, directory, before_tree, before_scratch)


def test_rg1_resolve_full_set_late_reader_check_after_last_hash_should_release_lease(
    tmp_path: Path, monkeypatch
) -> None:
    import json

    import src.services.system_backup_reader as reader_module

    config, _fixture, snapshot, _ = _setup_current(tmp_path, monkeypatch)
    _source, set_id, directory, sha = _source_set(tmp_path, config)
    before_tree = _rg1_tree_snapshot(directory)
    before_scratch = _rg1_scratch_snapshot(config)
    entries_count = len(json.loads((directory / "manifest.json").read_bytes())["entries"])
    assert entries_count >= 2
    real_hash = reader_module._hash_member
    stop = {"value": False}
    hashes: list[str] = []
    constructed: list[object] = []
    real_init = reader_module.PackageReader.__init__

    def hash_then_mark(base, entry, *args, **kwargs):
        value = real_hash(base, entry, *args, **kwargs)
        hashes.append(entry.logical_name)
        if len(hashes) == entries_count:
            stop["value"] = True
        return value

    def observe_init(self, *args, **kwargs):
        constructed.append(self)
        return real_init(self, *args, **kwargs)

    monkeypatch.setattr(reader_module, "_hash_member", hash_then_mark)
    monkeypatch.setattr(reader_module.PackageReader, "__init__", observe_init)
    with pytest.raises(SystemRecoveryError) as error:
        resolve_source(
            config,
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256=sha,
            snapshot=snapshot,
            stop=lambda: stop["value"],
        )
    assert len(hashes) == entries_count
    # The late check must run inside open_package before any PackageReader exists.
    assert constructed == []
    assert error.value.detail == "恢复操作已取消"
    assert error.value.status == 409
    assert error.value.code == "SYSTEM_RECOVERY_INTEGRITY_FAILED"
    _rg1_assert_full_set_clean(config, directory, before_tree, before_scratch)


def test_rg1_resolve_final_guard_refusal_should_close_owned_source_without_caller_help(
    tmp_path: Path, monkeypatch
) -> None:
    import src.services.system_recovery_verify as verify_module
    from src.services import system_backup_storage as backup_storage

    config, _fixture, snapshot, _ = _setup_current(tmp_path, monkeypatch)
    _source, set_id, directory, sha = _source_set(tmp_path, config)
    before_tree = _rg1_tree_snapshot(directory)
    before_scratch = _rg1_scratch_snapshot(config)
    original = verify_module._full_set_source
    retained = []
    milestones: list[str] = []
    stop = {"value": False}

    def actual_source_then_stop(*args, **kwargs):
        source = original(*args, **kwargs)
        retained.append(source)
        milestones.append("real-full-set-source-returned")
        stop["value"] = True
        return source

    monkeypatch.setattr(verify_module, "_full_set_source", actual_source_then_stop)
    try:
        with pytest.raises(SystemRecoveryError) as error:
            resolve_source(
                config,
                target_kind="full_set",
                target_id=set_id,
                expected_manifest_sha256=sha,
                snapshot=snapshot,
                stop=lambda: stop["value"],
            )
        assert milestones == ["real-full-set-source-returned"]
        assert len(retained) == 1
        assert error.value.detail == "恢复操作已取消"
        assert error.value.status == 409
        # The resolve branch itself must have released the acquired source lease.
        with backup_storage.set_removal_lease(directory.parent, directory.name, timeout=0):
            pass
        assert _rg1_tree_snapshot(directory) == before_tree
        assert _rg1_scratch_snapshot(config) == before_scratch
    finally:
        for source in retained:
            source.close()


def test_rg1_resolve_final_guard_close_failure_should_not_return_and_keep_context(tmp_path: Path, monkeypatch) -> None:
    import dataclasses

    import src.services.system_recovery_verify as verify_module
    from src.services import system_backup_storage as backup_storage
    from src.services.system_backup_errors import SystemBackupError

    config, _fixture, snapshot, _ = _setup_current(tmp_path, monkeypatch)
    _source, set_id, directory, sha = _source_set(tmp_path, config)
    before_tree = _rg1_tree_snapshot(directory)
    before_scratch = _rg1_scratch_snapshot(config)
    original = verify_module._full_set_source
    retained = []
    stop = {"value": False}
    close_calls = {"count": 0}
    close_failure = RuntimeError("synthetic close failure")

    def source_with_failing_close(*args, **kwargs):
        source = original(*args, **kwargs)
        retained.append(source)
        stop["value"] = True

        def failing_close() -> None:
            close_calls["count"] += 1
            raise close_failure

        return dataclasses.replace(source, close=failing_close)

    monkeypatch.setattr(verify_module, "_full_set_source", source_with_failing_close)
    try:
        with pytest.raises(RuntimeError) as error:
            resolve_source(
                config,
                target_kind="full_set",
                target_id=set_id,
                expected_manifest_sha256=sha,
                snapshot=snapshot,
                stop=lambda: stop["value"],
            )
        assert error.value is close_failure
        assert close_calls["count"] == 1
        context = error.value.__context__
        assert isinstance(context, SystemRecoveryError)
        assert context.detail == "恢复操作已取消"
        assert context.status == 409
        assert len(retained) == 1
        # A failed close does not pretend the lease was released.
        with (
            pytest.raises(SystemBackupError) as busy,
            backup_storage.set_removal_lease(directory.parent, directory.name, timeout=0),
        ):
            pass
        assert busy.value.code == "SYSTEM_BACKUP_BUSY"
        assert _rg1_tree_snapshot(directory) == before_tree
        assert _rg1_scratch_snapshot(config) == before_scratch
    finally:
        for source in retained:
            source.close()
    with backup_storage.set_removal_lease(directory.parent, directory.name, timeout=0):
        pass
