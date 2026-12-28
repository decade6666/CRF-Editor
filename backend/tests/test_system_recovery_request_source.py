"""S1 request-owned full-set consumption and atomic staged publication evidence.

All product feature lookups happen inside tests so missing new APIs fail individual
cases instead of collapsing collection. Synthetic roots only; no live data.
"""

from __future__ import annotations

import dataclasses
import inspect
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration


# --- local helpers ---------------------------------------------------------


def _api(obj, name):
    value = getattr(obj, name, None)
    assert value is not None, f"S1 API missing: {name}"
    return value


def _raw_connect(config, timeout=10.0):
    path = Path(os.path.abspath(config.system_backup_root)) / "control.sqlite3"
    return sqlite3.connect(str(path), timeout=timeout, isolation_level=None)


def _raw_exec(config, sql, params=()):
    connection = _raw_connect(config)
    try:
        return connection.execute(sql, params).rowcount
    finally:
        connection.close()


def _raw_row(config, table, key_column, key):
    connection = _raw_connect(config)
    connection.row_factory = sqlite3.Row
    try:
        row = connection.execute(f'SELECT * FROM "{table}" WHERE "{key_column}" = ?', (key,)).fetchone()
        return None if row is None else dict(row)
    finally:
        connection.close()


def _schema_rows(config):
    connection = _raw_connect(config)
    try:
        rows = connection.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name").fetchall()
        return [tuple(row) for row in rows]
    finally:
        connection.close()


def _control_rows(config):
    connection = _raw_connect(config)
    try:
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        snapshot = {}
        for table in tables:
            rows = connection.execute(f'SELECT * FROM "{table}"').fetchall()
            snapshot[table] = sorted(repr(tuple(row)) for row in rows)
        return snapshot
    finally:
        connection.close()


def _control_state(config):
    return (_schema_rows(config), _control_rows(config))


def _own_pin_id(control, request_id):
    with control._connect(write=False) as connection:
        return connection.execute(
            "SELECT source_pin_id FROM recovery_request WHERE request_id = ?", (request_id,)
        ).fetchone()[0]


def _genuine_authority(control, request_id):
    read = _api(control, "read_request_source_authority")
    return read(request_id)


def _set_directory(config, set_id):
    return Path(os.path.abspath(config.system_backup_root)) / "sets" / set_id


def _lease_is_free(directory, set_id):
    from src.services import system_backup_storage as backup_storage
    from src.services.system_backup_errors import SystemBackupError

    try:
        with backup_storage.set_removal_lease(directory.parent, set_id, timeout=0):
            pass
        return True
    except SystemBackupError as exc:
        if exc.code == "SYSTEM_BACKUP_BUSY":
            return False
        raise


def _assert_code(call, code, status=None):
    from src.services.system_recovery_errors import SystemRecoveryError

    with pytest.raises(SystemRecoveryError) as caught:
        call()
    assert caught.value.code == code, (caught.value.code, caught.value.detail)
    if status is not None:
        assert caught.value.status == status, (caught.value.status, caught.value.detail)
    return caught.value


def _subclass_instance(base_cls, instance):
    class SubRequestSourceAuthority(base_cls):
        pass

    return SubRequestSourceAuthority(**{f.name: getattr(instance, f.name) for f in dataclasses.fields(base_cls)})


class _ClosingFailsPackage:
    """Proxy for a real PackageReader whose close raises a supplied failure."""

    def __init__(self, inner, failure):
        self._inner = inner
        self.manifest = inner.manifest
        self.directory = inner.directory
        self._failure = failure

    def close(self):
        raise self._failure


class _ClosingAfterRealPackage:
    """Proxy whose close releases the real lease and then raises a supplied failure."""

    def __init__(self, inner, failure):
        self.inner = inner
        self.manifest = inner.manifest
        self.directory = inner.directory
        self._failure = failure
        self.close_calls = 0

    def close(self):
        self.close_calls += 1
        self.inner.close()
        raise self._failure


def _journal_codes(control, request_id):
    return [item.event_code for item in control.list_journal(request_id, limit=100).items]


def _count_journal(control, request_id, code):
    return _journal_codes(control, request_id).count(code)


# --- behavioral tests ------------------------------------------------------


def test_stage_target_refuses_missing_own_pin_while_real_orphan_pin_remains(tmp_path, monkeypatch):
    from src.services import system_recovery_verify as verify
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_STORAGE_INVALID, SystemRecoveryError
    from src.services.system_recovery_storage import build_layout
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, service, request_id, set_id, _session = case
        with control._connect(write=True) as connection:
            own = connection.execute(
                "SELECT source_pin_id FROM recovery_request WHERE request_id = ?", (request_id,)
            ).fetchone()[0]
            assert type(own) is int
            assert connection.execute("DELETE FROM pin WHERE pin_id = ?", (own,)).rowcount == 1
            inserted = connection.execute(
                "INSERT INTO pin(set_id, purpose, created_at) VALUES(?, 'recovery_request', ?)",
                (set_id, "2026-12-22T00:00:00Z"),
            )
            assert inserted.rowcount == 1
            assert connection.execute("SELECT COUNT(*) FROM pin WHERE set_id = ?", (set_id,)).fetchone()[0] >= 1

        opens = []
        real_open = verify.open_package

        def observing_open(*args, **kwargs):
            opens.append((args, kwargs))
            return real_open(*args, **kwargs)

        monkeypatch.setattr(verify, "open_package", observing_open)
        before = _control_state(config)
        with pytest.raises(SystemRecoveryError) as error:
            service.stage_target(request_id)
        assert error.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        assert opens == []
        assert _control_state(config) == before

        layout = build_layout(config)
        assert not Path(layout.db.artifact_path("stage", request_id)).exists()
        for kind in ("logos", "organization_logos", "history_objects"):
            assert not Path(layout.spec(kind).artifact_path("stage", request_id)).exists()
        with control._connect(write=False) as connection:
            assert (
                connection.execute("SELECT phase FROM recovery_request WHERE request_id = ?", (request_id,)).fetchone()[
                    0
                ]
                == "protection_verified"
            )


def test_stage_target_opens_full_set_package_exactly_once(tmp_path, monkeypatch):
    from src.services import system_recovery_verify as verify
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        _config, control, service, request_id, _set_id, _session = case
        real_open = verify.open_package
        opens = []

        def observing_open(*args, **kwargs):
            package = real_open(*args, **kwargs)
            opens.append(package)
            return package

        monkeypatch.setattr(verify, "open_package", observing_open)
        result = service.stage_target(request_id)
        assert result.request_id == request_id
        assert len(opens) == 1
        with control._connect(write=False) as connection:
            phase = connection.execute(
                "SELECT phase FROM recovery_request WHERE request_id = ?", (request_id,)
            ).fetchone()[0]
        assert phase == "staged_verified"


@pytest.mark.parametrize("mutation", ["wrong_purpose", "wrong_set", "shared_reference"])
def test_stage_target_refuses_misbound_pin_without_content_open_or_artifacts(tmp_path, monkeypatch, mutation):
    from src.services import system_recovery_verify as verify
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_STORAGE_INVALID
    from src.services.system_recovery_storage import build_layout
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, service, request_id, _set_id, _session = case
        own = _own_pin_id(control, request_id)
        with control._connect(write=True) as connection:
            if mutation == "wrong_purpose":
                count = connection.execute(
                    "UPDATE pin SET purpose = 'recovery_review' WHERE pin_id = ?", (own,)
                ).rowcount
            elif mutation == "wrong_set":
                count = connection.execute("UPDATE pin SET set_id = ? WHERE pin_id = ?", ("b" * 32, own)).rowcount
            else:
                count = connection.execute(
                    "INSERT INTO recovery_request(request_id,review_id,actor_user_id,actor_username,"
                    "actor_auth_version,generation,target_kind,target_id,expected_manifest_sha256,"
                    "compatibility_digest,contract_digest,target_admin_user_id,target_admin_username,"
                    "proof_verified_at,input_hash,source_pin_id,phase,outcome,created_at,updated_at)"
                    " SELECT ?, review_id, actor_user_id, actor_username, actor_auth_version, generation,"
                    " target_kind, target_id, expected_manifest_sha256, compatibility_digest, contract_digest,"
                    " target_admin_user_id, target_admin_username, proof_verified_at, ?, source_pin_id,"
                    " phase, outcome, created_at, updated_at FROM recovery_request WHERE request_id = ?",
                    ("3" * 32, "9" * 64, request_id),
                ).rowcount
            assert count == 1
        opens = []
        real_open = verify.open_package

        def observing_open(*args, **kwargs):
            opens.append(1)
            return real_open(*args, **kwargs)

        monkeypatch.setattr(verify, "open_package", observing_open)
        before = _control_state(config)
        _assert_code(lambda: service.stage_target(request_id), SYSTEM_RECOVERY_STORAGE_INVALID, 500)
        assert opens == []
        assert _control_state(config) == before
        layout = build_layout(config)
        assert not Path(layout.db.artifact_path("stage", request_id)).exists()
        for kind in ("logos", "organization_logos", "history_objects"):
            assert not Path(layout.spec(kind).artifact_path("stage", request_id)).exists()
        assert control.get_request(request_id).phase == "protection_verified"


def test_read_request_source_authority_returns_genuine_hidden_root_receipt(tmp_path, monkeypatch):
    from src.services.system_recovery_types import GenerationSnapshot
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, set_id, _session = case
        authority_cls = _api(
            __import__("src.services.system_recovery_types", fromlist=["RequestSourceAuthority"]),
            "RequestSourceAuthority",
        )
        authority = _genuine_authority(control, request_id)
        assert type(authority) is authority_cls
        record = control.get_request_record(request_id)
        view = record.view
        assert authority.request_id == request_id
        assert authority.target_kind == "full_set"
        assert authority.target_id == set_id
        assert authority.expected_manifest_sha256 == view.expected_manifest_sha256
        assert type(authority.source_pin_id) is int and authority.source_pin_id == record.source_pin_id
        assert type(authority.snapshot) is GenerationSnapshot
        assert authority.phase == "protection_verified"
        root = Path(os.path.abspath(config.system_backup_root))
        control_file = root / "control.sqlite3"
        assert authority.root_path == str(root)
        assert authority.root_identity == (root.stat().st_dev, root.stat().st_ino)
        assert authority.file_identity == (control_file.stat().st_dev, control_file.stat().st_ino)
        rendered = repr(authority)
        assert authority.root_path not in rendered
        assert str(authority.root_identity) not in rendered
        assert str(authority.file_identity) not in rendered
        field_map = {item.name: item for item in dataclasses.fields(authority_cls)}
        for name in ("root_path", "root_identity", "file_identity"):
            assert field_map[name].repr is False
        assert dataclasses.replace(authority, root_path=authority.root_path) == authority
        with pytest.raises(dataclasses.FrozenInstanceError):
            authority.phase = "quiescent"
        # No DDL or row writes happen during the authoritative read.
        before = _control_state(config)
        assert _genuine_authority(control, request_id) == authority
        assert _control_state(config) == before
        # Repr of the standard dataclass fields stays unchanged when root-bearing fields are hidden.
        assert "root_path" not in rendered and "root_identity" not in rendered and "file_identity" not in rendered


def test_read_request_source_authority_validates_caller_and_expected_shapes(tmp_path, monkeypatch):
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_INVALID_INPUT
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        _config, control, _service, request_id, _set_id, _session = case
        read = _api(control, "read_request_source_authority")
        authority = read(request_id)
        _assert_code(lambda: read("bad"), SYSTEM_RECOVERY_INVALID_INPUT, 400)
        _assert_code(lambda: read(request_id, expected="bad"), SYSTEM_RECOVERY_INVALID_INPUT, 400)
        _assert_code(lambda: read(request_id, expected=object()), SYSTEM_RECOVERY_INVALID_INPUT, 400)
        _assert_code(
            lambda: read(request_id, expected=_subclass_instance(type(authority), authority)),
            SYSTEM_RECOVERY_INVALID_INPUT,
            400,
        )
        malformed = [
            dataclasses.replace(authority, request_id="bad"),
            dataclasses.replace(authority, target_kind="protection"),
            dataclasses.replace(authority, target_id="bad"),
            dataclasses.replace(authority, expected_manifest_sha256="bad"),
            dataclasses.replace(authority, source_pin_id=True),
            dataclasses.replace(authority, source_pin_id=0),
            dataclasses.replace(authority, source_pin_id="1"),
            dataclasses.replace(authority, snapshot="bad"),
            dataclasses.replace(authority, snapshot=dataclasses.replace(authority.snapshot, counter=True)),
            dataclasses.replace(authority, phase="bogus"),
            dataclasses.replace(authority, root_path="relative/root"),
            dataclasses.replace(authority, root_identity=(1,)),
            dataclasses.replace(authority, root_identity=(True, 1)),
            dataclasses.replace(authority, file_identity="bad"),
        ]
        for item in malformed:
            _assert_code(lambda item=item: read(request_id, expected=item), SYSTEM_RECOVERY_INVALID_INPUT, 400)


def test_read_request_source_authority_rejects_phase_owner_attempt_prepared_fence_and_stored_shapes(
    tmp_path, monkeypatch
):
    from src.services.system_recovery_errors import (
        SYSTEM_RECOVERY_GENERATION_MISMATCH,
        SYSTEM_RECOVERY_STALE_STATE,
        SYSTEM_RECOVERY_STORAGE_INVALID,
    )
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, _set_id, _session = case
        read = _api(control, "read_request_source_authority")
        authority = read(request_id)
        schema_before = _schema_rows(config)
        original_request = _raw_row(config, "recovery_request", "request_id", request_id)
        original_owner = _raw_row(config, "owner", "id", 1)
        original_generation = _raw_row(config, "recovery_generation", "id", 1)
        assert original_request and original_owner and original_generation

        def expect_with_restore(sql, params, code, restore_sql, restore_params=()):
            _raw_exec(config, sql, params)
            before = _control_rows(config)
            _assert_code(lambda: read(request_id), code, 500 if code == SYSTEM_RECOVERY_STORAGE_INVALID else 409)
            assert _control_rows(config) == before
            if restore_sql:
                _raw_exec(config, restore_sql, restore_params)

        expect_with_restore(
            "UPDATE recovery_request SET phase = 'quiescent' WHERE request_id = ?",
            (request_id,),
            SYSTEM_RECOVERY_STALE_STATE,
            "UPDATE recovery_request SET phase = ? WHERE request_id = ?",
            ("protection_verified", request_id),
        )
        expect_with_restore(
            "UPDATE owner SET run_id = ? WHERE id = 1",
            ("9" * 32,),
            SYSTEM_RECOVERY_STALE_STATE,
            "UPDATE owner SET run_id = ? WHERE id = 1",
            (request_id,),
        )
        _raw_exec(
            config,
            "INSERT INTO recovery_attempt(request_id, attempt_no, process_instance_id, status, detail_code,"
            " started_at, deadline_at, finished_at) VALUES(?, 1, ?, 'in_progress', NULL,"
            " '2026-12-22T00:00:00Z', '2026-12-22T00:10:00Z', NULL)",
            (request_id, "p" * 32),
        )
        before_attempt = _control_rows(config)
        _assert_code(lambda: read(request_id), SYSTEM_RECOVERY_STALE_STATE, 409)
        assert _control_rows(config) == before_attempt
        _raw_exec(config, "DELETE FROM recovery_attempt WHERE request_id = ?", (request_id,))

        active_counter = original_generation["active_counter"]
        _raw_exec(
            config,
            "UPDATE recovery_generation SET prepared_generation = ?, prepared_counter = ?, prepared_at = ?,"
            " prepared_request_id = NULL WHERE id = 1",
            ("e" * 64, active_counter + 1, "2026-12-22T00:00:00Z"),
        )
        before_prepared = _control_rows(config)
        _assert_code(lambda: read(request_id), SYSTEM_RECOVERY_STALE_STATE, 409)
        assert _control_rows(config) == before_prepared
        _raw_exec(
            config,
            "UPDATE recovery_generation SET prepared_generation = NULL, prepared_counter = NULL,"
            " prepared_at = NULL, prepared_request_id = NULL WHERE id = 1",
        )

        seq = (
            max(
                [int(repr(row).split(",")[1].strip().strip(")")) for row in _control_rows(config)["recovery_journal"]],
                default=0,
            )
            + 1
        )
        _raw_exec(
            config,
            "INSERT INTO recovery_journal(request_id, seq, event_code, occurred_at) VALUES(?, ?, ?, ?)",
            (request_id, seq, "fence_committed", "2026-12-22T00:00:00Z"),
        )
        before_journal = _control_rows(config)
        _assert_code(lambda: read(request_id), SYSTEM_RECOVERY_STORAGE_INVALID, 500)
        assert _control_rows(config) == before_journal
        _raw_exec(config, "DELETE FROM recovery_journal WHERE request_id = ? AND seq = ?", (request_id, seq))

        original_install = _raw_row(config, "recovery_install", "id", 1)
        assert original_install
        _raw_exec(
            config,
            "INSERT INTO recovery_request_fence(request_id, installation_id, control_id, pre_counter,"
            " pre_generation, post_counter, post_generation, committed_at) VALUES(?,?,?,?,?,?,?,?)",
            (
                request_id,
                original_install["installation_id"],
                original_install["control_id"],
                active_counter,
                original_request["generation"],
                active_counter + 1,
                "f" * 64,
                "2026-12-22T00:00:00Z",
            ),
        )
        before_fence = _control_rows(config)
        _assert_code(lambda: read(request_id), SYSTEM_RECOVERY_STORAGE_INVALID, 500)
        assert _control_rows(config) == before_fence
        _raw_exec(config, "DELETE FROM recovery_request_fence WHERE request_id = ?", (request_id,))

        expect_with_restore(
            "UPDATE recovery_request SET generation = ? WHERE request_id = ?",
            ("f" * 64, request_id),
            SYSTEM_RECOVERY_GENERATION_MISMATCH,
            "UPDATE recovery_request SET generation = ? WHERE request_id = ?",
            (original_request["generation"], request_id),
        )

        malformed_updates = [
            ("target_kind", "protection"),
            ("target_id", "bad"),
            ("expected_manifest_sha256", "bad"),
            ("source_pin_id", 0),
            ("source_pin_id", "abc"),
            ("phase", ""),
        ]
        for column, value in malformed_updates:
            expect_with_restore(
                f"UPDATE recovery_request SET {column} = ? WHERE request_id = ?",
                (value, request_id),
                SYSTEM_RECOVERY_STORAGE_INVALID,
                f"UPDATE recovery_request SET {column} = ? WHERE request_id = ?",
                (original_request[column], request_id),
            )

        _raw_exec(config, "DELETE FROM pin WHERE pin_id = ?", (authority.source_pin_id,))
        before_missing = _control_rows(config)
        _assert_code(lambda: read(request_id), SYSTEM_RECOVERY_STORAGE_INVALID, 500)
        assert _control_rows(config) == before_missing
        assert _schema_rows(config) == schema_before


def test_read_request_source_authority_classifies_ineligible_source_as_unsupported_422(tmp_path, monkeypatch):
    from src.services.system_recovery_errors import (
        SYSTEM_RECOVERY_STORAGE_INVALID,
        SYSTEM_RECOVERY_UNSUPPORTED,
    )
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, set_id, _session = case
        read = _api(control, "read_request_source_authority")
        authority = read(request_id)
        original_request = _raw_row(config, "recovery_request", "request_id", request_id)
        assert original_request
        catalog_row = _raw_row(config, "set_catalog", "set_id", set_id)
        assert catalog_row
        run_row = _raw_row(config, "run", "run_id", catalog_row["run_id"])
        assert run_row

        cases = [
            (
                "run_failed",
                "UPDATE run SET status = 'failed' WHERE run_id = ?",
                (catalog_row["run_id"],),
                "UPDATE run SET status = ? WHERE run_id = ?",
                ("complete", catalog_row["run_id"]),
            ),
            (
                "run_bogus",
                "UPDATE run SET status = 'bogus' WHERE run_id = ?",
                (catalog_row["run_id"],),
                "UPDATE run SET status = ? WHERE run_id = ?",
                ("complete", catalog_row["run_id"]),
            ),
            (
                "cleanup_incomplete",
                "UPDATE set_catalog SET cleanup_complete = 0 WHERE set_id = ?",
                (set_id,),
                "UPDATE set_catalog SET cleanup_complete = 1 WHERE set_id = ?",
                (set_id,),
            ),
            (
                "unusable",
                "UPDATE set_catalog SET usable = 0 WHERE set_id = ?",
                (set_id,),
                "UPDATE set_catalog SET usable = 1 WHERE set_id = ?",
                (set_id,),
            ),
            (
                "digest_mismatch",
                "UPDATE recovery_request SET expected_manifest_sha256 = ? WHERE request_id = ?",
                ("f" * 64, request_id),
                "UPDATE recovery_request SET expected_manifest_sha256 = ? WHERE request_id = ?",
                (original_request["expected_manifest_sha256"], request_id),
            ),
        ]
        for name, mutate_sql, mutate_params, restore_sql, restore_params in cases:
            _raw_exec(config, mutate_sql, mutate_params)
            before = _control_rows(config)
            if name == "run_bogus":
                _assert_code(lambda: read(request_id), SYSTEM_RECOVERY_STORAGE_INVALID, 500)
            else:
                error = _assert_code(lambda: read(request_id), SYSTEM_RECOVERY_UNSUPPORTED, 422)
                assert error.detail == "恢复来源备份集不可用"
            assert _control_rows(config) == before
            _raw_exec(config, restore_sql, restore_params)

        _raw_exec(
            config,
            "INSERT INTO tombstone(set_id, created_at, residual_bytes) VALUES(?, '2026-12-22T00:00:00Z', NULL)",
            (set_id,),
        )
        before_tombstone = _control_rows(config)
        error = _assert_code(lambda: read(request_id), SYSTEM_RECOVERY_UNSUPPORTED, 422)
        assert error.detail == "恢复来源备份集不可用"
        assert _control_rows(config) == before_tombstone
        _raw_exec(config, "DELETE FROM tombstone WHERE set_id = ?", (set_id,))

        # The genuine authority read still succeeds after every restore.
        assert read(request_id) == authority


def test_read_request_source_authority_expected_compare_and_physical_root_drift(tmp_path, monkeypatch):
    from src.services.system_recovery_errors import (
        SYSTEM_RECOVERY_GENERATION_MISMATCH,
        SYSTEM_RECOVERY_STALE_STATE,
        SYSTEM_RECOVERY_STORAGE_INVALID,
    )
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, _set_id, _session = case
        read = _api(control, "read_request_source_authority")
        authority = read(request_id)
        schema_before = _schema_rows(config)
        for expected in (
            dataclasses.replace(authority, source_pin_id=authority.source_pin_id + 10000),
            dataclasses.replace(authority, target_id="f" * 32),
            dataclasses.replace(authority, request_id="f" * 32),
            dataclasses.replace(authority, phase="quiescent"),
            dataclasses.replace(authority, expected_manifest_sha256="f" * 64),
        ):
            _assert_code(
                lambda expected=expected: read(request_id, expected=expected), SYSTEM_RECOVERY_STALE_STATE, 409
            )
        stale_snapshot = dataclasses.replace(
            authority, snapshot=dataclasses.replace(authority.snapshot, generation="f" * 64)
        )
        _assert_code(lambda: read(request_id, expected=stale_snapshot), SYSTEM_RECOVERY_GENERATION_MISMATCH, 409)
        for expected in (
            dataclasses.replace(authority, root_path=str(tmp_path / "other-root")),
            dataclasses.replace(authority, root_identity=(authority.root_identity[0], authority.root_identity[1] + 1)),
            dataclasses.replace(authority, file_identity=(authority.file_identity[0], authority.file_identity[1] + 1)),
        ):
            _assert_code(
                lambda expected=expected: read(request_id, expected=expected), SYSTEM_RECOVERY_STORAGE_INVALID, 500
            )

        original_root = config.storage.system_backup_path
        try:
            config.storage.system_backup_path = str(tmp_path / "drifted-root")
            _assert_code(lambda: read(request_id), SYSTEM_RECOVERY_STORAGE_INVALID, 500)
            _assert_code(lambda: read(request_id, expected=authority), SYSTEM_RECOVERY_STORAGE_INVALID, 500)
        finally:
            config.storage.system_backup_path = original_root
        assert _schema_rows(config) == schema_before
        assert read(request_id) == authority


def test_connect_identified_returns_physical_identities_and_legacy_connect_hook_stays(tmp_path, monkeypatch):
    from src.services.system_recovery_control import SystemRecoveryControl
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_STORAGE_INVALID
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, _set_id, _session = case
        _api(control, "_connect_identified")
        legacy_sig = inspect.signature(SystemRecoveryControl._connect)
        assert list(legacy_sig.parameters) == ["self", "write"]
        assert legacy_sig.parameters["write"].kind is inspect.Parameter.KEYWORD_ONLY
        identified_sig = inspect.signature(SystemRecoveryControl._connect_identified)
        assert list(identified_sig.parameters) == [
            "self",
            "write",
            "expected_root_identity",
            "expected_file_identity",
        ]
        root = Path(os.path.abspath(config.system_backup_root))
        control_file = root / "control.sqlite3"
        root_identity = (root.stat().st_dev, root.stat().st_ino)
        file_identity = (control_file.stat().st_dev, control_file.stat().st_ino)
        with control._connect(write=False) as connection:
            assert isinstance(connection, sqlite3.Connection)
        with control._connect_identified(
            write=False, expected_root_identity=root_identity, expected_file_identity=file_identity
        ) as (connection, pinned_root, pinned_file):
            assert isinstance(connection, sqlite3.Connection)
            assert pinned_root == root_identity and pinned_file == file_identity
        from src.services.system_recovery_errors import SystemRecoveryError

        with (
            pytest.raises(SystemRecoveryError) as error,
            control._connect_identified(write=False, expected_root_identity=(1, 1)) as _,
        ):
            pass
        assert error.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        with (
            pytest.raises(SystemRecoveryError) as file_error,
            control._connect_identified(write=False, expected_file_identity=(1, 1)) as _,
        ):
            pass
        assert file_error.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        real_legacy = SystemRecoveryControl._connect
        calls = []

        def capture(self, *, write):
            if self is control:
                calls.append(write)
            return real_legacy(self, write=write)

        monkeypatch.setattr(SystemRecoveryControl, "_connect", capture)
        assert control.get_request(request_id).request_id == request_id
        assert calls == [False]


def test_generic_transition_request_keeps_validation_order_clock_and_shared_body(tmp_path, monkeypatch):
    from src.services.system_recovery_control import SystemRecoveryControl
    from src.services.system_recovery_errors import (
        SYSTEM_RECOVERY_INVALID_INPUT,
        SYSTEM_RECOVERY_STALE_STATE,
    )
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, _control, _service, request_id, _set_id, _session = case
        ticks = []
        fixed = datetime(2026, 12, 22, 0, 0, 0, tzinfo=timezone.utc)

        def clock():
            ticks.append(1)
            return fixed

        clock_control = SystemRecoveryControl(config, clock=clock)
        try:
            inner = _api(clock_control, "_transition_request_in")
            seen = []
            real_inner = inner

            def recording_inner(connection, rid, to_phase, now):
                seen.append((rid, to_phase, now))
                return real_inner(connection, rid, to_phase, now)

            monkeypatch.setattr(clock_control, "_transition_request_in", recording_inner)
            _assert_code(
                lambda: clock_control.transition_request("bad", to_phase="staged_verified"),
                SYSTEM_RECOVERY_INVALID_INPUT,
                400,
            )
            _assert_code(
                lambda: clock_control.transition_request(request_id, to_phase="bogus"),
                SYSTEM_RECOVERY_INVALID_INPUT,
                400,
            )
            _assert_code(
                lambda: clock_control.transition_request(request_id, to_phase="auth_fenced"),
                SYSTEM_RECOVERY_STALE_STATE,
                409,
            )
            assert ticks == []
            view = clock_control.transition_request(request_id, to_phase="staged_verified")
            assert view.phase == "staged_verified"
            assert ticks == [1]
            assert seen == [(request_id, "staged_verified", "2026-12-22T00:00:00Z")]
            updated = _raw_row(config, "recovery_request", "request_id", request_id)
            assert updated is not None and updated["updated_at"] == "2026-12-22T00:00:00Z"
        finally:
            clock_control.close()


def test_publish_staged_verified_success_uses_single_clock_and_shared_transition_body(tmp_path, monkeypatch):
    from src.services.system_recovery_control import SystemRecoveryControl
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_INVALID_INPUT
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, _set_id, _session = case
        _api(control, "publish_staged_verified")
        authority = _api(control, "read_request_source_authority")(request_id)
        ticks = []
        fixed = datetime(2026, 12, 22, 0, 0, 0, tzinfo=timezone.utc)

        def clock():
            ticks.append(1)
            return fixed

        clock_control = SystemRecoveryControl(config, clock=clock)
        try:
            _assert_code(lambda: clock_control.publish_staged_verified("bad"), SYSTEM_RECOVERY_INVALID_INPUT, 400)
            assert ticks == []
            inner = _api(clock_control, "_transition_request_in")
            seen = []

            def recording_inner(connection, rid, to_phase, now):
                seen.append((rid, to_phase, now, id(connection)))
                return inner(connection, rid, to_phase, now)

            monkeypatch.setattr(clock_control, "_transition_request_in", recording_inner)
            schema_before = _schema_rows(config)
            view = clock_control.publish_staged_verified(authority)
            assert view.phase == "staged_verified"
            assert ticks == [1]
            assert len(seen) == 1
            assert seen[0][0] == request_id and seen[0][1] == "staged_verified" and seen[0][2] == "2026-12-22T00:00:00Z"
            assert _count_journal(control, request_id, "staged_verified") == 1
            assert _schema_rows(config) == schema_before
        finally:
            clock_control.close()


def test_stage_target_adopts_one_borrowed_request_source_without_legacy_paths(tmp_path, monkeypatch):
    import src.services.system_backup_control as backup_control
    import src.services.system_recovery_service as service_module
    import src.services.system_recovery_verify as verify
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, service, request_id, set_id, _session = case
        real_resolve = _api(service_module, "resolve_request_source")
        assert real_resolve is verify.resolve_request_source
        resolve_calls = []
        preview_calls = []
        close_calls = {"n": 0}
        resolved_holder = {}

        def recording_resolve(*args, **kwargs):
            source = real_resolve(*args, **kwargs)
            real_close = source.close

            def counting_close():
                close_calls["n"] += 1
                real_close()

            wrapped = dataclasses.replace(source, close=counting_close)
            resolve_calls.append((args, kwargs, wrapped))
            resolved_holder["source"] = wrapped
            return wrapped

        real_preview = service_module.preview_recovery_source

        def recording_preview(*args, **kwargs):
            preview_calls.append((args, kwargs))
            return real_preview(*args, **kwargs)

        monkeypatch.setattr(service_module, "resolve_request_source", recording_resolve)
        monkeypatch.setattr(service_module, "preview_recovery_source", recording_preview)
        real_open = verify.open_package
        opens = []

        def observing_open(*args, **kwargs):
            opens.append((args, kwargs))
            return real_open(*args, **kwargs)

        monkeypatch.setattr(verify, "open_package", observing_open)
        legacy_calls = []

        def forbidden(*args, **kwargs):
            legacy_calls.append((args, kwargs))
            raise AssertionError("legacy/control facade path must not be used by stage_target")

        original_full_set_source = verify._full_set_source
        monkeypatch.setattr(
            verify, "_full_set_source", lambda *a, **k: legacy_calls.append((a, k)) or original_full_set_source(*a, **k)
        )
        monkeypatch.setattr(backup_control.ControlStore, "list_sets", forbidden)
        monkeypatch.setattr(backup_control.ControlStore, "is_pinned", forbidden)
        generic_transitions = []
        real_transition = control.transition_request

        def recording_transition(rid, *, to_phase):
            generic_transitions.append((rid, to_phase))
            return real_transition(rid, to_phase=to_phase)

        monkeypatch.setattr(control, "transition_request", recording_transition)
        result = service.stage_target(request_id)
        assert result.request_id == request_id
        assert len(opens) == 1
        assert len(resolve_calls) == 1
        assert len(preview_calls) == 1
        preview_source = preview_calls[0][1].get("source")
        assert preview_source is resolved_holder["source"]
        assert close_calls["n"] == 1
        assert legacy_calls == []
        assert generic_transitions == []
        assert control.get_request(request_id).phase == "staged_verified"
        assert request_id in service._stages
        assert _lease_is_free(_set_directory(config, set_id), set_id)


def test_resolve_request_source_reproofs_before_after_single_open_and_holds_lease(tmp_path, monkeypatch):
    import src.services.system_backup_control as backup_control
    from src.services import system_backup_storage as backup_storage
    from src.services import system_recovery_verify as verify
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, set_id, session = case
        resolve = _api(verify, "resolve_request_source")
        authority = _api(control, "read_request_source_authority")(request_id)
        snapshot = session.provider.snapshot()
        assert snapshot == authority.snapshot
        events = []
        read_calls = []
        real_read = control.read_request_source_authority

        def recording_read(rid, *, expected=None):
            events.append("read")
            read_calls.append((rid, expected))
            return real_read(rid, expected=expected)

        monkeypatch.setattr(control, "read_request_source_authority", recording_read)
        real_open = verify.open_package
        open_calls = []

        def recording_open(*args, **kwargs):
            events.append("open-start")
            package = real_open(*args, **kwargs)
            events.append("open-end")
            open_calls.append((args, kwargs))
            return package

        monkeypatch.setattr(verify, "open_package", recording_open)

        def forbidden(*args, **kwargs):
            raise AssertionError("resolver must not use control facade")

        monkeypatch.setattr(verify, "probe_control", forbidden)
        monkeypatch.setattr(verify, "ControlStore", type("NoStore", (), {"__init__": forbidden}))
        monkeypatch.setattr(backup_control.ControlStore, "list_sets", forbidden)
        monkeypatch.setattr(backup_control.ControlStore, "is_pinned", forbidden)
        source = resolve(config, authority, control=control, snapshot=snapshot)
        directory = _set_directory(config, set_id)
        try:
            assert events == ["read", "open-start", "open-end", "read"]
            assert len(open_calls) == 1
            assert read_calls == [(request_id, authority), (request_id, authority)]
            assert source.kind == "full_set" and source.source_id == set_id
            assert source.manifest_sha256 == authority.expected_manifest_sha256
            for logical, item in source.files.items():
                assert item.source_path == directory / logical
            assert not _lease_is_free(directory, set_id)
        finally:
            source.close()
        with backup_storage.set_removal_lease(directory.parent, set_id, timeout=0):
            pass


def test_resolve_request_source_rejects_forged_and_physical_mismatch_receipts_without_opens(tmp_path, monkeypatch):
    from src.services import system_recovery_verify as verify
    from src.services.system_recovery_errors import (
        SYSTEM_RECOVERY_GENERATION_MISMATCH,
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        SYSTEM_RECOVERY_NOT_FOUND,
        SYSTEM_RECOVERY_STALE_STATE,
        SYSTEM_RECOVERY_STORAGE_INVALID,
    )
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, _set_id, session = case
        resolve = _api(verify, "resolve_request_source")
        authority = _api(control, "read_request_source_authority")(request_id)
        snapshot = session.provider.snapshot()
        opens = []
        real_open = verify.open_package

        def observing_open(*args, **kwargs):
            opens.append(1)
            return real_open(*args, **kwargs)

        monkeypatch.setattr(verify, "open_package", observing_open)

        def rejected(bad_authority, bad_snapshot=snapshot, code=None, status=None):
            error = _assert_code(
                lambda: resolve(config, bad_authority, control=control, snapshot=bad_snapshot), code, status
            )
            assert opens == []
            return error

        for wrong_type in (None, "x", object()):
            rejected(wrong_type, code=SYSTEM_RECOVERY_INTEGRITY_FAILED, status=422)
        rejected(_subclass_instance(type(authority), authority), code=SYSTEM_RECOVERY_INTEGRITY_FAILED, status=422)
        malformed = [
            dataclasses.replace(authority, target_kind="protection"),
            dataclasses.replace(authority, source_pin_id=True),
            dataclasses.replace(authority, source_pin_id=0),
            dataclasses.replace(authority, target_id="bad"),
            dataclasses.replace(authority, expected_manifest_sha256="bad"),
            dataclasses.replace(authority, phase="bogus"),
            dataclasses.replace(authority, root_path="relative"),
            dataclasses.replace(authority, root_identity=(1,)),
            dataclasses.replace(authority, snapshot="bad"),
        ]
        for item in malformed:
            rejected(item, code=SYSTEM_RECOVERY_INTEGRITY_FAILED, status=422)
        rejected(authority, bad_snapshot="bad", code=SYSTEM_RECOVERY_INTEGRITY_FAILED, status=422)
        mismatched_snapshot = dataclasses.replace(authority.snapshot, generation="f" * 64)
        rejected(authority, bad_snapshot=mismatched_snapshot, code=SYSTEM_RECOVERY_GENERATION_MISMATCH, status=409)
        rejected(
            dataclasses.replace(authority, snapshot=mismatched_snapshot),
            code=SYSTEM_RECOVERY_GENERATION_MISMATCH,
            status=409,
        )
        for forged in (
            dataclasses.replace(authority, target_id="f" * 32),
            dataclasses.replace(authority, expected_manifest_sha256="f" * 64),
            dataclasses.replace(authority, source_pin_id=authority.source_pin_id + 10000),
            dataclasses.replace(authority, phase="quiescent"),
        ):
            rejected(forged, code=SYSTEM_RECOVERY_STALE_STATE, status=409)
        rejected(dataclasses.replace(authority, request_id="f" * 32), code=SYSTEM_RECOVERY_NOT_FOUND, status=404)
        for physical in (
            dataclasses.replace(authority, root_identity=(authority.root_identity[0], authority.root_identity[1] + 1)),
            dataclasses.replace(authority, file_identity=(authority.file_identity[0], authority.file_identity[1] + 1)),
            dataclasses.replace(authority, root_path=str(tmp_path / "other-root")),
        ):
            rejected(physical, code=SYSTEM_RECOVERY_STORAGE_INVALID, status=500)
        original_root = config.storage.system_backup_path
        try:
            config.storage.system_backup_path = str(tmp_path / "drifted-root")
            rejected(authority, code=SYSTEM_RECOVERY_STORAGE_INVALID, status=500)
        finally:
            config.storage.system_backup_path = original_root
        assert opens == []


def test_resolve_request_source_copied_receipt_requires_current_control_proof(tmp_path, monkeypatch):
    from src.services import system_recovery_verify as verify
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_STORAGE_INVALID
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, _set_id, session = case
        resolve = _api(verify, "resolve_request_source")
        authority = _api(control, "read_request_source_authority")(request_id)
        snapshot = session.provider.snapshot()
        copied = dataclasses.replace(authority)
        assert copied == authority and copied is not authority
        real_read = control.read_request_source_authority
        calls = []

        def recording_read(rid, *, expected=None):
            calls.append((rid, expected))
            return real_read(rid, expected=expected)

        monkeypatch.setattr(control, "read_request_source_authority", recording_read)
        source = resolve(config, copied, control=control, snapshot=snapshot)
        try:
            assert len(calls) == 2 and all(item[1] == copied for item in calls)
        finally:
            source.close()
        _raw_exec(config, "DELETE FROM pin WHERE pin_id = ?", (authority.source_pin_id,))
        opens = []
        real_open = verify.open_package
        monkeypatch.setattr(verify, "open_package", lambda *a, **k: opens.append(1) or real_open(*a, **k))
        _assert_code(
            lambda: resolve(config, copied, control=control, snapshot=snapshot), SYSTEM_RECOVERY_STORAGE_INVALID, 500
        )
        assert opens == []


def test_resolve_request_source_reproofs_after_open_drift_and_releases_lease(tmp_path, monkeypatch):
    from src.services import system_recovery_verify as verify
    from src.services.system_recovery_errors import (
        SYSTEM_RECOVERY_STORAGE_INVALID,
        SYSTEM_RECOVERY_UNSUPPORTED,
    )
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, set_id, session = case
        resolve = _api(verify, "resolve_request_source")
        authority = _api(control, "read_request_source_authority")(request_id)
        snapshot = session.provider.snapshot()
        directory = _set_directory(config, set_id)
        original_root = config.storage.system_backup_path
        action = {"mode": None}
        real_open = verify.open_package
        opens = []

        def drifting_open(*args, **kwargs):
            package = real_open(*args, **kwargs)
            opens.append(1)
            mode = action["mode"]
            if mode == "pin_purpose":
                _raw_exec(
                    config, "UPDATE pin SET purpose = 'recovery_review' WHERE pin_id = ?", (authority.source_pin_id,)
                )
            elif mode == "config_root":
                config.storage.system_backup_path = str(tmp_path / "drifted-root")
            elif mode == "tombstone":
                _raw_exec(
                    config,
                    "INSERT OR IGNORE INTO tombstone(set_id, created_at, residual_bytes) VALUES(?, '2026-12-22T00:00:00Z', NULL)",
                    (set_id,),
                )
            return package

        monkeypatch.setattr(verify, "open_package", drifting_open)

        # Before-open valid-state drift refuses with zero opens.
        _raw_exec(
            config,
            "INSERT INTO tombstone(set_id, created_at, residual_bytes) VALUES(?, '2026-12-22T00:00:00Z', NULL)",
            (set_id,),
        )
        _assert_code(
            lambda: resolve(config, authority, control=control, snapshot=snapshot), SYSTEM_RECOVERY_UNSUPPORTED, 422
        )
        assert opens == []
        _raw_exec(config, "DELETE FROM tombstone WHERE set_id = ?", (set_id,))

        action["mode"] = "pin_purpose"
        _assert_code(
            lambda: resolve(config, authority, control=control, snapshot=snapshot), SYSTEM_RECOVERY_STORAGE_INVALID, 500
        )
        assert opens == [1]
        assert _lease_is_free(directory, set_id)
        assert control.get_request(request_id).phase == "protection_verified"
        _raw_exec(config, "UPDATE pin SET purpose = 'recovery_request' WHERE pin_id = ?", (authority.source_pin_id,))

        action["mode"] = "config_root"
        try:
            _assert_code(
                lambda: resolve(config, authority, control=control, snapshot=snapshot),
                SYSTEM_RECOVERY_STORAGE_INVALID,
                500,
            )
        finally:
            config.storage.system_backup_path = original_root
        assert len(opens) == 2
        assert _lease_is_free(directory, set_id)

        action["mode"] = "tombstone"
        _assert_code(
            lambda: resolve(config, authority, control=control, snapshot=snapshot), SYSTEM_RECOVERY_UNSUPPORTED, 422
        )
        assert len(opens) == 3
        assert _lease_is_free(directory, set_id)
        _raw_exec(config, "DELETE FROM tombstone WHERE set_id = ?", (set_id,))
        action["mode"] = None
        assert control.get_request(request_id).phase == "protection_verified"


def test_resolve_request_source_refuses_opened_directory_or_file_path_mismatch(tmp_path, monkeypatch):
    import src.services.system_recovery_verify as verify
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_STORAGE_INVALID
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, set_id, session = case
        resolve = _api(verify, "resolve_request_source")
        authority = _api(control, "read_request_source_authority")(request_id)
        snapshot = session.provider.snapshot()
        directory = _set_directory(config, set_id)
        real_pair = verify._open_full_set_package
        closes = {"n": 0}

        def wrap_source(source):
            real_close = source.close

            def counting_close():
                closes["n"] += 1
                real_close()

            return dataclasses.replace(source, close=counting_close)

        for mode in ("opened_directory", "file_source_path"):
            closes["n"] = 0

            def altered_pair(dir_arg, target_id, digest, guard, mode=mode):
                source, opened = real_pair(dir_arg, target_id, digest, guard)
                if mode == "opened_directory":
                    return wrap_source(source), opened.parent
                files = dict(source.files)
                first_logical = "database/main.sqlite3"
                item = files[first_logical]
                files[first_logical] = dataclasses.replace(item, source_path=item.source_path.parent / "other.bin")
                return wrap_source(dataclasses.replace(source, files=files)), opened

            with monkeypatch.context() as scoped:
                scoped.setattr(verify, "_open_full_set_package", altered_pair)
                _assert_code(
                    lambda: resolve(config, authority, control=control, snapshot=snapshot),
                    SYSTEM_RECOVERY_STORAGE_INVALID,
                    500,
                )
            assert closes["n"] == 1
            assert _lease_is_free(directory, set_id)
            assert control.get_request(request_id).phase == "protection_verified"


def test_resolve_request_source_refuses_config_root_drift_between_final_reproof_and_return(tmp_path, monkeypatch):
    from src.services import system_recovery_verify as verify
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_STORAGE_INVALID
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, set_id, session = case
        resolve = _api(verify, "resolve_request_source")
        authority = _api(control, "read_request_source_authority")(request_id)
        snapshot = session.provider.snapshot()
        directory = _set_directory(config, set_id)
        original_root = config.storage.system_backup_path
        real_read = control.read_request_source_authority
        reads = {"n": 0}

        def drifting_second_read(rid, *, expected=None):
            value = real_read(rid, expected=expected)
            reads["n"] += 1
            if reads["n"] == 2:
                config.storage.system_backup_path = str(tmp_path / "drifted-root")
            return value

        monkeypatch.setattr(control, "read_request_source_authority", drifting_second_read)
        try:
            _assert_code(
                lambda: resolve(config, authority, control=control, snapshot=snapshot),
                SYSTEM_RECOVERY_STORAGE_INVALID,
                500,
            )
        finally:
            config.storage.system_backup_path = original_root
        assert reads["n"] == 2
        assert _lease_is_free(directory, set_id)
        assert control.get_request(request_id).phase == "protection_verified"


def test_resolve_request_source_guard_cancel_timeout_and_close_failure_context(tmp_path, monkeypatch):
    from src.services import system_recovery_verify as verify
    from src.services.system_recovery_errors import (
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        SYSTEM_RECOVERY_STORAGE_INVALID,
    )
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, set_id, session = case
        resolve = _api(verify, "resolve_request_source")
        authority = _api(control, "read_request_source_authority")(request_id)
        snapshot = session.provider.snapshot()
        directory = _set_directory(config, set_id)
        real_open = verify.open_package
        opens = []

        def recording_open(*args, **kwargs):
            opens.append(1)
            return real_open(*args, **kwargs)

        monkeypatch.setattr(verify, "open_package", recording_open)
        cancelled = _assert_code(
            lambda: resolve(config, authority, control=control, snapshot=snapshot, stop=lambda: True),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            409,
        )
        assert cancelled.detail == "恢复操作已取消"
        timed_out = _assert_code(
            lambda: resolve(config, authority, control=control, snapshot=snapshot, deadline=10.0, clock=lambda: 100.0),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            409,
        )
        assert timed_out.detail == "恢复操作已超时"
        assert opens == []
        assert _lease_is_free(directory, set_id)

        state = {"stop": False}
        after_open_action = {"mode": None}
        clock_now = {"t": 0.0}

        def stateful_open(*args, **kwargs):
            package = real_open(*args, **kwargs)
            opens.append(1)
            if after_open_action["mode"] == "stop":
                state["stop"] = True
            elif after_open_action["mode"] == "timeout":
                clock_now["t"] = 20.0
            return package

        monkeypatch.setattr(verify, "open_package", stateful_open)
        after_open_action["mode"] = "stop"
        error = _assert_code(
            lambda: resolve(config, authority, control=control, snapshot=snapshot, stop=lambda: state["stop"]),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            409,
        )
        assert error.detail == "恢复操作已取消"
        assert _lease_is_free(directory, set_id)
        state["stop"] = False
        after_open_action["mode"] = "timeout"
        error = _assert_code(
            lambda: resolve(
                config, authority, control=control, snapshot=snapshot, deadline=10.0, clock=lambda: clock_now["t"]
            ),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            409,
        )
        assert error.detail == "恢复操作已超时"
        assert _lease_is_free(directory, set_id)
        assert control.get_request(request_id).phase == "protection_verified"

        # Post-acquisition failure plus close failure keeps close context and source ownership.
        close_failure = RuntimeError("synthetic close failure")
        retained = []

        def proxy_open(*args, **kwargs):
            inner = real_open(*args, **kwargs)
            retained.append(inner)
            return _ClosingFailsPackage(inner, close_failure)

        monkeypatch.setattr(verify, "open_package", proxy_open)
        real_read = control.read_request_source_authority
        read_calls = {"n": 0}

        def failing_second_read(rid, *, expected=None):
            read_calls["n"] += 1
            if read_calls["n"] >= 2:
                raise SystemRecoveryError(SYSTEM_RECOVERY_STORAGE_INVALID, "synthetic reproof failure", 500)
            return real_read(rid, expected=expected)

        monkeypatch.setattr(control, "read_request_source_authority", failing_second_read)
        from src.services.system_recovery_errors import SystemRecoveryError

        with pytest.raises(RuntimeError) as raised:
            resolve(config, authority, control=control, snapshot=snapshot)
        assert raised.value is close_failure
        context = raised.value.__context__
        assert isinstance(context, SystemRecoveryError)
        assert context.code == SYSTEM_RECOVERY_STORAGE_INVALID and context.detail == "synthetic reproof failure"
        assert len(retained) == 1
        assert not _lease_is_free(directory, set_id)
        retained[0].close()
        assert _lease_is_free(directory, set_id)


def test_open_full_set_package_pair_actual_directory_and_legacy_delegation(tmp_path, monkeypatch):
    from src.services import system_recovery_verify as verify
    from src.services.system_recovery_storage import WorkGuard
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, set_id, _session = case
        open_full = _api(verify, "_open_full_set_package")
        authority = _api(control, "read_request_source_authority")(request_id)
        directory = _set_directory(config, set_id)
        pair = open_full(directory, set_id, authority.expected_manifest_sha256, WorkGuard())
        assert type(pair) is tuple and len(pair) == 2
        source, opened_directory = pair
        try:
            assert type(source) is verify.VerifiedSource
            assert opened_directory == directory
            for logical, item in source.files.items():
                assert item.source_path == directory / logical
            assert not _lease_is_free(directory, set_id)
        finally:
            source.close()
        assert _lease_is_free(directory, set_id)
        # Legacy request-less compatibility still allows any pin on the set.
        own = _own_pin_id(control, request_id)
        with control._connect(write=True) as connection:
            assert connection.execute("DELETE FROM pin WHERE pin_id = ?", (own,)).rowcount == 1
            assert (
                connection.execute(
                    "INSERT INTO pin(set_id, purpose, created_at) VALUES(?, 'recovery_request', ?)",
                    (set_id, "2026-12-22T00:00:00Z"),
                ).rowcount
                == 1
            )
        delegations = []
        real_open_full = open_full

        def recording_open_full(dir_arg, target_id, digest, guard):
            delegations.append(dir_arg)
            return real_open_full(dir_arg, target_id, digest, guard)

        monkeypatch.setattr(verify, "_open_full_set_package", recording_open_full)
        legacy = verify._full_set_source(config, set_id, authority.expected_manifest_sha256)
        try:
            assert type(legacy) is verify.VerifiedSource
            assert delegations == [directory]
        finally:
            legacy.close()
        assert _lease_is_free(directory, set_id)
        assert verify.resolve_request_source is not None


def test_preview_recovery_source_borrowed_validates_before_guard_scratch_and_never_closes(tmp_path, monkeypatch):
    from src.services import system_recovery_verify as verify
    from src.services.system_recovery_errors import (
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        SystemRecoveryError,
    )
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, set_id, session = case
        resolve = _api(verify, "resolve_request_source")
        authority = _api(control, "read_request_source_authority")(request_id)
        snapshot = session.provider.snapshot()
        preview = verify.preview_recovery_source
        assert "source" in inspect.signature(preview).parameters
        owned = resolve(config, authority, control=control, snapshot=snapshot)
        close_calls = {"n": 0}
        real_close = owned.close

        def counting_close():
            close_calls["n"] += 1
            real_close()

        borrowed = dataclasses.replace(owned, close=counting_close)
        directory = _set_directory(config, set_id)
        real_mkdtemp = verify.tempfile.mkdtemp
        created_scratch = []

        def recording_mkdtemp(*args, **kwargs):
            path = real_mkdtemp(*args, **kwargs)
            created_scratch.append(Path(path))
            return path

        monkeypatch.setattr(verify.tempfile, "mkdtemp", recording_mkdtemp)
        stop_hits = []

        def stopping_stop():
            stop_hits.append(1)
            return True

        def mismatch_call(**overrides):
            kwargs = {
                "target_kind": "full_set",
                "target_id": set_id,
                "expected_manifest_sha256": authority.expected_manifest_sha256,
                "snapshot": snapshot,
                "stop": stopping_stop,
                "source": borrowed,
            }
            kwargs.update(overrides)
            return lambda: preview(config, **kwargs)

        mismatch_cases = [
            {"source": object()},
            {"source": "bad"},
            {"snapshot": "bad"},
            {"source": _subclass_instance(verify.VerifiedSource, borrowed)},
            {"target_kind": "protection"},
            {"target_id": "f" * 32},
            {"expected_manifest_sha256": "f" * 64},
        ]
        try:
            for overrides in mismatch_cases:
                _assert_code(mismatch_call(**overrides), SYSTEM_RECOVERY_INTEGRITY_FAILED, 422)
            assert stop_hits == []
            assert created_scratch == []
            assert close_calls["n"] == 0

            resolve_calls = []
            real_resolve = verify.resolve_source

            def forbidden_resolve(*args, **kwargs):
                resolve_calls.append((args, kwargs))
                raise AssertionError("borrowed preview must not resolve a second source")

            monkeypatch.setattr(verify, "resolve_source", forbidden_resolve)
            removed = []
            real_rmtree = verify.shutil.rmtree

            def recording_rmtree(path, *args, **kwargs):
                removed.append(Path(path))
                return real_rmtree(path, *args, **kwargs)

            monkeypatch.setattr(verify.shutil, "rmtree", recording_rmtree)
            result = preview(
                config,
                target_kind="full_set",
                target_id=set_id,
                expected_manifest_sha256=authority.expected_manifest_sha256,
                snapshot=snapshot,
                source=borrowed,
            )
            assert result.source_id == set_id and sorted(result.projects) == [1, 2]
            assert resolve_calls == []
            assert len(created_scratch) == 1
            assert removed == created_scratch
            assert not created_scratch[0].exists()
            assert close_calls["n"] == 0
            assert not _lease_is_free(directory, set_id)

            # Error after own scratch creation cleans only that scratch and never borrow-close.
            created_scratch.clear()
            removed.clear()

            def failing_candidate(*args, **kwargs):
                raise SystemRecoveryError(SYSTEM_RECOVERY_INTEGRITY_FAILED, "synthetic candidate failure", 422)

            monkeypatch.setattr(verify, "verify_candidate_database", failing_candidate)
            error = _assert_code(
                lambda: preview(
                    config,
                    target_kind="full_set",
                    target_id=set_id,
                    expected_manifest_sha256=authority.expected_manifest_sha256,
                    snapshot=snapshot,
                    source=borrowed,
                ),
                SYSTEM_RECOVERY_INTEGRITY_FAILED,
                422,
            )
            assert error.detail == "synthetic candidate failure"
            assert len(created_scratch) == 1 and removed == created_scratch
            assert not created_scratch[0].exists()
            assert close_calls["n"] == 0
            assert not _lease_is_free(directory, set_id)
            monkeypatch.setattr(verify, "resolve_source", real_resolve)
        finally:
            real_close()


def test_preview_recovery_source_default_owned_mode_resolves_closes_and_cleans_scratch(tmp_path, monkeypatch):
    from src.services import system_recovery_verify as verify
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_INTEGRITY_FAILED
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, set_id, session = case
        snapshot = session.provider.snapshot()
        digest = control.get_request(request_id).expected_manifest_sha256
        directory = _set_directory(config, set_id)
        real_resolve = verify.resolve_source
        resolves = []
        closes = {"n": 0}

        def wrapped_resolve(*args, **kwargs):
            source = real_resolve(*args, **kwargs)
            resolves.append(source)
            real_close = source.close

            def counting_close():
                closes["n"] += 1
                real_close()

            return dataclasses.replace(source, close=counting_close)

        monkeypatch.setattr(verify, "resolve_source", wrapped_resolve)
        preview = verify.preview_recovery_source
        result = preview(
            config,
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256=digest,
            snapshot=snapshot,
        )
        assert result.source_id == set_id and sorted(result.projects) == [1, 2]
        assert len(resolves) == 1 and closes["n"] == 1
        assert _lease_is_free(directory, set_id)
        _assert_code(
            lambda: preview(
                config,
                target_kind="full_set",
                target_id=set_id,
                expected_manifest_sha256=digest,
                snapshot=snapshot,
                runtime_fingerprint="0" * 64,
            ),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
        )
        assert len(resolves) == 2 and closes["n"] == 2
        assert _lease_is_free(directory, set_id)


def test_stage_target_refuses_accepted_metadata_drift_before_read(tmp_path, monkeypatch):
    from src.services import system_recovery_verify as verify
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_UNSUPPORTED
    from src.services.system_recovery_storage import build_layout
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, service, request_id, set_id, _session = case
        original_request = _raw_row(config, "recovery_request", "request_id", request_id)
        assert original_request
        catalog_row = _raw_row(config, "set_catalog", "set_id", set_id)
        assert catalog_row
        opens = []
        real_open = verify.open_package
        monkeypatch.setattr(verify, "open_package", lambda *a, **k: opens.append(1) or real_open(*a, **k))
        layout = build_layout(config)

        def assert_clean_refusal():
            assert control.get_request(request_id).phase == "protection_verified"
            assert _count_journal(control, request_id, "staged_verified") == 0
            assert not Path(layout.db.artifact_path("stage", request_id)).exists()
            for kind in ("logos", "organization_logos", "history_objects"):
                assert not Path(layout.spec(kind).artifact_path("stage", request_id)).exists()

        _raw_exec(
            config,
            "INSERT INTO tombstone(set_id, created_at, residual_bytes) VALUES(?, '2026-12-22T00:00:00Z', NULL)",
            (set_id,),
        )
        try:
            _assert_code(lambda: service.stage_target(request_id), SYSTEM_RECOVERY_UNSUPPORTED, 422)
            assert opens == []
            assert_clean_refusal()
        finally:
            _raw_exec(config, "DELETE FROM tombstone WHERE set_id = ?", (set_id,))

        _raw_exec(config, "UPDATE run SET status = 'failed' WHERE run_id = ?", (catalog_row["run_id"],))
        try:
            _assert_code(lambda: service.stage_target(request_id), SYSTEM_RECOVERY_UNSUPPORTED, 422)
            assert opens == []
            assert_clean_refusal()
        finally:
            _raw_exec(config, "UPDATE run SET status = 'complete' WHERE run_id = ?", (catalog_row["run_id"],))

        _raw_exec(config, "UPDATE set_catalog SET cleanup_complete = 0 WHERE set_id = ?", (set_id,))
        try:
            _assert_code(lambda: service.stage_target(request_id), SYSTEM_RECOVERY_UNSUPPORTED, 422)
            assert opens == []
            assert_clean_refusal()
        finally:
            _raw_exec(config, "UPDATE set_catalog SET cleanup_complete = 1 WHERE set_id = ?", (set_id,))

        _raw_exec(config, "UPDATE set_catalog SET manifest_sha256 = ? WHERE set_id = ?", ("e" * 64, set_id))
        try:
            _assert_code(lambda: service.stage_target(request_id), SYSTEM_RECOVERY_UNSUPPORTED, 422)
            assert opens == []
            assert_clean_refusal()
        finally:
            _raw_exec(
                config,
                "UPDATE set_catalog SET manifest_sha256 = ? WHERE set_id = ?",
                (catalog_row["manifest_sha256"], set_id),
            )
        assert original_request["expected_manifest_sha256"]
        assert control.get_request(request_id).phase == "protection_verified"


def test_stage_target_refuses_accepted_metadata_drift_during_source_verification(tmp_path, monkeypatch):
    from src.services import system_recovery_verify as verify
    from src.services.system_recovery_errors import (
        SYSTEM_RECOVERY_STORAGE_INVALID,
        SYSTEM_RECOVERY_UNSUPPORTED,
    )
    from src.services.system_recovery_storage import build_layout
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, service, request_id, set_id, _session = case
        original_request = _raw_row(config, "recovery_request", "request_id", request_id)
        assert original_request
        catalog_row = _raw_row(config, "set_catalog", "set_id", set_id)
        assert catalog_row
        directory = _set_directory(config, set_id)
        layout = build_layout(config)
        action = {"mode": None}
        opens = []
        real_open = verify.open_package

        def drifting_open(*args, **kwargs):
            package = real_open(*args, **kwargs)
            opens.append(1)
            mode = action["mode"]
            if mode == "tombstone":
                _raw_exec(
                    config,
                    "INSERT OR IGNORE INTO tombstone(set_id, created_at, residual_bytes) VALUES(?, '2026-12-22T00:00:00Z', NULL)",
                    (set_id,),
                )
            elif mode == "run_failed":
                _raw_exec(config, "UPDATE run SET status = 'failed' WHERE run_id = ?", (catalog_row["run_id"],))
            elif mode == "cleanup_incomplete":
                _raw_exec(config, "UPDATE set_catalog SET cleanup_complete = 0 WHERE set_id = ?", (set_id,))
            elif mode == "digest_mismatch":
                _raw_exec(config, "UPDATE set_catalog SET manifest_sha256 = ? WHERE set_id = ?", ("e" * 64, set_id))
            elif mode == "malformed_target":
                _raw_exec(
                    config, "UPDATE recovery_request SET target_kind = 'protection' WHERE request_id = ?", (request_id,)
                )
            return package

        monkeypatch.setattr(verify, "open_package", drifting_open)
        for index, (mode, code, restore) in enumerate(
            [
                (
                    "tombstone",
                    SYSTEM_RECOVERY_UNSUPPORTED,
                    lambda: _raw_exec(config, "DELETE FROM tombstone WHERE set_id = ?", (set_id,)),
                ),
                (
                    "run_failed",
                    SYSTEM_RECOVERY_UNSUPPORTED,
                    lambda: _raw_exec(
                        config, "UPDATE run SET status = 'complete' WHERE run_id = ?", (catalog_row["run_id"],)
                    ),
                ),
                (
                    "cleanup_incomplete",
                    SYSTEM_RECOVERY_UNSUPPORTED,
                    lambda: _raw_exec(
                        config, "UPDATE set_catalog SET cleanup_complete = 1 WHERE set_id = ?", (set_id,)
                    ),
                ),
                (
                    "digest_mismatch",
                    SYSTEM_RECOVERY_UNSUPPORTED,
                    lambda: _raw_exec(
                        config,
                        "UPDATE set_catalog SET manifest_sha256 = ? WHERE set_id = ?",
                        (catalog_row["manifest_sha256"], set_id),
                    ),
                ),
                (
                    "malformed_target",
                    SYSTEM_RECOVERY_STORAGE_INVALID,
                    lambda: _raw_exec(
                        config,
                        "UPDATE recovery_request SET target_kind = ? WHERE request_id = ?",
                        (original_request["target_kind"], request_id),
                    ),
                ),
            ]
        ):
            action["mode"] = mode
            try:
                _assert_code(
                    lambda: service.stage_target(request_id),
                    code,
                    500 if code == SYSTEM_RECOVERY_STORAGE_INVALID else 422,
                )
            finally:
                restore()
            assert len(opens) == index + 1
            assert control.get_request(request_id).phase == "protection_verified"
            assert _count_journal(control, request_id, "staged_verified") == 0
            assert not Path(layout.db.artifact_path("stage", request_id)).exists()
            assert _lease_is_free(directory, set_id)


def test_stage_target_refuses_metadata_drift_during_staging_publication(tmp_path, monkeypatch):
    import src.services.system_recovery_service as service_module
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_UNSUPPORTED
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, service, request_id, set_id, _session = case
        publish = _api(control, "publish_staged_verified")
        assert publish is not None
        real_copy = service_module.copy_file_verified
        mutated = {"done": False}

        def mutating_copy(*args, **kwargs):
            result = real_copy(*args, **kwargs)
            if not mutated["done"]:
                mutated["done"] = True
                _raw_exec(
                    config,
                    "INSERT INTO tombstone(set_id, created_at, residual_bytes) VALUES(?, '2026-12-22T00:00:00Z', NULL)",
                    (set_id,),
                )
            return result

        monkeypatch.setattr(service_module, "copy_file_verified", mutating_copy)
        try:
            _assert_code(lambda: service.stage_target(request_id), SYSTEM_RECOVERY_UNSUPPORTED, 422)
        finally:
            _raw_exec(config, "DELETE FROM tombstone WHERE set_id = ?", (set_id,))
        assert mutated["done"] is True
        assert control.get_request(request_id).phase == "protection_verified"
        assert _count_journal(control, request_id, "staged_verified") == 0
        assert request_id in service._stages
        assert _lease_is_free(_set_directory(config, set_id), set_id)


def test_stage_target_receipt_snapshot_mismatch_refuses_before_open(tmp_path, monkeypatch):
    from src.services import system_recovery_verify as verify
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_GENERATION_MISMATCH
    from src.services.system_recovery_storage import build_layout
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, service, request_id, _set_id, _session = case
        read = _api(control, "read_request_source_authority")
        real_read = read

        def tampered_read(rid, *, expected=None):
            value = real_read(rid, expected=expected)
            return dataclasses.replace(value, snapshot=dataclasses.replace(value.snapshot, generation="f" * 64))

        monkeypatch.setattr(control, "read_request_source_authority", tampered_read)
        opens = []
        real_open = verify.open_package
        monkeypatch.setattr(verify, "open_package", lambda *a, **k: opens.append(1) or real_open(*a, **k))
        _assert_code(lambda: service.stage_target(request_id), SYSTEM_RECOVERY_GENERATION_MISMATCH, 409)
        assert opens == []
        assert control.get_request(request_id).phase == "protection_verified"
        layout = build_layout(config)
        assert not Path(layout.db.artifact_path("stage", request_id)).exists()


def test_stage_target_source_close_failure_prevents_publication_and_keeps_cache(tmp_path, monkeypatch):
    from src.services import system_recovery_verify as verify
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, service, request_id, set_id, _session = case
        publish = _api(control, "publish_staged_verified")
        publish_calls = []

        def recording_publish(authority):
            publish_calls.append(authority)
            return publish(authority)

        monkeypatch.setattr(control, "publish_staged_verified", recording_publish)
        close_failure = RuntimeError("synthetic source close failure")
        real_open = verify.open_package
        proxies = []

        def proxy_open(*args, **kwargs):
            inner = real_open(*args, **kwargs)
            proxy = _ClosingAfterRealPackage(inner, close_failure)
            proxies.append(proxy)
            return proxy

        monkeypatch.setattr(verify, "open_package", proxy_open)
        with pytest.raises(RuntimeError) as raised:
            service.stage_target(request_id)
        assert raised.value is close_failure
        assert len(proxies) == 1 and proxies[0].close_calls == 1
        assert publish_calls == []
        assert control.get_request(request_id).phase == "protection_verified"
        assert _count_journal(control, request_id, "staged_verified") == 0
        assert request_id in service._stages
        assert _lease_is_free(_set_directory(config, set_id), set_id)


def test_stage_target_staging_error_plus_source_close_failure_preserves_context_and_no_publication(
    tmp_path, monkeypatch
):
    import src.services.system_recovery_service as service_module
    from src.services import system_recovery_verify as verify
    from src.services.system_recovery_errors import SystemRecoveryError
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, service, request_id, set_id, _session = case
        publish = _api(control, "publish_staged_verified")
        publish_calls = []
        monkeypatch.setattr(
            control, "publish_staged_verified", lambda authority: publish_calls.append(authority) or publish(authority)
        )
        close_failure = RuntimeError("synthetic close failure")
        real_open = verify.open_package

        def proxy_open(*args, **kwargs):
            inner = real_open(*args, **kwargs)
            return _ClosingAfterRealPackage(inner, close_failure)

        monkeypatch.setattr(verify, "open_package", proxy_open)
        copy_error = SystemRecoveryError("SYSTEM_RECOVERY_STORAGE_INVALID", "synthetic copy failure", 500)

        def failing_copy(*args, **kwargs):
            raise copy_error

        monkeypatch.setattr(service_module, "copy_file_verified", failing_copy)
        with pytest.raises(RuntimeError) as raised:
            service.stage_target(request_id)
        assert raised.value is close_failure
        assert raised.value.__context__ is copy_error
        assert publish_calls == []
        assert control.get_request(request_id).phase == "protection_verified"
        assert _count_journal(control, request_id, "staged_verified") == 0
        assert request_id not in service._stages
        assert _lease_is_free(_set_directory(config, set_id), set_id)


def test_stage_target_commit_then_lost_ack_is_single_journal_cache_present_no_resend(tmp_path, monkeypatch):
    import src.services.system_recovery_control as control_module
    from src.services.system_recovery_errors import (
        SYSTEM_RECOVERY_OUTCOME_UNKNOWN,
        SYSTEM_RECOVERY_STALE_STATE,
    )
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, service, request_id, set_id, _session = case
        publish = _api(control, "publish_staged_verified")
        publish_calls = []
        real_commit = control_module._commit
        commits = {"n": 0}

        def commit_then_raise(connection):
            commits["n"] += 1
            real_commit(connection)
            raise RuntimeError("synthetic ACK loss after real COMMIT")

        def recording_publish(authority):
            publish_calls.append(authority)
            with monkeypatch.context() as scoped:
                scoped.setattr(control_module, "_commit", commit_then_raise)
                return publish(authority)

        monkeypatch.setattr(control, "publish_staged_verified", recording_publish)
        _assert_code(lambda: service.stage_target(request_id), SYSTEM_RECOVERY_OUTCOME_UNKNOWN, 500)
        assert commits["n"] == 1
        assert len(publish_calls) == 1
        assert control.get_request(request_id).phase == "staged_verified"
        assert _count_journal(control, request_id, "staged_verified") == 1
        assert request_id in service._stages
        assert _lease_is_free(_set_directory(config, set_id), set_id)
        rows_after_ack = _control_rows(config)
        _assert_code(lambda: service.stage_target(request_id), SYSTEM_RECOVERY_STALE_STATE, 409)
        assert len(publish_calls) == 1
        assert _control_rows(config) == rows_after_ack
        assert _count_journal(control, request_id, "staged_verified") == 1


def test_stage_target_precommit_fault_rolls_back_all_control_rows(tmp_path, monkeypatch):
    import src.services.system_recovery_control as control_module
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_OUTCOME_UNKNOWN
    from src.services.system_recovery_storage import build_layout
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, service, request_id, _set_id, _session = case
        publish = _api(control, "publish_staged_verified")
        publish_calls = []
        before = _control_state(config)

        def fault_before_commit(connection):
            raise RuntimeError("synthetic pre-COMMIT fault")

        def recording_publish(authority):
            publish_calls.append(authority)
            with monkeypatch.context() as scoped:
                scoped.setattr(control_module, "_commit", fault_before_commit)
                return publish(authority)

        monkeypatch.setattr(control, "publish_staged_verified", recording_publish)
        _assert_code(lambda: service.stage_target(request_id), SYSTEM_RECOVERY_OUTCOME_UNKNOWN, 500)
        assert len(publish_calls) == 1
        assert _control_state(config) == before
        assert control.get_request(request_id).phase == "protection_verified"
        assert _count_journal(control, request_id, "staged_verified") == 0
        layout = build_layout(config)
        assert Path(layout.db.artifact_path("stage", request_id)).exists()


@pytest.mark.parametrize(
    ("drift", "expected_code", "expected_status"),
    [
        ("tombstone", "SYSTEM_RECOVERY_UNSUPPORTED", 422),
        ("cleanup_incomplete", "SYSTEM_RECOVERY_UNSUPPORTED", 422),
        ("pin_purpose", "SYSTEM_RECOVERY_STORAGE_INVALID", 500),
        ("owner_changed", "SYSTEM_RECOVERY_STALE_STATE", 409),
        ("phase_changed", "SYSTEM_RECOVERY_STALE_STATE", 409),
        ("generation_changed", "SYSTEM_RECOVERY_GENERATION_MISMATCH", 409),
    ],
)
def test_publish_staged_verified_refuses_final_drift_leaving_no_phase_or_journal(
    tmp_path, monkeypatch, drift, expected_code, expected_status
):
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, set_id, _session = case
        publish = _api(control, "publish_staged_verified")
        authority = _api(control, "read_request_source_authority")(request_id)
        schema_before = _schema_rows(config)
        journal_before = _journal_codes(control, request_id)
        if drift == "tombstone":
            _raw_exec(
                config,
                "INSERT INTO tombstone(set_id, created_at, residual_bytes) VALUES(?, '2026-12-22T00:00:00Z', NULL)",
                (set_id,),
            )
        elif drift == "cleanup_incomplete":
            _raw_exec(config, "UPDATE set_catalog SET cleanup_complete = 0 WHERE set_id = ?", (set_id,))
        elif drift == "pin_purpose":
            _raw_exec(
                config,
                "UPDATE pin SET purpose = 'recovery_review' WHERE pin_id = ?",
                (authority.source_pin_id,),
            )
        elif drift == "owner_changed":
            _raw_exec(config, "UPDATE owner SET run_id = ? WHERE id = 1", ("9" * 32,))
        elif drift == "phase_changed":
            _raw_exec(
                config,
                "UPDATE recovery_request SET phase = 'quiescent' WHERE request_id = ?",
                (request_id,),
            )
        elif drift == "generation_changed":
            _raw_exec(config, "UPDATE recovery_generation SET active_generation = ? WHERE id = 1", ("f" * 64,))
        _assert_code(lambda: publish(authority), expected_code, expected_status)
        assert _journal_codes(control, request_id) == journal_before
        assert _schema_rows(config) == schema_before
        expected_phase = "quiescent" if drift == "phase_changed" else "protection_verified"
        assert control.get_request(request_id).phase == expected_phase


def test_publish_staged_verified_validates_caller_receipt_and_physical_identities(tmp_path, monkeypatch):
    from src.services.system_recovery_errors import (
        SYSTEM_RECOVERY_INVALID_INPUT,
        SYSTEM_RECOVERY_STALE_STATE,
        SYSTEM_RECOVERY_STORAGE_INVALID,
    )
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, _set_id, _session = case
        publish = _api(control, "publish_staged_verified")
        authority = _api(control, "read_request_source_authority")(request_id)
        before = _control_state(config)
        _assert_code(lambda: publish(None), SYSTEM_RECOVERY_INVALID_INPUT, 400)
        _assert_code(lambda: publish("bad"), SYSTEM_RECOVERY_INVALID_INPUT, 400)
        _assert_code(
            lambda: publish(_subclass_instance(type(authority), authority)), SYSTEM_RECOVERY_INVALID_INPUT, 400
        )
        _assert_code(
            lambda: publish(dataclasses.replace(authority, source_pin_id=True)),
            SYSTEM_RECOVERY_INVALID_INPUT,
            400,
        )
        _assert_code(
            lambda: publish(dataclasses.replace(authority, target_id="f" * 32)), SYSTEM_RECOVERY_STALE_STATE, 409
        )
        for physical in (
            dataclasses.replace(authority, root_identity=(authority.root_identity[0], authority.root_identity[1] + 1)),
            dataclasses.replace(authority, file_identity=(authority.file_identity[0], authority.file_identity[1] + 1)),
            dataclasses.replace(authority, root_path=str(tmp_path / "other-root")),
        ):
            _assert_code(lambda physical=physical: publish(physical), SYSTEM_RECOVERY_STORAGE_INVALID, 500)
        assert _control_state(config) == before
        original_root = config.storage.system_backup_path
        try:
            config.storage.system_backup_path = str(tmp_path / "drifted-root")
            _assert_code(lambda: publish(authority), SYSTEM_RECOVERY_STORAGE_INVALID, 500)
        finally:
            config.storage.system_backup_path = original_root
        assert _control_state(config) == before


def test_publish_staged_verified_begin_immediate_contention_and_postcommit_competitor(tmp_path, monkeypatch):
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, set_id, _session = case
        publish = _api(control, "publish_staged_verified")
        real_inner = _api(control, "_transition_request_in")
        authority = _api(control, "read_request_source_authority")(request_id)
        control_path = Path(os.path.abspath(config.system_backup_root)) / "control.sqlite3"
        hook = {
            "done": False,
            "locked": False,
            "error": None,
            "phase_before": None,
            "pin_count": None,
            "to_phase": None,
            "now": None,
        }

        def planted_inner(connection, rid, to_phase, now):
            if not hook["done"]:
                hook["done"] = True
                hook["phase_before"] = connection.execute(
                    "SELECT phase FROM recovery_request WHERE request_id = ?", (rid,)
                ).fetchone()[0]
                hook["pin_count"] = connection.execute(
                    "SELECT COUNT(*) FROM pin WHERE pin_id = ?", (authority.source_pin_id,)
                ).fetchone()[0]
                hook["to_phase"] = to_phase
                hook["now"] = now
                competitor = sqlite3.connect(str(control_path), timeout=0.0, isolation_level=None)
                try:
                    try:
                        competitor.execute("BEGIN IMMEDIATE")
                        hook["locked"] = False
                    except sqlite3.OperationalError as exc:
                        hook["locked"] = True
                        hook["error"] = str(exc)
                finally:
                    competitor.close()
            return real_inner(connection, rid, to_phase, now)

        monkeypatch.setattr(control, "_transition_request_in", planted_inner)
        view = publish(authority)
        assert view.phase == "staged_verified"
        assert hook["done"] is True
        assert hook["locked"] is True
        assert "locked" in (hook["error"] or "").lower()
        assert hook["phase_before"] == "protection_verified"
        assert hook["pin_count"] == 1
        assert hook["to_phase"] == "staged_verified"
        assert hook["now"] == "2026-12-22T00:00:00Z" or isinstance(hook["now"], str)
        assert _count_journal(control, request_id, "staged_verified") == 1
        assert control.get_request(request_id).phase == "staged_verified"
        competitor = sqlite3.connect(str(control_path), timeout=0.0, isolation_level=None)
        try:
            cursor = competitor.execute(
                "INSERT INTO tombstone(set_id, created_at, residual_bytes) VALUES(?, '2026-12-22T00:00:00Z', NULL)",
                (set_id,),
            )
            assert cursor.rowcount == 1
        finally:
            competitor.close()
        connection = _raw_connect(config)
        try:
            assert connection.execute("SELECT COUNT(*) FROM tombstone WHERE set_id = ?", (set_id,)).fetchone()[0] == 1
        finally:
            connection.close()


# --- S1/R1 non-exact receipt string fields ---------------------------------


_RECEIPT_STRING_FIELD_CASES = (
    "request_id",
    "target_kind",
    "target_id",
    "expected_manifest_sha256",
    "phase",
    "root_path",
    "snapshot.installation_id",
    "snapshot.control_id",
    "snapshot.generation",
)


def _recording_subclass(value):
    """Return a str subclass carrying genuine text plus the value-operation call log."""
    record = []

    class _RecordingString(str):
        __hash__ = str.__hash__

        def __eq__(self, other):
            record.append("__eq__")
            return True

        def __ne__(self, other):
            record.append("__ne__")
            return False

        def __len__(self):
            record.append("__len__")
            return str.__len__(self)

        def __iter__(self):
            record.append("__iter__")
            return str.__iter__(self)

    return _RecordingString(value), record


def _forge_authority_string_field(authority, field):
    """Return one receipt with exactly one string field replaced by a recording subclass."""
    if field.startswith("snapshot."):
        name = field.split(".", 1)[1]
        forged_value, record = _recording_subclass(getattr(authority.snapshot, name))
        snapshot = dataclasses.replace(authority.snapshot, **{name: forged_value})
        return dataclasses.replace(authority, snapshot=snapshot), record
    forged_value, record = _recording_subclass(getattr(authority, field))
    return dataclasses.replace(authority, **{field: forged_value}), record


def _capture_result_or_error(call):
    from src.services.system_recovery_errors import SystemRecoveryError

    try:
        return call(), None
    except SystemRecoveryError as exc:  # any other exception propagates and fails the test
        return None, exc


def _journal_max_seq(config, request_id):
    connection = _raw_connect(config)
    try:
        return connection.execute(
            "SELECT COALESCE(MAX(seq), 0) FROM recovery_journal WHERE request_id = ?", (request_id,)
        ).fetchone()[0]
    finally:
        connection.close()


def _begin_immediate_probe(control_path):
    result = {"admitted": False, "locked": False, "error": None}
    competitor = sqlite3.connect(str(control_path), timeout=0.0, isolation_level=None)
    try:
        try:
            competitor.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            result["locked"] = True
            result["error"] = str(exc)
        else:
            result["admitted"] = True
            competitor.execute("ROLLBACK")
    finally:
        competitor.close()
    return result


@pytest.mark.parametrize("field", _RECEIPT_STRING_FIELD_CASES)
def test_control_refuses_non_exact_string_receipt_fields_without_value_operations(tmp_path, monkeypatch, field):
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_INVALID_INPUT, SystemRecoveryError
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, _set_id, _session = case
        read = _api(control, "read_request_source_authority")
        publish = _api(control, "publish_staged_verified")
        authority = read(request_id)
        forged, record = _forge_authority_string_field(authority, field)
        before = _control_state(config)
        journal_before = _journal_codes(control, request_id)
        _result, read_error = _capture_result_or_error(lambda: read(request_id, expected=forged))
        assert read_error is not None, f"control read admitted non-exact {field}"
        assert type(read_error) is SystemRecoveryError, read_error
        assert (read_error.code, read_error.status) == (SYSTEM_RECOVERY_INVALID_INPUT, 400)
        _result, publish_error = _capture_result_or_error(lambda: publish(forged))
        assert publish_error is not None, f"control publish admitted non-exact {field}"
        assert type(publish_error) is SystemRecoveryError, publish_error
        assert (publish_error.code, publish_error.status) == (SYSTEM_RECOVERY_INVALID_INPUT, 400)
        assert record == []
        assert _control_state(config) == before
        assert _journal_codes(control, request_id) == journal_before
        assert control.get_request(request_id).phase == "protection_verified"


@pytest.mark.parametrize("field", _RECEIPT_STRING_FIELD_CASES)
def test_resolve_request_source_refuses_non_exact_string_fields_before_any_open(tmp_path, monkeypatch, field):
    from src.services import system_recovery_verify as verify
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_INTEGRITY_FAILED, SystemRecoveryError
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, set_id, session = case
        authority = _api(control, "read_request_source_authority")(request_id)
        exact_snapshot = session.provider.snapshot()
        assert exact_snapshot == authority.snapshot
        forged, record = _forge_authority_string_field(authority, field)
        pin_before = _own_pin_id(control, request_id)
        opens = []
        real_open = verify.open_package

        def recording_open(*args, **kwargs):
            opens.append(str(args[0]))
            return real_open(*args, **kwargs)

        monkeypatch.setattr(verify, "open_package", recording_open)
        source, error = _capture_result_or_error(
            lambda: verify.resolve_request_source(config, forged, control=control, snapshot=exact_snapshot)
        )
        try:
            assert error is not None, f"resolver admitted non-exact {field}"
            assert type(error) is SystemRecoveryError, error
            assert (error.code, error.status) == (SYSTEM_RECOVERY_INTEGRITY_FAILED, 422)
            assert opens == []
            assert record == []
            assert control.get_request(request_id).phase == "protection_verified"
            assert _own_pin_id(control, request_id) == pin_before
            assert _lease_is_free(_set_directory(config, set_id), set_id)
        finally:
            if source is not None:
                source.close()


@pytest.mark.parametrize("field", ["installation_id", "control_id", "generation"])
def test_resolve_request_source_refuses_non_exact_independent_snapshot_fields_before_any_open(
    tmp_path, monkeypatch, field
):
    from src.services import system_recovery_verify as verify
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_INTEGRITY_FAILED, SystemRecoveryError
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, set_id, session = case
        authority = _api(control, "read_request_source_authority")(request_id)
        genuine_snapshot = session.provider.snapshot()
        forged_value, record = _recording_subclass(getattr(genuine_snapshot, field))
        forged_snapshot = dataclasses.replace(genuine_snapshot, **{field: forged_value})
        pin_before = _own_pin_id(control, request_id)
        opens = []
        real_open = verify.open_package

        def recording_open(*args, **kwargs):
            opens.append(str(args[0]))
            return real_open(*args, **kwargs)

        monkeypatch.setattr(verify, "open_package", recording_open)
        source, error = _capture_result_or_error(
            lambda: verify.resolve_request_source(config, authority, control=control, snapshot=forged_snapshot)
        )
        try:
            assert error is not None, f"resolver admitted non-exact independent snapshot {field}"
            assert type(error) is SystemRecoveryError, error
            assert (error.code, error.status) == (SYSTEM_RECOVERY_INTEGRITY_FAILED, 422)
            assert opens == []
            assert record == []
            assert control.get_request(request_id).phase == "protection_verified"
            assert _own_pin_id(control, request_id) == pin_before
            assert _lease_is_free(_set_directory(config, set_id), set_id)
        finally:
            if source is not None:
                source.close()


def test_resolve_request_source_refuses_uncatalogued_alternate_set_with_non_exact_selector(tmp_path, monkeypatch):
    from src.services import system_recovery_verify as verify
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_INTEGRITY_FAILED, SystemRecoveryError
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service
    from tests.recovery_storage_helpers import (
        make_config,
        manifest_sha256,
        seed_business_database,
        write_sealed_full_set,
    )

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, set_id, _session = case
        authority = _api(control, "read_request_source_authority")(request_id)
        other_id = "b" * 32
        other_source = seed_business_database(
            make_config(tmp_path / "other-source"), project_revisions={1: 71}, target_admin=True
        )
        other_directory = write_sealed_full_set(
            config,
            other_source,
            set_id=other_id,
            installation_id_override=authority.snapshot.installation_id,
            register=False,
        )
        with control._connect(write=False) as connection:
            assert (
                connection.execute("SELECT COUNT(*) FROM set_catalog WHERE set_id = ?", (other_id,)).fetchone()[0] == 0
            )
            assert connection.execute("SELECT COUNT(*) FROM pin WHERE set_id = ?", (other_id,)).fetchone()[0] == 0
        selector, selector_record = _recording_subclass(other_id)
        digest, digest_record = _recording_subclass(manifest_sha256(other_directory))
        forged = dataclasses.replace(authority, target_id=selector, expected_manifest_sha256=digest)
        phase_before = control.get_request(request_id).phase
        pin_before = _own_pin_id(control, request_id)
        opens = []
        real_open = verify.open_package

        def recording_open(*args, **kwargs):
            opens.append(args[0])
            return real_open(*args, **kwargs)

        monkeypatch.setattr(verify, "open_package", recording_open)
        source, error = _capture_result_or_error(
            lambda: verify.resolve_request_source(config, forged, control=control, snapshot=authority.snapshot)
        )
        try:
            assert error is not None, "non-exact selector admitted an uncatalogued alternate set"
            assert type(error) is SystemRecoveryError, error
            assert (error.code, error.status) == (SYSTEM_RECOVERY_INTEGRITY_FAILED, 422)
            assert opens == []
            assert selector_record == []
            assert digest_record == []
            assert phase_before == "protection_verified"
            assert control.get_request(request_id).phase == "protection_verified"
            assert _own_pin_id(control, request_id) == pin_before
            with control._connect(write=False) as connection:
                assert (
                    connection.execute("SELECT COUNT(*) FROM set_catalog WHERE set_id = ?", (other_id,)).fetchone()[0]
                    == 0
                )
                assert connection.execute("SELECT COUNT(*) FROM pin WHERE set_id = ?", (other_id,)).fetchone()[0] == 0
            assert _lease_is_free(other_directory.parent, other_id)
            assert _lease_is_free(_set_directory(config, set_id), set_id)
        finally:
            if source is not None:
                source.close()
        genuine = verify.resolve_request_source(config, authority, control=control, snapshot=authority.snapshot)
        try:
            assert len(opens) == 1
            assert Path(os.path.abspath(opens[0])) == _set_directory(config, set_id)
            assert genuine.source_id == set_id
        finally:
            genuine.close()
        assert _lease_is_free(_set_directory(config, set_id), set_id)


def test_publish_staged_verified_recomputes_genuine_receipt_under_atomic_publication(tmp_path, monkeypatch):
    from src.services.system_recovery_types import RequestSourceAuthority
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, _service, request_id, _set_id, _session = case
        publish = _api(control, "publish_staged_verified")
        authority = _api(control, "read_request_source_authority")(request_id)
        control_path = Path(os.path.abspath(config.system_backup_root)) / "control.sqlite3"
        journal_before = _count_journal(control, request_id, "staged_verified")
        state = {
            "active": False,
            "milestone": None,
            "milestone_connection": None,
            "milestone_identities": None,
            "milestone_in_transaction": None,
            "milestone_receipt": None,
            "authority_calls": 0,
            "transition_calls": 0,
            "transition_same_connection": None,
            "transition_in_transaction": None,
            "milestone_before_transition": None,
            "competitor": None,
            "connect_kwargs": [],
            "statements_after_milestone": [],
        }
        precondition = _begin_immediate_probe(control_path)
        assert precondition["admitted"] is True and precondition["locked"] is False, precondition
        real_authority_in = control._request_source_authority_in
        real_transition = control._transition_request_in
        real_connect = control._connect_identified

        def observing_authority_in(connection, rid, identities):
            result = real_authority_in(connection, rid, identities)
            if not state["active"]:
                return result
            state["authority_calls"] += 1
            if state["milestone"] is None:
                state["milestone"] = True
                state["milestone_connection"] = connection
                state["milestone_identities"] = identities
                state["milestone_in_transaction"] = connection.in_transaction
                state["milestone_receipt"] = result
                state["competitor"] = _begin_immediate_probe(control_path)
                connection.set_trace_callback(state["statements_after_milestone"].append)
            return result

        def observing_transition(connection, rid, to_phase, now):
            if state["active"]:
                state["transition_calls"] += 1
                state["transition_same_connection"] = connection is state["milestone_connection"]
                state["transition_in_transaction"] = connection.in_transaction
                state["milestone_before_transition"] = state["milestone"] is True
            return real_transition(connection, rid, to_phase, now)

        def observing_connect(*args, **kwargs):
            if state["active"]:
                state["connect_kwargs"].append(dict(kwargs))
            return real_connect(*args, **kwargs)

        monkeypatch.setattr(control, "_request_source_authority_in", observing_authority_in)
        monkeypatch.setattr(control, "_transition_request_in", observing_transition)
        monkeypatch.setattr(control, "_connect_identified", observing_connect)
        state["active"] = True
        try:
            view = publish(authority)
        finally:
            state["active"] = False
        assert view.phase == "staged_verified"
        assert state["authority_calls"] == 1
        assert state["transition_calls"] == 1
        assert state["milestone"] is True
        assert state["milestone_in_transaction"] is True
        assert state["milestone_identities"] == (authority.root_identity, authority.file_identity)
        assert type(state["milestone_receipt"]) is RequestSourceAuthority
        assert state["milestone_receipt"] == authority
        assert state["transition_same_connection"] is True
        assert state["transition_in_transaction"] is True
        assert state["milestone_before_transition"] is True
        # One uninterrupted transaction: from recomputation on, the writer issues a single final COMMIT.
        statements = [" ".join(sql.split()).upper() for sql in state["statements_after_milestone"]]
        boundaries = ("BEGIN", "COMMIT", "END", "ROLLBACK", "SAVEPOINT", "RELEASE")
        assert [sql for sql in statements if sql.startswith(boundaries)] == ["COMMIT"], statements
        assert statements[-1] == "COMMIT"
        assert any(sql.startswith("UPDATE RECOVERY_REQUEST SET PHASE") for sql in statements)
        assert any(sql.startswith("INSERT INTO RECOVERY_JOURNAL") for sql in statements)
        competitor = state["competitor"]
        assert competitor is not None
        assert competitor["admitted"] is False
        assert competitor["locked"] is True
        assert "locked" in (competitor["error"] or "").lower()
        assert len(state["connect_kwargs"]) == 1
        connect_kwargs = state["connect_kwargs"][0]
        assert connect_kwargs["write"] is True
        assert connect_kwargs["expected_root_identity"] == authority.root_identity
        assert connect_kwargs["expected_file_identity"] == authority.file_identity
        assert control.get_request(request_id).phase == "staged_verified"
        assert _count_journal(control, request_id, "staged_verified") == journal_before + 1


def test_stage_target_precommit_fault_observes_pending_staged_publication(tmp_path, monkeypatch):
    import src.services.system_recovery_control as control_module
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_OUTCOME_UNKNOWN
    from src.services.system_recovery_storage import build_layout
    from tests.recovery_lifecycle_helpers import protection_ready_full_set_service

    with protection_ready_full_set_service(tmp_path, monkeypatch) as case:
        config, control, service, request_id, _set_id, _session = case
        publish = _api(control, "publish_staged_verified")
        authority = _api(control, "read_request_source_authority")(request_id)
        pin_before = _raw_row(config, "pin", "pin_id", authority.source_pin_id)
        assert pin_before is not None
        pre_max = _journal_max_seq(config, request_id)
        staged_before = _count_journal(control, request_id, "staged_verified")
        before = _control_state(config)
        sentinel = RuntimeError("synthetic pre-COMMIT sentinel: staged publication")
        calls = {"commit": 0}
        reached = {"flag": False}

        def fault_before_commit(connection):
            calls["commit"] += 1
            assert connection.in_transaction is True
            row = connection.execute(
                "SELECT phase FROM recovery_request WHERE request_id = ?", (request_id,)
            ).fetchone()
            assert row is not None and row[0] == "staged_verified"
            staged = connection.execute(
                "SELECT request_id, seq, event_code FROM recovery_journal WHERE request_id = ? AND seq > ?",
                (request_id, pre_max),
            ).fetchall()
            assert len(staged) == 1
            assert staged[0][0] == request_id
            assert staged[0][1] == pre_max + 1
            assert staged[0][2] == "staged_verified"
            pin = connection.execute(
                "SELECT set_id, purpose FROM pin WHERE pin_id = ?", (authority.source_pin_id,)
            ).fetchone()
            assert pin is not None
            assert tuple(pin) == (pin_before["set_id"], pin_before["purpose"])
            reached["flag"] = True
            raise sentinel

        def recording_publish(receipt):
            with monkeypatch.context() as scoped:
                scoped.setattr(control_module, "_commit", fault_before_commit)
                return publish(receipt)

        monkeypatch.setattr(control, "publish_staged_verified", recording_publish)
        error = _assert_code(lambda: service.stage_target(request_id), SYSTEM_RECOVERY_OUTCOME_UNKNOWN, 500)
        assert calls["commit"] == 1
        assert reached["flag"] is True
        assert error.__cause__ is sentinel
        assert _control_state(config) == before
        assert control.get_request(request_id).phase == "protection_verified"
        assert _count_journal(control, request_id, "staged_verified") == staged_before
        assert _journal_max_seq(config, request_id) == pre_max
        layout = build_layout(config)
        assert Path(layout.db.artifact_path("stage", request_id)).exists()
