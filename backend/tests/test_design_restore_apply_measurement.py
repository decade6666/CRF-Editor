"""Opt-in C6 S3b-3 final measurement: the real preview and apply at maximum scale with 5000 proposals.

Run only with CRF_C6_S3B_MEASURE=1 and pytest -s. Every case prints one ``C6_S3B_RESULT=`` JSON line.
Each database is a file-backed WAL ``init_db()`` schema with the production pragmas (busy 5000 ms,
synchronous=NORMAL, foreign keys on) under pytest's ``tmp_path``; only the latest one is kept. The
reachable D8 shapes (research/s3b-plan.md "D8 Results") each run RUNS times through the real
``preview_restore`` and ``apply_restore``, and the database file leaves the page cache before the
writer, as in D8 r2; a run whose eviction is not verified (``cold`` false) fails, because a warm
writer would understate the hold. Assertions otherwise pin outcomes only. ``stop`` marks a writer
hold or a competing writer's wait (failed attempts included) of 5 s or more: the decision returns
to the human and no threshold changes. ``hold_s`` is an upper bound (see ``_instrument``);
``probe_longest_s`` is the contention another writer actually saw.
"""

from __future__ import annotations

import json
import os
import platform
import random
import sqlite3
import string
import threading
import time
from collections import defaultdict
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import event, insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src import database
from src.config import AppConfig
from src.models import Base, Project, User
from src.models.agent_access import AgentCredential, AgentOperation
from src.services import design_restore_apply_service as apply
from src.services import design_restore_preview_service as preview
from src.services.auth_service import create_access_token
from src.services.design_baseline_access_service import AdminArchiveScope, begin_snapshot
from src.services.design_quick_codec import encode_quick_design
from src.services.design_quick_storage_service import insert_quick_snapshot
from src.services.design_restore_plan import DESIGN_TABLES
from src.services.design_revision_service import drop_design_triggers, initialize_design_state, read_design_revision
from src.services.design_snapshot_service import FrozenProjectDesign, capture_project_design, decode_project_design
from test_design_restore_preview_measurement import PRODUCTION_BUSY_MS, STOP_SECONDS, _rss_kib
from tests.quick_capture_helpers import open_quick_engine
from tests.quick_cold_helpers import evict_file

pytestmark = pytest.mark.skipif(
    os.environ.get("CRF_C6_S3B_MEASURE") != "1", reason="explicit C6 S3b final measurement opt-in required"
)

PROJECT = 11
OTHER = 12
OTHER_BASE = 100_000
SHIFT = 10_000_000
PROPOSALS = 5000
RENUMBER = 3
REPLACED = 4400  # D8 r2 calibration: the largest definition re-key whose preview fits the 8 MiB C3 cap
KEPT_B2 = 1500  # D8 r2 calibration: removing the 1800 forms above it keeps the preview under 8 MiB
PADDED_LABEL = 200
PADDED_DEFAULT = 1100
RESULT_JSON = json.dumps({"preview": "x" * 4080})
ADMIN_NAME = "synthetic-s3b-admin"
ALPHABET = string.ascii_letters + string.digits + "+/"
PROBE_TIMEOUT = 30.0
PROBE_INTERVAL = 0.002
RUNS = 3
ORDERED_SCOPES = (
    ("unit", "order_index"),
    ("codelist", "order_index"),
    ("codelist_option", "order_index"),
    ("field_definition", "order_index"),
    ("form", "order_index"),
    ("form_field", "order_index"),
    ("visit", "sequence"),
    ("visit_form", "sequence"),
)
_PREVIOUS: list[Path] = []


@dataclass(frozen=True)
class Sizes:
    units: int = 100
    codelists: int = 1000
    options: int = 6
    hot_options: int = 0
    definitions: int = 15_000
    hot_definitions: int = 0
    forms: int = 300
    form_fields: int = 15_000
    legacy: int = 8000
    hot_legacy: int = 0
    visits: int = 30
    visit_forms: int = 4500
    padded: bool = False


BASE = Sizes()
# D8 r2's reachable shapes; (c) is omitted because its preview exceeds the C3 caps and can never be pinned.
SHAPE_SIZES = {
    "e": BASE,
    "d2": BASE,
    "c2": Sizes(options=2, hot_options=4000, hot_definitions=10_000, legacy=5900, hot_legacy=4000),
    "a2": BASE,
    "b2": Sizes(forms=3300, form_fields=12_000),
    "e_heavy": Sizes(padded=True),
    "d2_heavy": Sizes(padded=True),
}
CASES = [(shape, run) for shape in SHAPE_SIZES for run in range(1, RUNS + 1)]


def _design(project: int, base: int, sizes: Sizes) -> dict[str, list[dict[str, Any]]]:
    """The D8 generator: about 49.9k rows, optionally padded to a 28.9 MiB design."""
    s = sizes
    rng = random.Random(project)
    first = 2 if s.hot_definitions else 1
    span = s.codelists - first + 1

    def noise(length: int) -> str:
        return "".join(rng.choices(ALPHABET, k=length))

    units = [
        {"id": base + i, "project_id": project, "symbol": f"u{i}", "code": f"U{i:04d}", "order_index": i}
        for i in range(1, s.units + 1)
    ]
    codelists = [
        {
            "id": base + i,
            "project_id": project,
            "name": f"字典{i}",
            "code": f"CL{i:04d}",
            "description": f"合成字典{i}",
            "order_index": i,
        }
        for i in range(1, s.codelists + 1)
    ]
    options: list[dict[str, Any]] = []
    for c in range(1, s.codelists + 1):
        count = s.hot_options if c == 1 and s.hot_options else s.options
        for k in range(1, count + 1):
            options.append(
                {
                    "id": base + len(options) + 1,
                    "codelist_id": base + c,
                    "code": f"C{k}",
                    "decode": f"选项{k}",
                    "order_index": k,
                }
            )
    definitions = []
    for j in range(1, s.definitions + 1):
        row = {
            "id": base + j,
            "project_id": project,
            "variable_name": f"V{j:05d}",
            "label": f"合成字段{j}" + (noise(PADDED_LABEL) if s.padded else ""),
            "field_type": "文本",
            "checkbox_label": None,
            "integer_digits": None,
            "decimal_digits": None,
            "date_format": None,
            "codelist_id": None,
            "unit_id": None,
            "is_multi_record": 0,
            "table_type": "固定行",
            "order_index": j,
        }
        if j <= s.hot_definitions:
            row.update(field_type="单选", codelist_id=base + 1)
        elif j % 2:
            row.update(field_type="单选", codelist_id=base + first + (j // 2) % span)
        else:
            row.update(field_type="数值", integer_digits=5, decimal_digits=2, unit_id=base + 1 + (j // 2) % s.units)
        definitions.append(row)
    forms = [
        {
            "id": base + f,
            "project_id": project,
            "name": f"表单{f}",
            "code": f"F{f:04d}",
            "domain": None,
            "order_index": f,
            "design_notes": None,
            "annotation_positions": None,
            "paper_orientation": "auto",
        }
        for f in range(1, s.forms + 1)
    ]
    form_fields = [
        {
            "id": base + n + 1,
            "form_id": base + 1 + n % s.forms,
            "field_definition_id": base + 1 + n % s.definitions,
            "is_log_row": 0,
            "order_index": n // s.forms + 1,
            "required": 0,
            "label_override": None,
            "help_text": None,
            "default_value": noise(PADDED_DEFAULT) if s.padded else None,
            "inline_mark": 0,
            "bg_color": None,
            "text_color": None,
            "label_bold": 1,
            "label_font_size": None,
        }
        for n in range(s.form_fields)
    ]
    legacy = []
    for n in range(s.legacy):
        row = {
            "id": base + n + 1,
            "form_id": base + 1 + n % s.forms,
            "variable_name": f"L{n:05d}",
            "label": f"旧版字段{n}",
            "field_type": "文本",
            "integer_digits": None,
            "decimal_digits": None,
            "date_format": None,
            "precision": 2,
            "codelist_id": None,
            "unit_id": None,
            "is_multi_record": 0,
            "table_type": "固定行",
        }
        if n < s.hot_legacy:
            row.update(field_type="单选", codelist_id=base + 1)
        elif n % 3 == 0:
            row.update(field_type="单选", codelist_id=base + first + (n // 3) % span)
        elif n % 3 == 1:
            row.update(field_type="数值", integer_digits=5, decimal_digits=2, unit_id=base + 1 + (n // 3) % s.units)
        legacy.append(row)
    visits = [
        {"id": base + v, "project_id": project, "name": f"访视{v}", "code": f"VIS{v:03d}", "sequence": v}
        for v in range(1, s.visits + 1)
    ]
    per_visit, stride = s.visit_forms // s.visits, max(1, s.forms // s.visits)
    visit_forms = [
        {
            "id": base + vi * per_visit + slot + 1,
            "visit_id": base + vi + 1,
            "form_id": base + 1 + (vi * stride + slot) % s.forms,
            "sequence": slot + 1,
        }
        for vi in range(s.visits)
        for slot in range(per_visit)
    ]
    return {
        "unit": units,
        "codelist": codelists,
        "codelist_option": options,
        "field_definition": definitions,
        "form": forms,
        "form_field": form_fields,
        "field": legacy,
        "visit": visits,
        "visit_form": visit_forms,
    }


def _operation(credential: int, project: int, number: int, definition: int) -> dict[str, Any]:
    """A retirable proposal: pending, not yet applied, with a 4 KB result."""
    return {
        "credential_id": credential,
        "project_id": project,
        "request_id": f"s3b-p{project}-{number}",
        "tool_name": "crf_preview_shared_definition_change",
        "input_digest": f"{number:064x}",
        "status": "done",
        "result_json": RESULT_JSON,
        "change_kind": "shared_definition",
        "definition_id": definition,
        "approval_state": "pending",
        "after_fingerprint": None,
        "expires_at": datetime(2027, 1, 1),
    }


def _seed(engine: Engine, sizes: Sizes) -> int:
    """Bulk rows with the triggers dropped, then reinstalled with fresh state rows, as startup does."""
    with engine.begin() as connection:
        drop_design_triggers(connection)
    with Session(engine) as session:
        admin = User(username=ADMIN_NAME, is_admin=True)
        owner = User(username="synthetic-s3b-owner", is_admin=False)
        session.add_all([admin, owner])
        session.flush()
        session.add_all(
            [
                Project(id=PROJECT, name="S3b 恢复测量", version="1", owner_id=owner.id),
                Project(id=OTHER, name="S3b 背景项目", version="1", owner_id=owner.id),
            ]
        )
        session.flush()
        credentials = [
            AgentCredential(
                project_id=project,
                owner_id=owner.id,
                name=f"synthetic-s3b-agent-{project}",
                token_hash=str(project % 10) * 64,
                permission="read_write",
                expires_at=datetime(2027, 1, 1),
            )
            for project in (PROJECT, OTHER)
        ]
        session.add_all(credentials)
        session.commit()
        admin_id, credential, other_credential = admin.id, credentials[0].id, credentials[1].id
    with engine.begin() as connection:
        for project, base, design_sizes in ((PROJECT, 0, sizes), (OTHER, OTHER_BASE, BASE)):
            rows = _design(project, base, design_sizes)
            for table in DESIGN_TABLES:
                if rows[table]:
                    connection.execute(insert(Base.metadata.tables[table]), rows[table])
        operations = [_operation(credential, PROJECT, n, 1 + n % sizes.definitions) for n in range(PROPOSALS)]
        operations += [
            _operation(other_credential, OTHER, n, OTHER_BASE + 1 + n % BASE.definitions) for n in range(PROPOSALS)
        ]
        connection.execute(insert(AgentOperation.__table__), operations)
    initialize_design_state(engine)
    return admin_id


def _renumbered(rows: list[dict[str, Any]], column: str, keep: Any = None) -> list[dict[str, Any]]:
    """Shift ``column`` by RENUMBER on rows passing ``keep``: relative order, hence C3, unchanged."""
    return [
        {**row, column: row[column] + RENUMBER} if row[column] is not None and (keep is None or keep(row)) else row
        for row in rows
    ]


def _renumber_all(payload: dict[str, Any]) -> dict[str, Any]:
    """(d2) Every ordered scope shifted: all rows S, every unique-scoped one parked and finalized."""
    tables = dict(payload["tables"])
    for table, column in ORDERED_SCOPES:
        tables[table] = _renumbered(tables[table], column)
    return {**payload, "tables": tables}


def _hot_renumbered(payload: dict[str, Any]) -> dict[str, Any]:
    """(c2) Only the hot codelist's 4000 options renumbered; about 10k definitions and 4000 fields use it."""
    tables = payload["tables"]
    options = _renumbered(tables["codelist_option"], "order_index", lambda row: row["codelist_id"] == 1)
    return {**payload, "tables": {**tables, "codelist_option": options}}


def _replaced_definitions(payload: dict[str, Any]) -> dict[str, Any]:
    """(a2) The first REPLACED definitions re-keyed (O+T, same content); their S form_fields re-pointed."""
    tables = payload["tables"]
    moved = {row["id"] for row in tables["field_definition"] if row["id"] <= REPLACED}
    definitions = [
        {**row, "id": row["id"] + SHIFT} if row["id"] in moved else row for row in tables["field_definition"]
    ]
    form_fields = [
        {**row, "field_definition_id": row["field_definition_id"] + SHIFT}
        if row["field_definition_id"] in moved
        else row
        for row in tables["form_field"]
    ]
    return {**payload, "tables": {**tables, "field_definition": definitions, "form_field": form_fields}}


def _without_forms(payload: dict[str, Any]) -> dict[str, Any]:
    """(b2) Forms above KEPT_B2 become O together with every leaf on them."""
    tables = payload["tables"]
    obsolete = {row["id"] for row in tables["form"] if row["id"] > KEPT_B2}
    kept = {
        "form": [row for row in tables["form"] if row["id"] not in obsolete],
        **{
            table: [row for row in tables[table] if row["form_id"] not in obsolete]
            for table in ("form_field", "field", "visit_form")
        },
    }
    return {**payload, "tables": {**tables, **kept}}


TARGETS = {
    "d2": _renumber_all,
    "d2_heavy": _renumber_all,
    "c2": _hot_renumbered,
    "a2": _replaced_definitions,
    "b2": _without_forms,
}


def _store_target(engine: Engine, payload: dict[str, Any]) -> str:
    """The restore target is a stored scheduled quick snapshot, as in the product."""
    encoded = encode_quick_design(decode_project_design(json.dumps(payload, ensure_ascii=False)))
    with Session(engine) as session:
        begin_snapshot(session, write=True)
        identity = insert_quick_snapshot(
            session, PROJECT, encoded, "scheduled", source_revision=read_design_revision(session, PROJECT)
        )
        session.commit()
    return identity.id


class _Probe:
    """A competing writer for the whole apply; failed attempts count with their elapsed time."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.waits: list[float] = []
        self.failures: list[tuple[str, float]] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        with closing(sqlite3.connect(self.path, timeout=PROBE_TIMEOUT, isolation_level=None)) as connection:
            while not self._stop.is_set():
                started = time.perf_counter()
                try:
                    connection.execute("BEGIN IMMEDIATE")
                except sqlite3.Error as exc:
                    self.failures.append((type(exc).__name__, round(time.perf_counter() - started, 6)))
                    continue
                self.waits.append(time.perf_counter() - started)
                connection.execute("ROLLBACK")
                time.sleep(PROBE_INTERVAL)

    def __enter__(self) -> _Probe:
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._stop.set()
        self._thread.join(timeout=PROBE_TIMEOUT + 5)

    @property
    def longest(self) -> float:
        return max([*self.waits, *(elapsed for _name, elapsed in self.failures)], default=0.0)


def _instrument(monkeypatch: pytest.MonkeyPatch, path: Path) -> dict[str, Any]:
    """Timers around the real engine's phases; the file leaves the page cache right before the writer.

    ``hold_s`` runs from the moment BEGIN IMMEDIATE succeeded to the end of the writer phase. It
    includes the whole COMMIT call, and with it SQLite's passive WAL auto-checkpoint, which runs after
    the write lock is released, so it is an upper bound on the lock hold. Nested timers overlap:
    ``replace_graph_s`` contains retirement and the proof.
    """
    figures: dict[str, Any] = defaultdict(float)
    phase = {"name": "read"}

    def timed(name: str, *, by_phase: bool = False) -> None:
        original = getattr(apply, name)
        label = name.strip("_")

        def wrapper(*args: Any, **kwargs: Any) -> Any:
            started = time.perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                key = f"{phase['name']}_{label}_s" if by_phase else f"{label}_s"
                figures[key] += time.perf_counter() - started

        monkeypatch.setattr(apply, name, wrapper)

    for name in ("_read_phase", "build_restore_plan", "_prepare", "insert_quick_snapshot", "_replace_graph"):
        timed(name)
    for name in ("_retire_proposals", "_prove", "rotate_project_design_identity", "_insert_receipt"):
        timed(name)
    timed("capture_project_design", by_phase=True)
    begin_writer, write_phase = apply.begin_writer, apply._write_phase

    def begun(*args: Any, **kwargs: Any) -> Any:
        started = time.perf_counter()
        try:
            return begin_writer(*args, **kwargs)
        finally:
            figures["acquired_at"] = time.perf_counter()
            figures["begin_writer_s"] = figures["acquired_at"] - started

    def writer(*args: Any, **kwargs: Any) -> Any:
        figures["eviction"] = evict_file(path.parent, path)
        phase["name"] = "writer"
        try:
            return write_phase(*args, **kwargs)
        finally:
            figures["hold_s"] = time.perf_counter() - figures.pop("acquired_at")

    monkeypatch.setattr(apply, "begin_writer", begun)
    monkeypatch.setattr(apply, "_write_phase", writer)
    return figures


@pytest.fixture
def measure_path(tmp_path: Path) -> Iterator[Path]:
    """Only the most recent measurement database is kept (the standing rule for test databases)."""
    while _PREVIOUS:
        old = _PREVIOUS.pop()
        for suffix in ("", "-wal", "-shm"):
            Path(f"{old}{suffix}").unlink(missing_ok=True)
    path = tmp_path / "s3b-measure.db"
    yield path
    _PREVIOUS.append(path)


def _engine(path: Path) -> Engine:
    engine = open_quick_engine(path, busy_ms=PRODUCTION_BUSY_MS)
    event.listen(engine, "connect", lambda connection, _record: connection.execute("PRAGMA synchronous=NORMAL"))
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA journal_mode=WAL").scalar_one() == "wal"
    return engine


def _settings(engine: Engine) -> dict[str, Any]:
    names = ("page_size", "cache_size", "journal_mode", "synchronous", "foreign_keys", "busy_timeout", "mmap_size")
    with engine.connect() as connection:
        values = {"sqlite_version": connection.exec_driver_sql("SELECT sqlite_version()").scalar()}
        values.update({name: connection.exec_driver_sql(f"PRAGMA {name}").scalar() for name in names})
    return values


def _checkpoint(engine: Engine) -> None:
    with engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")


def _state(engine: Engine, project: int) -> tuple[str, int]:
    with engine.connect() as connection:
        row = connection.exec_driver_sql(
            "SELECT incarnation, revision FROM project_design_state WHERE project_id=?", (project,)
        ).one()
    return row[0], row[1]


def _captures(engine: Engine) -> tuple[FrozenProjectDesign, FrozenProjectDesign]:
    with Session(engine) as session:
        try:
            return capture_project_design(session, PROJECT), capture_project_design(session, OTHER)
        finally:
            session.rollback()


def _scope(session: Session, admin_id: int) -> AdminArchiveScope:
    bearer = create_access_token(admin_id, ADMIN_NAME, 0)
    return AdminArchiveScope(session, admin_id, ADMIN_NAME, AppConfig(), bearer, PROJECT)


def _rows(design: FrozenProjectDesign) -> int:
    tables = design.to_dict()["tables"]
    return sum(len(tables[table]) for table in DESIGN_TABLES)


def _measured_apply(engine: Engine, path: Path, admin_id: int, target: str, review: dict[str, str]) -> dict[str, Any]:
    wal = Path(f"{path}-wal")
    with pytest.MonkeyPatch.context() as patch:
        figures = _instrument(patch, path)
        with _Probe(path) as probe, Session(engine) as session:
            commit = session.commit

            def timed_commit() -> None:
                started = time.perf_counter()
                try:
                    commit()
                finally:
                    figures["commit_s"] = time.perf_counter() - started
                    # Read before the last connection closes: SQLite then checkpoints and removes the WAL.
                    figures["wal_bytes"] = wal.stat().st_size if wal.exists() else 0

            session.commit = timed_commit  # type: ignore[method-assign]
            receipt = apply.apply_restore(
                _scope(session, admin_id),
                target,
                review_id=review["id"],
                token=review["token"],
                request_id=uuid4().hex,
            )
    eviction = figures.pop("eviction")
    return {
        "receipt": receipt,
        "eviction": {key: eviction.get(key) for key in ("status", "resident_pages", "bytes", "reason")},
        **{key: round(value, 6) for key, value in figures.items()},
        "probe_attempts": len(probe.waits),
        "probe_failures": probe.failures,
        "probe_longest_s": round(probe.longest, 6),
    }


@pytest.mark.parametrize(("shape", "run"), CASES, ids=[f"{shape}-r{run}" for shape, run in CASES])
def test_should_measure_the_real_restore_at_maximum_scale(
    raw_client: Any, shape: str, run: int, measure_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(measure_path)
    try:
        monkeypatch.setattr(database, "get_engine", lambda: engine)
        database.init_db()
        admin_id = _seed(engine, SHAPE_SIZES[shape])
        current, other_before = _captures(engine)
        builder = TARGETS.get(shape)
        target = _store_target(engine, builder(current.to_dict()) if builder else current.to_dict())
        state_before, other_state = _state(engine, PROJECT), _state(engine, OTHER)
        started = time.perf_counter()
        with Session(engine) as session:
            reviewed = preview.preview_restore(_scope(session, admin_id), target)
        preview_s = time.perf_counter() - started
        _checkpoint(engine)
        rss_before = _rss_kib()
        measured = _measured_apply(engine, measure_path, admin_id, target, reviewed["review"])
        receipt = measured.pop("receipt")
        rss_after = _rss_kib()
        after, other_after = _captures(engine)
        with engine.connect() as connection:
            violations = connection.exec_driver_sql("PRAGMA foreign_key_check").all()
        state_after = _state(engine, PROJECT)
        planned = sum(item["survivors"] + item["targets"] for item in reviewed["tables"])
        result = {
            "scenario": f"s3b_{shape}",
            "run": run,
            "python": platform.python_version(),
            "machine": platform.machine(),
            "busy_ms": PRODUCTION_BUSY_MS,
            "settings": _settings(engine),
            "current_rows": _rows(current),
            "current_bytes": len(current.payload_json.encode("utf-8")),
            "planned_rows": planned,
            "tables_s_t_o_r": {
                item["table"]: [item["survivors"], item["targets"], item["obsolete"], item["rebound"]]
                for item in reviewed["tables"]
            },
            "retirement_count": reviewed["retirement_count"],
            "preview_s": round(preview_s, 6),
            **measured,
            "retired_proposals": receipt["retired_proposals"],
            "rss_before": rss_before,
            "rss_after": rss_after,
            "fk_violations": len(violations),
            "other_project_unchanged": other_after.content_hash == other_before.content_hash,
            "other_state_unchanged": _state(engine, OTHER) == other_state,
            "rotated": state_after[0] != state_before[0] and state_after[1] > state_before[1],
            "after_rows": _rows(after),
        }
        result["stop"] = (
            result["hold_s"] >= STOP_SECONDS
            or result["probe_longest_s"] >= STOP_SECONDS
            or bool(result["probe_failures"])
        )
        result["cold"] = result["eviction"]["status"] == "valid" and result["eviction"]["resident_pages"] == 0
    finally:
        engine.dispose()
    print("C6_S3B_RESULT=" + json.dumps(result, sort_keys=True, ensure_ascii=False), flush=True)
    assert result["cold"], "the writer did not start from a verified cold file; this run is not evidence"
    assert result["retirement_count"] == result["retired_proposals"] == PROPOSALS
    assert result["fk_violations"] == 0
    assert result["other_project_unchanged"] and result["other_state_unchanged"] and result["rotated"]
    assert result["after_rows"] == result["planned_rows"]
