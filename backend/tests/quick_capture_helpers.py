"""File-backed WAL fixtures and probes for automatic quick-history unit tests."""

from __future__ import annotations

import hashlib
import itertools
import sqlite3
import zlib
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, fields
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, insert, select, text, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from src.config import QuickHistoryPolicy
from src.models import Base
from src.models.design_quick import DesignQuickReview, DesignQuickSnapshot, DesignQuickStatus
from src.models.field import Field
from src.models.field_definition import FieldDefinition
from src.models.form import Form
from src.models.form_field import FormField
from src.models.project import Project
from src.models.user import User
from src.models.visit import Visit
from src.models.visit_form import VisitForm
from src.services import design_quick_capture_service as capture
from src.services.agent_state_service import compute_project_fingerprint
from src.services.design_baseline_access_service import begin_snapshot
from src.services.design_baseline_state_service import initialize_design_baselines
from src.services.design_quick_codec import EncodedQuickDesign, decode_quick_design, encode_quick_design
from src.services.design_quick_state_service import initialize_design_quick_history
from src.services.design_quick_storage_service import delete_quick_snapshots, insert_quick_snapshot
from src.services.design_revision_service import (
    initialize_design_state,
    read_design_revision,
    rotate_project_design_identity,
)
from src.services.design_snapshot_service import FrozenProjectDesign, capture_project_design

NOW = datetime(2026, 12, 2, 8, 0, 0)
# H2 synthetic budgets for success-flow fixtures; NOT product defaults (the singleton starts NULL).
# 4 GiB of scheduled/protection budget keeps the 1 GiB floor + 2p + 2*reserve satisfied by PLENTY.
SAFETY = 1 << 32
PROJECT = 11
RECYCLED = 12
UNOWNED = 13
BARE = 14
PLENTY = 1 << 40
MIB = 1024 * 1024
ANNOTATIONS = '{"legacy.AGE":{"y":25},"_form":{"y":-18}}'


@dataclass(frozen=True)
class QuickDb:
    engine: Engine
    path: Path


def open_quick_engine(path: Path, *, busy_ms: int = 1000) -> Engine:
    """Independent NullPool connections, like separate workers on one WAL file."""
    engine = create_engine(f"sqlite+pysqlite:///{path}", connect_args={"check_same_thread": False}, poolclass=NullPool)

    @event.listens_for(engine, "connect")
    def configure(connection: Any, _record: Any) -> None:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute(f"PRAGMA busy_timeout={busy_ms}")

    return engine


def _seed(engine: Engine) -> None:
    with Session(engine) as session:
        session.add_all(
            [
                User(id=1, username="synthetic-quick-admin", is_admin=True),
                User(id=2, username="synthetic-quick-owner", is_admin=False),
            ]
        )
        session.flush()
        session.add_all(
            [
                Project(id=PROJECT, name="自动快照测试", version="1", owner_id=2),
                Project(id=RECYCLED, name="回收项目", version="1", owner_id=2, deleted_at=datetime(2026, 11, 30)),
                Project(id=UNOWNED, name="无主项目", version="1", owner_id=None),
                Project(id=BARE, name="空项目", version="1", owner_id=2),
            ]
        )
        session.flush()
        session.add_all(
            [
                Form(
                    id=21,
                    project_id=PROJECT,
                    code="F1",
                    name="表单A",
                    paper_orientation="landscape",
                    annotation_positions=ANNOTATIONS,
                ),
                Visit(id=31, project_id=PROJECT, name="基线", sequence=1),
                FieldDefinition(id=41, project_id=PROJECT, variable_name="FIELD", label="原始标签", field_type="文本"),
                FieldDefinition(id=42, project_id=PROJECT, variable_name="UNPLACED", label="未放置", field_type="文本"),
            ]
        )
        session.flush()
        session.add_all(
            [
                FormField(id=51, form_id=21, field_definition_id=41, order_index=1),
                VisitForm(visit_id=31, form_id=21, sequence=1),
                Field(id=61, form_id=21, variable_name="AGE", label="旧版年龄", field_type="文本"),
            ]
        )
        session.commit()


def configure_budgets(db: QuickDb, scheduled: int = SAFETY, protection: int = SAFETY) -> None:
    """Explicit synthetic H2 budget for a success-flow fixture; never a product default."""
    with db.engine.begin() as connection:
        connection.exec_driver_sql(
            "UPDATE design_quick_safety_state SET scheduled_limit_bytes=?,protection_limit_bytes=? WHERE id=1",
            (scheduled, protection),
        )


def clear_budgets(db: QuickDb) -> None:
    """Return the singleton to its installed NULL default (H2 pause state)."""
    with db.engine.begin() as connection:
        connection.exec_driver_sql(
            "UPDATE design_quick_safety_state SET scheduled_limit_bytes=NULL,protection_limit_bytes=NULL WHERE id=1"
        )


def make_quick_db(path: Path, *, busy_ms: int = 1000, configure: bool = True) -> QuickDb:
    """A seeded file-backed WAL database with every quick-history guard installed."""
    engine = open_quick_engine(path, busy_ms=busy_ms)
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA journal_mode=WAL").scalar_one() == "wal"
    Base.metadata.create_all(engine)
    initialize_design_state(engine)
    initialize_design_baselines(engine)
    initialize_design_quick_history(engine)
    _seed(engine)
    db = QuickDb(engine, path)
    if configure:
        configure_budgets(db)
    return db


@pytest.fixture
def quick_db(tmp_path: Path) -> Iterator[QuickDb]:
    db = make_quick_db(tmp_path / "quick-capture.db")
    try:
        yield db
    finally:
        db.engine.dispose()


def run_unit(
    db: QuickDb,
    project_id: int = PROJECT,
    *,
    policy: QuickHistoryPolicy | None = None,
    now: datetime = NOW,
    engine: Engine | None = None,
    session_class: type[Session] = Session,
    **options: Any,
) -> capture.QuickUnitResult:
    bind = engine if engine is not None else db.engine
    options.setdefault("free_bytes", lambda _session: PLENTY)
    return capture.run_quick_project_unit(
        project_id,
        policy=policy if policy is not None else QuickHistoryPolicy(),
        session_factory=lambda: session_class(bind),
        now=lambda: now,
        **options,
    )


def execute(db: QuickDb, statement: str, **params: Any) -> None:
    with db.engine.begin() as connection:
        connection.execute(text(statement), params)


def rename_form(db: QuickDb, name: str) -> None:
    execute(db, "UPDATE form SET name=:name WHERE id=21", name=name)


def reorder_project(db: QuickDb) -> None:
    execute(db, "UPDATE project SET order_index=order_index+1 WHERE id=:id", id=PROJECT)


def relink_logo(db: QuickDb) -> None:
    execute(db, "UPDATE project SET company_logo_path=:path WHERE id=:id", path="synthetic-logo.png", id=PROJECT)


def rotate_identity(db: QuickDb, project_id: int = PROJECT) -> None:
    with Session(db.engine) as session:
        begin_snapshot(session, write=True)
        rotate_project_design_identity(session, project_id)
        session.commit()


def dangle_owner(db: QuickDb, project_id: int) -> None:
    """Legacy data may reference a deleted user; FK enforcement is per connection."""
    with db.engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.execute(text("UPDATE project SET owner_id=999 WHERE id=:id"), {"id": project_id})
        connection.commit()


def revision(db: QuickDb, project_id: int = PROJECT) -> str:
    with Session(db.engine) as session:
        return read_design_revision(session, project_id)


def bookkeeping(db: QuickDb, project_id: int = PROJECT) -> tuple[str, Any]:
    with Session(db.engine) as session:
        return read_design_revision(session, project_id), compute_project_fingerprint(session, project_id)


def current_design(db: QuickDb, project_id: int = PROJECT) -> FrozenProjectDesign:
    with Session(db.engine) as session:
        return capture_project_design(session, project_id)


def current_encoded(db: QuickDb, project_id: int = PROJECT) -> EncodedQuickDesign:
    return encode_quick_design(current_design(db, project_id))


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def corrupt_encoded() -> EncodedQuickDesign:
    """Stored integrity is intact; semantic decoding must still refuse it."""
    raw = b'{"broken":' + b"x" * 32
    payload = zlib.compress(raw)
    return EncodedQuickDesign(
        "quick-zlib-v1", 1, 1, len(payload), len(raw), _sha(payload), _sha(raw), "b" * 64, payload
    )


def blob_encoded(size: int, marker: int = 1) -> EncodedQuickDesign:
    """Cleanup never decodes non-anchor rows, so an opaque stored value suffices."""
    payload = bytes([marker]) * size
    return EncodedQuickDesign("quick-zlib-v1", 1, 1, size, size, _sha(payload), "c" * 64, "d" * 64, payload)


def insert_rows(
    db: QuickDb,
    values: Sequence[tuple[EncodedQuickDesign, datetime]],
    *,
    origin: str = "scheduled",
    project_id: int = PROJECT,
    source_revision: str | None = None,
) -> list[str]:
    with Session(db.engine) as session:
        begin_snapshot(session, write=True)
        tag = source_revision if source_revision is not None else read_design_revision(session, project_id)
        identities = [
            insert_quick_snapshot(session, project_id, encoded, origin, source_revision=tag, created_at=created_at).id
            for encoded, created_at in values
        ]
        session.commit()
    return identities


def insert_row(
    db: QuickDb,
    encoded: EncodedQuickDesign,
    *,
    created_at: datetime = NOW,
    origin: str = "scheduled",
    project_id: int = PROJECT,
    source_revision: str | None = None,
) -> str:
    return insert_rows(
        db, [(encoded, created_at)], origin=origin, project_id=project_id, source_revision=source_revision
    )[0]


def delete_rows(db: QuickDb, ids: Sequence[str], project_id: int = PROJECT) -> None:
    with Session(db.engine) as session:
        begin_snapshot(session, write=True)
        delete_quick_snapshots(session, project_id, list(ids))
        session.commit()


def rows(db: QuickDb, project_id: int = PROJECT) -> list[tuple[int, str, str]]:
    table = DesignQuickSnapshot.__table__
    statement = (
        select(table.c.capture_seq, table.c.origin, table.c.source_revision)
        .where(table.c.project_id == project_id)
        .order_by(table.c.capture_seq)
    )
    with db.engine.connect() as connection:
        return [tuple(row) for row in connection.execute(statement)]


def seqs(db: QuickDb, project_id: int = PROJECT) -> list[int]:
    return [row[0] for row in rows(db, project_id)]


def row_id(db: QuickDb, capture_seq: int, project_id: int = PROJECT) -> str:
    table = DesignQuickSnapshot.__table__
    with db.engine.connect() as connection:
        return connection.execute(
            select(table.c.id).where(table.c.project_id == project_id, table.c.capture_seq == capture_seq)
        ).scalar_one()


def stored_row(db: QuickDb, capture_seq: int, project_id: int = PROJECT) -> dict[str, Any]:
    table = DesignQuickSnapshot.__table__
    with db.engine.connect() as connection:
        return dict(
            connection.execute(
                select(table).where(table.c.project_id == project_id, table.c.capture_seq == capture_seq)
            )
            .mappings()
            .one()
        )


def decode_row(db: QuickDb, capture_seq: int, project_id: int = PROJECT) -> FrozenProjectDesign:
    row = stored_row(db, capture_seq, project_id)
    return decode_quick_design(EncodedQuickDesign(**{item.name: row[item.name] for item in fields(EncodedQuickDesign)}))


def status(db: QuickDb, project_id: int = PROJECT) -> dict[str, Any] | None:
    table = DesignQuickStatus.__table__
    with db.engine.connect() as connection:
        row = connection.execute(select(table).where(table.c.project_id == project_id)).mappings().one_or_none()
    return dict(row) if row is not None else None


def put_status(db: QuickDb, project_id: int = PROJECT, **values: Any) -> None:
    table = DesignQuickStatus.__table__
    with db.engine.begin() as connection:
        changed = connection.execute(update(table).where(table.c.project_id == project_id).values(**values)).rowcount
        if not changed:
            connection.execute(
                insert(table).values(key=f"project:{project_id}", project_id=project_id, last_capture_seq=0, **values)
            )


def pin(db: QuickDb, target_id: str, project_id: int = PROJECT) -> None:
    created = datetime.utcnow()
    with db.engine.begin() as connection:
        connection.execute(
            insert(DesignQuickReview.__table__).values(
                id=uuid4().hex,
                project_id=project_id,
                actor_user_id=1,
                owner_id=2,
                target_id=target_id,
                token_hash=_sha(uuid4().bytes),
                target_hash="a" * 64,
                source_revision="synthetic",
                current_hash="a" * 64,
                result_hash="e" * 64,
                contract_hash="f" * 64,
                proposal_digest="a" * 64,
                proposal_count=0,
                created_at=created,
                expires_at=created + timedelta(minutes=10),
                consumed_at=None,
            )
        )


def hold_writer(path: Path) -> sqlite3.Connection:
    """Another process's writer: the unit must observe SQLite busy, not a lease."""
    connection = sqlite3.connect(path, isolation_level=None, timeout=0.1)
    connection.execute("BEGIN IMMEDIATE")
    return connection


def release_writer(connection: sqlite3.Connection) -> None:
    connection.execute("ROLLBACK")
    connection.close()


def side_files(db: QuickDb) -> list[str]:
    ignored = {db.path.name, f"{db.path.name}-wal", f"{db.path.name}-shm"}
    return sorted(item.name for item in db.path.parent.iterdir() if item.name not in ignored)


def wrap(monkeypatch: pytest.MonkeyPatch, name: str, after: Callable[..., Any]) -> list[Any]:
    """Run ``after(result, *args)`` once the real module function returns."""
    real = getattr(capture, name)
    calls: list[Any] = []

    def wrapped(*args: Any) -> Any:
        result = real(*args)
        calls.append(args)
        after(result, *args)
        return result

    monkeypatch.setattr(capture, name, wrapped)
    return calls


def spy(monkeypatch: pytest.MonkeyPatch, name: str) -> list[Any]:
    return wrap(monkeypatch, name, lambda *_args: None)


def fail(monkeypatch: pytest.MonkeyPatch, name: str, error: BaseException) -> list[Any]:
    calls: list[Any] = []

    def failing(*args: Any) -> Any:
        calls.append(args)
        raise error

    monkeypatch.setattr(capture, name, failing)
    return calls


def before_writer(monkeypatch: pytest.MonkeyPatch, nth: int, action: Callable[[], None]) -> None:
    """Run ``action`` just before the unit's ``nth`` (1-based) BEGIN IMMEDIATE."""
    real = capture.begin_snapshot
    writers = itertools.count(1)

    def hooked(session: Session, *, write: bool) -> None:
        if write and next(writers) == nth:
            action()
        real(session, write=write)

    monkeypatch.setattr(capture, "begin_snapshot", hooked)


def contend_first_writer(monkeypatch: pytest.MonkeyPatch, db: QuickDb) -> list[str]:
    """Block only the unit's first writer, so any later write attempt would succeed and be visible."""
    real = capture.begin_snapshot
    outcomes: list[str] = []

    def contended(session: Session, *, write: bool) -> None:
        if not write or outcomes:
            real(session, write=write)
            return
        holder = hold_writer(db.path)
        try:
            real(session, write=write)
        except Exception as exc:
            outcomes.append("locked" if "database is locked" in str(exc) else type(exc).__name__)
            raise
        finally:
            release_writer(holder)
        outcomes.append("begun")

    monkeypatch.setattr(capture, "begin_snapshot", contended)
    return outcomes
