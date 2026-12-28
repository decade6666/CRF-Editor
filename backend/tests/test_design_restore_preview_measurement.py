"""Opt-in C6 S3a-2 measurements (D14): hermetic synthetic timings, never production acceptance.

Run only with CRF_C6_S3A_MEASURE=1 and pytest -s. Each scenario prints one ``C6_S3A_RESULT=``
JSON line; databases live under pytest's ``tmp_path``. Assertions pin outcomes only; timings
are recorded, not gated. ``stop`` marks a writer hold or a competing writer's wait of 5 s or
more, which returns the decision to the human instead of changing any threshold.
"""

from __future__ import annotations

import json
import os
import platform
import sqlite3
import threading
import time
import tracemalloc
from collections import defaultdict
from collections.abc import Iterator
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import event, insert
from sqlalchemy.orm import Session

from src.config import AppConfig
from src.models.agent_access import AgentCredential, AgentOperation
from src.models.field_definition import FieldDefinition
from src.schemas.design_quick_restore import RestorePreviewResponse
from src.services import design_comparison_service as comparison
from src.services import design_restore_plan as plan
from src.services import design_restore_preview_service as preview
from src.services.auth_service import create_access_token
from src.services.design_baseline_access_service import AdminArchiveScope
from src.services.design_snapshot_service import MAX_SNAPSHOT_ROWS, SnapshotError, capture_project_design
from test_design_quick_round_measurement import _make_near_max
from tests.quick_capture_helpers import NOW, PROJECT, QuickDb, current_encoded, execute, insert_rows, make_quick_db

pytestmark = pytest.mark.skipif(
    os.environ.get("CRF_C6_S3A_MEASURE") != "1", reason="explicit C6 S3a measurement opt-in required"
)
PRODUCTION_BUSY_MS = 5000
STOP_SECONDS = 5.0
PROBE_TIMEOUT = 6.0
PROBE_INTERVAL = 0.002
LARGE_JSON = 1024 * 1024
ROW_MARGIN = 100
RELABELED_ROWS = 19_000


@pytest.fixture
def measure_db(tmp_path: Path) -> Iterator[QuickDb]:
    """Production pragmas: 5 s busy timeout, WAL and synchronous=NORMAL."""
    db = make_quick_db(tmp_path / "s3a-measure.db", busy_ms=PRODUCTION_BUSY_MS)
    event.listen(db.engine, "connect", lambda connection, _record: connection.execute("PRAGMA synchronous=NORMAL"))
    try:
        yield db
    finally:
        db.engine.dispose()


class _WriterProbe:
    """Another connection's writer for the whole preview; records its longest wait for BEGIN IMMEDIATE."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.waits: list[float] = []
        self.errors: list[str] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        with closing(sqlite3.connect(self.path, timeout=PROBE_TIMEOUT, isolation_level=None)) as connection:
            while not self._stop.is_set():
                started = time.perf_counter()
                try:
                    connection.execute("BEGIN IMMEDIATE")
                except sqlite3.Error as exc:
                    self.errors.append(type(exc).__name__)
                    continue
                self.waits.append(time.perf_counter() - started)
                connection.execute("ROLLBACK")
                time.sleep(PROBE_INTERVAL)

    def __enter__(self) -> _WriterProbe:
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._stop.set()
        self._thread.join(timeout=PROBE_TIMEOUT + 5)


def _rss_kib() -> dict[str, int | None]:
    """Linux-only process figures; the peak is process-wide, so ``before`` bounds what the preview added."""
    import resource  # Unix-only; imported lazily so collection stays portable.

    current = None
    try:
        with open("/proc/self/status", encoding="ascii") as status:
            current = next((int(line.split()[1]) for line in status if line.startswith("VmRSS:")), None)
    except OSError:
        pass
    return {"rss_kib": current, "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}


def _instrument(monkeypatch: pytest.MonkeyPatch) -> dict[str, float]:
    """Phase timings plus the count and time of JSON parses/encodes of at least 1 MiB (O-5).

    `writer_s` times the whole `_publish`, including any wait for BEGIN IMMEDIATE, so it is an
    upper bound on the writer hold. Encodes through `JSONEncoder.iterencode` bypass the patched
    `json.dumps`, so `large_dumps` is a lower bound.
    """
    figures: dict[str, float] = defaultdict(float)

    def timed(module: Any, name: str, key: str) -> None:
        original = getattr(module, name)

        def wrapper(*args: Any, **kwargs: Any) -> Any:
            started = time.perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                figures[key] += time.perf_counter() - started

        monkeypatch.setattr(module, name, wrapper)

    for module, name, key in (
        (preview, "_read_phase", "read_phase_s"),
        (preview, "_preview_view", "view_s"),
        (preview, "_publish", "writer_s"),
        (preview, "capture_project_design", "current_capture_s"),
        (preview, "build_restore_plan", "plan_s"),
        (plan, "read_schema_inventory", "inventory_s"),
        (plan, "_load_planned", "shadow_load_s"),
        (preview, "make_captured_record", "captured_records_s"),
        (comparison, "compare_design_records", "compare_s"),
    ):
        timed(module, name, key)
    loads, dumps = json.loads, json.dumps

    def counted_loads(value: Any, *args: Any, **kwargs: Any) -> Any:
        started = time.perf_counter()
        result = loads(value, *args, **kwargs)
        if isinstance(value, (str, bytes)) and len(value) >= LARGE_JSON:
            figures["large_loads"] += 1
            figures["large_loads_s"] += time.perf_counter() - started
        return result

    def counted_dumps(value: Any, *args: Any, **kwargs: Any) -> str:
        started = time.perf_counter()
        result = dumps(value, *args, **kwargs)
        if len(result) >= LARGE_JSON:
            figures["large_dumps"] += 1
            figures["large_dumps_s"] += time.perf_counter() - started
        return result

    monkeypatch.setattr(json, "loads", counted_loads)
    monkeypatch.setattr(json, "dumps", counted_dumps)
    return figures


def _scope(session: Session) -> AdminArchiveScope:
    token = create_access_token(1, "synthetic-quick-admin", 0)
    return AdminArchiveScope(session, 1, "synthetic-quick-admin", AppConfig(), token, PROJECT)


def _measured_preview(db: QuickDb, target: str) -> dict[str, Any]:
    """One timed preview under a competing-writer probe, then one tracemalloc pass for the heap peak."""
    before = _rss_kib()
    with pytest.MonkeyPatch.context() as patch:
        figures = _instrument(patch)
        started = time.perf_counter()
        with _WriterProbe(db.path) as probe, Session(db.engine) as session:
            try:
                result: dict[str, Any] | None = preview.preview_restore(_scope(session), target)
                refusal = None
            except SnapshotError as exc:
                result, refusal = None, exc.code
        total = time.perf_counter() - started
    dto = {}
    if result is not None:
        started = time.perf_counter()
        encoded = RestorePreviewResponse.model_validate(result).model_dump_json()
        dto = {"dto_validate_dump_s": time.perf_counter() - started, "dto_bytes": len(encoded.encode("utf-8"))}
        dto["changes"] = len(result["comparison"]["changes"])
        dto["rebound"] = len(result["rebound"])
    tracemalloc.start()
    try:
        with Session(db.engine) as session:
            try:
                preview.preview_restore(_scope(session), target)
            except SnapshotError:
                pass
        heap_peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    max_wait = max(probe.waits, default=0.0)
    writer = figures.get("writer_s", 0.0)
    return {
        "outcome": refusal or "pinned",
        "total_s": total,
        **{key: round(value, 6) if key.endswith("_s") else int(value) for key, value in figures.items()},
        **dto,
        "probe_attempts": len(probe.waits),
        "probe_errors": probe.errors,
        "probe_max_wait_s": max_wait,
        "rss_before": before,
        "rss_after": _rss_kib(),
        "python_heap_peak_mib": round(heap_peak / (1024 * 1024), 3),
        "stop": writer >= STOP_SECONDS or max_wait >= STOP_SECONDS or bool(probe.errors),
    }


def _report(scenario: str, **values: Any) -> None:
    context = {"python": platform.python_version(), "machine": platform.machine(), "busy_ms": PRODUCTION_BUSY_MS}
    print("C6_S3A_RESULT=" + json.dumps({"scenario": scenario, **context, **values}, sort_keys=True), flush=True)


def _design_size(db: QuickDb) -> dict[str, int]:
    with Session(db.engine) as session:
        design = capture_project_design(session, PROJECT)
    payload = design.to_dict()
    return {
        "design_bytes": len(design.payload_json.encode()),
        "design_rows": 1 + sum(map(len, payload["tables"].values())),
    }


def _fill_rows(db: QuickDb) -> None:
    """Field definitions up to the row limit less a margin; Core insert applies the column defaults."""
    missing = MAX_SNAPSHOT_ROWS - _design_size(db)["design_rows"] - ROW_MARGIN
    rows = [
        {"project_id": PROJECT, "variable_name": f"M{number:05d}", "label": f"合成字段{number}", "field_type": "文本"}
        for number in range(missing)
    ]
    with db.engine.begin() as connection:
        connection.execute(insert(FieldDefinition), rows)


def _seed_proposals(db: QuickDb, count: int) -> None:
    with Session(db.engine) as session:
        credential = AgentCredential(
            project_id=PROJECT,
            owner_id=2,
            name="synthetic-measure-agent",
            token_hash="9" * 64,
            permission="read_write",
            expires_at=datetime(2027, 1, 1),
        )
        session.add(credential)
        session.commit()
        credential_id = credential.id
    rows = [
        {
            "credential_id": credential_id,
            "project_id": PROJECT,
            "request_id": f"synthetic-measure-{number}",
            "tool_name": "crf_preview_shared_definition_change",
            "input_digest": f"{number:064x}",
            "status": "done",
            "change_kind": "shared_definition",
            "approval_state": "pending",
            "after_fingerprint": None,
            "expires_at": datetime(2027, 1, 1),
        }
        for number in range(count)
    ]
    with db.engine.begin() as connection:
        connection.execute(insert(AgentOperation), rows)


def test_should_measure_a_near_max_bytes_preview(raw_client: Any, measure_db: QuickDb) -> None:
    _make_near_max(measure_db)
    [target] = insert_rows(measure_db, [(current_encoded(measure_db), NOW)])
    execute(measure_db, "UPDATE form SET name='改后表单' WHERE id=21")

    result = _measured_preview(measure_db, target)

    assert result["outcome"] == "pinned"
    _report("near_max_bytes", **_design_size(measure_db), **result)


@pytest.mark.parametrize("relabeled", [0, RELABELED_ROWS])
def test_should_measure_a_near_max_rows_preview(raw_client: Any, measure_db: QuickDb, relabeled: int) -> None:
    _fill_rows(measure_db)
    [target] = insert_rows(measure_db, [(current_encoded(measure_db), NOW)])
    execute(measure_db, "UPDATE form SET name='改后表单' WHERE id=21")
    execute(
        measure_db,
        "UPDATE field_definition SET label=label || '改' WHERE id IN "
        "(SELECT id FROM field_definition WHERE project_id=:id ORDER BY id LIMIT :count)",
        id=PROJECT,
        count=relabeled,
    )

    result = _measured_preview(measure_db, target)

    assert result["outcome"] in {"pinned", "COMPARISON_LIMIT_EXCEEDED"}
    _report("near_max_rows", relabeled_rows=relabeled, **_design_size(measure_db), **result)


def test_should_measure_the_pin_writer_with_5000_retirable_proposals(raw_client: Any, measure_db: QuickDb) -> None:
    _seed_proposals(measure_db, preview.MAX_RETIRABLE_PROPOSALS)
    [target] = insert_rows(measure_db, [(current_encoded(measure_db), NOW)])

    result = _measured_preview(measure_db, target)

    assert result["outcome"] == "pinned"
    _report("max_proposals", proposals=preview.MAX_RETIRABLE_PROPOSALS, **_design_size(measure_db), **result)
