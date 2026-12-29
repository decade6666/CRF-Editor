"""Opt-in C6 H3 final-purge lock measurement at real limits.

Run only with ``CRF_C6_H3_MEASURE=1`` and pytest -s. Three profiles are built
once each under ``tmp_path`` as file-backed WAL databases: a bytes profile just
under 256 MiB of incompressible quick-history payload and a rows profile just
under 5,000 quick-history rows, and a combined profile just under both. All also carry a several-thousand-field design
graph, 10 formal archives with ~1 MiB snapshot_json and 2,000 agent
operations/audit rows. Each profile is copied for three samples of each caller;
every sample measures the write lock (BEGIN IMMEDIATE to COMMIT) and a second
connection's competing BEGIN IMMEDIATE wait, prints one ``C6_H3_RESULT=`` JSON
line and deletes its own large files. A sample over 1.0 s fails the test.
"""

from __future__ import annotations

import json
import os
import random
import sqlite3
import string
import threading
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, insert, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src.config import AppConfig, DatabaseConfig, RecycleBinAgeRule, RecycleBinConfig, StorageConfig
from src.database import (
    _migrate_add_performance_fk_indexes,
    _migrate_add_restore_child_fk_indexes,
    get_plain_session,
)
from src.dependencies import require_admin
from src.models import Base
from src.models.agent_access import AgentAuditEvent, AgentCredential, AgentOperation
from src.models.design_baseline import DesignBaseline, DesignBaselineArtifact
from src.models.field_definition import FieldDefinition
from src.models.form import Form
from src.models.form_field import FormField
from src.models.project import Project
from src.models.user import User
from src.routers import admin as admin_routes
from src.services import logo_storage_service, project_purge_service, project_size_service
from src.services import recycle_bin_cleanup_service as recycle
from src.services.design_baseline_access_service import begin_snapshot
from src.services.design_baseline_state_service import initialize_design_baselines
from src.services.design_quick_codec import MAX_QUICK_BYTES, EncodedQuickDesign, encode_quick_design
from src.services.design_quick_state_service import initialize_design_quick_history
from src.services.design_quick_storage_service import insert_quick_snapshot
from src.services.design_revision_service import initialize_design_state, read_design_revision
from src.services.design_snapshot_service import capture_project_design
from test_design_quick_scale import _checkpoint, _copy_db, _engine, _synthetic_design

pytestmark = pytest.mark.skipif(
    os.environ.get("CRF_C6_H3_MEASURE") != "1", reason="explicit C6 H3 measurement opt-in required"
)

SAMPLES = 3
MAX_LOCK_SECONDS = 1.0
BYTES_PROFILE_TOTAL_BYTES = 254 * 1024 * 1024
BYTES_PROFILE_SNAPSHOTS = 12
ROWS_PROFILE_SNAPSHOTS = 200
ROWS_PROFILE_REVIEWS = 2_000
ROWS_PROFILE_RECEIPTS = 2_790
DESIGN_FORM_FIELDS = 3_000
FORMAL_ARCHIVES = 10
FORMAL_SNAPSHOT_BYTES = 1024 * 1024
AGENT_ROWS = 2_000
COMBINED_PROFILE_SNAPSHOTS = 4_000
COMBINED_PROFILE_REVIEWS = 400
COMBINED_PROFILE_RECEIPTS = 590
PROJECT = 2
ADMIN_ID = 1
ALPHABET = string.ascii_letters + string.digits + "!@#$%^&*()-_=+[]{};:,.<>/?|~`"
_ASCII_TABLE = bytes(ALPHABET[value % len(ALPHABET)].encode("ascii")[0] for value in range(256))


def _random_text(length: int) -> str:
    return random.Random(601).randbytes(length).translate(_ASCII_TABLE).decode("ascii")


def _remove_db(path: Path) -> None:
    for suffix in ("", "-wal", "-shm", "-journal"):
        try:
            Path(str(path) + suffix).unlink()
        except FileNotFoundError:
            continue


def _calibrated_encoded(template: dict[str, Any], target: int) -> EncodedQuickDesign:
    length = max(1, target)
    encoded: EncodedQuickDesign | None = None
    for _attempt in range(5):
        design = _synthetic_design(template, _random_text(length))
        encoded = encode_quick_design(design)
        if abs(encoded.stored_bytes - target) <= 64:
            break
        length = max(1, length + (target - encoded.stored_bytes))
    assert encoded is not None
    assert encoded.stored_bytes <= MAX_QUICK_BYTES and encoded.expanded_bytes <= MAX_QUICK_BYTES
    assert abs(encoded.stored_bytes - target) <= max(4096, target // 500), (
        encoded.stored_bytes,
        target,
    )
    return encoded


def _seed_extras(connection: Any) -> None:
    definitions = [
        {
            "id": index,
            "project_id": PROJECT,
            "variable_name": f"H3_FIELD_{index}",
            "label": f"H3 字段 {index}",
            "field_type": "文本",
            "is_multi_record": 0,
            "table_type": "固定行",
            "order_index": index,
        }
        for index in range(1, DESIGN_FORM_FIELDS + 1)
    ]
    form_fields = [
        {
            "id": index,
            "form_id": 1,
            "field_definition_id": index,
            "is_log_row": 0,
            "order_index": index,
            "required": 0,
            "inline_mark": 0,
            "label_bold": 1,
        }
        for index in range(1, DESIGN_FORM_FIELDS + 1)
    ]
    if definitions:
        connection.execute(insert(FieldDefinition.__table__), definitions)
        connection.execute(insert(FormField.__table__), form_fields)
    for index in range(1, FORMAL_ARCHIVES + 1):
        baseline_id = f"{index:032x}"
        storage_key = f"{index + 10_000:032x}"
        for kind in ("ecrf", "acrf"):
            connection.execute(
                insert(DesignBaselineArtifact.__table__).values(
                    baseline_id=baseline_id,
                    kind=kind,
                    relative_name=f"{kind}.docx",
                    byte_count=1,
                    sha256="e" * 64,
                )
            )
        connection.execute(
            insert(DesignBaseline.__table__).values(
                id=baseline_id,
                project_id=PROJECT,
                creator_user_id=ADMIN_ID,
                creator_name="synthetic-h3-admin",
                label=f"H3 formal {index}",
                remark="",
                source_revision='"synthetic"',
                snapshot_schema=1,
                snapshot_json="x" * FORMAL_SNAPSHOT_BYTES,
                content_hash="c" * 64,
                layout_json="{}",
                layout_hash="d" * 64,
                storage_key=storage_key,
                app_version="synthetic",
                render_version="frozen-word-v1",
            )
        )
    connection.execute(
        insert(AgentCredential.__table__).values(
            id=1,
            project_id=PROJECT,
            owner_id=ADMIN_ID,
            name="h3-agent",
            token_hash="a" * 64,
            permission="read_write",
            auth_version=0,
            expires_at=datetime(2027, 1, 1),
            revoked=False,
        )
    )
    if AGENT_ROWS:
        operations = [
            {
                "id": index,
                "credential_id": 1,
                "project_id": PROJECT,
                "request_id": f"{index:064x}",
                "tool_name": "crf_read_project",
                "input_digest": "b" * 64,
                "status": "done",
            }
            for index in range(1, AGENT_ROWS + 1)
        ]
        audits = [
            {
                "id": index,
                "credential_id": 1,
                "project_id": PROJECT,
                "operation_id": index,
                "actor_user_id": ADMIN_ID,
                "tool_name": "crf_read_project",
                "result_code": "OK",
                "summary_json": "{}",
            }
            for index in range(1, AGENT_ROWS + 1)
        ]
        connection.execute(insert(AgentOperation.__table__), operations)
        connection.execute(insert(AgentAuditEvent.__table__), audits)


def _seed_snapshots(
    engine: Engine,
    encoded: EncodedQuickDesign,
    revision: str,
    count: int,
) -> list[str]:
    batch = 1 if encoded.stored_bytes > 4 * 1024 * 1024 else 25
    with Session(engine) as session:
        for offset in range(0, count, batch):
            begin_snapshot(session, write=True)
            for _ in range(min(batch, count - offset)):
                insert_quick_snapshot(
                    session,
                    PROJECT,
                    encoded,
                    "scheduled",
                    source_revision=revision,
                    created_at=datetime(2026, 11, 30),
                )
            session.commit()
        return list(
            session.scalars(
                select(Base.metadata.tables["design_quick_snapshot"].c.id)
                .where(Base.metadata.tables["design_quick_snapshot"].c.project_id == PROJECT)
                .order_by(Base.metadata.tables["design_quick_snapshot"].c.capture_seq)
            ).all()
        )


def _seed_reviews_and_receipts(
    engine: Engine,
    snapshot_ids: list[str],
    revision: str,
    reviews: int,
    receipts: int,
) -> None:
    snapshot_table = Base.metadata.tables["design_quick_snapshot"]
    with Session(engine) as session:
        snapshot_ids = list(
            session.scalars(
                select(snapshot_table.c.id)
                .where(snapshot_table.c.project_id == PROJECT)
                .order_by(snapshot_table.c.capture_seq)
            ).all()
        )
    now = datetime(2026, 11, 30)
    review_table = Base.metadata.tables["design_quick_review"]
    receipt_table = Base.metadata.tables["design_restore_request"]
    with engine.begin() as connection:
        for offset in range(0, reviews, 500):
            rows = [
                {
                    "id": f"c{index:031x}",
                    "project_id": PROJECT,
                    "actor_user_id": 8 + index,
                    "owner_id": ADMIN_ID,
                    "target_id": snapshot_ids[index % len(snapshot_ids)],
                    "token_hash": f"{index + 1:064x}",
                    "target_hash": "1" * 64,
                    "source_revision": revision,
                    "current_hash": "2" * 64,
                    "result_hash": "3" * 64,
                    "contract_hash": "4" * 64,
                    "proposal_digest": "5" * 64,
                    "proposal_count": 0,
                    "created_at": now,
                    "expires_at": now - timedelta(days=1),
                    "consumed_at": now,
                }
                for index in range(offset + 1, min(reviews, offset + 500) + 1)
            ]
            if rows:
                connection.execute(insert(review_table), rows)
        for offset in range(0, receipts, 500):
            rows = [
                {
                    "project_id": PROJECT,
                    "actor_user_id": 8,
                    "actor_username": "synthetic-h3-admin",
                    "request_id": f"d{index:031x}",
                    "input_hash": "6" * 64,
                    "committed_at": now,
                    "target_id": snapshot_ids[index % len(snapshot_ids)],
                    "target_origin": "scheduled",
                    "target_hash": "7" * 64,
                    "protection_id": snapshot_ids[0],
                    "protection_hash": "8" * 64,
                    "resulting_revision": revision,
                    "retired_proposals": 0,
                    "receipt_json": "{}",
                }
                for index in range(offset + 1, min(receipts, offset + 500) + 1)
            ]
            if rows:
                connection.execute(insert(receipt_table), rows)


def _seed_template(
    path: Path, *, bytes_total: int | None, snapshots: int, reviews: int, receipts: int
) -> dict[str, Any]:
    _remove_db(path)
    engine = _engine(path)
    try:
        Base.metadata.create_all(engine)
        # Real startups add these; without them each field delete scans every agent row.
        _migrate_add_performance_fk_indexes(engine)
        _migrate_add_restore_child_fk_indexes(engine)
        initialize_design_state(engine)
        initialize_design_baselines(engine)
        initialize_design_quick_history(engine)
        with Session(engine) as session:
            session.add(User(id=ADMIN_ID, username="synthetic-h3-admin", is_admin=True))
            session.flush()
            session.add(
                Project(id=PROJECT, name="H3 recycled", version="1", owner_id=ADMIN_ID, deleted_at=datetime(2026, 1, 1))
            )
            session.flush()
            session.add(Form(id=1, project_id=PROJECT, name="H3 form", code="H3F", order_index=1))
            session.flush()
            connection = session.connection()
            _seed_extras(connection)
            session.commit()
        with Session(engine) as session:
            begin_snapshot(session, write=False)
            design = capture_project_design(session, PROJECT)
            template = design.to_dict()
            revision = read_design_revision(session, PROJECT)
            session.rollback()
        if bytes_total is not None:
            assert snapshots > 0
            target = bytes_total // snapshots
            encoded = _calibrated_encoded(template, target)
            assert encoded.stored_bytes * snapshots <= project_purge_service.PURGE_MAX_HISTORY_BYTES
        else:
            encoded = encode_quick_design(design)
        snapshot_ids = _seed_snapshots(engine, encoded, revision, snapshots)
        _seed_reviews_and_receipts(engine, snapshot_ids, revision, reviews, receipts)
        _checkpoint(engine)
        with Session(engine) as session:
            work = project_purge_service.measure_purge_work(session, [PROJECT])[PROJECT]
        assert work.snapshots == snapshots and work.reviews == reviews and work.receipts == receipts
        assert project_purge_service.purge_block_reason(work) is None, work
        return {
            "work": work,
            "snapshots": snapshots,
            "reviews": reviews,
            "receipts": receipts,
            "rows": snapshots + reviews + receipts,
            "stored_bytes": work.stored_bytes,
            "design_fields": DESIGN_FORM_FIELDS,
            "formal_archives": FORMAL_ARCHIVES,
            "agent_rows": AGENT_ROWS,
        }
    finally:
        engine.dispose()


class _Probe:
    """Second connection: BEGIN IMMEDIATE waits for the writer's lock."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.ready = threading.Event()
        self.result: dict[str, Any] = {}
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def _run(self) -> None:
        with closing(sqlite3.connect(self.path, timeout=5.0, isolation_level=None)) as connection:
            connection.execute("PRAGMA busy_timeout=5000")

            def trace(statement: str) -> None:
                if statement.strip().upper().startswith("BEGIN IMMEDIATE"):
                    self.ready.set()

            connection.set_trace_callback(trace)
            started = time.perf_counter()
            try:
                connection.execute("BEGIN IMMEDIATE")
                self.result["wait_seconds"] = time.perf_counter() - started
                self.result["sqlite_busy"] = False
                connection.execute("ROLLBACK")
            except sqlite3.Error as exc:
                self.result["wait_seconds"] = time.perf_counter() - started
                self.result["sqlite_busy"] = "locked" in str(exc).lower() or "busy" in str(exc).lower()
                self.result["error_type"] = type(exc).__name__


class _MeasuredSession(Session):
    def __init__(self, engine: Engine, timing: dict[str, Any]) -> None:
        super().__init__(engine)
        self._timing = timing

    def commit(self) -> None:
        super().commit()
        self._timing["end"] = time.perf_counter()


@contextmanager
def _instrument(engine: Engine, path: Path) -> Iterator[dict[str, Any]]:
    timing: dict[str, Any] = {"start": None, "end": None, "probe": None}

    def after_cursor_execute(
        _connection: Any, _cursor: Any, statement: str, _parameters: Any, _context: Any, _executemany: bool
    ) -> None:
        if timing["start"] is None and statement.strip().upper() == "BEGIN IMMEDIATE":
            timing["start"] = time.perf_counter()
            probe = _Probe(path)
            probe.start()
            if not probe.ready.wait(5.0):
                probe.result["ready_timeout"] = True
            timing["probe"] = probe

    event.listen(engine, "after_cursor_execute", after_cursor_execute)
    try:
        yield timing
    finally:
        event.remove(engine, "after_cursor_execute", after_cursor_execute)


def _sample_config(root: Path, label: str) -> AppConfig:
    return AppConfig(
        database=DatabaseConfig(path=str(root / f"{label}.db")),
        storage=StorageConfig(
            upload_path=str(root / "uploads"),
            design_history_path=str(root / f"history-{label}"),
        ),
    )


def _run_admin_sample(engine: Engine, timing: dict[str, Any]) -> None:
    from main import app

    sessions: list[_MeasuredSession] = []

    def dependency() -> Iterator[Session]:
        session = _MeasuredSession(engine, timing)
        sessions.append(session)
        try:
            yield session
        finally:
            session.close()

    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_plain_session] = dependency
    app.dependency_overrides[require_admin] = lambda: User(id=ADMIN_ID, username="synthetic-h3-admin", is_admin=True)
    try:
        client = TestClient(app, raise_server_exceptions=True)
        response = client.delete(f"/api/admin/projects/{PROJECT}/hard-delete")
        assert response.status_code == 204, response.text
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)
    assert len(sessions) == 1


def _run_recycle_sample(engine: Engine, timing: dict[str, Any]) -> None:
    policy = RecycleBinConfig(age=RecycleBinAgeRule(enabled=True, value=1, unit="day"), min_retain_hours=0)
    session = _MeasuredSession(engine, timing)
    try:
        report = recycle.run_recycle_bin_cleanup(session, policy=policy, now=datetime(2026, 11, 30))
        assert report["purged_count"] == 1 and report["blocked_count"] == 0, report
    finally:
        session.close()


def _measure_sample(
    sample: Path,
    root: Path,
    profile: str,
    caller: str,
    index: int,
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, Any]:
    engine = _engine(sample)
    config = _sample_config(root, f"{profile}-{caller}-{index}")
    try:
        with (
            _instrument(engine, sample) as timing,
            monkeypatch.context() as patch,
        ):
            patch.setattr(admin_routes, "get_config", lambda: config)
            patch.setattr(recycle, "get_config", lambda: config)
            patch.setattr(project_size_service, "get_config", lambda: config)
            patch.setattr(logo_storage_service, "get_config", lambda: config)
            if caller == "admin":
                _run_admin_sample(engine, timing)
            else:
                _run_recycle_sample(engine, timing)
        probe = timing["probe"]
        assert probe is not None and timing["start"] is not None and timing["end"] is not None
        probe.thread.join(timeout=10.0)
        assert not probe.thread.is_alive()
        assert "wait_seconds" in probe.result, probe.result
        hold = timing["end"] - timing["start"]
        wait = probe.result["wait_seconds"]
        with Session(engine) as session:
            assert session.get(Project, PROJECT) is None
        return {
            "profile": profile,
            "caller": caller,
            "sample": index,
            "writer_hold_seconds": round(hold, 6),
            "competing_wait_seconds": round(wait, 6),
            "sqlite_busy": bool(probe.result.get("sqlite_busy", False)),
            "probe_error_type": probe.result.get("error_type"),
            "limits": {
                "bytes": project_purge_service.PURGE_MAX_HISTORY_BYTES,
                "rows": project_purge_service.PURGE_MAX_HISTORY_ROWS,
            },
        }
    finally:
        engine.dispose()


def _run_all(root: Path, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    profiles = (
        (
            "bytes",
            {
                "bytes_total": BYTES_PROFILE_TOTAL_BYTES,
                "snapshots": BYTES_PROFILE_SNAPSHOTS,
                "reviews": 0,
                "receipts": 0,
            },
        ),
        (
            "rows",
            {
                "bytes_total": None,
                "snapshots": ROWS_PROFILE_SNAPSHOTS,
                "reviews": ROWS_PROFILE_REVIEWS,
                "receipts": ROWS_PROFILE_RECEIPTS,
            },
        ),
        (
            "combined",
            {
                "bytes_total": BYTES_PROFILE_TOTAL_BYTES,
                "snapshots": COMBINED_PROFILE_SNAPSHOTS,
                "reviews": COMBINED_PROFILE_REVIEWS,
                "receipts": COMBINED_PROFILE_RECEIPTS,
            },
        ),
    )
    results: list[dict[str, Any]] = []
    for profile, spec in profiles:
        template = root / f"{profile}.template.db"
        seeded = _seed_template(template, **spec)
        print(
            "C6_H3_SEED="
            + json.dumps(
                {
                    "profile": profile,
                    **{key: value for key, value in seeded.items() if key != "work"},
                    "work": {
                        "stored_bytes": seeded["work"].stored_bytes,
                        "snapshots": seeded["work"].snapshots,
                        "reviews": seeded["work"].reviews,
                        "receipts": seeded["work"].receipts,
                    },
                },
                sort_keys=True,
                ensure_ascii=False,
            ),
            flush=True,
        )
        try:
            for caller in ("admin", "scheduled-recycle"):
                for index in range(SAMPLES):
                    sample = root / f"{profile}-{caller}-{index}.db"
                    _copy_db(template, sample)
                    try:
                        result = _measure_sample(sample, root, profile, caller, index, monkeypatch)
                    finally:
                        _remove_db(sample)
                    results.append(result)
                    print("C6_H3_RESULT=" + json.dumps(result, sort_keys=True, ensure_ascii=False), flush=True)
        finally:
            _remove_db(template)
    violations = [
        result
        for result in results
        if result["writer_hold_seconds"] > MAX_LOCK_SECONDS
        or result["competing_wait_seconds"] > MAX_LOCK_SECONDS
        or result["sqlite_busy"]
    ]
    if violations:
        pytest.fail("C6 H3 lock limit exceeded: " + json.dumps(violations, ensure_ascii=False))
    return results


def test_should_measure_final_purge_write_lock_under_the_real_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results = _run_all(tmp_path, monkeypatch)
    assert len(results) == 3 * 2 * SAMPLES
