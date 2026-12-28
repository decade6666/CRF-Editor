"""A3a full-set metadata admission integrated into publish_review / accept_request.

Synthetic control only: proves the current catalog/run metadata binding on one
opened control transaction; makes no content, root-continuity or readiness claim.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from src.services import system_recovery_control as recovery_control
from src.services import system_recovery_generation as generation
from src.services.system_backup_control import ControlStore
from src.services.system_backup_errors import SYSTEM_BACKUP_PROTECTED, SystemBackupError
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_errors import SystemRecoveryError
from src.services.system_recovery_types import (
    REVIEW_TTL_SECONDS,
    RecoveryActor,
    TargetAdminProof,
)
from tests.recovery_control_helpers import (
    FakeClock,
    direct_control_connect,
    make_config,
    write_sentinel_db,
)
from tests.recovery_lifecycle_helpers import (
    seed_full_set_review_metadata,
)

TARGET = "a" * 32
OTHER_TARGET = "b" * 32
RUN = "b" * 32
OTHER_RUN = "c" * 32
MANIFEST = "d" * 64
OTHER_MANIFEST = "9" * 64
NOT_FOUND = "SYSTEM_RECOVERY_NOT_FOUND"
REVIEW_MISMATCH = "SYSTEM_RECOVERY_REVIEW_MISMATCH"
STORAGE_INVALID = "SYSTEM_RECOVERY_STORAGE_INVALID"
OUTCOME_UNKNOWN = "SYSTEM_RECOVERY_OUTCOME_UNKNOWN"
REQUEST_CONFLICT = "SYSTEM_RECOVERY_REQUEST_CONFLICT"
BUSY = "SYSTEM_RECOVERY_BUSY"
GENERATION_MISMATCH = "SYSTEM_RECOVERY_GENERATION_MISMATCH"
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


def _actor(generation_id: str, *, user_id: int = 1, username: str = "admin") -> RecoveryActor:
    return RecoveryActor(user_id=user_id, username=username, auth_version=3, generation=generation_id)


def _proof() -> TargetAdminProof:
    return TargetAdminProof(
        target_user_id=7,
        target_username="backup-admin",
        verified_at=NOW,
    )


def _publish(
    control: SystemRecoveryControl,
    actor: RecoveryActor,
    *,
    target_id: str = TARGET,
    manifest: str = MANIFEST,
):
    return control.publish_review(
        actor,
        target_kind="full_set",
        target_id=target_id,
        expected_manifest_sha256=manifest,
        compatibility_digest="e" * 64,
        contract_digest="f" * 64,
        proof=_proof(),
    )


def _accept_kwargs(
    publication: Any,
    *,
    target_id: str = TARGET,
    manifest: str = MANIFEST,
    request_id: str = "1" * 32,
) -> dict[str, Any]:
    return {
        "request_id": request_id,
        "review_id": publication.review.review_id,
        "token": publication.token,
        "target_kind": "full_set",
        "target_id": target_id,
        "expected_manifest_sha256": manifest,
        "compatibility_digest": "e" * 64,
        "contract_digest": "f" * 64,
    }


def _seed(config: Any, *, set_id: str = TARGET, manifest: str = MANIFEST, run_id: str = RUN, origin: str = "manual"):
    seed_full_set_review_metadata(
        config,
        set_id,
        manifest_sha256=manifest,
        run_id=run_id,
        origin=origin,
    )


def _sql(config: Any, statement: str, params: tuple[Any, ...] = ()) -> None:
    with _raw(config) as connection:
        connection.execute(statement, params)
        connection.commit()


def _state(config: Any) -> tuple[int, int, int, int]:
    with _raw(config) as connection:
        return tuple(
            connection.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]
            for table in ("recovery_review", "recovery_request", "owner", "pin")
        )


def _review_rows(config: Any) -> list[tuple[Any, ...]]:
    with _raw(config) as connection:
        rows = connection.execute(
            "SELECT review_id, pin_id, target_id, expected_manifest_sha256 FROM recovery_review ORDER BY review_id"
        ).fetchall()
    return [tuple(row) for row in rows]


def _pin_rows(config: Any) -> list[tuple[Any, ...]]:
    with _raw(config) as connection:
        rows = connection.execute("SELECT pin_id, set_id, purpose FROM pin ORDER BY pin_id").fetchall()
    return [tuple(row) for row in rows]


def _request_rows(config: Any) -> list[tuple[Any, ...]]:
    with _raw(config) as connection:
        rows = connection.execute(
            "SELECT request_id, review_id, target_id, expected_manifest_sha256, phase FROM recovery_request"
            " ORDER BY request_id"
        ).fetchall()
    return [tuple(row) for row in rows]


def _catalog_row(config: Any, set_id: str = TARGET) -> tuple[Any, ...] | None:
    with _raw(config) as connection:
        row = connection.execute(
            "SELECT set_id, run_id, origin, manifest_sha256, usable, cleanup_complete FROM set_catalog"
            " WHERE set_id = ?",
            (set_id,),
        ).fetchone()
    return None if row is None else tuple(row)


def _run_row(config: Any, run_id: str = RUN) -> tuple[Any, ...] | None:
    with _raw(config) as connection:
        row = connection.execute(
            "SELECT run_id, origin, status, set_id FROM run WHERE run_id = ?",
            (run_id,),
        ).fetchone()
    return None if row is None else tuple(row)


def _journal_rows(config: Any, request_id: str = "1" * 32) -> list[tuple[Any, ...]]:
    with _raw(config) as connection:
        rows = connection.execute(
            "SELECT seq, event_code, occurred_at FROM recovery_journal WHERE request_id = ? ORDER BY seq",
            (request_id,),
        ).fetchall()
    return [tuple(row) for row in rows]


def _snapshot_control_metadata(config: Any) -> dict[str, Any]:
    with _raw(config) as connection:
        tables = {
            row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        }
        order = {
            "catalog": ("set_catalog", "ORDER BY set_id"),
            "runs": ("run", "ORDER BY run_id"),
            "tombstones": ("tombstone", "ORDER BY set_id"),
            "pins": ("pin", "ORDER BY pin_id"),
            "reviews": ("recovery_review", "ORDER BY review_id"),
        }
        result: dict[str, Any] = {}
        for key, (table, ordering) in order.items():
            if table not in tables:
                result[key] = "missing"
            else:
                result[key] = [tuple(row) for row in connection.execute(f"SELECT * FROM {table} {ordering}").fetchall()]
        return result


# --- valid metadata admission -------------------------------------------------


@pytest.mark.integration
def test_should_admit_publish_and_accept_when_complete_run_binds_registered_catalog(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        actor = _actor(snapshot.generation)
        publication = _publish(control, actor)
        assert publication.review.target_id == TARGET
        assert publication.review.expected_manifest_sha256 == MANIFEST
        assert _pin_rows(config) == [(publication.review.pin_id, TARGET, "recovery_review")]
        assert _review_rows(config) == [(publication.review.review_id, publication.review.pin_id, TARGET, MANIFEST)]
        accepted = control.accept_request(actor, **_accept_kwargs(publication))
        assert accepted.replayed is False
        assert accepted.request.target_id == TARGET
        assert accepted.request.expected_manifest_sha256 == MANIFEST
        assert _state(config) == (0, 1, 1, 1)
        assert _pin_rows(config) == [(publication.review.pin_id, TARGET, "recovery_request")]
        assert control.get_request("1" * 32).phase == "accepted"
    finally:
        control.close()


@pytest.mark.integration
@pytest.mark.parametrize("origin", ["manual", "scheduled"])
def test_should_admit_both_supported_run_origins(tmp_path: Path, origin: str) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config, origin=origin)
        actor = _actor(snapshot.generation)
        publication = _publish(control, actor)
        accepted = control.accept_request(actor, **_accept_kwargs(publication))
        assert accepted.replayed is False
        assert _state(config) == (0, 1, 1, 1)
    finally:
        control.close()


@pytest.mark.integration
def test_should_remain_idempotent_for_identical_seed_and_reject_contradictory_seed(tmp_path: Path) -> None:
    config, _clock, _snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        before = _snapshot_control_metadata(config)
        _seed(config)
        assert _snapshot_control_metadata(config) == before
        with pytest.raises(AssertionError):
            _seed(config, manifest=OTHER_MANIFEST)
        with pytest.raises(AssertionError):
            _seed(config, origin="scheduled")
        with pytest.raises(AssertionError):
            _seed(config, run_id=OTHER_RUN)
        assert _snapshot_control_metadata(config) == before
    finally:
        control.close()


# --- publish refusals: missing/known-unavailable -> 404, malformed -> 500 -------


@pytest.mark.integration
@pytest.mark.parametrize(
    "condition",
    [
        "missing_catalog",
        "unusable",
        "cleanup_incomplete",
        "manifest_changed",
        "tombstoned",
        "missing_run",
        "earlier_run_null_set",
        "failed",
        "interrupted",
        "cancelled",
        "publishing",
        "capturing",
        "accepted",
        "origin_mismatch",
        "run_set_other",
    ],
)
def test_should_refuse_publish_when_source_unavailable_without_writing_any_state(
    tmp_path: Path, condition: str
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        changes: dict[str, list[tuple[str, tuple[Any, ...]]]] = {
            "missing_catalog": [("DELETE FROM set_catalog WHERE set_id = ?", (TARGET,))],
            "unusable": [("UPDATE set_catalog SET usable = 0 WHERE set_id = ?", (TARGET,))],
            "cleanup_incomplete": [("UPDATE set_catalog SET cleanup_complete = 0 WHERE set_id = ?", (TARGET,))],
            "manifest_changed": [
                ("UPDATE set_catalog SET manifest_sha256 = ? WHERE set_id = ?", (OTHER_MANIFEST, TARGET))
            ],
            "tombstoned": [("INSERT INTO tombstone(set_id, created_at) VALUES(?, ?)", (TARGET, NOW))],
            "missing_run": [("DELETE FROM run WHERE run_id = ?", (RUN,))],
            "earlier_run_null_set": [("UPDATE run SET set_id = NULL WHERE run_id = ?", (RUN,))],
            "failed": [("UPDATE run SET status = 'failed' WHERE run_id = ?", (RUN,))],
            "interrupted": [("UPDATE run SET status = 'interrupted' WHERE run_id = ?", (RUN,))],
            "cancelled": [("UPDATE run SET status = 'cancelled' WHERE run_id = ?", (RUN,))],
            "publishing": [("UPDATE run SET status = 'publishing' WHERE run_id = ?", (RUN,))],
            "capturing": [("UPDATE run SET status = 'capturing' WHERE run_id = ?", (RUN,))],
            "accepted": [("UPDATE run SET status = 'accepted' WHERE run_id = ?", (RUN,))],
            "origin_mismatch": [("UPDATE run SET origin = 'scheduled' WHERE run_id = ?", (RUN,))],
            "run_set_other": [("UPDATE run SET set_id = ? WHERE run_id = ?", (OTHER_TARGET, RUN))],
        }
        for statement, params in changes[condition]:
            _sql(config, statement, params)
        actor = _actor(snapshot.generation)
        before = _snapshot_control_metadata(config)
        with pytest.raises(SystemRecoveryError) as error:
            _publish(control, actor)
        assert (error.value.code, error.value.status) == (NOT_FOUND, 404)
        assert _snapshot_control_metadata(config) == before
        assert _state(config) == (0, 0, 0, 0)
    finally:
        control.close()


@pytest.mark.integration
def test_should_refuse_publish_on_tombstone_even_when_catalog_and_run_remain(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        _sql(config, "INSERT INTO tombstone(set_id, created_at) VALUES(?, ?)", (TARGET, NOW))
        assert _catalog_row(config) is not None and _run_row(config) is not None
        before = _snapshot_control_metadata(config)
        with pytest.raises(SystemRecoveryError) as error:
            _publish(control, _actor(snapshot.generation))
        assert (error.value.code, error.value.status) == (NOT_FOUND, 404)
        assert _snapshot_control_metadata(config) == before
    finally:
        control.close()


@pytest.mark.integration
@pytest.mark.parametrize(
    "condition",
    [
        "usable_text",
        "usable_float",
        "usable_two",
        "usable_negative",
        "cleanup_text",
        "cleanup_float",
        "cleanup_two",
        "manifest_uppercase",
        "manifest_short",
        "manifest_text_type",
        "catalog_run_malformed",
        "catalog_run_uppercase",
        "catalog_origin_unknown",
        "catalog_origin_type",
        "run_status_unknown",
        "run_status_type",
        "run_set_malformed",
        "run_origin_type",
    ],
)
def test_should_refuse_publish_on_malformed_stored_metadata_as_storage_invalid(tmp_path: Path, condition: str) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        changes: dict[str, tuple[str, tuple[Any, ...]]] = {
            "usable_text": ("UPDATE set_catalog SET usable = ? WHERE set_id = ?", ("yes", TARGET)),
            "usable_float": ("UPDATE set_catalog SET usable = ? WHERE set_id = ?", (0.5, TARGET)),
            "usable_two": ("UPDATE set_catalog SET usable = 2 WHERE set_id = ?", (TARGET,)),
            "usable_negative": ("UPDATE set_catalog SET usable = -1 WHERE set_id = ?", (TARGET,)),
            "cleanup_text": ("UPDATE set_catalog SET cleanup_complete = ? WHERE set_id = ?", ("yes", TARGET)),
            "cleanup_float": ("UPDATE set_catalog SET cleanup_complete = ? WHERE set_id = ?", (0.5, TARGET)),
            "cleanup_two": ("UPDATE set_catalog SET cleanup_complete = 2 WHERE set_id = ?", (TARGET,)),
            "manifest_uppercase": (
                "UPDATE set_catalog SET manifest_sha256 = ? WHERE set_id = ?",
                (MANIFEST.upper(), TARGET),
            ),
            "manifest_short": ("UPDATE set_catalog SET manifest_sha256 = ? WHERE set_id = ?", ("d" * 63, TARGET)),
            "manifest_text_type": ("UPDATE set_catalog SET manifest_sha256 = ? WHERE set_id = ?", (12345, TARGET)),
            "catalog_run_malformed": ("UPDATE set_catalog SET run_id = ? WHERE set_id = ?", ("malformed", TARGET)),
            "catalog_run_uppercase": ("UPDATE set_catalog SET run_id = ? WHERE set_id = ?", (RUN.upper(), TARGET)),
            "catalog_origin_unknown": ("UPDATE set_catalog SET origin = ? WHERE set_id = ?", ("other", TARGET)),
            "catalog_origin_type": ("UPDATE set_catalog SET origin = ? WHERE set_id = ?", (123, TARGET)),
            "run_status_unknown": ("UPDATE run SET status = ? WHERE run_id = ?", ("made_up", RUN)),
            "run_status_type": ("UPDATE run SET status = ? WHERE run_id = ?", (5, RUN)),
            "run_set_malformed": ("UPDATE run SET set_id = ? WHERE run_id = ?", ("malformed", RUN)),
            "run_origin_type": ("UPDATE run SET origin = ? WHERE run_id = ?", (b"manual", RUN)),
        }
        statement, params = changes[condition]
        _sql(config, statement, params)
        before = _snapshot_control_metadata(config)
        with pytest.raises(SystemRecoveryError) as error:
            _publish(control, _actor(snapshot.generation))
        assert (error.value.code, error.value.status) == (STORAGE_INVALID, 500)
        assert _snapshot_control_metadata(config) == before
        assert _state(config) == (0, 0, 0, 0)
    finally:
        control.close()


@pytest.mark.integration
def test_should_keep_malformed_catalog_run_id_storage_invalid_even_without_run_row(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        _sql(config, "UPDATE set_catalog SET run_id = ? WHERE set_id = ?", ("malformed", TARGET))
        _sql(config, "DELETE FROM run WHERE run_id = ?", (RUN,))
        before = _snapshot_control_metadata(config)
        with pytest.raises(SystemRecoveryError) as error:
            _publish(control, _actor(snapshot.generation))
        assert (error.value.code, error.value.status) == (STORAGE_INVALID, 500)
        assert _snapshot_control_metadata(config) == before
    finally:
        control.close()


@pytest.mark.integration
@pytest.mark.parametrize("condition", ["missing_catalog_table", "missing_run_table", "missing_tombstone_table"])
def test_should_refuse_publish_on_missing_metadata_table_without_healing_schema(tmp_path: Path, condition: str) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        table = {
            "missing_catalog_table": "set_catalog",
            "missing_run_table": "run",
            "missing_tombstone_table": "tombstone",
        }[condition]
        _sql(config, f"DROP TABLE {table}")
        schema_before = _schema_rows(config)
        with pytest.raises(SystemRecoveryError) as error:
            _publish(control, _actor(snapshot.generation))
        assert (error.value.code, error.value.status) == (STORAGE_INVALID, 500)
        assert _schema_rows(config) == schema_before
        assert _state(config) == (0, 0, 0, 0)
    finally:
        control.close()


def _schema_rows(config: Any) -> list[tuple[Any, ...]]:
    with _raw(config) as connection:
        rows = connection.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name").fetchall()
    return [tuple(row) for row in rows]


@pytest.mark.integration
@pytest.mark.parametrize("kind", ["wrong_column_type", "extra_column_name"])
def test_should_refuse_publish_on_altered_metadata_schema_without_healing(tmp_path: Path, kind: str) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        if kind == "wrong_column_type":
            _sql(config, "ALTER TABLE set_catalog RENAME TO set_catalog_old")
            _sql(
                config,
                "CREATE TABLE set_catalog (set_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, origin TEXT NOT NULL,"
                " manifest_sha256 TEXT NOT NULL, usable BLOB, cleanup_complete INTEGER NOT NULL DEFAULT 1)",
            )
            _sql(config, "DROP TABLE set_catalog_old")
        else:
            _sql(config, "ALTER TABLE set_catalog RENAME TO set_catalog_old")
            _sql(
                config,
                "CREATE TABLE set_catalog (set_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, origin TEXT NOT NULL,"
                " manifest_sha256 TEXT NOT NULL, usable INTEGER NOT NULL, cleanup_complete INTEGER NOT NULL)",
            )
            _sql(config, "DROP TABLE set_catalog_old")
        schema_before = _schema_rows(config)
        with pytest.raises(SystemRecoveryError) as error:
            _publish(control, _actor(snapshot.generation))
        assert (error.value.code, error.value.status) == (STORAGE_INVALID, 500)
        assert _schema_rows(config) == schema_before
        assert _state(config) == (0, 0, 0, 0)
    finally:
        control.close()


@pytest.mark.integration
@pytest.mark.parametrize("kind", ["catalog_set_key", "catalog_run_key"])
def test_should_not_treat_case_insensitive_altered_key_columns_as_matching_metadata(tmp_path: Path, kind: str) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        if kind == "catalog_set_key":
            _sql(config, "ALTER TABLE set_catalog RENAME TO set_catalog_old")
            _sql(
                config,
                "CREATE TABLE set_catalog (set_id TEXT PRIMARY KEY COLLATE NOCASE, run_id TEXT NOT NULL,"
                " origin TEXT NOT NULL, captured_at TEXT NOT NULL, completed_at TEXT NOT NULL,"
                " byte_count INTEGER NOT NULL, project_count INTEGER NOT NULL, active_project_count INTEGER NOT NULL,"
                " manifest_sha256 TEXT NOT NULL, usable INTEGER NOT NULL, protected_reasons TEXT NOT NULL,"
                " cleanup_complete INTEGER NOT NULL)",
            )
            _sql(config, "UPDATE set_catalog_old SET set_id = ?", (TARGET.upper(),))
            with _raw(config) as connection:
                connection.execute("INSERT INTO set_catalog SELECT * FROM set_catalog_old")
                connection.commit()
            _sql(config, "DROP TABLE set_catalog_old")
        else:
            _sql(config, "ALTER TABLE run RENAME TO run_old")
            _sql(
                config,
                "CREATE TABLE run (run_id TEXT PRIMARY KEY COLLATE NOCASE, origin TEXT NOT NULL,"
                " status TEXT NOT NULL, actor_user_id INTEGER, actor_username TEXT, auth_version INTEGER,"
                " request_id TEXT, input_hash TEXT NOT NULL, created_at TEXT NOT NULL, capture_started_at TEXT,"
                " capture_completed_at TEXT, completed_at TEXT, set_id TEXT, error_code TEXT, error_detail TEXT)",
            )
            _sql(config, "UPDATE run_old SET run_id = ? WHERE run_id = ?", (RUN.upper(), RUN))
            with _raw(config) as connection:
                connection.execute("INSERT INTO run SELECT * FROM run_old")
                connection.commit()
            _sql(config, "DROP TABLE run_old")
        schema_before = _schema_rows(config)
        with pytest.raises(SystemRecoveryError) as error:
            _publish(control, _actor(snapshot.generation))
        assert (error.value.code, error.value.status) == (STORAGE_INVALID, 500)
        assert _schema_rows(config) == schema_before
        assert _state(config) == (0, 0, 0, 0)
    finally:
        control.close()


@pytest.mark.integration
def test_should_not_accept_non_canonical_target_from_metadata(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        other_actor = _actor(snapshot.generation)
        before = _snapshot_control_metadata(config)
        with pytest.raises(SystemRecoveryError) as error:
            _publish(control, other_actor, target_id=OTHER_TARGET)
        assert (error.value.code, error.value.status) == (NOT_FOUND, 404)
        assert _snapshot_control_metadata(config) == before
    finally:
        control.close()


# --- fresh accept validation & atomicity ------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize(
    "condition",
    [
        "catalog_unusable",
        "cleanup_incomplete",
        "tombstoned",
        "manifest_changed",
        "run_failed",
        "run_origin_mismatch",
        "missing_catalog",
        "missing_run",
    ],
)
def test_should_refuse_fresh_accept_on_source_drift_with_zero_owner_request_or_pin_writes(
    tmp_path: Path, condition: str
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        actor = _actor(snapshot.generation)
        publication = _publish(control, actor)
        changes: dict[str, list[tuple[str, tuple[Any, ...]]]] = {
            "catalog_unusable": [("UPDATE set_catalog SET usable = 0 WHERE set_id = ?", (TARGET,))],
            "cleanup_incomplete": [("UPDATE set_catalog SET cleanup_complete = 0 WHERE set_id = ?", (TARGET,))],
            "tombstoned": [("INSERT INTO tombstone(set_id, created_at) VALUES(?, ?)", (TARGET, NOW))],
            "manifest_changed": [
                ("UPDATE set_catalog SET manifest_sha256 = ? WHERE set_id = ?", (OTHER_MANIFEST, TARGET))
            ],
            "run_failed": [("UPDATE run SET status = 'failed' WHERE run_id = ?", (RUN,))],
            "run_origin_mismatch": [("UPDATE run SET origin = 'scheduled' WHERE run_id = ?", (RUN,))],
            "missing_catalog": [("DELETE FROM set_catalog WHERE set_id = ?", (TARGET,))],
            "missing_run": [("DELETE FROM run WHERE run_id = ?", (RUN,))],
        }
        for statement, params in changes[condition]:
            _sql(config, statement, params)
        before_reviews = _review_rows(config)
        before_pins = _pin_rows(config)
        before_metadata = _snapshot_control_metadata(config)
        with pytest.raises(SystemRecoveryError) as error:
            control.accept_request(actor, **_accept_kwargs(publication))
        assert (error.value.code, error.value.status) == (REVIEW_MISMATCH, 409)
        assert _state(config) == (1, 0, 0, 1)
        assert _request_rows(config) == []
        assert _review_rows(config) == before_reviews
        assert _pin_rows(config) == before_pins == [(publication.review.pin_id, TARGET, "recovery_review")]
        assert _snapshot_control_metadata(config) == before_metadata
    finally:
        control.close()


@pytest.mark.integration
@pytest.mark.parametrize(
    "condition",
    [
        "wrong_flag",
        "bad_manifest",
        "bad_catalog_run_id",
        "bad_status",
        "missing_table",
    ],
)
def test_should_report_malformed_accept_metadata_as_storage_invalid_without_mutation(
    tmp_path: Path, condition: str
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        actor = _actor(snapshot.generation)
        publication = _publish(control, actor)
        if condition == "wrong_flag":
            _sql(config, "UPDATE set_catalog SET usable = 2 WHERE set_id = ?", (TARGET,))
        elif condition == "bad_manifest":
            _sql(config, "UPDATE set_catalog SET manifest_sha256 = ? WHERE set_id = ?", ("z" * 64, TARGET))
        elif condition == "bad_catalog_run_id":
            _sql(config, "UPDATE set_catalog SET run_id = ? WHERE set_id = ?", ("malformed", TARGET))
        elif condition == "bad_status":
            _sql(config, "UPDATE run SET status = ? WHERE run_id = ?", ("made_up", RUN))
        else:
            _sql(config, "DROP TABLE run")
        schema_before = _schema_rows(config)
        before_metadata = _snapshot_control_metadata(config)
        with pytest.raises(SystemRecoveryError) as error:
            control.accept_request(actor, **_accept_kwargs(publication))
        assert (error.value.code, error.value.status) == (STORAGE_INVALID, 500)
        assert _state(config) == (1, 0, 0, 1)
        assert _request_rows(config) == []
        assert _snapshot_control_metadata(config) == before_metadata
        assert _schema_rows(config) == schema_before
    finally:
        control.close()


@pytest.mark.integration
def test_should_refuse_accept_when_own_review_pin_points_to_other_set_without_transfer(
    tmp_path: Path,
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        _seed(config, set_id=OTHER_TARGET, run_id=OTHER_RUN)
        actor = _actor(snapshot.generation)
        publication = _publish(control, actor)
        _sql(config, "UPDATE pin SET set_id = ? WHERE pin_id = ?", (OTHER_TARGET, publication.review.pin_id))
        pins_before = _pin_rows(config)
        with pytest.raises(SystemRecoveryError) as error:
            control.accept_request(actor, **_accept_kwargs(publication))
        assert (error.value.code, error.value.status) == (REVIEW_MISMATCH, 409)
        assert _pin_rows(config) == pins_before == [(publication.review.pin_id, OTHER_TARGET, "recovery_review")]
        assert _state(config) == (1, 0, 0, 1)
        assert _request_rows(config) == []
    finally:
        control.close()


@pytest.mark.integration
def test_should_not_unpin_other_set_when_pin_update_set_id_predicate_mismatches(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        _seed(config, set_id=OTHER_TARGET, run_id=OTHER_RUN)
        actor = _actor(snapshot.generation)
        publication = _publish(control, actor)
        pin_id = publication.review.pin_id
        _sql(config, "UPDATE pin SET set_id = ? WHERE pin_id = ?", (OTHER_TARGET, pin_id))
        before = _snapshot_control_metadata(config)
        statements: list[str] = []
        real_connect = control._connect

        @contextmanager
        def tracing_connect(*, write: bool) -> Iterator[sqlite3.Connection]:
            with real_connect(write=write) as connection:
                connection.set_trace_callback(statements.append)
                yield connection

        with pytest.MonkeyPatch.context() as scoped:
            scoped.setattr(control, "_connect", tracing_connect)
            with pytest.raises(SystemRecoveryError) as error:
                control.accept_request(actor, **_accept_kwargs(publication))
        assert (error.value.code, error.value.status) == (REVIEW_MISMATCH, 409)
        assert any("SELECT * FROM pin WHERE pin_id" in statement for statement in statements)
        assert not any("UPDATE pin SET purpose = 'recovery_request'" in statement for statement in statements)
        assert _snapshot_control_metadata(config) == before
        assert _request_rows(config) == []
    finally:
        control.close()


@pytest.mark.integration
def test_should_keep_publish_pin_on_exact_catalog_key_and_real_c7_tombstone_refused(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        actor = _actor(snapshot.generation)
        publication = _publish(control, actor)
        assert _pin_rows(config) == [(publication.review.pin_id, TARGET, "recovery_review")]
        store = ControlStore(config)
        try:
            with pytest.raises(SystemBackupError) as error:
                store.tombstone_set(TARGET)
        finally:
            store.close()
        assert error.value.code == SYSTEM_BACKUP_PROTECTED
        assert _catalog_row(config) is not None
        assert _state(config) == (1, 0, 0, 1)
    finally:
        control.close()


# --- publish refusal preserves prior review; replay precedence ---------------


@pytest.mark.integration
@pytest.mark.parametrize("condition", ["unusable", "missing_run", "tombstoned", "manifest_changed"])
def test_should_preserve_existing_review_and_pin_when_replacement_publish_refused(
    tmp_path: Path, condition: str
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        actor = _actor(snapshot.generation)
        first = _publish(control, actor)
        changes = {
            "unusable": ("UPDATE set_catalog SET usable = 0 WHERE set_id = ?", (TARGET,)),
            "missing_run": ("DELETE FROM run WHERE run_id = ?", (RUN,)),
            "tombstoned": ("INSERT INTO tombstone(set_id, created_at) VALUES(?, ?)", (TARGET, NOW)),
            "manifest_changed": (
                "UPDATE set_catalog SET manifest_sha256 = ? WHERE set_id = ?",
                (OTHER_MANIFEST, TARGET),
            ),
        }
        statement, params = changes[condition]
        _sql(config, statement, params)
        before_reviews = _review_rows(config)
        before_pins = _pin_rows(config)
        before_metadata = _snapshot_control_metadata(config)
        before_state = _state(config)
        with pytest.raises(SystemRecoveryError) as error:
            _publish(control, actor)
        assert (error.value.code, error.value.status) == (NOT_FOUND, 404)
        assert (
            _review_rows(config) == before_reviews == [(first.review.review_id, first.review.pin_id, TARGET, MANIFEST)]
        )
        assert _pin_rows(config) == before_pins == [(first.review.pin_id, TARGET, "recovery_review")]
        assert _snapshot_control_metadata(config) == before_metadata
        assert _state(config) == before_state == (1, 0, 0, 1)
    finally:
        control.close()


@pytest.mark.integration
def test_should_not_sweep_expired_reviews_or_other_actor_review_when_source_unavailable(
    tmp_path: Path,
) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        actor = _actor(snapshot.generation, user_id=1, username="admin-1")
        other = _actor(snapshot.generation, user_id=2, username="admin-2")
        actor1 = _publish(control, actor)
        actor2 = _publish(control, other)
        clock.advance(REVIEW_TTL_SECONDS + 1)
        _sql(config, "UPDATE set_catalog SET usable = 0 WHERE set_id = ?", (TARGET,))
        before_reviews = _review_rows(config)
        before_pins = _pin_rows(config)
        with pytest.raises(SystemRecoveryError) as error:
            _publish(control, actor)
        assert (error.value.code, error.value.status) == (NOT_FOUND, 404)
        assert _review_rows(config) == before_reviews
        assert _pin_rows(config) == before_pins
        assert {actor1.review.review_id, actor2.review.review_id} == {row[0] for row in before_reviews}
        assert _state(config) == (2, 0, 0, 2)
    finally:
        control.close()


@pytest.mark.integration
def test_should_replay_exact_accepted_request_before_fresh_metadata_revalidation(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        actor = _actor(snapshot.generation)
        publication = _publish(control, actor)
        kwargs = _accept_kwargs(publication)
        accepted = control.accept_request(actor, **kwargs)
        assert accepted.replayed is False
        _sql(config, "UPDATE set_catalog SET usable = 0 WHERE set_id = ?", (TARGET,))
        _sql(config, "DELETE FROM run WHERE run_id = ?", (RUN,))
        before_reviews = _review_rows(config)
        before_pins = _pin_rows(config)
        before_requests = _request_rows(config)
        before_metadata = _snapshot_control_metadata(config)
        replay = control.accept_request(actor, **kwargs)
        assert replay.replayed is True
        assert replay.request == accepted.request
        assert _review_rows(config) == before_reviews == []
        assert _pin_rows(config) == before_pins
        assert _request_rows(config) == before_requests
        assert _snapshot_control_metadata(config) == before_metadata
        assert _state(config) == (0, 1, 1, 1)
    finally:
        control.close()


@pytest.mark.integration
def test_should_validate_current_generation_before_exact_replay_of_prior_request(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        actor = _actor(snapshot.generation)
        publication = _publish(control, actor)
        kwargs = _accept_kwargs(publication)
        accepted = control.accept_request(actor, **kwargs)
        assert accepted.replayed is False
        provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
        try:
            provider.load()
            provider.fence()
        finally:
            provider.close()
        before_metadata = _snapshot_control_metadata(config)
        before_requests = _request_rows(config)
        before_journal = _journal_rows(config)
        with pytest.raises(SystemRecoveryError) as error:
            control.accept_request(actor, **kwargs)
        assert (error.value.code, error.value.status) == (GENERATION_MISMATCH, 409)
        assert _snapshot_control_metadata(config) == before_metadata
        assert _request_rows(config) == before_requests
        assert _journal_rows(config) == before_journal
    finally:
        control.close()


@pytest.mark.integration
def test_should_reject_mismatched_replay_before_metadata_admission_even_when_unavailable(
    tmp_path: Path,
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        actor = _actor(snapshot.generation)
        publication = _publish(control, actor)
        kwargs = _accept_kwargs(publication)
        control.accept_request(actor, **kwargs)
        _sql(config, "UPDATE set_catalog SET usable = 0 WHERE set_id = ?", (TARGET,))
        before_metadata = _snapshot_control_metadata(config)
        changed = dict(kwargs)
        changed["token"] = "0" * 64
        with pytest.raises(SystemRecoveryError) as error:
            control.accept_request(actor, **changed)
        assert (error.value.code, error.value.status) == (REQUEST_CONFLICT, 409)
        assert _snapshot_control_metadata(config) == before_metadata
        assert _state(config) == (0, 1, 1, 1)
    finally:
        control.close()


@pytest.mark.integration
def test_should_check_review_target_match_before_metadata_admission(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        _seed(config, set_id=OTHER_TARGET, run_id=OTHER_RUN, manifest=OTHER_MANIFEST)
        actor = _actor(snapshot.generation)
        publication = _publish(control, actor, target_id=TARGET, manifest=MANIFEST)
        _sql(config, "UPDATE set_catalog SET usable = 0 WHERE set_id = ?", (TARGET,))
        before_metadata = _snapshot_control_metadata(config)
        with pytest.raises(SystemRecoveryError) as error:
            control.accept_request(
                actor,
                **_accept_kwargs(publication, target_id=OTHER_TARGET, manifest=OTHER_MANIFEST),
            )
        assert (error.value.code, error.value.status) == (REVIEW_MISMATCH, 409)
        assert _snapshot_control_metadata(config) == before_metadata
        assert _state(config) == (1, 0, 0, 1)
    finally:
        control.close()


@pytest.mark.integration
def test_should_refuse_digest_drift_on_exact_review_target_without_creating_request(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        actor = _actor(snapshot.generation)
        publication = _publish(control, actor, target_id=TARGET, manifest=MANIFEST)
        _sql(config, "UPDATE set_catalog SET manifest_sha256 = ? WHERE set_id = ?", ("e" * 64, TARGET))
        before_metadata = _snapshot_control_metadata(config)
        with pytest.raises(SystemRecoveryError) as error:
            control.accept_request(actor, **_accept_kwargs(publication))
        assert (error.value.code, error.value.status) == (REVIEW_MISMATCH, 409)
        assert _snapshot_control_metadata(config) == before_metadata
        assert _state(config) == (1, 0, 0, 1)
    finally:
        control.close()


@pytest.mark.integration
def test_should_keep_duplicate_metadata_observable_as_storage_invalid_not_first_match(
    tmp_path: Path,
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        _sql(config, "ALTER TABLE run RENAME TO run_original")
        _sql(
            config,
            "CREATE TABLE run (run_id TEXT NOT NULL, origin TEXT NOT NULL, status TEXT NOT NULL,"
            " actor_user_id INTEGER, actor_username TEXT, auth_version INTEGER, request_id TEXT,"
            " input_hash TEXT NOT NULL, created_at TEXT NOT NULL, capture_started_at TEXT,"
            " capture_completed_at TEXT, completed_at TEXT, set_id TEXT, error_code TEXT, error_detail TEXT)",
        )
        with _raw(config) as connection:
            connection.execute("INSERT INTO run SELECT * FROM run_original")
            connection.execute("INSERT INTO run SELECT * FROM run_original")
            connection.commit()
            assert connection.execute("SELECT COUNT(*) FROM run").fetchone()[0] == 2
        assert _run_row(config) is not None
        with pytest.raises(SystemRecoveryError) as error:
            _publish(control, _actor(snapshot.generation))
        assert (error.value.code, error.value.status) == (STORAGE_INVALID, 500)
        assert _state(config) == (0, 0, 0, 0)
    finally:
        control.close()


# --- faults, rollback, unknown commit, and real two-connection serialization -


@pytest.mark.integration
def test_should_map_unexpected_sqlite_error_during_admission_to_storage_invalid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        actor = _actor(snapshot.generation)
        real_connect = recovery_control.sqlite3.connect

        def failing_connect(database, *args, **kwargs):
            connection = real_connect(database, *args, **kwargs)

            def authorize(action, arg1, arg2, dbname, source):
                if action == sqlite3.SQLITE_READ and arg1 in {"set_catalog", "run", "tombstone"}:
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            connection.set_authorizer(authorize)
            return connection

        before_metadata = _snapshot_control_metadata(config)
        with monkeypatch.context() as m:
            m.setattr(recovery_control.sqlite3, "connect", failing_connect)
            with pytest.raises(SystemRecoveryError) as error:
                _publish(control, actor)
        assert (error.value.code, error.value.status) == (STORAGE_INVALID, 500)
        assert _snapshot_control_metadata(config) == before_metadata
        assert _state(config) == (0, 0, 0, 0)
    finally:
        control.close()


@pytest.mark.integration
@pytest.mark.parametrize(
    "operation, table",
    [
        ("INSERT", "recovery_request"),
        ("INSERT", "owner"),
        ("INSERT", "recovery_journal"),
        ("DELETE", "recovery_review"),
        ("UPDATE", "pin"),
    ],
)
def test_should_roll_back_acceptance_when_write_faults_after_admission(
    tmp_path: Path, operation: str, table: str
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        actor = _actor(snapshot.generation)
        publication = _publish(control, actor)
        kwargs = _accept_kwargs(publication)
        before_pins = _pin_rows(config)
        before_state = _snapshot_full_control_rows(config)
        trigger_name = f"fail_{table}_{operation.lower()}"
        udf_name = f"a3a_fault_{operation.lower()}_{table}"
        milestone_events: list[str] = []
        statements: list[str] = []

        def record_fault_milestone() -> int:
            milestone_events.append(f"{table}:{operation}")
            return 0

        with _raw(config) as connection:
            connection.execute(
                f"CREATE TRIGGER {trigger_name} BEFORE {operation} ON {table}"
                f" BEGIN SELECT {udf_name}(); SELECT RAISE(ABORT, 'synthetic'); END"
            )
        real_connect = control._connect

        @contextmanager
        def observing_connect(*, write: bool) -> Iterator[sqlite3.Connection]:
            with real_connect(write=write) as connection:
                connection.create_function(udf_name, 0, record_fault_milestone)
                connection.set_trace_callback(statements.append)
                yield connection

        with pytest.MonkeyPatch.context() as scoped:
            scoped.setattr(control, "_connect", observing_connect)
            with pytest.raises(SystemRecoveryError) as error:
                control.accept_request(actor, **kwargs)
        assert (error.value.code, error.value.status) == (STORAGE_INVALID, 500)
        cause = error.value.__cause__
        assert isinstance(cause, sqlite3.Error)
        assert str(cause) == "synthetic"
        assert milestone_events == [f"{table}:{operation}"]
        target_marker = {
            "INSERT": f"INSERT INTO {table}",
            "DELETE": f"DELETE FROM {table}",
            "UPDATE": f"UPDATE {table}",
        }[operation]
        admission_indices = [
            index for index, statement in enumerate(statements) if "FROM set_catalog c LEFT JOIN run r" in statement
        ]
        target_indices = [index for index, statement in enumerate(statements) if target_marker in statement]
        assert admission_indices and target_indices
        assert admission_indices[0] < target_indices[0]
        assert _state(config) == (1, 0, 0, 1)
        assert _pin_rows(config) == before_pins == [(publication.review.pin_id, TARGET, "recovery_review")]
        assert _request_rows(config) == []
        assert _snapshot_full_control_rows(config) == before_state
        with _raw(config) as connection:
            connection.execute(f"DROP TRIGGER {trigger_name}")
        accepted = control.accept_request(actor, **kwargs)
        assert accepted.replayed is False
        assert _state(config) == (0, 1, 1, 1)
    finally:
        control.close()


@pytest.mark.integration
def test_should_preserve_persisted_acceptance_after_lost_commit_ack_while_replay_stays_exact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """First fault precedes COMMIT, so it is not evidence of persisted acceptance.

    This case proves rollback and OUTCOME_UNKNOWN for a pre-commit commit failure.
    The separate committed-ACK-loss case below covers durable first acceptance.
    """
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        actor = _actor(snapshot.generation)
        publication = _publish(control, actor)
        kwargs = _accept_kwargs(publication)
        real_commit = recovery_control._commit
        fail_commit_calls: list[int] = []
        review_before = _review_rows(config)
        pins_before = _pin_rows(config)
        journal_before = _journal_rows(config)

        def fail_commit(connection: sqlite3.Connection) -> None:
            fail_commit_calls.append(1)
            raise sqlite3.OperationalError("synthetic commit failure")

        monkeypatch.setattr(recovery_control, "_commit", fail_commit)
        with pytest.raises(SystemRecoveryError) as unknown:
            control.accept_request(actor, **kwargs)
        assert fail_commit_calls == [1]
        assert (unknown.value.code, unknown.value.status) == (OUTCOME_UNKNOWN, 500)
        monkeypatch.setattr(recovery_control, "_commit", real_commit)
        assert _state(config) == (1, 0, 0, 1)
        assert _review_rows(config) == review_before
        assert _pin_rows(config) == pins_before
        assert _request_rows(config) == []
        assert _journal_rows(config) == journal_before
        accepted = control.accept_request(actor, **kwargs)
        assert accepted.replayed is False
        _sql(config, "UPDATE set_catalog SET usable = 0 WHERE set_id = ?", (TARGET,))
        replay = control.accept_request(actor, **kwargs)
        assert replay.replayed is True
        assert replay.request == accepted.request
        assert _state(config) == (0, 1, 1, 1)
    finally:
        control.close()


@pytest.mark.integration
def test_should_serialize_real_two_connection_writer_until_admission_transaction_commits(
    tmp_path: Path,
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        actor = _actor(snapshot.generation)
        entered = threading.Event()
        proceed = threading.Event()
        b_begin_start = threading.Event()
        b_begin_returned = threading.Event()
        milestones: list[str] = []
        milestone_lock = threading.Lock()
        real_generation_check = SystemRecoveryControl._require_initialized_generation_in
        real_commit = recovery_control._commit

        def record_milestone(name: str) -> None:
            with milestone_lock:
                milestones.append(name)

        def pause_after_generation_check(self, connection, expected_generation):
            result = real_generation_check(self, connection, expected_generation)
            if not entered.is_set():
                entered.set()
                if not proceed.wait(timeout=10.0):
                    raise TimeoutError("publisher was not released while holding the write transaction")
            return result

        # Writer B opens its own connection/transaction while writer A is paused
        # inside the single BEGIN IMMEDIATE admission transaction.
        def mutate_metadata() -> None:
            connection = direct_control_connect(config)
            try:
                connection.execute("PRAGMA busy_timeout = 10000")

                def trace_b(statement: str) -> None:
                    if statement.strip().upper().startswith("BEGIN IMMEDIATE") and not b_begin_start.is_set():
                        record_milestone("B-begin-start")
                        b_begin_start.set()

                connection.set_trace_callback(trace_b)
                connection.execute("BEGIN IMMEDIATE")
                record_milestone("B-begin-returned")
                b_begin_returned.set()
                try:
                    connection.execute("UPDATE set_catalog SET usable = 0 WHERE set_id = ?", (TARGET,))
                    connection.execute("COMMIT")
                    record_milestone("B-committed")
                except BaseException:
                    connection.execute("ROLLBACK")
                    raise
            finally:
                connection.close()

        def record_a_commit(connection: sqlite3.Connection) -> None:
            record_milestone("A-commit-enter")
            real_commit(connection)

        executor = ThreadPoolExecutor(max_workers=2)
        publish_future = None
        mutate_future = None
        try:
            with pytest.MonkeyPatch.context() as scoped:
                scoped.setattr(
                    SystemRecoveryControl, "_require_initialized_generation_in", pause_after_generation_check
                )
                scoped.setattr(recovery_control, "_commit", record_a_commit)
                publish_future = executor.submit(_publish, control, actor)
                assert entered.wait(timeout=10.0)
                mutate_future = executor.submit(mutate_metadata)
                assert b_begin_start.wait(timeout=10.0)
                # B has entered its BEGIN IMMEDIATE statement but cannot return
                # while A holds the admission write transaction.
                assert b_begin_start.is_set()
                assert not b_begin_returned.wait(timeout=0.5)
                proceed.set()
                publication = publish_future.result(timeout=10.0)
                mutant_result = mutate_future.result(timeout=10.0)
        finally:
            proceed.set()
            executor.shutdown(wait=True)
        assert mutant_result is None
        assert milestones == ["B-begin-start", "A-commit-enter", "B-begin-returned", "B-committed"]
        assert b_begin_start.is_set()
        assert b_begin_returned.is_set()
        assert _catalog_row(config)[4] == 0
        assert _pin_rows(config) == [(publication.review.pin_id, TARGET, "recovery_review")]
        with pytest.raises(SystemRecoveryError) as error:
            control.accept_request(actor, **_accept_kwargs(publication))
        assert (error.value.code, error.value.status) == (REVIEW_MISMATCH, 409)
        assert _state(config) == (1, 0, 0, 1)
    finally:
        control.close()


@pytest.mark.integration
def test_should_observe_cross_connection_metadata_change_before_next_accept_transaction(
    tmp_path: Path,
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        actor = _actor(snapshot.generation)
        publication = _publish(control, actor)
        with _raw(config) as connection:
            connection.execute("PRAGMA busy_timeout = 10000")
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("UPDATE set_catalog SET cleanup_complete = 0 WHERE set_id = ?", (TARGET,))
            connection.execute("COMMIT")
        with pytest.raises(SystemRecoveryError) as error:
            control.accept_request(actor, **_accept_kwargs(publication))
        assert (error.value.code, error.value.status) == (REVIEW_MISMATCH, 409)
        assert _state(config) == (1, 0, 0, 1)
    finally:
        control.close()


@pytest.mark.integration
def test_should_refuse_unavailable_source_even_when_owner_slot_is_held_by_full_run(
    tmp_path: Path,
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        actor = _actor(snapshot.generation)
        publication = _publish(control, actor)
        with _raw(config) as connection:
            connection.execute("INSERT OR REPLACE INTO owner(id, kind, run_id) VALUES(1, 'full', ?)", ("f" * 32,))
            connection.commit()
            connection.execute("UPDATE set_catalog SET usable = 0 WHERE set_id = ?", (TARGET,))
            connection.commit()
        before_owners = None
        with _raw(config) as connection:
            before_owners = tuple(connection.execute("SELECT kind, run_id FROM owner WHERE id = 1").fetchone())
        before_reviews = _review_rows(config)
        before_pins = _pin_rows(config)
        with pytest.raises(SystemRecoveryError) as error:
            control.accept_request(actor, **_accept_kwargs(publication))
        assert (error.value.code, error.value.status) == (REVIEW_MISMATCH, 409)
        with _raw(config) as connection:
            assert tuple(connection.execute("SELECT kind, run_id FROM owner WHERE id = 1").fetchone()) == before_owners
        assert _review_rows(config) == before_reviews
        assert _pin_rows(config) == before_pins
        assert _state(config) == (1, 0, 1, 1)
    finally:
        control.close()


@pytest.mark.integration
def test_should_check_admission_before_pin_retained_and_owner_writes_on_accept(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        actor = _actor(snapshot.generation)
        publication = _publish(control, actor)
        assert _pin_rows(config) == [(publication.review.pin_id, TARGET, "recovery_review")]
        _sql(config, "UPDATE set_catalog SET cleanup_complete = 0 WHERE set_id = ?", (TARGET,))
        before_metadata = _snapshot_control_metadata(config)
        before_journal: list[tuple[Any, ...]] = []
        with pytest.raises(SystemRecoveryError) as error:
            control.accept_request(actor, **_accept_kwargs(publication))
        assert (error.value.code, error.value.status) == (REVIEW_MISMATCH, 409)
        assert _snapshot_control_metadata(config) == before_metadata
        assert _journal_rows(config) == before_journal
        assert _state(config) == (1, 0, 0, 1)
    finally:
        control.close()


@pytest.mark.integration
def test_should_reject_expired_review_before_metadata_admission(tmp_path: Path) -> None:
    config, clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        actor = _actor(snapshot.generation)
        publication = _publish(control, actor)
        _sql(config, "UPDATE set_catalog SET usable = 0 WHERE set_id = ?", (TARGET,))
        clock.advance(REVIEW_TTL_SECONDS + 1)
        before_metadata = _snapshot_control_metadata(config)
        with pytest.raises(SystemRecoveryError) as error:
            control.accept_request(actor, **_accept_kwargs(publication))
        assert error.value.code == "SYSTEM_RECOVERY_REVIEW_EXPIRED"
        assert _snapshot_control_metadata(config) == before_metadata
        assert _state(config) == (1, 0, 0, 1)
    finally:
        control.close()


# --- helper semantic guards (fixture only; no product behavior claim) --------


@pytest.mark.integration
def test_should_require_already_registered_catalog_for_admit_registered_helper(tmp_path: Path) -> None:
    from tests.recovery_lifecycle_helpers import admit_registered_full_set

    config, _clock, _snapshot, control = _initialized(tmp_path)
    try:
        with pytest.raises(AssertionError):
            admit_registered_full_set(config, TARGET)
        assert _catalog_row(config) is None
    finally:
        control.close()


@pytest.mark.integration
def test_should_admit_registered_helper_only_missing_run_and_fail_on_conflict(tmp_path: Path) -> None:
    from tests.recovery_lifecycle_helpers import admit_registered_full_set

    config, _clock, _snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        _sql(config, "DELETE FROM run WHERE run_id = ?", (RUN,))
        _sql(
            config,
            "UPDATE set_catalog SET usable = 1, cleanup_complete = 1 WHERE set_id = ?",
            (TARGET,),
        )
        before_catalog = _catalog_row(config)
        admit_registered_full_set(config, TARGET)
        after_first = _snapshot_control_metadata(config)
        assert _catalog_row(config) == before_catalog
        assert _run_row(config) == (RUN, "manual", "complete", TARGET)
        admit_registered_full_set(config, TARGET)
        assert _snapshot_control_metadata(config) == after_first
        _sql(config, "UPDATE run SET set_id = ? WHERE run_id = ?", (OTHER_TARGET, RUN))
        with pytest.raises(AssertionError):
            admit_registered_full_set(config, TARGET)
    finally:
        control.close()


@pytest.mark.integration
def test_should_seed_metadata_reject_uninitialized_and_contradictory_rows(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    write_sentinel_db(config)
    with pytest.raises(AssertionError):
        _seed(config)
    assert not (Path(config.system_backup_root) / "control.sqlite3").exists()


@pytest.mark.integration
def test_should_keep_admit_helper_synthetic_run_invariants(tmp_path: Path) -> None:
    config, _clock, _snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        with _raw(config) as connection:
            row = connection.execute(
                "SELECT actor_user_id, actor_username, auth_version, request_id, error_code, error_detail"
                " FROM run WHERE run_id = ?",
                (RUN,),
            ).fetchone()
        assert tuple(row) == (None, None, None, None, None, None)
        assert _run_row(config) == (RUN, "manual", "complete", TARGET)
    finally:
        control.close()


def _snapshot_full_control_rows(config: Any) -> dict[str, Any]:
    """Full ordered control rows for rollback checks, including review and journal."""
    with _raw(config) as connection:
        tables = {
            row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        }
        order = {
            "catalog": ("set_catalog", "ORDER BY set_id"),
            "runs": ("run", "ORDER BY run_id"),
            "tombstones": ("tombstone", "ORDER BY set_id"),
            "pins": ("pin", "ORDER BY pin_id"),
            "reviews": ("recovery_review", "ORDER BY review_id"),
            "requests": ("recovery_request", "ORDER BY request_id"),
            "owners": ("owner", "ORDER BY id"),
            "journal": ("recovery_journal", "ORDER BY request_id, seq"),
        }
        result: dict[str, Any] = {}
        for key, (table, ordering) in order.items():
            if table not in tables:
                result[key] = "missing"
            else:
                result[key] = [tuple(row) for row in connection.execute(f"SELECT * FROM {table} {ordering}").fetchall()]
        return result


@pytest.mark.integration
def test_should_replay_persisted_acceptance_after_real_commit_then_ack_failure(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        actor = _actor(snapshot.generation)
        publication = _publish(control, actor)
        kwargs = _accept_kwargs(publication)
        real_commit = recovery_control._commit
        commit_returned: list[str] = []

        def committed_ack_lost(connection: sqlite3.Connection) -> None:
            real_commit(connection)
            commit_returned.append("actual-commit-returned")
            raise sqlite3.OperationalError("synthetic acknowledgement lost after durable commit")

        monkeypatch_ctx = pytest.MonkeyPatch()
        try:
            monkeypatch_ctx.setattr(recovery_control, "_commit", committed_ack_lost)
            with pytest.raises(SystemRecoveryError) as unknown:
                control.accept_request(actor, **kwargs)
        finally:
            monkeypatch_ctx.undo()
        assert commit_returned == ["actual-commit-returned"]
        assert (unknown.value.code, unknown.value.status) == (OUTCOME_UNKNOWN, 500)
        assert _state(config) == (0, 1, 1, 1)
        persisted = control.get_request("1" * 32)
        assert persisted.request_id == "1" * 32
        assert persisted.phase == "accepted"
        assert persisted.target_id == TARGET
        assert persisted.expected_manifest_sha256 == MANIFEST
        assert persisted.actor_username == "admin"
        rows = _snapshot_full_control_rows(config)
        assert rows["reviews"] == []
        assert len(rows["requests"]) == 1
        assert rows["owners"] == [(1, "restore", "1" * 32)]
        assert len(rows["pins"]) == 1
        assert rows["pins"][0][0] == publication.review.pin_id
        assert rows["pins"][0][1] == TARGET
        assert rows["pins"][0][2] == "recovery_request"
        assert rows["journal"] == [("1" * 32, 1, "accepted", NOW)]
        _sql(config, "UPDATE set_catalog SET usable = 0 WHERE set_id = ?", (TARGET,))
        before_replay = _snapshot_full_control_rows(config)
        replay = control.accept_request(actor, **kwargs)
        assert replay.replayed is True
        assert replay.request == persisted
        assert _snapshot_full_control_rows(config) == before_replay
    finally:
        control.close()


@pytest.mark.integration
def test_should_reach_late_pin_update_predicate_and_roll_back_own_pin_drift(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path)
    try:
        _seed(config)
        actor = _actor(snapshot.generation)
        publication = _publish(control, actor)
        before_state = _snapshot_full_control_rows(config)
        trigger_name = "a3a_late_pin_drift"
        udf_name = "a3a_pin_milestone"
        milestone_events: list[str] = []
        statements: list[str] = []

        def pin_milestone() -> int:
            milestone_events.append("request-insert-trigger-after-pin-check")
            return 0

        with _raw(config) as connection:
            connection.execute(
                f"CREATE TRIGGER {trigger_name} AFTER INSERT ON recovery_request"
                f" BEGIN SELECT {udf_name}();"
                f" UPDATE pin SET set_id = '{OTHER_TARGET}' WHERE pin_id = NEW.source_pin_id; END"
            )
        real_connect = control._connect

        @contextmanager
        def observing_connect(*, write: bool) -> Iterator[sqlite3.Connection]:
            with real_connect(write=write) as connection:
                connection.create_function(udf_name, 0, pin_milestone)
                connection.set_trace_callback(statements.append)
                yield connection

        with pytest.MonkeyPatch.context() as scoped:
            scoped.setattr(control, "_connect", observing_connect)
            with pytest.raises(SystemRecoveryError) as error:
                control.accept_request(actor, **_accept_kwargs(publication))
        assert milestone_events == ["request-insert-trigger-after-pin-check"]
        assert (error.value.code, error.value.status) == (REVIEW_MISMATCH, 409)
        request_insert = [i for i, s in enumerate(statements) if "INSERT INTO recovery_request(" in s]
        guarded_update = [
            i
            for i, s in enumerate(statements)
            if "UPDATE pin SET purpose = 'recovery_request'" in s and "AND set_id =" in s
        ]
        assert request_insert and guarded_update
        assert request_insert[0] < guarded_update[0]
        assert not any("DELETE FROM recovery_review" in s for s in statements[request_insert[0] :])
        assert not any("INSERT INTO recovery_journal" in s for s in statements[request_insert[0] :])
        assert _snapshot_full_control_rows(config) == before_state
        assert _pin_rows(config) == [(publication.review.pin_id, TARGET, "recovery_review")]
        assert _request_rows(config) == []
        with _raw(config) as connection:
            connection.execute(f"DROP TRIGGER {trigger_name}")
        accepted = control.accept_request(actor, **_accept_kwargs(publication))
        assert accepted.replayed is False
        assert _state(config) == (0, 1, 1, 1)
    finally:
        control.close()
