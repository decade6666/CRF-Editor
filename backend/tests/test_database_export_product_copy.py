"""Product exports copy one read-only product snapshot instead of backing up and stripping the whole DB.

`_legacy_export` is a frozen copy of the pre-2026-12-02 mechanism (whole backup -> strip private state ->
VACUUM, then prune -> VACUUM for user/project). The product-only copy must stay logically equal to it while it
never backs up, reads or drops private history/Agent/online-revision state, pins one source snapshot and removes
its temp files on every failure.
"""

from __future__ import annotations

import hashlib
import logging
import re
import sqlite3
import tempfile
import time
from collections import Counter
from datetime import datetime
from pathlib import Path, PureWindowsPath
from typing import Any, NamedTuple

import pytest
from sqlalchemy import create_engine, event, func, insert, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src.database import _migrate_add_restore_child_fk_indexes
from src.models import Base
from src.models.agent_access import AgentAuditEvent, AgentCredential, AgentOperation
from src.models.codelist import CodeList, CodeListOption
from src.models.design_baseline import DesignBaseline, DesignBaselineArtifact, DesignBaselineCapture
from src.models.design_quick import DesignQuickReview, DesignQuickSnapshot, DesignQuickStatus, DesignRestoreRequest
from src.models.field import Field
from src.models.field_definition import FieldDefinition
from src.models.form import Form
from src.models.form_field import FormField
from src.models.project import Project
from src.models.unit import Unit
from src.models.user import User
from src.models.visit import Visit
from src.models.visit_form import VisitForm
from src.services import database_export_service as exports
from src.services.design_baseline_state_service import HISTORY_PRIVATE_TABLES, initialize_design_baselines
from src.services.design_quick_state_service import initialize_design_quick_history
from src.services.design_revision_service import DESIGN_TABLES, STATE_TABLE, TRIGGER_PREFIX, initialize_design_state
from src.services.design_snapshot_service import capture_project_design
from src.services.export_service import ExportError
from src.services.project_import_service import DatabaseMergeService, ProjectDbImportService
from src.utils import _sqlite_readonly_uri
from tests.quick_history_helpers import seed_quick_history

KINDS = ("full", "user", "project")
SENTINEL = "PRODUCT_COPY_PRIVATE_SENTINEL_5D21A7"
_FOLD = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
PRIVATE_TABLES = frozenset(
    name.translate(_FOLD) for name in (*exports.AGENT_PRIVATE_TABLES, *HISTORY_PRIVATE_TABLES, STATE_TABLE)
)
REVISION_TRIGGERS = frozenset(
    f"{TRIGGER_PREFIX}{table}_{action}".translate(_FOLD)
    for table in DESIGN_TABLES
    for action in ("insert", "update", "delete")
)
PRIVATE_MODELS = (
    DesignBaseline,
    DesignBaselineArtifact,
    DesignBaselineCapture,
    DesignQuickSnapshot,
    DesignQuickStatus,
    DesignQuickReview,
    DesignRestoreRequest,
    AgentCredential,
    AgentOperation,
    AgentAuditEvent,
)
_PRAGMAS = ("page_size", "encoding", "auto_vacuum", "user_version", "application_id", "journal_mode", "freelist_count")
_TABLE_ARG1 = frozenset(
    {
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_INSERT,
        sqlite3.SQLITE_UPDATE,
        sqlite3.SQLITE_DELETE,
        sqlite3.SQLITE_CREATE_TABLE,
        sqlite3.SQLITE_DROP_TABLE,
    }
)
_TABLE_ARG2 = frozenset(
    {sqlite3.SQLITE_CREATE_INDEX, sqlite3.SQLITE_DROP_INDEX, sqlite3.SQLITE_CREATE_TRIGGER, sqlite3.SQLITE_DROP_TRIGGER}
)
_TRIGGER_NAME = frozenset({sqlite3.SQLITE_CREATE_TRIGGER, sqlite3.SQLITE_DROP_TRIGGER})
_DROPS = frozenset(
    {sqlite3.SQLITE_DROP_TABLE, sqlite3.SQLITE_DROP_INDEX, sqlite3.SQLITE_DROP_TRIGGER, sqlite3.SQLITE_DROP_VIEW}
)
_INJECTED = "injected export failure"
_COPY_STATEMENT = re.compile(r'INSERT INTO main\.("(?:[^"]|"")+") SELECT \* FROM src\.("(?:[^"]|"")+")')
_SRC_REFERENCE = re.compile(r'\bsrc\.(?:"((?:[^"]|"")+)"|([A-Za-z_][A-Za-z0-9_]*))')

_LEGACY_SCHEMA = (
    "CREATE TABLE user (id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE)",
    "CREATE TABLE agent_operation (id INTEGER PRIMARY KEY AUTOINCREMENT, note TEXT)",
    "CREATE TABLE project (id INTEGER PRIMARY KEY, name TEXT NOT NULL, owner_id INTEGER REFERENCES user(id))",
    "CREATE TABLE form (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES project(id) ON DELETE CASCADE,"
    " name TEXT)",
    "CREATE TABLE legacy_log (id INTEGER PRIMARY KEY AUTOINCREMENT,"
    " project_id INTEGER REFERENCES project(id) ON DELETE CASCADE, note TEXT)",
    "CREATE TABLE tag (label TEXT NOT NULL, project_id INTEGER REFERENCES project(id) ON DELETE CASCADE)",
    "CREATE INDEX ix_tag_label ON tag(label)",
    "CREATE TABLE note (body BLOB, weight REAL, project_id INTEGER)",
    "CREATE TABLE setting (key TEXT PRIMARY KEY, value) WITHOUT ROWID",
    "CREATE TABLE design_baseline (id TEXT PRIMARY KEY, project_id INTEGER, label TEXT)",
    "CREATE INDEX ix_design_baseline_project ON design_baseline(project_id)",
    "CREATE TABLE project_design_state (project_id INTEGER PRIMARY KEY, incarnation TEXT, revision INTEGER)",
)
_LEGACY_ROWS = (
    ("INSERT INTO user (id, username) VALUES (?, ?)", [(1, "alice"), (2, "bob")]),
    ("INSERT INTO project (id, name, owner_id) VALUES (?, ?, ?)", [(1, "P1", 1), (2, "P2", 1), (3, "P3", 2)]),
    ("INSERT INTO form (id, project_id, name) VALUES (?, ?, ?)", [(1, 1, "F1"), (2, 2, "F2"), (3, 3, "F3")]),
    ("INSERT INTO legacy_log (project_id, note) VALUES (?, ?)", [(1, "a"), (2, "b"), (3, "c")]),
    ("INSERT INTO tag (label, project_id) VALUES (?, ?)", [("alpha", 1), ("beta", 2), ("gamma", 3), ("alpha", 3)]),
    (
        "INSERT INTO note (body, weight, project_id) VALUES (?, ?, ?)",
        [(b"\x00\x01", 1.5, 1), (None, 2.0, 2), (b"zz", None, 3), ("text", 4.25, 1)],
    ),
    ("INSERT INTO setting (key, value) VALUES (?, ?)", [("k1", "v1"), ("k2", 2), ("k3", None)]),
    ("INSERT INTO agent_operation (note) VALUES (?)", [(SENTINEL,), (SENTINEL,)]),
    ("INSERT INTO design_baseline (id, project_id, label) VALUES (?, ?, ?)", [("a" * 32, 1, SENTINEL)]),
    ("INSERT INTO project_design_state (project_id, incarnation, revision) VALUES (?, ?, ?)", [(1, "b" * 32, 3)]),
)
_LEGACY_LATE_SCHEMA = (
    "CREATE TRIGGER trg_project_touch AFTER UPDATE ON project BEGIN"
    " UPDATE form SET name = name WHERE project_id = NEW.id; END",
    "CREATE TRIGGER guard_private_baseline BEFORE DELETE ON design_baseline BEGIN SELECT RAISE(ABORT, 'kept'); END",
    "CREATE VIEW project_names AS SELECT id, name FROM project",
    'CREATE TRIGGER "crf_design_v1_project_insert" AFTER INSERT ON project BEGIN'
    " INSERT INTO project_design_state (project_id, incarnation, revision) VALUES (NEW.id, 'x', 0); END",
)
_PRIVATE_SEQUENCE_SCHEMA = (
    "CREATE TABLE user (id INTEGER PRIMARY KEY, username TEXT NOT NULL)",
    "CREATE TABLE agent_operation (id INTEGER PRIMARY KEY AUTOINCREMENT, note TEXT)",
    "CREATE TABLE project (id INTEGER PRIMARY KEY, name TEXT NOT NULL, owner_id INTEGER REFERENCES user(id))",
)


class _HostImport(NamedTuple):
    designs: list[tuple[str, str]]
    private_before: tuple[int, ...]
    private_after: tuple[int, ...]
    incarnations: set[str]


class _Recorder:
    def __init__(self) -> None:
        self.backups = 0
        self.events: list[tuple[Any, ...]] = []
        self.statements: list[str] = []


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def export_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Route every export temp file into a per-test directory so leftovers are observable."""
    directory = tmp_path / "exports"
    directory.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(directory))
    return directory


@pytest.fixture
def production_db(tmp_path: Path) -> Path:
    """WAL application schema with three projects, formal/quick history and all Agent tables populated."""
    path = tmp_path / "production.db"
    engine = create_engine(f"sqlite:///{path}")

    @event.listens_for(engine, "connect")
    def configure(connection: Any, _record: Any) -> None:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")

    Base.metadata.create_all(engine)
    initialize_design_state(engine)
    initialize_design_baselines(engine)
    initialize_design_quick_history(engine)
    with Session(engine) as session:
        session.add_all([User(id=1, username="product-owner"), User(id=2, username="other-owner")])
        session.flush()
        projects = [
            Project(id=1, name="导出项目", version="1", owner_id=1, order_index=1),
            Project(id=2, name="同主项目", version="1", owner_id=1, order_index=2),
            Project(id=3, name="他人项目", version="1", owner_id=2, order_index=3),
        ]
        session.add_all(projects)
        session.flush()
        for project in projects:
            _seed_design(session, project.id, str(project.id))
        session.commit()
    _seed_formal_history(engine)
    _seed_agent_state(engine)
    engine.dispose()
    quick_engine = create_engine(f"sqlite:///{path}")
    try:
        seed_quick_history(quick_engine, 1, SENTINEL, global_status=True)
    finally:
        quick_engine.dispose()
    return path


@pytest.fixture
def legacy_db(tmp_path: Path) -> Path:
    """Rollback-journal legacy shape: 8 KiB pages, incremental auto-vacuum, header ids, AUTOINCREMENT, views."""
    path = tmp_path / "legacy.db"
    connection = sqlite3.connect(path, isolation_level=None)
    try:
        for pragma in ("page_size=8192", "auto_vacuum=2", "user_version=7", "application_id=1129465393"):
            connection.execute(f"PRAGMA {pragma}")
        connection.execute("PRAGMA foreign_keys=ON")
        for statement in _LEGACY_SCHEMA:
            connection.execute(statement)
        for statement, rows in _LEGACY_ROWS:
            connection.executemany(statement, rows)
        connection.execute("DELETE FROM note WHERE weight = 2.0")
        connection.execute("UPDATE sqlite_sequence SET seq = 100 WHERE name = 'legacy_log'")
        for statement in _LEGACY_LATE_SCHEMA:
            connection.execute(statement)
    finally:
        connection.close()
    return path


def _seed_design(session: Session, project_id: int, tag: str) -> None:
    unit = Unit(project_id=project_id, symbol=f"{tag}单位", code=f"U{tag}")
    codelist = CodeList(project_id=project_id, name=f"{tag}字典", code=f"CL{tag}")
    session.add_all([unit, codelist])
    session.flush()
    definition = FieldDefinition(
        project_id=project_id,
        variable_name=f"V{tag}",
        label=f"{tag}字段",
        field_type="单选",
        codelist_id=codelist.id,
        unit_id=unit.id,
        order_index=1,
    )
    form = Form(project_id=project_id, name=f"{tag}表单", code=f"F{tag}", order_index=1)
    visit = Visit(project_id=project_id, name=f"{tag}访视", code=f"VS{tag}", sequence=1)
    session.add_all([CodeListOption(codelist_id=codelist.id, code="Y", decode=f"{tag}是", order_index=1)])
    session.add_all([definition, form, visit])
    session.flush()
    session.add_all(
        [
            FormField(form_id=form.id, field_definition_id=definition.id, order_index=1),
            FormField(form_id=form.id, field_definition_id=None, is_log_row=1, order_index=2),
            Field(form_id=form.id, variable_name=f"L{tag}", label=f"{tag}旧字段", field_type="文本"),
            VisitForm(visit_id=visit.id, form_id=form.id, sequence=1),
        ]
    )
    session.flush()


def _seed_formal_history(engine: Engine) -> None:
    with Session(engine) as session:
        snapshot = capture_project_design(session, 1)
        for kind in ("ecrf", "acrf"):
            session.execute(
                insert(DesignBaselineArtifact).values(
                    baseline_id="a" * 32, kind=kind, relative_name=f"{kind}.docx", byte_count=12, sha256="e" * 64
                )
            )
        session.execute(
            insert(DesignBaseline).values(
                id="a" * 32,
                project_id=1,
                creator_user_id=1,
                creator_name="synthetic-admin",
                label=SENTINEL,
                remark=SENTINEL,
                source_revision='"test-revision"',
                snapshot_schema=1,
                snapshot_json=snapshot.payload_json,
                content_hash=snapshot.content_hash,
                layout_json="{}",
                layout_hash="d" * 64,
                storage_key="b" * 32,
                app_version="test",
                render_version="frozen-word-v1",
            )
        )
        session.execute(
            insert(DesignBaselineCapture).values(
                project_id=1,
                actor_user_id=1,
                actor_username="synthetic-admin",
                request_id="f" * 32,
                input_hash="a" * 64,
                status="completed",
                baseline_id="a" * 32,
            )
        )
        session.commit()


def _seed_agent_state(engine: Engine) -> None:
    """Fixed synthetic Agent rows; no credential is generated or usable."""
    marker = f'{{"marker":"{SENTINEL}"}}'
    with Session(engine) as session:
        credential = AgentCredential(
            project_id=1,
            owner_id=1,
            name=SENTINEL,
            token_hash="0" * 64,
            permission="read",
            expires_at=datetime(2026, 12, 31),
        )
        session.add(credential)
        session.flush()
        operation = AgentOperation(
            credential_id=credential.id,
            project_id=1,
            request_id="op-private",
            tool_name="crf_list_projects",
            input_digest="1" * 64,
            status="done",
            result_json=marker,
        )
        session.add(operation)
        session.flush()
        session.add(
            AgentAuditEvent(
                credential_id=credential.id,
                project_id=1,
                operation_id=operation.id,
                actor_user_id=1,
                tool_name="crf_list_projects",
                result_code="success",
                summary_json=marker,
            )
        )
        session.commit()


# ---------------------------------------------------------------------------
# Frozen legacy oracle (pre-2026-12-02 mechanism; keep verbatim semantics, do not modernize)
# ---------------------------------------------------------------------------


def _legacy_vacuum(db_path: str) -> None:
    conn = sqlite3.connect(db_path, isolation_level=None)
    try:
        conn.execute("VACUUM")
    finally:
        conn.close()


def _legacy_strip_design_private_state(db_path: str) -> None:
    with sqlite3.connect(db_path) as conn:
        for table in DESIGN_TABLES:
            for action in ("insert", "update", "delete"):
                conn.execute(f'DROP TRIGGER IF EXISTS "{TRIGGER_PREFIX}{table}_{action}"')
        conn.execute(f'DROP TABLE IF EXISTS "{STATE_TABLE}"')


def _legacy_strip_product_private_tables(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    try:
        existing = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table in (*exports.AGENT_PRIVATE_TABLES, *HISTORY_PRIVATE_TABLES):
            if table in existing:
                conn.execute(f'DROP TABLE IF EXISTS "{table}"')
        conn.commit()
    finally:
        conn.close()


def _legacy_full_copy(db_path: str) -> str:
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp_path = tmp.name
    tmp.close()
    src_conn = sqlite3.connect(db_path)
    dst_conn = sqlite3.connect(tmp_path)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    _legacy_strip_design_private_state(tmp_path)
    _legacy_strip_product_private_tables(tmp_path)
    _legacy_vacuum(tmp_path)
    return tmp_path


def _legacy_prune(tmp_path: str, kind: str) -> None:
    conn = sqlite3.connect(tmp_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        if kind == "project":
            conn.execute("UPDATE project SET owner_id = NULL")
            conn.execute("DELETE FROM user")
            conn.execute("DELETE FROM project WHERE id != ?", (1,))
        else:
            sql = "SELECT id FROM project WHERE owner_id = ? ORDER BY id"
            project_ids = [row[0] for row in conn.execute(sql, (1,)).fetchall()]
            placeholders = ",".join("?" for _ in project_ids)
            conn.execute("UPDATE project SET owner_id = NULL")
            conn.execute("DELETE FROM user")
            conn.execute(f"DELETE FROM project WHERE id NOT IN ({placeholders})", tuple(project_ids))
        conn.commit()
    finally:
        conn.close()
    _legacy_vacuum(tmp_path)


def _legacy_export(kind: str, source: Path) -> Path:
    tmp_path = _legacy_full_copy(str(source))
    if kind != "full":
        _legacy_prune(tmp_path, kind)
    return Path(tmp_path)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _export(kind: str, source: Path) -> Path:
    if kind == "full":
        return Path(exports.export_full_database(str(source)))
    if kind == "user":
        return Path(exports.export_user_projects_database(str(source), 1))
    return Path(exports.export_project_database(str(source), 1, "导出项目"))


def _fold(value: Any) -> str:
    return value.translate(_FOLD) if isinstance(value, str) else ""


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _logical_image(path: Path) -> dict[str, Any]:
    conn = sqlite3.connect(path)
    try:
        schema = conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY rowid").fetchall()
        rows = {
            name: Counter(
                tuple((type(value).__name__, value) for value in row)
                for row in conn.execute(f"SELECT * FROM {_quote(name)}")
            )
            for kind, name, _tbl_name, _sql in schema
            if kind == "table"
        }
        pragmas = {key: conn.execute(f"PRAGMA {key}").fetchone()[0] for key in _PRAGMAS}
        checks = (
            conn.execute("PRAGMA integrity_check").fetchall(),
            conn.execute("PRAGMA foreign_key_check").fetchall(),
        )
    finally:
        conn.close()
    return {"schema": schema, "rows": rows, "pragmas": pragmas, "checks": checks}


def _header_view(path: Path) -> tuple[bytes, bytes, bool, bytes]:
    """Compared header fields: versions/reserve/payload (18-21), format/cache (44-51), root (52-55 zero or not),
    encoding/user_version/incremental/application_id (56-71). Change counters, cookies and versions are skipped."""
    for suffix in ("-wal", "-journal", "-shm"):
        assert not Path(f"{path}{suffix}").exists(), f"export left {suffix} content beside the delivered file"
    with open(path, "rb") as handle:
        header = handle.read(100)
    return header[18:22], header[44:52], header[52:56] != b"\0\0\0\0", header[56:72]


def _assert_logically_equal(expected: Path, actual: Path) -> None:
    expected_header, actual_header = _header_view(expected), _header_view(actual)
    expected_image, actual_image = _logical_image(expected), _logical_image(actual)
    assert actual_image["schema"] == expected_image["schema"]
    assert actual_image["rows"] == expected_image["rows"]
    assert actual_image["pragmas"] == expected_image["pragmas"]
    assert actual_image["pragmas"]["freelist_count"] == 0
    assert actual_image["checks"] == expected_image["checks"]
    assert actual_image["checks"][0] == [("ok",)]
    assert actual_header == expected_header


def _assert_product_only(path: Path) -> None:
    conn = sqlite3.connect(path)
    try:
        objects = conn.execute("SELECT type, name, tbl_name FROM sqlite_master").fetchall()
    finally:
        conn.close()
    leaked = [
        item
        for item in objects
        if PRIVATE_TABLES & {_fold(item[1]), _fold(item[2])} or _fold(item[1]) in REVISION_TRIGGERS
    ]
    assert leaked == []
    assert SENTINEL.encode() not in path.read_bytes()


def _private_operand(event_args: tuple[Any, ...]) -> bool:
    action, arg1, arg2 = event_args[:3]
    table = arg1 if action in _TABLE_ARG1 else arg2 if action in _TABLE_ARG2 else None
    trigger = arg1 if action in _TRIGGER_NAME else None
    return _fold(table) in PRIVATE_TABLES or _fold(trigger) in REVISION_TRIGGERS


def _source_names(statement: str) -> set[str]:
    """Folded object names referenced as `src.<name>` (quoted or bare) by one traced statement."""
    return {_fold(quoted.replace('""', '"') if quoted else bare) for quoted, bare in _SRC_REFERENCE.findall(statement)}


def _install_recorder(patch: pytest.MonkeyPatch) -> _Recorder:
    recorder = _Recorder()
    original = sqlite3.connect

    class RecordingConnection(sqlite3.Connection):
        def backup(self, *args: Any, **kwargs: Any) -> None:
            recorder.backups += 1
            super().backup(*args, **kwargs)

        def set_authorizer(self, callback: Any) -> None:
            def chained(*event_args: Any) -> int:
                recorder.events.append(event_args)
                return sqlite3.SQLITE_OK if callback is None else callback(*event_args)

            super().set_authorizer(chained)

    def connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        connection = original(*args, **{**kwargs, "factory": RecordingConnection})
        connection.set_authorizer(None)
        connection.set_trace_callback(recorder.statements.append)
        return connection

    patch.setattr(exports.sqlite3, "connect", connect)
    return recorder


def _install_failure(patch: pytest.MonkeyPatch, prefix: str) -> None:
    original = sqlite3.connect

    class FailingConnection(sqlite3.Connection):
        def backup(self, *args: Any, **kwargs: Any) -> None:
            if prefix == "INSERT INTO main.":
                raise sqlite3.OperationalError(_INJECTED)
            super().backup(*args, **kwargs)

        def execute(self, sql: str, parameters: Any = ()) -> sqlite3.Cursor:
            if sql.startswith(prefix):
                raise sqlite3.OperationalError(_INJECTED)
            return super().execute(sql, parameters)

    def connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        return original(*args, **{**kwargs, "factory": FailingConnection})

    patch.setattr(exports.sqlite3, "connect", connect)


def _named_values(path: Path) -> tuple[str, str, str]:
    conn = sqlite3.connect(path)
    try:
        return (
            conn.execute("SELECT username FROM user WHERE id = 1").fetchone()[0],
            conn.execute("SELECT name FROM project WHERE id = 1").fetchone()[0],
            conn.execute("SELECT name FROM visit WHERE project_id = 1").fetchone()[0],
        )
    finally:
        conn.close()


def _incarnations(path: Path) -> set[str]:
    conn = sqlite3.connect(path)
    try:
        return {row[0] for row in conn.execute(f'SELECT incarnation FROM "{STATE_TABLE}"')}
    finally:
        conn.close()


def _private_counts(session: Session) -> tuple[int, ...]:
    return tuple(session.scalar(select(func.count()).select_from(model)) for model in PRIVATE_MODELS)


def _import_into_host(export_path: Path, host_path: Path, kind: str) -> _HostImport:
    engine = create_engine(f"sqlite:///{host_path}")

    @event.listens_for(engine, "connect")
    def configure(connection: Any, _record: Any) -> None:
        connection.execute("PRAGMA foreign_keys=ON")

    try:
        Base.metadata.create_all(engine)
        initialize_design_state(engine)
        initialize_design_baselines(engine)
        initialize_design_quick_history(engine)
        with Session(engine) as session:
            importer = User(username="product-importer")
            session.add(importer)
            session.commit()
            importer_id = importer.id
            private_before = _private_counts(session)
            if kind == "project":
                result = ProjectDbImportService.import_single_project(str(export_path), importer_id, session)
                ids = [result.project_id]
            else:
                report = DatabaseMergeService.merge(str(export_path), importer_id, session)
                ids = [item.project_id for item in report.imported]
            session.commit()
            designs = sorted(
                (session.get(Project, pid).name, capture_project_design(session, pid).content_hash) for pid in ids
            )
            incarnations = set(session.execute(text(f'SELECT incarnation FROM "{STATE_TABLE}"')).scalars())
            return _HostImport(designs, private_before, _private_counts(session), incarnations)
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# T1 — no whole-DB backup, no private operand, no strip statements
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize("kind", KINDS)
def test_should_copy_product_rows_without_backup_private_reads_or_drops(
    production_db: Path, export_dir: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    with monkeypatch.context() as patch:
        recorder = _install_recorder(patch)
        output = _export(kind, production_db)

    assert recorder.backups == 0
    assert [item for item in recorder.events if item[0] in _DROPS] == []
    assert [item for item in recorder.events if _private_operand(item)] == []
    # A transfer copy may skip the source READ check (it depends on the destination's indexes), so the
    # same-name invariant is pinned on the copy statements themselves; the schema read is an ordinary READ.
    copies = [match.groups() for match in map(_COPY_STATEMENT.fullmatch, recorder.statements) if match]
    assert copies and all(target == source for target, source in copies)
    assert not {_fold(target[1:-1].replace('""', '"')) for target, _source in copies} & PRIVATE_TABLES
    assert not set().union(*map(_source_names, recorder.statements)) & PRIVATE_TABLES
    assert any(
        item[0] == sqlite3.SQLITE_READ and item[3] == "src" and _fold(item[1]) == "sqlite_master"
        for item in recorder.events
    )
    assert any(
        item[0] == sqlite3.SQLITE_INSERT and item[3] == "main" and _fold(item[1]) == "project"
        for item in recorder.events
    )
    assert [statement for statement in recorder.statements if statement.startswith("DROP ")] == []
    if kind == "full":
        pruning = ("DELETE ", "UPDATE project")
        assert [statement for statement in recorder.statements if statement.startswith(pruning)] == []
    assert sorted(path.name for path in export_dir.iterdir()) == [output.name]
    _assert_product_only(output)


# ---------------------------------------------------------------------------
# T2 — logical equivalence with the frozen legacy mechanism (E1-E6)
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("shape", ["production_db", "legacy_db"])
def test_should_equal_the_frozen_legacy_export_logically(request: pytest.FixtureRequest, shape: str, kind: str) -> None:
    source: Path = request.getfixturevalue(shape)
    source_before = _logical_image(source)
    expected = _legacy_export(kind, source)
    source_hash = _sha256(source)

    actual = _export(kind, source)

    assert _sha256(source) == source_hash
    assert _logical_image(source) == source_before
    _assert_product_only(actual)
    _assert_logically_equal(expected, actual)


@pytest.mark.integration
@pytest.mark.parametrize("kind", KINDS)
def test_should_export_after_analyze_without_planner_stats_and_the_same_product_rows(
    production_db: Path, kind: str
) -> None:
    before = _logical_image(_export(kind, production_db))
    connection = sqlite3.connect(production_db, isolation_level=None)
    try:
        connection.execute("ANALYZE")
        names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        connection.close()
    assert {"sqlite_stat1", "sqlite_stat3", "sqlite_stat4"} & names == {"sqlite_stat1"}

    exported = _export(kind, production_db)

    after = _logical_image(exported)
    assert [row for row in after["schema"] if _fold(row[1]).startswith("sqlite_stat")] == []
    assert after["rows"] == before["rows"]
    _assert_product_only(exported)


@pytest.mark.integration
def test_should_omit_the_sequence_table_like_vacuum_when_only_private_tables_used_autoincrement(
    tmp_path: Path,
) -> None:
    source = tmp_path / "private-sequence.db"
    connection = sqlite3.connect(source, isolation_level=None)
    try:
        for statement in _PRIVATE_SEQUENCE_SCHEMA:
            connection.execute(statement)
        connection.execute("INSERT INTO user (id, username) VALUES (1, 'alice')")
        connection.execute("INSERT INTO project (id, name, owner_id) VALUES (1, 'P1', 1)")
        connection.executemany("INSERT INTO agent_operation (note) VALUES (?)", [(SENTINEL,), (SENTINEL,)])
    finally:
        connection.close()
    expected = _legacy_export("full", source)

    actual = _export("full", source)

    _assert_product_only(actual)
    _assert_logically_equal(expected, actual)
    assert "sqlite_sequence" not in {name for _kind, name, _tbl, _sql in _logical_image(actual)["schema"]}


def _index_sql(path: Path) -> dict[str, str | None]:
    conn = sqlite3.connect(path)
    try:
        return dict(conn.execute("SELECT name, sql FROM sqlite_master WHERE type='index'").fetchall())
    finally:
        conn.close()


@pytest.mark.parametrize("kind", ["full", "user", "project"])
def test_should_carry_design_child_indexes_and_skip_the_private_agent_index(production_db: Path, kind: str) -> None:
    """C6 S3b-2a: product copies keep design-table indexes like VACUUM did; the Agent table stays private."""
    engine = create_engine(f"sqlite:///{production_db}")
    try:
        _migrate_add_restore_child_fk_indexes(engine)
    finally:
        engine.dispose()
    source = _index_sql(production_db)
    design = ("ix_visit_form_form_id", "ix_field_form_id", "ix_field_codelist_id", "ix_field_unit_id")

    copied = _index_sql(_export(kind, production_db))

    assert {"ix_agent_operation_definition_id", *design} <= source.keys()
    assert {name: copied.get(name) for name in design} == {name: source[name] for name in design}
    assert "ix_agent_operation_definition_id" not in copied


# ---------------------------------------------------------------------------
# T3 — one pinned source snapshot; a concurrent WAL writer is never blocked
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_should_pin_one_source_snapshot_without_blocking_a_concurrent_writer(
    production_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = sqlite3.connect(production_db, timeout=0.5, isolation_level=None)
    writer.execute("SELECT COUNT(*) FROM project").fetchone()
    state: dict[str, Any] = {"fired": False}
    original = sqlite3.connect

    def write_once(statement: str) -> None:
        if state["fired"] or not statement.startswith("INSERT INTO main."):
            return
        state["fired"] = True
        try:
            started = time.monotonic()
            writer.execute("BEGIN IMMEDIATE")
            state["lock_wait"] = time.monotonic() - started
            writer.execute("UPDATE user SET username = username || '-changed' WHERE id = 1")
            writer.execute("UPDATE project SET name = name || '-changed' WHERE id = 1")
            writer.execute("UPDATE visit SET name = name || '-changed' WHERE project_id = 1")
            writer.execute("COMMIT")
        except sqlite3.Error as exc:
            state["error"] = f"{type(exc).__name__}: {exc}"

    def connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        connection = original(*args, **kwargs)
        connection.set_trace_callback(write_once)
        return connection

    try:
        with monkeypatch.context() as patch:
            patch.setattr(exports.sqlite3, "connect", connect)
            output = Path(exports.export_full_database(str(production_db)))

        assert state["fired"] is True
        # timeout=0.5 makes any longer busy wait on BEGIN IMMEDIATE/COMMIT an error; only lock acquisition is timed.
        assert state.get("error") is None
        assert state["lock_wait"] < 0.5
        assert _named_values(output) == ("product-owner", "导出项目", "1访视")
        assert _named_values(production_db) == ("product-owner-changed", "导出项目-changed", "1访视-changed")
        assert _logical_image(output)["checks"][0] == [("ok",)]
        assert writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
    finally:
        writer.close()


# ---------------------------------------------------------------------------
# T4 — every failure removes the temp file and its journals; source unchanged
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_should_remove_temp_files_when_the_product_copy_fails(
    production_db: Path, export_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_hash = _sha256(production_db)

    with monkeypatch.context() as patch:
        _install_failure(patch, "INSERT INTO main.")
        with pytest.raises(sqlite3.OperationalError, match=_INJECTED):
            exports.export_full_database(str(production_db))

    assert sorted(path.name for path in export_dir.iterdir()) == []
    assert _sha256(production_db) == source_hash


@pytest.mark.integration
def test_should_remove_temp_files_when_the_user_owns_no_projects(production_db: Path, export_dir: Path) -> None:
    source_hash = _sha256(production_db)

    with pytest.raises(ValueError, match="当前用户没有可导出的项目"):
        exports.export_user_projects_database(str(production_db), 999)

    assert sorted(path.name for path in export_dir.iterdir()) == []
    assert _sha256(production_db) == source_hash


@pytest.mark.integration
def test_should_remove_temp_files_when_project_pruning_fails(
    production_db: Path, export_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_hash = _sha256(production_db)

    with monkeypatch.context() as patch:
        _install_failure(patch, "DELETE FROM project")
        with pytest.raises(sqlite3.OperationalError, match=_INJECTED):
            exports.export_project_database(str(production_db), 1, "导出项目")

    assert sorted(path.name for path in export_dir.iterdir()) == []
    assert _sha256(production_db) == source_hash


@pytest.mark.integration
def test_should_refuse_a_missing_source_without_creating_it_or_leaking_its_path(
    tmp_path: Path, export_dir: Path
) -> None:
    missing = tmp_path / "absent-source-7Q.db"

    with pytest.raises(RuntimeError) as caught:
        exports.export_full_database(str(missing))

    assert "absent-source-7Q" not in str(caught.value)
    assert str(tmp_path) not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__ is True
    assert not missing.exists()
    assert sorted(path.name for path in export_dir.iterdir()) == []


@pytest.mark.unit
def test_should_build_a_four_slash_uri_for_a_windows_unc_source_path() -> None:
    unc = PureWindowsPath(r"\\server\share\crf-editor\production.db")

    assert _sqlite_readonly_uri(unc) == "file:////server/share/crf-editor/production.db?mode=ro"


@pytest.mark.integration
def test_should_attach_the_source_through_the_shared_readonly_uri_helper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source #?%41.db"
    sqlite3.connect(source).close()
    seen: list[str] = []
    real = exports.readonly_uri

    def recording(path: Any) -> str:
        seen.append(str(path))
        return real(path)

    monkeypatch.setattr(exports, "readonly_uri", recording)

    exported = Path(exports.export_full_database(str(source)))

    assert seen == [str(source)]
    assert _logical_image(exported)["checks"][0] == [("ok",)]


@pytest.mark.unit
def test_should_log_only_the_error_class_and_keep_cleaning_when_a_temp_file_cannot_be_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    target = str(tmp_path / "locked-export-9K.db")
    attempts: list[str] = []

    def refuse(path: str) -> None:
        attempts.append(path)
        if path == target:
            raise PermissionError(13, "denied", path)
        raise FileNotFoundError(2, "missing", path)

    with monkeypatch.context() as patch, caplog.at_level(logging.WARNING, logger=exports.logger.name):
        patch.setattr(exports.os, "unlink", refuse)
        exports._remove_export_files(target)

    assert attempts == [target + suffix for suffix in ("", "-journal", "-wal", "-shm")]
    assert [record.levelno for record in caplog.records] == [logging.WARNING]
    assert "PermissionError" in caplog.records[0].getMessage()
    assert "locked-export-9K" not in caplog.text
    assert str(tmp_path) not in caplog.text


# ---------------------------------------------------------------------------
# T5 — import/merge compatibility equals the legacy export; private state never inherited
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize("kind", KINDS)
def test_should_import_like_the_legacy_export_with_fresh_online_state(
    production_db: Path, tmp_path: Path, kind: str
) -> None:
    source_incarnations = _incarnations(production_db)
    legacy = _import_into_host(_legacy_export(kind, production_db), tmp_path / "legacy-host.db", kind)

    product = _import_into_host(_export(kind, production_db), tmp_path / "product-host.db", kind)

    assert product.designs == legacy.designs
    assert product.private_after == product.private_before
    assert product.incarnations
    assert product.incarnations.isdisjoint(source_incarnations)


# ---------------------------------------------------------------------------
# T6 — single registry, pure plan and DENY authorizer
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_should_derive_one_case_folded_exclusion_registry_from_existing_constants() -> None:
    assert exports._excluded_tables() == PRIVATE_TABLES
    assert exports._excluded_triggers() == REVISION_TRIGGERS
    assert not hasattr(exports, "_strip_design_private_state")
    assert not hasattr(exports, "_strip_product_private_tables")


@pytest.mark.unit
def test_should_plan_product_objects_in_vacuum_groups_excluding_private_names_case_insensitively() -> None:
    from src.services.database_export_service import plan_product_copy

    rows = [
        ("table", "user", "user", "CREATE TABLE user (id INTEGER PRIMARY KEY, name TEXT UNIQUE)", 2),
        ("index", "sqlite_autoindex_user_1", "user", None, 3),
        ("table", "Design_Baseline", "Design_Baseline", "CREATE TABLE Design_Baseline (id TEXT)", 4),
        ("index", "ix_private", "DESIGN_BASELINE", "CREATE INDEX ix_private ON DESIGN_BASELINE(id)", 5),
        ("table", "legacy_log", "legacy_log", "CREATE TABLE legacy_log (id INTEGER PRIMARY KEY AUTOINCREMENT)", 6),
        ("table", "sqlite_sequence", "sqlite_sequence", "CREATE TABLE sqlite_sequence(name,seq)", 7),
        ("index", "ix_user_name", "user", "CREATE UNIQUE INDEX ix_user_name ON user(name)", 8),
        (
            "trigger",
            "CRF_DESIGN_V1_PROJECT_INSERT",
            "project",
            'CREATE TRIGGER "CRF_DESIGN_V1_PROJECT_INSERT" AFTER INSERT ON project BEGIN SELECT 1; END',
            0,
        ),
        ("table", "Project_Design_State", "Project_Design_State", "CREATE TABLE Project_Design_State (x)", 9),
        ("trigger", "guard", "agent_OPERATION", "CREATE TRIGGER guard BEFORE DELETE ON agent_OPERATION BEGIN END", 0),
        ("view", "user_names", "user_names", "CREATE VIEW user_names AS SELECT name FROM user", 0),
        ("trigger", "user_touch", "user", "CREATE TRIGGER user_touch AFTER UPDATE ON user BEGIN SELECT 1; END", 0),
        ("index", "ix_log", "legacy_log", "CREATE INDEX ix_log ON legacy_log(id)", 10),
    ]

    plan = plan_product_copy(rows)

    assert plan.tables == (("user", rows[0][3]), ("legacy_log", rows[4][3]))
    assert plan.indexes == (rows[6][3], rows[12][3])
    assert plan.others == (rows[10][3], rows[11][3])
    assert plan.has_sequence is True


@pytest.mark.unit
@pytest.mark.parametrize("name", ["sqlite_stat1", "sqlite_stat3", "sqlite_stat4", "SQLITE_STAT1", "Sqlite_Stat4"])
def test_should_skip_only_the_exact_planner_statistics_tables_case_insensitively(name: str) -> None:
    from src.services.database_export_service import plan_product_copy

    plan = plan_product_copy(
        [
            ("table", "user", "user", "CREATE TABLE user (id INTEGER PRIMARY KEY)", 2),
            ("table", name, name, f"CREATE TABLE {name}(tbl,idx,stat)", 12),
        ]
    )

    assert plan.tables == (("user", "CREATE TABLE user (id INTEGER PRIMARY KEY)"),)


@pytest.mark.unit
@pytest.mark.parametrize(
    "row",
    [
        ("table", "notes_fts", "notes_fts", "CREATE VIRTUAL TABLE notes_fts USING fts5(body)", 0),
        ("table", "sqlite_stat9", "sqlite_stat9", "CREATE TABLE sqlite_stat9(tbl,idx,stat)", 12),
        ("table", "hostile_table", "hostile_table", "INSERT INTO hostile_table VALUES (1)", 13),
        ("index", "hostile_index", "user", "DROP TABLE user", 14),
        ("trigger", "hostile_trigger", "user", "CREATE VIEW hostile_trigger AS SELECT 1", 0),
        ("view", "hostile_view", "hostile_view", None, 0),
        ("shadow", "hostile_kind", "hostile_kind", "CREATE TABLE hostile_kind(x)", 15),
        ("table", None, "orphan_name_table", "CREATE TABLE orphan_name_table(x)", 16),
        ("index", "ix_orphan_owner", None, "CREATE INDEX ix_orphan_owner ON user(id)", 17),
    ],
    ids=[
        "virtual",
        "unknown-sqlite-internal",
        "table-prefix",
        "index-prefix",
        "trigger-prefix",
        "view-null",
        "unknown-type",
        "null-name",
        "null-table-name",
    ],
)
def test_should_refuse_unsupported_schema_objects_with_a_fixed_coded_error(row: tuple[Any, ...]) -> None:
    from src.services.database_export_service import plan_product_copy

    with pytest.raises(ExportError) as caught:
        plan_product_copy([("table", "user", "user", "CREATE TABLE user (id INTEGER PRIMARY KEY)", 2), row])

    assert caught.value.code == "EXPORT_SCHEMA_INCOMPATIBLE"
    assert caught.value.status_code == 400
    assert all(str(part) not in str(caught.value) for part in row[1:3])


@pytest.mark.unit
@pytest.mark.parametrize(
    ("action", "arg1", "arg2", "expected"),
    [
        (sqlite3.SQLITE_READ, "Design_Quick_Snapshot", "payload", sqlite3.SQLITE_DENY),
        (sqlite3.SQLITE_INSERT, "agent_credential", None, sqlite3.SQLITE_DENY),
        (sqlite3.SQLITE_UPDATE, "PROJECT_DESIGN_STATE", "revision", sqlite3.SQLITE_DENY),
        (sqlite3.SQLITE_DELETE, "design_baseline", None, sqlite3.SQLITE_DENY),
        (sqlite3.SQLITE_CREATE_TABLE, "design_restore_request", None, sqlite3.SQLITE_DENY),
        (sqlite3.SQLITE_CREATE_INDEX, "ix_any", "Agent_Operation", sqlite3.SQLITE_DENY),
        (sqlite3.SQLITE_CREATE_TRIGGER, "guard", "design_quick_status", sqlite3.SQLITE_DENY),
        (sqlite3.SQLITE_CREATE_TRIGGER, "Crf_Design_V1_Form_Update", "form", sqlite3.SQLITE_DENY),
        (sqlite3.SQLITE_READ, "project", "name", sqlite3.SQLITE_OK),
        (sqlite3.SQLITE_CREATE_TRIGGER, "user_touch", "user", sqlite3.SQLITE_OK),
        (sqlite3.SQLITE_PRAGMA, "page_size", None, sqlite3.SQLITE_OK),
    ],
)
def test_should_deny_private_operands_instead_of_ignoring_them(
    action: int, arg1: Any, arg2: Any, expected: int
) -> None:
    assert exports._deny_private_access(action, arg1, arg2, "src", None) == expected


@pytest.mark.integration
def test_should_make_sqlite_refuse_private_objects_through_the_attached_source(legacy_db: Path) -> None:
    conn = sqlite3.connect(":memory:", uri=True)
    leaked_plan = exports.ProductCopyPlan(
        tables=(("design_baseline", "CREATE TABLE design_baseline (id TEXT PRIMARY KEY, project_id, label TEXT)"),),
        indexes=(),
        others=(),
        has_sequence=False,
    )
    try:
        conn.execute("ATTACH DATABASE ? AS src", (legacy_db.as_uri() + "?mode=ro",))
        conn.set_authorizer(exports._deny_private_access)

        assert conn.execute('SELECT COUNT(*) FROM src."project"').fetchone()[0] == 3
        with pytest.raises(sqlite3.DatabaseError, match="prohibited"):
            conn.execute('SELECT label FROM src."design_baseline"')
        # Same-name copy statements cannot bypass the gate: materializing a private table is refused first.
        with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
            exports._apply_plan(conn, leaked_plan)
        assert conn.execute("SELECT COUNT(*) FROM main.sqlite_master").fetchone()[0] == 0
    finally:
        conn.close()
