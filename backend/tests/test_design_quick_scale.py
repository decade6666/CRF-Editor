"""Explicit F2 component measurements, never S2 job/restore or production acceptance.

Run only with CRF_C6_F2_SCALE=1 and pytest -s. All generated DBs/outputs are
retained outside pytest's auto-cleanup root: removal needs separate permission.
"""

from __future__ import annotations

import base64
from contextlib import closing, contextmanager
from datetime import datetime
import json
import multiprocessing
import os
from pathlib import Path
import platform
import queue
import random
import sqlite3
import sys
import tempfile
import threading
import time
import tracemalloc
from typing import Any, Callable, Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, insert, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src import database
from src.config import AppConfig, DatabaseConfig, RecycleBinAgeRule, RecycleBinConfig, StorageConfig
from src.database import get_plain_session
from src.dependencies import require_admin
from src.models import Base
from src.models.design_baseline import DesignBaseline, DesignBaselineArtifact
from src.models.design_quick import DesignQuickSnapshot
from src.models.project import Project
from src.models.user import User
from src.routers import admin as admin_routes
from src.services import database_export_service as exports
from src.services import recycle_bin_cleanup_service as recycle
from src.services.design_baseline_access_service import begin_snapshot
from src.services.design_baseline_state_service import HISTORY_PRIVATE_TABLES, initialize_design_baselines
from src.services.design_quick_codec import (
    MAX_QUICK_BYTES,
    EncodedQuickDesign,
    decode_quick_design,
    encode_quick_design,
)
from src.services.design_quick_state_service import initialize_design_quick_history
from src.services.design_quick_storage_service import (
    MAX_DELETE_BYTES,
    MAX_DELETE_ROWS,
    QuickDeletionCandidate,
    delete_quick_snapshots,
    insert_quick_snapshot,
    take_deletion_batch,
)
from src.services.design_revision_service import initialize_design_state, read_design_revision
from src.services.design_snapshot_service import FrozenProjectDesign, capture_project_design, decode_project_design
from tests import quick_cold_helpers as cold

pytestmark = pytest.mark.skipif(
    os.environ.get("CRF_C6_F2_SCALE") not in ("1", "guest-cold"), reason="explicit C6 F2 scale opt-in required"
)
_SETTINGS = ("secure_delete", "journal_mode", "temp_store", "page_size", "synchronous", "busy_timeout", "foreign_keys")
_SCHEMA_STAT_NAME = "sqlite_schema"
_DBSTAT_BYTES = "SELECT COALESCE(SUM(pgsize), 0) FROM dbstat WHERE name = ?"
_ROWS = 2016
_RESERVE = 1024**3


def _settings(connection: Any) -> dict[str, Any]:
    return {
        "sqlite_version": sqlite3.sqlite_version,
        **{key: connection.execute(f"PRAGMA {key}").fetchone()[0] for key in _SETTINGS},
    }


def _engine(path: Path) -> Engine:
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def configure(connection: Any, _record: Any) -> None:
        for pragma in ("foreign_keys=ON", "journal_mode=WAL", "busy_timeout=5000", "synchronous=NORMAL"):
            connection.execute(f"PRAGMA {pragma}")

    return engine


def _temp_devices(root: Path) -> dict[str, Path]:
    candidates = [root, Path(tempfile.gettempdir()), Path("/tmp"), Path("/var/tmp"), Path("/usr/tmp")]
    if os.environ.get("CRF_C6_F2_SCALE") == "guest-cold" and os.environ.get("CRF_C6_F2_EVIDENCE_DIR"):
        candidates.append(Path(os.environ["CRF_C6_F2_EVIDENCE_DIR"]))
    for key in ("SQLITE_TMPDIR", "TMPDIR"):
        if os.environ.get(key):
            candidates.append(Path(os.environ[key]))
    return {str(path.stat().st_dev): path for path in candidates if path.is_dir()}


def _precheck(root: Path, stored_bytes: int) -> dict[str, Any]:
    # Source + four destructive-scenario copies + generous export/WAL headroom;
    # retained smaller profiles are already deducted from currently free space.
    required = 10 * stored_bytes + 4 * MAX_QUICK_BYTES + _RESERVE
    free = {
        device: os.statvfs(path).f_bavail * os.statvfs(path).f_frsize for device, path in _temp_devices(root).items()
    }
    if any(value < required for value in free.values()):
        pytest.fail(f"F2 NOT RUN (space): free_by_device={free}, required={required}; no profile seeded")
    return {"free_bytes_by_device": free, "required_bytes_per_device": required}


def _cold_settings() -> dict[str, Any]:
    # Operator markers never supply missing human consent; task notes own it.
    decision = os.environ.get("CRF_C6_F2_EVIDENCE_CLASS")
    host, evidence = os.environ.get("CRF_C6_F2_CONFIRMED_HOST_MOUNT"), os.environ.get("CRF_C6_F2_EVIDENCE_DIR")
    if (
        decision not in ("diagnostic-only", "guest-only-accepted")
        or not host
        or not evidence
        or os.environ.get("CRF_C6_F2_QUIET_GUEST") != "1"
        or not Path(host).is_absolute()
        or not Path(evidence).is_absolute()
    ):
        return {"status": "blocked", "reason": "human evidence/drive/quiet/persistent-root premises missing"}
    return {"status": "valid", "decision": decision, "host_root": host, "evidence_root": evidence}


def _checkpoint(engine: Engine) -> None:
    with engine.connect() as connection:
        result = connection.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)").one()
        assert result[0] == 0


def _seed_product(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    initialize_design_state(engine)
    initialize_design_baselines(engine)
    initialize_design_quick_history(engine)
    with Session(engine) as session:
        session.add(User(id=1, username="synthetic-f2-admin", is_admin=True))
        session.flush()
        session.add_all(
            [
                Project(id=1, name="F2 active product", version="1", owner_id=1),
                Project(id=2, name="F2 recycled retained", version="1", owner_id=1, deleted_at=datetime(2026, 1, 1)),
            ]
        )
        session.flush()
        design = capture_project_design(session, 1)
        for kind in ("ecrf", "acrf"):
            session.execute(
                insert(DesignBaselineArtifact).values(
                    baseline_id="a" * 32, kind=kind, relative_name=f"{kind}.docx", byte_count=1, sha256="b" * 64
                )
            )
        session.execute(
            insert(DesignBaseline).values(
                id="a" * 32,
                project_id=1,
                creator_user_id=1,
                creator_name="synthetic",
                label="F2 same C2 data",
                remark="",
                source_revision=read_design_revision(session, 1),
                snapshot_schema=1,
                snapshot_json=design.payload_json,
                content_hash=design.content_hash,
                layout_json="{}",
                layout_hash="c" * 64,
                storage_key="d" * 32,
                app_version="synthetic",
                render_version="frozen-word-v1",
            )
        )
        session.commit()
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE f2_probe(id INTEGER PRIMARY KEY, value INTEGER NOT NULL)")
        connection.exec_driver_sql("INSERT INTO f2_probe VALUES(1,0)")


def _synthetic_design(template: dict[str, Any], text: str) -> FrozenProjectDesign:
    data = {**template, "project": {**template["project"], "trial_name": text}}
    return decode_project_design(json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True))


def _codec_profile(engine: Engine, target: int | None) -> tuple[EncodedQuickDesign, dict[str, Any]]:
    import resource

    preparation_start = time.perf_counter()
    with Session(engine) as session:
        template = capture_project_design(session, 2).to_dict()
    if target is None:
        overhead = len(_synthetic_design(template, "").payload_json.encode())
        length = MAX_QUICK_BYTES - overhead
    else:
        length = int(target * 1.33)
    # Deterministic synthetic text, not a credential or a real compression sample.
    text = base64.b64encode(random.Random(601).randbytes((length * 3 + 3) // 4)).decode()[:length]
    design = _synthetic_design(template, text)
    encoded = encode_quick_design(design)
    if target is not None:
        length = int(length * target / encoded.stored_bytes)
        text = base64.b64encode(random.Random(601).randbytes((length * 3 + 3) // 4)).decode()[:length]
        design = _synthetic_design(template, text)
    preparation_seconds = time.perf_counter() - preparation_start
    tracemalloc.start()
    start = time.perf_counter()
    encoded = encode_quick_design(design)
    encode_seconds = time.perf_counter() - start
    start = time.perf_counter()
    decoded = decode_quick_design(encoded)
    decode_seconds = time.perf_counter() - start
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert decoded == design
    assert encoded.stored_bytes <= MAX_QUICK_BYTES and encoded.expanded_bytes <= MAX_QUICK_BYTES
    if target is None:
        assert encoded.expanded_bytes == MAX_QUICK_BYTES
    else:
        assert abs(encoded.stored_bytes - target) <= target * 0.01
    return encoded, {
        "stored_bytes": encoded.stored_bytes,
        "expanded_bytes": encoded.expanded_bytes,
        "preparation_seconds": preparation_seconds,
        "encode_seconds": encode_seconds,
        "decode_verify_seconds": decode_seconds,
        "tracemalloc_peak_bytes": peak,
        "ru_maxrss_kib_process_highwater": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


def _seed_history(engine: Engine, encoded: EncodedQuickDesign, maximum: EncodedQuickDesign) -> None:
    with Session(engine) as session:
        revision = read_design_revision(session, 2)
        session.rollback()
        for offset in range(0, _ROWS, 32):
            begin_snapshot(session, write=True)
            for _ in range(min(32, _ROWS - offset)):
                insert_quick_snapshot(
                    session, 2, encoded, "scheduled", source_revision=revision, created_at=datetime(2026, 11, 30)
                )
            session.commit()
        begin_snapshot(session, write=True)
        insert_quick_snapshot(session, 2, maximum, "restore_protection", source_revision=revision)
        session.commit()
        assert (
            session.scalar(
                select(func.count()).select_from(DesignQuickSnapshot).where(DesignQuickSnapshot.origin == "scheduled")
            )
            == _ROWS
        )
        assert session.get(Project, 2).deleted_at is not None


def _copy_db(source: Path, destination: Path) -> None:
    with closing(sqlite3.connect(source)) as reader, closing(sqlite3.connect(destination)) as writer:
        reader.backup(writer)


class _Samples:
    """Volume-wide deltas include unrelated activity; fd sizes attribute unlinked files."""

    def __init__(self, root: Path, parent_pid: int) -> None:
        self.parent_pid = parent_pid
        self.devices = _temp_devices(root)
        self.initial = {
            device: os.statvfs(path).f_bavail * os.statvfs(path).f_frsize for device, path in self.devices.items()
        }
        self.peak = {device: 0 for device in self.devices}
        self.phase = "setup"
        self.phase_peaks: dict[str, dict[str, int]] = {}
        self.paths: set[Path] = set()
        self.files: dict[str, int] = {}
        self.phase_files: dict[str, dict[str, int]] = {}
        self.fd_peak = 0
        self.last_sample: float | None = None
        self.max_gap = 0.0
        self.max_sample_seconds = 0.0
        self.errors: list[str] = []

    def sample(self) -> None:
        now = time.perf_counter()
        if self.last_sample is not None:
            self.max_gap = max(self.max_gap, now - self.last_sample)
        self.last_sample = now
        phase = self.phase_peaks.setdefault(self.phase, {device: 0 for device in self.devices})
        for device, path in self.devices.items():
            free = os.statvfs(path).f_bavail * os.statvfs(path).f_frsize
            delta = max(0, self.initial[device] - free)
            self.peak[device] = max(self.peak[device], delta)
            phase[device] = max(phase[device], delta)
        phase_files = self.phase_files.setdefault(self.phase, {})
        for path in tuple(self.paths):
            for suffix in ("", "-journal", "-wal", "-shm"):
                target = Path(str(path) + suffix)
                try:
                    size = target.stat().st_size
                except FileNotFoundError:
                    size = 0
                key = suffix or "db"
                self.files[key] = max(self.files.get(key, 0), size)
                phase_files[key] = max(phase_files.get(key, 0), size)
        sizes = []
        for fd in Path(f"/proc/{self.parent_pid}/fd").iterdir():
            try:
                target = os.readlink(fd)
                if "etilqs" in target and "(deleted)" in target:
                    sizes.append(fd.stat().st_size)
            except FileNotFoundError:
                continue
        self.fd_peak = max(self.fd_peak, sum(sizes))
        phase_files["unlinked_sqlite_temp_fd"] = max(phase_files.get("unlinked_sqlite_temp_fd", 0), sum(sizes))
        self.max_sample_seconds = max(self.max_sample_seconds, time.perf_counter() - now)

    def result(self) -> dict[str, Any]:
        return {
            "peak_volume_free_delta_by_device": self.peak,
            "phase_volume_deltas": self.phase_peaks,
            "peak_files": self.files,
            "sampled_phase_file_peaks": self.phase_files,
            "unlinked_sqlite_temp_fd_peak_bytes": self.fd_peak,
            "requested_sample_seconds": 0.01,
            "actual_max_sample_gap_seconds": self.max_gap,
            "max_sample_work_seconds": self.max_sample_seconds,
            "sampler_errors": self.errors,
            "space_metric_scope": "whole device, includes unrelated activity",
        }


def _sampling_worker(root: Path, parent_pid: int, commands: Any, results: Any, ready: Any) -> None:
    samples = _Samples(root, parent_pid)
    try:
        samples.sample()
        ready.set()
        deadline = time.perf_counter() + 0.01
        while True:
            if time.perf_counter() >= deadline:
                samples.sample()
                deadline = time.perf_counter() + 0.01
            try:
                action, value = commands.get(timeout=max(0, deadline - time.perf_counter()))
            except queue.Empty:
                continue
            if action == "stop":
                samples.sample()
                break
            if action == "phase":
                samples.phase = value
            elif action == "watch":
                samples.paths.add(value)
    except Exception as exc:
        samples.errors.append(type(exc).__name__)
        ready.set()
    results.put(samples.result())


class _Sampler:
    """Independent spawned sampler avoids the measured process's GIL stalls."""

    def __init__(self, root: Path) -> None:
        context = multiprocessing.get_context("spawn")
        self.commands = context.Queue()
        self.results = context.Queue()
        self.ready = context.Event()
        self.process = context.Process(
            target=_sampling_worker, args=(root, os.getpid(), self.commands, self.results, self.ready), daemon=True
        )
        self.measurements: dict[str, Any] | None = None
        self._phase = "setup"

    @property
    def phase(self) -> str:
        return self._phase

    @phase.setter
    def phase(self, value: str) -> None:
        self._phase = value
        self.commands.put(("phase", value))

    def watch(self, path: Path) -> None:
        self.commands.put(("watch", path))

    def __enter__(self) -> _Sampler:
        self.process.start()
        assert self.ready.wait(30), "F2 sampler startup failure"
        return self

    def __exit__(self, *_args: Any) -> None:
        self.commands.put(("stop", None))
        self.measurements = self.results.get(timeout=30)
        self.process.join(timeout=30)
        assert self.process.exitcode == 0, "F2 sampler did not finish cleanly"
        self.commands.close()
        self.results.close()

    def result(self) -> dict[str, Any]:
        assert self.measurements is not None
        return {**self.measurements, "sampler_execution": "independent spawned process"}


class _Probe:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.result: dict[str, Any] = {}
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        start = time.perf_counter()
        try:
            with sqlite3.connect(self.path, timeout=5) as connection:
                connection.execute("PRAGMA busy_timeout=5000")

                def trace(statement: str) -> None:
                    if statement.startswith("UPDATE f2_probe"):
                        self.ready.set()

                connection.set_trace_callback(trace)
                start = time.perf_counter()
                connection.execute("UPDATE f2_probe SET value=value+1 WHERE id=1")
                connection.commit()
            self.result["sqlite_busy"] = False
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                self.result["sqlite_busy"] = True
            else:
                self.result["error_type"] = type(exc).__name__
        except Exception as exc:
            self.result["error_type"] = type(exc).__name__
        finally:
            self.result["wait_seconds"] = time.perf_counter() - start


class _WriterSession(Session):
    def __init__(self, engine: Engine, path: Path) -> None:
        super().__init__(engine)
        self.path = path
        self.started = 0.0
        self.probe: _Probe | None = None
        self.hold_seconds: float | None = None
        self.handshake_seconds: float | None = None

    def begin_measured(self) -> None:
        begin_snapshot(self, write=True)
        self.start_measured()

    def start_measured(self) -> None:
        self.started = time.perf_counter()
        self.probe = _Probe(self.path)
        self.probe.thread.start()
        assert self.probe.ready.wait(5), "F2 probe did not become ready under the writer lock"
        self.handshake_seconds = time.perf_counter() - self.started
        assert self.probe.thread.is_alive() and "wait_seconds" not in self.probe.result, (
            "F2 invalid competing writer probe overlap"
        )

    def commit(self) -> None:
        super().commit()
        if self.started:
            self.hold_seconds = time.perf_counter() - self.started
            self.started = 0.0

    def measurements(self) -> dict[str, Any]:
        assert self.probe is not None
        self.probe.thread.join(timeout=10)
        assert not self.probe.thread.is_alive()
        assert self.hold_seconds is not None and "wait_seconds" in self.probe.result
        return {
            "writer_hold_seconds": self.hold_seconds,
            "probe": {
                **self.probe.result,
                "ready_before_measured_operation": self.probe.ready.is_set(),
                "handshake_seconds": self.handshake_seconds,
            },
        }


def _wal(path: Path) -> int:
    file = Path(str(path) + "-wal")
    return file.stat().st_size if file.exists() else 0


def _writer_component(
    root: Path, source: Path, name: str, maximum: EncodedQuickDesign | None, *, guest_cold: bool = False
) -> dict[str, Any]:
    path = root / f"{name}.db"
    _copy_db(source, path)
    engine = _engine(path)
    try:
        with Session(engine) as reader:
            rows = reader.execute(
                select(DesignQuickSnapshot.id, DesignQuickSnapshot.capture_seq, DesignQuickSnapshot.stored_bytes)
                .where(DesignQuickSnapshot.project_id == 2, DesignQuickSnapshot.origin == "scheduled")
                .order_by(DesignQuickSnapshot.capture_seq)
            ).all()
            batch = take_deletion_batch(QuickDeletionCandidate(*row) for row in rows)
            revision = read_design_revision(reader, 2)
        assert len(batch) <= MAX_DELETE_ROWS and sum(row.stored_bytes for row in batch) <= MAX_DELETE_BYTES
        if len(batch) < MAX_DELETE_ROWS:
            assert sum(row.stored_bytes for row in batch) + rows[len(batch)].stored_bytes > MAX_DELETE_BYTES
        if guest_cold:
            engine.dispose()
        with (
            cold.observe_operation(root, path, sum(row.stored_bytes for row in batch), enabled=guest_cold) as observed,
            _Sampler(root) as sampler,
            _WriterSession(engine, path) as session,
        ):
            assert not guest_cold or observed["status"] == "prepared", f"F2 invalid cold preparation: {observed}"
            sampler.watch(path)
            sampler.phase = name
            session.begin_measured()
            if maximum is not None:
                insert_quick_snapshot(session, 2, maximum, "scheduled", source_revision=revision)
            removed = delete_quick_snapshots(session, 2, [row.id for row in batch])
            session.commit()
            result = session.measurements()
            result["residual_wal_bytes_before_dispose"] = _wal(path)
        assert removed.rows == len(batch)
        return {
            **result,
            **sampler.result(),
            "removed_rows": removed.rows,
            "removed_stored_bytes": removed.stored_bytes,
            **({"cold": observed} if guest_cold else {}),
        }
    finally:
        engine.dispose()


def _purge_component(
    root: Path,
    source: Path,
    kind: str,
    label: str,
    monkeypatch: pytest.MonkeyPatch,
    *,
    guest_cold: bool = False,
    expected_cold_bytes: int = 0,
) -> dict[str, Any]:
    path = root / f"purge-{kind}-{label}.db"
    _copy_db(source, path)
    engine = _engine(path)
    config = AppConfig(
        database=DatabaseConfig(path=str(path)), storage=StorageConfig(upload_path=str(root / "uploads"))
    )
    sessions: list[_WriterSession] = []

    def start_measured_on_caller_begin(
        connection: Any, cursor: Any, statement: str, parameters: Any, context: Any, executemany: bool
    ) -> None:
        if statement.strip().upper() == "BEGIN IMMEDIATE":
            for session in sessions:
                if session.probe is None:
                    session.start_measured()

    try:
        with (
            monkeypatch.context() as patch,
            cold.observe_operation(root, path, expected_cold_bytes, enabled=guest_cold) as observed,
            _Sampler(root) as sampler,
        ):
            assert not guest_cold or observed["status"] == "prepared", f"F2 invalid cold preparation: {observed}"
            patch.setattr(admin_routes, "get_config", lambda: config)
            patch.setattr(recycle, "get_config", lambda: config)
            sampler.watch(path)
            sampler.phase = "final-purge-caller-own-immediate"
            event.listen(engine, "after_cursor_execute", start_measured_on_caller_begin)
            try:
                if kind == "admin":
                    from main import app

                    def dependency() -> Iterator[_WriterSession]:
                        with _WriterSession(engine, path) as session:
                            sessions.append(session)
                            yield session

                    old = app.dependency_overrides.copy()
                    app.dependency_overrides[get_plain_session] = dependency
                    app.dependency_overrides[require_admin] = lambda: User(
                        id=1, username="synthetic-f2-admin", is_admin=True
                    )
                    try:
                        # No lifespan: normal startup must not touch unrelated runtime DBs.
                        client = TestClient(app, raise_server_exceptions=True)
                        assert client.delete("/api/admin/projects/2/hard-delete").status_code == 204
                    finally:
                        app.dependency_overrides.clear()
                        app.dependency_overrides.update(old)
                else:
                    with _WriterSession(engine, path) as session:
                        sessions.append(session)
                        policy = RecycleBinConfig(
                            age=RecycleBinAgeRule(enabled=True, value=1, unit="day"), min_retain_hours=0
                        )
                        assert (
                            recycle.run_recycle_bin_cleanup(session, policy=policy, now=datetime(2026, 11, 30))[
                                "purged_count"
                            ]
                            == 1
                        )
            finally:
                event.remove(engine, "after_cursor_execute", start_measured_on_caller_begin)
            assert len(sessions) == 1
            result = sessions[0].measurements()
            result["residual_wal_bytes_before_dispose"] = _wal(path)
        with Session(engine) as session:
            assert session.get(Project, 2) is None and session.get(Project, 1) is not None
            assert session.scalar(select(func.count()).select_from(DesignQuickSnapshot)) == 0
        return {
            **result,
            **sampler.result(),
            "admission": "caller-owned physical BEGIN IMMEDIATE; probe starts after BEGIN and before purge DML",
            **({"cold": observed} if guest_cold else {}),
        }
    finally:
        engine.dispose()


def _product_read_floor(source: Path) -> dict[str, Any]:
    """Bytes a product-only export must read cold: schema pages plus every planned product table.

    Index pages stay informational because SQLite's transfer path decides whether source index
    B-trees are read. A missing or empty component fails closed before the operation starts.
    """
    uri = source.resolve(strict=True).as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            connection.execute("PRAGMA mmap_size=0")
            rows = connection.execute(
                "SELECT type,name,tbl_name,sql,rootpage FROM sqlite_schema ORDER BY rowid"
            ).fetchall()
            tables = [name for name, _sql in exports.plan_product_copy(rows).tables]
            indexes = [row[1] for row in rows if row[0] == "index" and row[2] in tables]
            page_size = int(connection.execute("PRAGMA page_size").fetchone()[0])

            def measure(name: str) -> int:
                return int(connection.execute(_DBSTAT_BYTES, (name,)).fetchone()[0])

            schema = measure(_SCHEMA_STAT_NAME)
            table_bytes = {name: measure(name) for name in tables}
            index_bytes = sum(measure(name) for name in indexes)
    except sqlite3.Error as error:
        pytest.fail(f"F2 invalid export read floor: {type(error).__name__}")
    if not table_bytes or min(schema, *table_bytes.values()) < page_size:
        pytest.fail("F2 invalid export read floor: a schema or product table has no measured page")
    return {
        "basis": "product-read-floor",
        "floor_bytes": schema + sum(table_bytes.values()),
        "schema_bytes": schema,
        "table_bytes": table_bytes,
        "info_product_index_bytes": index_bytes,
        "page_size": page_size,
        "source_bytes": source.stat().st_size,
    }


@contextmanager
def _observe_export(sampler: _Sampler, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[dict[str, Any]]]:
    original_connect = sqlite3.connect
    original_temp = tempfile.NamedTemporaryFile
    connections: list[dict[str, Any]] = []

    class ObservedConnection(sqlite3.Connection):
        def execute(self, sql: str, parameters: Any = ()) -> sqlite3.Cursor:
            cursor = super().execute(sql, parameters)
            if sql.upper().replace(" ", "") == "PRAGMAFOREIGN_KEYS=ON":
                connections.append({"phase": "copy-prune-fk-enabled", **_settings(self)})
            return cursor

        def backup(self, target: Any, **kwargs: Any) -> None:
            sampler.phase = "backup"
            super().backup(target, **kwargs)
            connections.append({"phase": "copy-after-backup", **_settings(target)})

    def connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        connection = original_connect(*args, **{**kwargs, "factory": ObservedConnection})
        connections.append(_settings(connection))

        def trace(statement: str) -> None:
            if statement.startswith("DROP "):
                sampler.phase = "strip"
            elif statement.startswith("DELETE ") or statement.startswith("UPDATE project"):
                sampler.phase = "prune"
            elif statement.startswith("VACUUM"):
                sampler.phase = "vacuum"

        connection.set_trace_callback(trace)
        return connection

    def temp(*args: Any, **kwargs: Any) -> Any:
        file = original_temp(*args, **kwargs)
        sampler.watch(Path(file.name))
        return file

    with monkeypatch.context() as patch:
        patch.setattr(exports.sqlite3, "connect", connect)
        patch.setattr(exports.tempfile, "NamedTemporaryFile", temp)
        yield connections


def _export_component(
    root: Path, source: Path, kind: str, monkeypatch: pytest.MonkeyPatch, *, guest_cold: bool = False
) -> dict[str, Any]:
    output: Path | None = None
    error: str | None = None
    # Product-only exports never read private pages, so the cold read floor replaces the file size.
    expectation = _product_read_floor(source) if guest_cold else None
    with (
        cold.observe_operation(
            root, source, expectation["floor_bytes"] if expectation else 0, enabled=guest_cold
        ) as observed,
        _Sampler(root) as sampler,
        _observe_export(sampler, monkeypatch) as connections,
    ):
        assert not guest_cold or observed["status"] == "prepared", f"F2 invalid cold preparation: {observed}"
        start = time.perf_counter()
        try:
            if kind == "full":
                output = Path(exports.export_full_database(str(source)))
            elif kind == "user":
                output = Path(exports.export_user_projects_database(str(source), 1))
            else:
                output = Path(exports.export_project_database(str(source), 2, "synthetic"))
        except Exception as exc:
            error = type(exc).__name__
        elapsed = time.perf_counter() - start
    if output is not None:
        with sqlite3.connect(output) as connection:
            names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}
            assert not set(HISTORY_PRIVATE_TABLES).intersection(names)
            assert connection.execute("PRAGMA freelist_count").fetchone()[0] == 0
    return {
        **sampler.result(),
        "seconds": elapsed,
        "error_type": error,
        "connection_settings": connections,
        "retained_output": str(output) if output else None,
        **({"cold": observed, "cold_expectation": expectation} if guest_cold else {}),
    }


def _stop_for_writer(result: dict[str, Any]) -> list[str]:
    reasons = []
    probe = result["probe"]
    if result["writer_hold_seconds"] >= 5:
        reasons.append("writer hold >=5s")
    if probe.get("wait_seconds", 0) >= 5 or probe.get("sqlite_busy", False):
        reasons.append("competing writer wait >=5s or SQLITE_BUSY")
    if not reasons:
        assert not probe.get("error_type") and type(probe.get("sqlite_busy")) is bool and "wait_seconds" in probe, (
            "F2 invalid competing writer probe; no performance pass"
        )
    return reasons


def _stop_for_export(baseline: dict[str, Any], history: dict[str, Any], retained_bytes: int) -> list[str]:
    reasons = []
    history["time_increment_seconds"] = history["seconds"] - baseline["seconds"]
    devices = set(baseline["peak_volume_free_delta_by_device"]) | set(history["peak_volume_free_delta_by_device"])
    increments = {
        device: history["peak_volume_free_delta_by_device"].get(device, 0)
        - baseline["peak_volume_free_delta_by_device"].get(device, 0)
        for device in devices
    }
    history["peak_temp_increment_by_device"] = increments
    if baseline["error_type"] or history["error_type"]:
        reasons.append("export failure")
    if history["time_increment_seconds"] >= 5:
        reasons.append("export time increment >=5s")
    if sum(max(0, value) for value in increments.values()) > 1.5 * retained_bytes:
        reasons.append("peak temp increment >1.5x retained quick stored bytes")
    return reasons


def _record_operation(
    report: dict[str, Any],
    label: str,
    operation: Callable[[], dict[str, Any]],
    stop: Callable[[dict[str, Any]], list[str]],
) -> None:
    if report.get("measurement_mode") == "guest-cold":
        report["last_started_operation"] = label
        before_load = os.getloadavg()
    result = operation()
    if report.get("measurement_mode") == "guest-cold":
        result["loadavg_before_after"] = [before_load, os.getloadavg()]
    report["operations"][label] = result
    reasons = stop(result)
    if not reasons:
        assert not result["sampler_errors"], "F2 invalid sampler; no performance pass"
        assert result["actual_max_sample_gap_seconds"] <= 0.1, "F2 invalid sample interval; no performance pass"
        if report.get("measurement_mode") == "guest-cold":
            observation = result.get("cold", {})
            assert observation.get("status") == "valid" and observation.get("mode") == "guest-cold", (
                "F2 invalid cold observation; warm evidence cannot satisfy the cold gate"
            )
    if reasons:
        report["stop"] = {"operation": label, "reasons": reasons}
        if report.get("measurement_mode") != "guest-cold":
            print("C6_F2_RESULT=" + json.dumps(report, ensure_ascii=False, sort_keys=True), flush=True)
        pytest.fail("F2 STOP: " + "; ".join(reasons))


def _record_export_pair(
    report: dict[str, Any],
    label: str,
    baseline_bytes: int,
    retained_bytes: int,
    baseline: Callable[[], dict[str, Any]],
    history: Callable[[], dict[str, Any]],
) -> None:
    _record_operation(
        report, f"{label}-baseline", baseline, lambda result: ["export failure"] if result["error_type"] else []
    )
    before = report["operations"][f"{label}-baseline"]
    before["peak_over_baseline_live_db_ratio"] = (
        sum(before["peak_volume_free_delta_by_device"].values()) / baseline_bytes
    )
    _record_operation(
        report, f"{label}-history", history, lambda result: _stop_for_export(before, result, retained_bytes)
    )


def _start_cold_report(root: Path, settings: dict[str, Any], report: dict[str, Any], source_root: Path) -> None:
    files = {Path(__file__).resolve(), Path(cold.__file__).resolve()}
    for name, module in tuple(sys.modules.items()):
        path = getattr(module, "__file__", None)
        if path and (name == "main" or name.startswith("src.")):
            source = Path(path).resolve()
            assert source.is_relative_to(source_root.resolve()), (
                "F2 invalid loaded production module outside the source root"
            )
            if source.suffix == ".py":
                files.add(source)
    report["source_start"] = cold.source_manifest(source_root, sorted(files))
    assert report["source_start"]["status"] == "valid", "F2 invalid source manifest"
    report["virtual_capacity"] = cold.virtual_capacity(root)
    assert report["virtual_capacity"]["status"] == "valid", "F2 NOT RUN: backing device geometry unavailable"
    environment = {
        "kernel": platform.release(),
        "boot_time": next(row for row in Path("/proc/stat").read_text().splitlines() if row.startswith("btime ")),
        "mem_available": next(
            row for row in Path("/proc/meminfo").read_text().splitlines() if row.startswith("MemAvailable:")
        ),
        "loadavg": os.getloadavg(),
        "psi": {
            kind: Path(f"/proc/pressure/{kind}").read_text()
            for kind in ("cpu", "io", "memory")
            if Path(f"/proc/pressure/{kind}").is_file()
        },
        "operator_premises": settings,
        "source_start": report["source_start"],
        "virtual_capacity": report["virtual_capacity"],
        "opens_s2": False,
    }
    report["environment_evidence"] = cold.write_evidence(
        Path(settings["evidence_root"]), f"environment-{root.name}.json", environment
    )
    assert report["environment_evidence"]["status"] == "valid", "F2 NOT RUN: persistent evidence unavailable"


def _minimum_baseline_sensitivity(report: dict[str, Any]) -> dict[str, Any]:
    result = {}
    for kind in ("full", "user", "project"):
        before = [
            row["seconds"] for label, row in report["operations"].items() if label.endswith(f":M5-{kind}-baseline")
        ]
        after = [row["seconds"] for label, row in report["operations"].items() if label.endswith(f":M5-{kind}-history")]
        if before and after:
            result[kind] = {
                "minimum_baseline_seconds": min(before),
                "maximum_history_seconds": max(after),
                "increment_seconds": max(after) - min(before),
            }
    return result


def _finish_cold_report(
    root: Path,
    settings: dict[str, Any],
    report: dict[str, Any],
    source_root: Path,
    *,
    temp_roots: tuple[Path, ...] | None = None,
) -> dict[str, Any]:
    report["source_end"] = cold.verify_sources(source_root, report.get("source_start", {}))
    report["minimum_baseline_sensitivity"] = _minimum_baseline_sensitivity(report)
    evidence = Path(settings["evidence_root"])
    result = cold.write_evidence(evidence, f"result-{root.name}.json", report, temp_roots=temp_roots)
    manifest = cold.write_evidence(
        evidence,
        f"manifest-{root.name}.json",
        {
            "result": result,
            "environment": report.get("environment_evidence"),
            "source_start": report.get("source_start"),
            "source_end": report["source_end"],
        },
        temp_roots=temp_roots,
    )
    valid = all(row["status"] == "valid" for row in (report["source_end"], result, manifest))
    return {"status": "valid" if valid else "invalid", "result": result, "manifest": manifest}


def test_should_measure_f2_storage_export_and_purge_components(monkeypatch: pytest.MonkeyPatch) -> None:
    guest_cold = os.environ.get("CRF_C6_F2_SCALE") == "guest-cold"
    cold_settings = _cold_settings() if guest_cold else {}
    if guest_cold and cold_settings["status"] != "valid":
        pytest.fail("F2 NOT RUN: " + cold_settings["reason"])
    root = Path(tempfile.mkdtemp(prefix="crf-c6-f2-"))
    report: dict[str, Any] = {
        "scope": "S1a physical components only, not S2 job/restore/production acceptance",
        "measurement_mode": "guest-cold" if guest_cold else "warm",
        "platform": platform.platform(),
        "retained_evidence_root": str(root),
        "operations": {},
        "profiles": [],
        "limitations": [
            "synthetic chosen stored sizes, not observed compression ratios",
            "one probe, not real traffic",
            "whole-volume free-space sampling can include unrelated activity",
            "no automatic artifact removal authorization",
            "Windows host/VHDX cache uncontrolled; no automatic S2 clearance",
        ],
    }
    source_root, failed = Path(__file__).resolve().parents[1], False
    try:
        if guest_cold:
            _start_cold_report(root, cold_settings, report, source_root)
        with database.get_engine().connect() as connection:
            production = _settings(connection.connection.driver_connection)
        report["hermetic_production_connection_settings"] = production
        for target in (100_000, 500_000, 1_000_000):
            profile_root = root / str(target)
            profile_root.mkdir()
            report["profiles"].append({"target_stored_bytes": target, "precheck": _precheck(root, target * _ROWS)})
            if guest_cold:
                space = cold.check_space(
                    root,
                    report["profiles"][-1]["precheck"]["required_bytes_per_device"],
                    host_root=Path(cold_settings["host_root"]),
                    confirmed=True,
                    virtual_capacity=report["virtual_capacity"]["virtual_capacity_bytes"],
                )
                report["profiles"][-1]["host_space"] = space
                assert space["status"] == "valid", "F2 NOT RUN: guest/confirmed-host space bound failed"
            source, baseline = profile_root / "history.db", profile_root / "baseline.db"
            engine, baseline_engine = _engine(source), _engine(baseline)
            try:
                _seed_product(baseline_engine)
                _checkpoint(baseline_engine)
                _copy_db(baseline, source)
                with engine.connect() as connection:
                    settings = _settings(connection.connection.driver_connection)
                assert settings == production
                report["profiles"][-1]["settings"] = settings
                encoded, codec = _codec_profile(engine, target)
                maximum, max_codec = _codec_profile(engine, None)
                retained = encoded.stored_bytes * _ROWS + maximum.stored_bytes
                _seed_history(engine, encoded, maximum)
                _checkpoint(engine)
                report["profiles"][-1].update(
                    {
                        "codec": codec,
                        "maximal_valid_codec": max_codec,
                        "scheduled_rows": _ROWS,
                        "retained_quick_stored_bytes": retained,
                        "history_live_db_bytes": source.stat().st_size,
                        "baseline_live_db_bytes": baseline.stat().st_size,
                        "baseline_never_had_quick_history": True,
                        "recycled_retained": True,
                    }
                )
                if guest_cold:
                    engine.dispose()
                    baseline_engine.dispose()
                for name, value in (("M1-insert-plus-budget-delete", maximum), ("M2-budget-delete", None)):
                    _record_operation(
                        report,
                        f"{target}:{name}",
                        lambda name=name, value=value: _writer_component(
                            profile_root, source, name, value, guest_cold=guest_cold
                        ),
                        _stop_for_writer,
                    )
                for kind in ("admin", "scheduled-recycle"):
                    for label, path in (("baseline", baseline), ("history", source)):
                        _record_operation(
                            report,
                            f"{target}:M4-{kind}-{label}",
                            lambda path=path, kind=kind, label=label: _purge_component(
                                profile_root,
                                path,
                                kind,
                                label,
                                monkeypatch,
                                guest_cold=guest_cold,
                                expected_cold_bytes=retained if label == "history" else 0,
                            ),
                            _stop_for_writer,
                        )
                for kind in ("full", "user", "project"):
                    _record_export_pair(
                        report,
                        f"{target}:M5-{kind}",
                        baseline.stat().st_size,
                        retained,
                        lambda kind=kind: _export_component(
                            profile_root, baseline, kind, monkeypatch, guest_cold=guest_cold
                        ),
                        lambda kind=kind: _export_component(
                            profile_root, source, kind, monkeypatch, guest_cold=guest_cold
                        ),
                    )
            finally:
                engine.dispose()
                baseline_engine.dispose()
        if not guest_cold:
            print("C6_F2_RESULT=" + json.dumps(report, ensure_ascii=False, sort_keys=True), flush=True)
    except BaseException:
        failed = True
        if "stop" not in report:
            report["incomplete"] = True
            if not guest_cold:
                print("C6_F2_RESULT=" + json.dumps(report, ensure_ascii=False, sort_keys=True), flush=True)
        raise
    finally:
        if guest_cold:
            report["evidence"] = _finish_cold_report(root, cold_settings, report, source_root)
            print("C6_F2_RESULT=" + json.dumps(report, ensure_ascii=False, sort_keys=True), flush=True)
            if not failed:
                assert report["evidence"]["status"] == "valid", "F2 invalid provenance or persistent evidence"
