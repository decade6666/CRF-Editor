"""Synthetic init_db() graph, reviews and exact-state probes for the C6 S3b-2b restore apply tests."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from datetime import datetime
from typing import Any

import pytest
from fastapi import HTTPException
from sqlalchemy import insert, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src import database
from src.config import AppConfig
from src.models.agent_access import AgentCredential, AgentOperation
from src.models.codelist import CodeList, CodeListOption
from src.models.design_quick import DesignQuickReview, DesignQuickSnapshot, DesignRestoreRequest
from src.models.field import Field
from src.models.field_definition import FieldDefinition
from src.models.form import Form
from src.models.form_field import FormField
from src.models.project import Project
from src.models.unit import Unit
from src.models.user import User
from src.models.visit import Visit
from src.models.visit_form import VisitForm
from src.services import design_restore_apply_service as apply
from src.services import design_restore_preview_service as preview
from src.services.auth_service import create_access_token
from src.services.design_baseline_access_service import AdminArchiveScope, begin_snapshot
from src.services.design_quick_codec import encode_quick_design
from src.services.design_quick_reader import decode_stored_quick_design
from src.services.design_quick_storage_service import insert_quick_snapshot
from src.services.design_restore_plan import (
    DESIGN_TABLES,
    RestorePlan,
    build_restore_plan,
    inverse_mapped_payload,
    logical_result_hash,
)
from src.services.design_revision_service import TRIGGER_PREFIX, design_trigger_statements, read_design_revision
from src.services.design_snapshot_service import SnapshotError, capture_project_design
from tests.quick_history_helpers import configure_budgets

PROJECT = 11
OTHER = 12
ADMIN = (1, "synthetic-restore-admin")
OWNER = (2, "synthetic-restore-owner")
ADMIN_2 = (3, "synthetic-restore-admin-2")
REQUEST = "0123456789abcdef" * 2
PLENTY = 1 << 40
ANNOTATIONS = '{"legacy.AGE":{"y":25},"_form":{"y":-18}}'
_TAG = re.compile(r'"crf-design-v1:p(\d+):([0-9a-f]{32}):r(\d+)"')


def seed(engine: Engine) -> None:
    """Project 11 under test plus project 12, whose higher IDs set every table's live maximum."""
    with Session(engine) as session:
        session.add_all(
            [
                User(id=ADMIN[0], username=ADMIN[1], is_admin=True),
                User(id=OWNER[0], username=OWNER[1], is_admin=False),
                User(id=ADMIN_2[0], username=ADMIN_2[1], is_admin=True),
            ]
        )
        session.flush()
        session.add_all(
            [
                Project(id=PROJECT, name="恢复测试项目", version="1", owner_id=OWNER[0]),
                Project(id=OTHER, name="其他项目", version="1", owner_id=OWNER[0]),
            ]
        )
        session.flush()
        session.add_all(
            [
                Unit(id=101, project_id=PROJECT, symbol="kg", code="KG", order_index=1),
                Unit(id=102, project_id=PROJECT, symbol="cm", code="CM", order_index=2),
                CodeList(id=201, project_id=PROJECT, name="性别", code="SEX", order_index=1),
                CodeList(id=202, project_id=PROJECT, name="是否", code="YN", order_index=2),
                Form(
                    id=501,
                    project_id=PROJECT,
                    name="人口学",
                    code="DM",
                    order_index=1,
                    annotation_positions=ANNOTATIONS,
                ),
                Form(id=502, project_id=PROJECT, name="生命体征", code="VS", order_index=2),
                Visit(id=801, project_id=PROJECT, name="筛选", code="V1", sequence=1),
                Visit(id=802, project_id=PROJECT, name="基线", code="V2", sequence=2),
                Unit(id=1101, project_id=OTHER, symbol="mm", code="MM", order_index=1),
                CodeList(id=1201, project_id=OTHER, name="其他", code="OT", order_index=1),
                Form(id=1501, project_id=OTHER, name="其他表单", code="OF", order_index=1),
                Visit(id=1801, project_id=OTHER, name="其他访视", code="OV", sequence=1),
            ]
        )
        session.flush()
        session.add_all(
            [
                CodeListOption(id=301, codelist_id=201, code="M", decode="男", order_index=1),
                CodeListOption(id=302, codelist_id=201, code="F", decode="女", order_index=2),
                CodeListOption(id=303, codelist_id=202, code="Y", decode="是", order_index=1),
                CodeListOption(id=304, codelist_id=202, code="N", decode="否", order_index=2),
                CodeListOption(id=1301, codelist_id=1201, code="O", decode="其他", order_index=1),
                FieldDefinition(
                    id=401,
                    project_id=PROJECT,
                    variable_name="AGE",
                    label="年龄",
                    field_type="数值",
                    integer_digits=3,
                    unit_id=101,
                    order_index=1,
                ),
                FieldDefinition(
                    id=402,
                    project_id=PROJECT,
                    variable_name="SEX",
                    label="性别",
                    field_type="单选",
                    codelist_id=201,
                    order_index=2,
                ),
                FieldDefinition(
                    id=403,
                    project_id=PROJECT,
                    variable_name="WT",
                    label="体重",
                    field_type="数值",
                    integer_digits=3,
                    decimal_digits=1,
                    unit_id=101,
                    order_index=3,
                ),
                FieldDefinition(
                    id=1401, project_id=OTHER, variable_name="OTH", label="其他", field_type="文本", order_index=1
                ),
            ]
        )
        session.flush()
        session.add_all(
            [
                FormField(id=601, form_id=501, field_definition_id=401, order_index=1),
                FormField(id=602, form_id=501, field_definition_id=402, order_index=2),
                FormField(id=603, form_id=502, field_definition_id=403, order_index=1),
                Field(
                    id=701,
                    form_id=501,
                    variable_name="AGE",
                    label="旧版年龄",
                    field_type="数值",
                    integer_digits=3,
                    decimal_digits=0,
                    precision=0,
                ),
                VisitForm(id=901, visit_id=801, form_id=501, sequence=1),
                VisitForm(id=902, visit_id=801, form_id=502, sequence=2),
                VisitForm(id=903, visit_id=802, form_id=501, sequence=1),
                FormField(id=1601, form_id=1501, field_definition_id=1401, order_index=1),
                VisitForm(id=1901, visit_id=1801, form_id=1501, sequence=1),
            ]
        )
        session.commit()


@pytest.fixture
def restore_db(engine: Engine, raw_client: Any, monkeypatch: pytest.MonkeyPatch) -> Engine:
    """A real init_db() schema (migration-only uniques, child indexes, every guard) with the seed graph."""
    monkeypatch.setattr(database, "get_engine", lambda: engine)
    database.init_db()
    seed(engine)
    configure_budgets(engine)
    monkeypatch.setattr(apply, "database_free_bytes", lambda _session: PLENTY)
    return engine


def scope(session: Session, actor: tuple[int, str] = ADMIN, project_id: int = PROJECT) -> AdminArchiveScope:
    user_id, username = actor
    return AdminArchiveScope(
        session, user_id, username, AppConfig(), create_access_token(user_id, username, 0), project_id
    )


def sql(engine: Engine, statement: str, **params: Any) -> None:
    with engine.begin() as connection:
        connection.execute(text(statement), params)


def scalars(engine: Engine, statement: str, **params: Any) -> list[Any]:
    with engine.connect() as connection:
        return list(connection.execute(text(statement), params).scalars())


def snapshot(engine: Engine, project_id: int = PROJECT) -> str:
    """Store the current design as a scheduled quick snapshot and return its id."""
    with Session(engine) as session:
        begin_snapshot(session, write=True)
        current = capture_project_design(session, project_id)
        identity = insert_quick_snapshot(
            session,
            project_id,
            encode_quick_design(current),
            "scheduled",
            source_revision=read_design_revision(session, project_id),
        )
        session.commit()
    return identity.id


def review(engine: Engine, target: str, actor: tuple[int, str] = ADMIN) -> dict[str, str]:
    with Session(engine) as session:
        return preview.preview_restore(scope(session, actor), target)["review"]


def drifted_review(engine: Engine) -> tuple[str, dict[str, str]]:
    """A scheduled target, then a renamed form and a deleted visit form, then a pinned review."""
    target = snapshot(engine)
    sql(engine, "UPDATE form SET name='人口学资料' WHERE id=501")
    sql(engine, "DELETE FROM visit_form WHERE id=903")
    return target, review(engine, target)


def silent_form_rename(engine: Engine) -> None:
    """A design change that fires no revision trigger, so only a content capture can notice it."""
    name = f"{TRIGGER_PREFIX}form_update"
    statement = next(item for item in design_trigger_statements() if f'"{name}"' in item)
    with engine.begin() as connection:
        connection.exec_driver_sql(f'DROP TRIGGER "{name}"')
        connection.exec_driver_sql("UPDATE form SET name='无声改名' WHERE id=501")
        connection.exec_driver_sql(statement)


def run_apply(
    engine: Engine,
    target: str,
    pinned: dict[str, str],
    *,
    request_id: str = REQUEST,
    actor: tuple[int, str] = ADMIN,
    project_id: int = PROJECT,
    session: Session | None = None,
) -> dict[str, Any]:
    if session is not None:
        return apply.apply_restore(
            scope(session, actor, project_id),
            target,
            review_id=pinned["id"],
            token=pinned["token"],
            request_id=request_id,
        )
    with Session(engine) as owned:
        return run_apply(
            engine, target, pinned, request_id=request_id, actor=actor, project_id=project_id, session=owned
        )


def refused(engine: Engine, target: str, pinned: dict[str, str], **kwargs: Any) -> tuple[int, str]:
    """(status, code) of a coded refusal; authorization refusals carry their HTTP status only."""
    try:
        run_apply(engine, target, pinned, **kwargs)
    except SnapshotError as exc:
        return exc.status_code, exc.code
    except HTTPException as exc:
        return exc.status_code, "HTTP"
    raise AssertionError("restore apply unexpectedly succeeded")


def state(engine: Engine) -> dict[str, Any]:
    """Every row of every table plus the whole schema: the exact-rollback reference."""
    with engine.connect() as connection:
        schema = connection.exec_driver_sql(
            "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"
        ).all()
        tables = [row[1] for row in schema if row[0] == "table" and not row[1].startswith("sqlite_")]
        rows = {name: connection.exec_driver_sql(f'SELECT * FROM "{name}" ORDER BY rowid').all() for name in tables}
    return {"schema": schema, "rows": rows}


def design_triggers(engine: Engine) -> list[str]:
    return scalars(
        engine,
        "SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE :prefix ORDER BY name",
        prefix=f"{TRIGGER_PREFIX}%",
    )


def revision(engine: Engine, project_id: int = PROJECT) -> tuple[str, int]:
    """(incarnation, revision counter) of the online design state."""
    with Session(engine) as session:
        tag = read_design_revision(session, project_id)
    match = _TAG.fullmatch(tag)
    assert match is not None
    return match.group(2), int(match.group(3))


def revision_tag(engine: Engine, project_id: int = PROJECT) -> str:
    with Session(engine) as session:
        return read_design_revision(session, project_id)


def stored_review(engine: Engine, review_id: str) -> dict[str, Any]:
    table = DesignQuickReview.__table__
    with engine.connect() as connection:
        return dict(connection.execute(select(table).where(table.c.id == review_id)).mappings().one())


def receipts(engine: Engine) -> list[dict[str, Any]]:
    table = DesignRestoreRequest.__table__
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(select(table).order_by(table.c.id)).mappings()]


def quick_rows(engine: Engine, project_id: int = PROJECT) -> list[dict[str, Any]]:
    table = DesignQuickSnapshot.__table__
    with engine.connect() as connection:
        statement = select(table).where(table.c.project_id == project_id).order_by(table.c.capture_seq)
        return [dict(row) for row in connection.execute(statement).mappings()]


def current_design(engine: Engine, project_id: int = PROJECT) -> dict[str, Any]:
    with Session(engine) as session:
        return capture_project_design(session, project_id).to_dict()


def expected_plan(engine: Engine, target: str) -> RestorePlan:
    with Session(engine) as session:
        begin_snapshot(session, write=False)
        row = session.get(DesignQuickSnapshot, target)
        current = capture_project_design(session, PROJECT)
        return build_restore_plan(session, current=current, target=decode_stored_quick_design(row, PROJECT))


def live_max(engine: Engine) -> dict[str, int]:
    with engine.connect() as connection:
        return {
            table: connection.exec_driver_sql(f'SELECT coalesce(max(id), 0) FROM "{table}"').scalar()
            for table in DESIGN_TABLES
        }


def expected_map(plan: RestorePlan, live: dict[str, int]) -> dict[str, dict[int, int]]:
    """The contract's allocation, computed independently: sorted target keys above max(live, planned keys)."""
    planned = plan.planned.to_dict()["tables"]
    mapping: dict[str, dict[int, int]] = {}
    for table in DESIGN_TABLES:
        targets = plan.tables[table].targets
        if targets:
            base = max(live[table], max(row["id"] for row in planned[table]), 0)
            mapping[table] = {key: base + offset for offset, key in enumerate(targets, start=1)}
    return mapping


def proved_hash(engine: Engine, plan: RestorePlan, live: dict[str, int]) -> str:
    """Logical hash of the final graph under the independently expected map."""
    return logical_result_hash(inverse_mapped_payload(current_design(engine), expected_map(plan, live)))


def input_hash(review_id: str, token: str, target: str, project_id: int = PROJECT) -> str:
    document = {
        "project_id": project_id,
        "review_id": review_id,
        "snapshot_id": target,
        "token_sha256": hashlib.sha256(token.encode("utf-8")).hexdigest(),
    }
    encoded = json.dumps(document, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def between_phases(monkeypatch: pytest.MonkeyPatch, engine: Engine, action: Callable[[], None]) -> list[Any]:
    """Run ``action`` after the read phase rolled back and before the writer begins; record the state then."""
    write_phase = apply._write_phase
    recorded: list[Any] = []

    def interleaved(*args: Any, **kwargs: Any) -> Any:
        action()
        recorded.append(state(engine))
        return write_phase(*args, **kwargs)

    monkeypatch.setattr(apply, "_write_phase", interleaved)
    return recorded


def credential(engine: Engine, project_id: int) -> int:
    with Session(engine) as session:
        existing = session.scalar(select(AgentCredential.id).where(AgentCredential.project_id == project_id))
        if existing is not None:
            return existing
        row = AgentCredential(
            project_id=project_id,
            owner_id=OWNER[0],
            name=f"synthetic-restore-agent-{project_id}",
            token_hash=f"{project_id:064x}",
            permission="read_write",
            expires_at=datetime(2027, 1, 1),
        )
        session.add(row)
        session.commit()
        return row.id


def proposals(engine: Engine, specs: list[dict[str, Any]], *, prefix: str = "synthetic-proposal") -> list[int]:
    """Synthetic Agent operation rows in spec order; returns their IDs in the same order."""
    rows = []
    for number, spec in enumerate(specs):
        project_id = spec.get("project_id", PROJECT)
        rows.append(
            {
                "credential_id": credential(engine, project_id),
                "project_id": project_id,
                "request_id": f"{prefix}-{number}",
                "tool_name": "crf_preview_shared_definition_change",
                "input_digest": f"{number:064x}",
                "status": "done",
                "change_kind": "shared_definition",
                "approval_state": "pending",
                "after_fingerprint": None,
                "expires_at": datetime(2027, 1, 1),
                "created_at": datetime(2026, 1, 1),
                "updated_at": datetime(2026, 1, 1),
                **spec,
            }
        )
    table = AgentOperation.__table__
    with engine.begin() as connection:
        connection.execute(insert(table), rows)
        statement = select(table.c.request_id, table.c.id).where(table.c.request_id.like(f"{prefix}-%"))
        identities = dict(connection.execute(statement).tuples().all())
    return [identities[f"{prefix}-{number}"] for number in range(len(specs))]
