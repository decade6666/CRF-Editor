"""A2c-2: an automatic cleanup stop ends promptly while hashing, without false corruption.

Contract (``research/A2c-backup-drain-plan.md`` "A2c-2 cleanup stop"):

* ``run_scheduled_retention`` builds a reader ``check`` callback from ``stop``; a stop
  raises a private non-``SystemBackupError``/non-``OSError`` exception inside hashing,
  caught only by ``run_scheduled_retention`` after the last-good reader and pin release.
* A stop during any hashing pass ends early with ``applied=True``,
  ``cleanup_complete=False`` and ``removed_ids=()``; every set stays usable, and no pin,
  lease or stored preview is left, with no corrupt/no-safe-point warning invented.
* A started deletion finishes and records its result; the next set is untouched.
* Warnings established by a finished pass are kept; ``cleanup``, ``protect_latest`` and
  ``build_preview`` without a check pass none to ``open_package``; ``stop=None`` passes none.
"""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.services import system_backup_control as control
from src.services import system_backup_manifest as manifest_module
from src.services import system_backup_reader as reader
from src.services import system_backup_retention as retention
from src.services import system_backup_storage as storage
from src.services import system_backup_worker as worker
from src.services.system_backup_errors import SystemBackupError
from src.services.system_backup_types import SetDescriptor

ACTOR = control.Principal(user_id=1, username="admin", auth_version=0)
NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _config(tmp_path: Path) -> AppConfig:
    return AppConfig(
        database=DatabaseConfig(path=str(tmp_path / "data" / "crf_editor.db")),
        storage=StorageConfig(upload_path=str(tmp_path / "uploads"), system_backup_path=str(tmp_path / "backups")),
    )


def _store(config: AppConfig) -> control.ControlStore:
    store = control.ControlStore(config)
    store.initialize()
    return store


def _days_ago(days: int) -> str:
    return (NOW - timedelta(days=days)).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _write_set(config: AppConfig, descriptor: SetDescriptor) -> None:
    """Create one real sealed set on disk with two hashed members matching ``descriptor``."""
    target = storage.backup_root(config) / "sets" / descriptor.set_id
    target.mkdir(parents=True, mode=0o700)
    database = b"SQLite format 3\x00" + descriptor.set_id.encode()
    extra = b"extra-member-content-" + descriptor.set_id.encode()
    (target / "database").mkdir(mode=0o700)
    (target / "database" / "main.sqlite3").write_bytes(database)
    (target / "logos").mkdir(mode=0o700)
    (target / "logos" / "logo.png").write_bytes(extra)
    entries = (
        manifest_module.ManifestEntry(
            logical_name="database/main.sqlite3", byte_count=len(database), sha256=_sha(database)
        ),
        manifest_module.ManifestEntry(logical_name="logos/logo.png", byte_count=len(extra), sha256=_sha(extra)),
    )
    built = manifest_module.BackupManifest(
        set_id=descriptor.set_id,
        run_id=descriptor.run_id,
        origin=descriptor.origin,
        captured_at=descriptor.captured_at,
        completed_at=descriptor.completed_at,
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
            schedule_local_date=descriptor.captured_at[:10],
            schedule_time="02:00",
            schedule_zone="CST",
            schedule_offset_minutes=480,
            capture_started_at=descriptor.captured_at,
            source_database_sha256="e" * 64,
            source_database_bytes=len(database),
            projects=(),
        ),
    )
    (target / "manifest.json").write_bytes(built.to_bytes())


def _seed(config: AppConfig, store: control.ControlStore, *, ages: tuple[int, ...] = (40, 20, 0)) -> list[str]:
    """Register and write real scheduled sets, oldest first, one per age in days."""
    ids: list[str] = []
    for index, age in enumerate(ages):
        set_id = str(index + 1) * 32
        captured = _days_ago(age)
        descriptor = SetDescriptor(
            set_id=set_id,
            run_id=("a" * 31) + str(index + 1),
            origin="scheduled",
            captured_at=captured,
            completed_at=captured,
            byte_count=100 + index,
            project_count=1,
            active_project_count=1,
            manifest_sha256="b" * 64,
            usable=True,
        )
        _write_set(config, descriptor)
        blob = (storage.backup_root(config) / "sets" / set_id / "manifest.json").read_bytes()
        store.register_set(replace(descriptor, manifest_sha256=_sha(blob)))
        ids.append(set_id)
    return ids


def _corrupt_member(config: AppConfig, set_id: str) -> None:
    (storage.backup_root(config) / "sets" / set_id / "database" / "main.sqlite3").write_bytes(b"corrupt synthetic")


def _rows(store: control.ControlStore, sql: str) -> list[tuple[Any, ...]]:
    connection = sqlite3.connect(store.path)
    try:
        return [tuple(row) for row in connection.execute(sql).fetchall()]
    finally:
        connection.close()


def _pins(store: control.ControlStore) -> list[tuple[Any, ...]]:
    return _rows(store, "SELECT set_id, purpose FROM pin ORDER BY pin_id")


def _tombstones(store: control.ControlStore) -> list[tuple[Any, ...]]:
    return _rows(store, "SELECT set_id, residual_bytes FROM tombstone ORDER BY set_id")


def _assert_read_lease_free(config: AppConfig, ids: list[str]) -> None:
    for set_id in ids:
        directory = storage.backup_root(config) / "sets" / set_id
        with storage.set_removal_lease(directory.parent, directory.name, timeout=0):
            pass


class _HashingStopProbe:
    """Return ``True`` from ``stop`` only while hashing a member of one exact open call.

    ``open_package`` calls are counted in execution order (newest-first per verification
    pass). The stop is armed inside ``reader._hash_member`` after the first bounded chunk
    of the first member, so an earlier stop (or a stop outside hashing) can never satisfy
    the assertions, and later members/sets of that pass are never opened.
    """

    def __init__(self, interrupt_call: int) -> None:
        self.interrupt_call = interrupt_call
        self.open_calls: list[str] = []
        # Kept alive so that garbage collection cannot release a lease the product forgot.
        self.packages: list[Any] = []
        self.member_calls: list[tuple[int, str]] = []
        self.interrupted: tuple[int, str] | None = None
        self.stop_calls = 0
        self._armed = False
        self.on_interrupt: Callable[[], None] = lambda: None

    def stop(self) -> bool:
        self.stop_calls += 1
        return self._armed

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        real_open = reader.open_package
        real_hash = reader._hash_member

        def open_package(directory: Path, **kwargs: Any) -> Any:
            self.open_calls.append(Path(directory).name)
            package = real_open(directory, **kwargs)
            self.packages.append(package)
            return package

        def hash_member(base: Path, entry: Any, *, check: Callable[[], None] | None = None) -> None:
            call_number = len(self.open_calls)
            self.member_calls.append((call_number, entry.logical_name))
            if call_number != self.interrupt_call or check is None:
                return real_hash(base, entry, check=check)
            seen = 0

            def probing_check() -> None:
                nonlocal seen
                seen += 1
                if seen >= 4:
                    self._armed = True
                    self.on_interrupt()
                    self.interrupted = (call_number, entry.logical_name)
                check()

            return real_hash(base, entry, check=probing_check)

        monkeypatch.setattr(retention.reader, "open_package", open_package)
        monkeypatch.setattr(retention.reader, "_hash_member", hash_member)
        monkeypatch.setattr(retention.reader, "_STREAM_CHUNK", 4)


@pytest.fixture(autouse=True)
def _reset_previews() -> None:
    retention.reset_previews()
    yield
    retention.reset_previews()


@pytest.mark.unit
@pytest.mark.parametrize(
    ("interrupt_call", "expected_open_indices"),
    [
        (1, [2]),
        (4, [2, 1, 0, 2]),
        (7, [2, 1, 0, 2, 1, 0, 2]),
        (8, [2, 1, 0, 2, 1, 0, 2, 2]),
    ],
    ids=["preview-pass", "hold-last-good-first-verification", "hold-last-good-second-open", "later-verified-pass"],
)
def test_should_end_early_without_corrupt_or_pin_when_stopped_while_hashing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, interrupt_call: int, expected_open_indices: list[int]
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seed(config, store)
    probe = _HashingStopProbe(interrupt_call)
    probe.install(monkeypatch)
    catalog_before = store.list_sets(page=1, limit=100).items

    result = retention.run_scheduled_retention(config, store, now=NOW, stop=probe.stop)

    assert probe.interrupted == (interrupt_call, "database/main.sqlite3")
    assert probe.open_calls == [ids[index] for index in expected_open_indices]
    assert [call for call, _name in probe.member_calls if call == interrupt_call] == [interrupt_call]
    assert all(call <= interrupt_call for call, _name in probe.member_calls)
    assert result.applied is True
    assert result.cleanup_complete is False
    assert result.removed_ids == ()
    assert result.warnings == ()
    for set_id in ids:
        assert (storage.backup_root(config) / "sets" / set_id).exists()
    assert store.list_sets(page=1, limit=100).items == catalog_before
    assert _pins(store) == []
    _assert_read_lease_free(config, ids)
    assert retention._PREVIEWS == {}


@pytest.mark.unit
def test_should_finish_a_started_deletion_and_stop_before_the_next_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seed(config, store, ages=(50, 40, 20, 0))
    removals: list[str] = []
    armed = {"value": False}
    real_remove = retention._remove_set

    def stop() -> bool:
        return armed["value"]

    def remove_set(config_arg: AppConfig, control_arg: control.ControlStore, descriptor: SetDescriptor) -> Any:
        removals.append(descriptor.set_id)
        armed["value"] = True
        return real_remove(config_arg, control_arg, descriptor)

    monkeypatch.setattr(retention, "_remove_set", remove_set)

    result = retention.run_scheduled_retention(config, store, now=NOW, stop=stop)

    assert result.applied is True
    assert result.cleanup_complete is False
    assert result.removed_ids == (ids[0],)
    assert removals == [ids[0]]
    assert not (storage.backup_root(config) / "sets" / ids[0]).exists()
    assert (storage.backup_root(config) / "sets" / ids[1]).exists()
    remaining = {item.set_id for item in store.list_sets(page=1, limit=100).items}
    assert ids[0] not in remaining
    assert {ids[1], ids[2], ids[3]} <= remaining
    assert _tombstones(store) == [(ids[0], 0)]
    assert _pins(store) == []
    assert retention._PREVIEWS == {}


@pytest.mark.unit
@pytest.mark.parametrize(
    "interrupt_call",
    [4, 8],
    ids=["hold-last-good-first-verification", "later-verified-pass"],
)
def test_should_keep_a_finished_pass_corruption_warning_when_stopped_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, interrupt_call: int
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seed(config, store)
    _corrupt_member(config, ids[1])
    probe = _HashingStopProbe(interrupt_call)
    probe.install(monkeypatch)
    catalog_before = store.list_sets(page=1, limit=100).items

    result = retention.run_scheduled_retention(config, store, now=NOW, stop=probe.stop)

    assert probe.interrupted == (interrupt_call, "database/main.sqlite3")
    assert result.applied is True
    assert result.cleanup_complete is False
    assert result.removed_ids == ()
    assert [warning["code"] for warning in result.warnings] == ["SYSTEM_BACKUP_INTEGRITY_FAILED"]
    for set_id in ids:
        assert (storage.backup_root(config) / "sets" / set_id).exists()
    assert store.list_sets(page=1, limit=100).items == catalog_before
    assert _pins(store) == []
    _assert_read_lease_free(config, ids)
    assert retention._PREVIEWS == {}


def _run_once(root: Path, *, stop: Callable[[], bool] | None) -> retention.AutomaticRetentionOutcome:
    config = _config(root)
    store = _store(config)
    ids = _seed(config, store)
    outcome = retention.run_scheduled_retention(config, store, now=NOW, stop=stop)
    assert not (storage.backup_root(config) / "sets" / ids[0]).exists()
    assert (storage.backup_root(config) / "sets" / ids[1]).exists()
    assert (storage.backup_root(config) / "sets" / ids[2]).exists()
    assert _pins(store) == []
    assert retention._PREVIEWS == {}
    return outcome


@pytest.mark.unit
def test_should_match_todays_result_without_stop_or_with_an_always_false_stop(tmp_path: Path) -> None:
    baseline = _run_once(tmp_path / "no-stop", stop=None)
    assert baseline.applied is True
    assert baseline.cleanup_complete is True
    assert baseline.removed_ids == ("1" * 32,)
    assert baseline.warnings == ()
    assert _run_once(tmp_path / "always-false", stop=lambda: False) == baseline


@pytest.mark.unit
def test_should_pass_no_check_from_public_paths_called_without_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seed(config, store)
    recorded: list[dict[str, Any]] = []
    real_open = reader.open_package

    def recording_open(directory: Path, **kwargs: Any) -> Any:
        recorded.append(dict(kwargs))
        return real_open(directory, **kwargs)

    monkeypatch.setattr(retention.reader, "open_package", recording_open)

    candidates, _last_good, _warnings = retention.build_verified_candidates(store)
    assert candidates
    preview = retention.build_preview(store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW)
    assert [item["id"] for item in preview.eligible] == [ids[0]]
    result = retention.cleanup(
        config, store, actor=ACTOR, preview_id=preview.preview_id, preview_hash_value=preview.preview_hash
    )
    assert result["removed_ids"] == [ids[0]]
    assert isinstance(retention.protect_latest(store), int)
    assert recorded
    assert all("check" not in kwargs for kwargs in recorded)


@pytest.mark.unit
@pytest.mark.parametrize("with_stop", [False, True], ids=["stop-none", "always-false-stop"])
def test_should_pass_a_reader_check_only_when_run_scheduled_retention_has_a_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, with_stop: bool
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    _seed(config, store)
    recorded: list[dict[str, Any]] = []
    real_open = reader.open_package

    def recording_open(directory: Path, **kwargs: Any) -> Any:
        recorded.append(dict(kwargs))
        return real_open(directory, **kwargs)

    monkeypatch.setattr(retention.reader, "open_package", recording_open)
    stop = (lambda: False) if with_stop else None

    result = retention.run_scheduled_retention(config, store, now=NOW, stop=stop)

    assert result.applied is True and result.cleanup_complete is True
    assert recorded
    if with_stop:
        assert all(callable(kwargs.get("check")) for kwargs in recorded)
    else:
        assert all("check" not in kwargs for kwargs in recorded)


@pytest.mark.unit
@pytest.mark.parametrize("stop_after", [1, 3, 7, 10])
def test_should_release_everything_when_stopped_right_after_a_successful_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stop_after: int
) -> None:
    """The stop arrives between a verified open and the statement that closes the package."""
    config = _config(tmp_path)
    store = _store(config)
    ids = _seed(config, store)
    packages: list[Any] = []
    real_open = reader.open_package

    def open_package(directory: Path, **kwargs: Any) -> Any:
        package = real_open(directory, **kwargs)
        packages.append(package)
        return package

    monkeypatch.setattr(retention.reader, "open_package", open_package)
    monkeypatch.setattr(retention, "_remove_set", lambda *_args: pytest.fail("no deletion may start"))

    result = retention.run_scheduled_retention(config, store, now=NOW, stop=lambda: len(packages) >= stop_after)

    assert len(packages) == stop_after
    assert result == retention.AutomaticRetentionOutcome(
        applied=True, removed_ids=(), cleanup_complete=False, warnings=()
    )
    assert _pins(store) == []
    _assert_read_lease_free(config, ids)
    assert retention._PREVIEWS == {}


@pytest.mark.unit
@pytest.mark.parametrize("with_stop", [False, True], ids=["stop-none", "always-false-stop"])
def test_should_raise_a_real_deletion_failure_and_leave_nothing_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, with_stop: bool
) -> None:
    """Only a stop becomes a partial result; a real failure still reaches the caller."""
    config = _config(tmp_path)
    store = _store(config)
    ids = _seed(config, store)

    def failing(*_args: Any) -> Any:
        raise SystemBackupError("SYSTEM_BACKUP_INTEGRITY_FAILED", "synthetic failure", 422)

    monkeypatch.setattr(retention, "_remove_set", failing)
    with pytest.raises(SystemBackupError, match="synthetic failure"):
        retention.run_scheduled_retention(config, store, now=NOW, stop=(lambda: False) if with_stop else None)
    assert _pins(store) == []
    _assert_read_lease_free(config, ids)
    assert retention._PREVIEWS == {}


@pytest.mark.unit
def test_should_report_complete_when_the_stop_arrives_during_the_last_deletion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seed(config, store)
    started: list[str] = []
    real_remove = retention._remove_set

    def remove_set(config_arg: AppConfig, control_arg: control.ControlStore, descriptor: SetDescriptor) -> Any:
        started.append(descriptor.set_id)
        return real_remove(config_arg, control_arg, descriptor)

    monkeypatch.setattr(retention, "_remove_set", remove_set)
    result = retention.run_scheduled_retention(config, store, now=NOW, stop=lambda: bool(started))
    assert started == [ids[0]]
    assert (result.applied, result.cleanup_complete, result.removed_ids) == (True, True, (ids[0],))


@pytest.mark.unit
@pytest.mark.parametrize("corrupt", [(1,), (0, 1, 2)], ids=["one-corrupt", "no-safe-point"])
def test_should_match_the_result_without_stop_when_sets_are_corrupt(tmp_path: Path, corrupt: tuple[int, ...]) -> None:
    outcomes = []
    for name, stop in (("none", None), ("false", lambda: False)):
        config = _config(tmp_path / name)
        store = _store(config)
        ids = _seed(config, store)
        for index in corrupt:
            _corrupt_member(config, ids[index])
        outcomes.append(retention.run_scheduled_retention(config, store, now=NOW, stop=stop))
    assert outcomes[0] == outcomes[1]
    expected = ["SYSTEM_BACKUP_INTEGRITY_FAILED"]
    if len(corrupt) == 3:
        expected.append("SYSTEM_BACKUP_NO_SAFE_POINT")
    assert [item["code"] for item in outcomes[0].warnings] == expected


@pytest.mark.integration
def test_should_stop_real_cleanup_through_the_host_stop_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The host's own stop event reaches hashing through the default retention runner."""
    config = _config(tmp_path)
    store = _store(config)
    ids = _seed(config, store)
    host = worker.BackupHost(control_factory=lambda _config: store)
    probe = _HashingStopProbe(1)
    probe.on_interrupt = host.stop.set
    probe.install(monkeypatch)

    host._apply_scheduled_retention(config, store)

    assert host.stop.is_set()
    assert probe.open_calls == [ids[2]]
    assert all((storage.backup_root(config) / "sets" / set_id).exists() for set_id in ids)
    messages = [record.getMessage() for record in caplog.records]
    assert [message for message in messages if "removed=0 complete=False warnings=0" in message]
    assert not [message for message in messages if "自动清理失败" in message]


@pytest.mark.unit
def test_should_refuse_a_tree_whose_declared_directory_is_missing(tmp_path: Path) -> None:
    """Nothing else is wrong with the tree, so the result does not depend on directory order."""
    (tmp_path / "manifest.json").write_bytes(b"{}")
    with pytest.raises(SystemBackupError) as refusal:
        retention._verify_exact_tree(tmp_path, {"": ["manifest.json"], "logos": ["logo.png"]})
    assert refusal.value.code == "SYSTEM_BACKUP_INTEGRITY_FAILED"
    assert isinstance(refusal.value.__cause__, OSError)


@pytest.mark.unit
def test_should_report_partial_when_an_eligible_set_leaves_the_catalog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seed(config, store)
    asked: list[str] = []
    monkeypatch.setattr(retention, "_descriptor_for", lambda _control, set_id: asked.append(set_id))
    result = retention.run_scheduled_retention(config, store, now=NOW, stop=lambda: False)
    assert asked == [ids[0]]
    assert (result.applied, result.cleanup_complete, result.removed_ids) == (True, False, ())
    assert (storage.backup_root(config) / "sets" / ids[0]).exists()
