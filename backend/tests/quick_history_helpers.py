"""Synthetic private-history values shared by model, guard and exchange tests."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta
import json
from typing import Any

from sqlalchemy import insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src.models.design_quick import DesignQuickReview, DesignQuickSnapshot, DesignQuickStatus, DesignRestoreRequest
from src.models.project import Project
from src.services.design_quick_codec import encode_quick_design
from src.services.design_revision_service import read_design_revision
from src.services.design_snapshot_service import capture_project_design


SAFETY = 1 << 32


def configure_budgets(engine: Engine, scheduled: int = SAFETY, protection: int = SAFETY) -> None:
    """Explicit synthetic H2 budgets for success-flow fixtures; never a product default."""
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "UPDATE design_quick_safety_state SET scheduled_limit_bytes=?,protection_limit_bytes=? WHERE id=1",
            (scheduled, protection),
        )


def seed_quick_projects(engine: Engine) -> None:
    with Session(engine) as session:
        session.add_all([Project(id=1, name="私有历史", version="legacy"), Project(id=2, name="外部项目", version="1")])
        session.commit()


def quick_snapshot_values(engine: Engine, *, source_project_id: int = 1, **changes: Any) -> dict[str, Any]:
    with Session(engine) as session:
        design = capture_project_design(session, source_project_id)
        source_revision = read_design_revision(session, source_project_id)
    return {
        **asdict(encode_quick_design(design)),
        "id": "a" * 32,
        "project_id": source_project_id,
        "capture_seq": 1,
        "created_at": datetime(2026, 11, 29),
        "source_revision": source_revision,
        "creator_user_id": None,
        "creator_name": "system",
        "label": "自动快照",
        "remark": "",
        "kind": "data_only",
        "origin": "scheduled",
        "storage_source": "live_history",
        **changes,
    }


def quick_status_values(**changes: Any) -> dict[str, Any]:
    return {
        "key": "project:1",
        "project_id": 1,
        "last_capture_seq": 0,
        "capture_status": "captured",
        "cleanup_status": "cleanup_partial",
        "round_status": None,
        **changes,
    }


def quick_review_values(engine: Engine, *, source_project_id: int = 1, **changes: Any) -> dict[str, Any]:
    snapshot = quick_snapshot_values(engine, source_project_id=source_project_id)
    now = datetime.utcnow()
    return {
        "id": "c" * 32,
        "project_id": source_project_id,
        "actor_user_id": 8,
        "owner_id": None,
        "target_id": "a" * 32,
        "token_hash": "d" * 64,
        "target_hash": snapshot["content_hash"],
        "source_revision": snapshot["source_revision"],
        "current_hash": snapshot["content_hash"],
        "result_hash": "e" * 64,
        "contract_hash": "f" * 64,
        "proposal_digest": "a" * 64,
        "proposal_count": 0,
        "created_at": now,
        "expires_at": now + timedelta(minutes=10),
        "consumed_at": None,
        **changes,
    }


def restore_request_values(engine: Engine, *, source_project_id: int = 1, **changes: Any) -> dict[str, Any]:
    snapshot = quick_snapshot_values(engine, source_project_id=source_project_id)
    return {
        "project_id": source_project_id,
        "actor_user_id": 8,
        "actor_username": "synthetic-admin",
        "request_id": "d" * 32,
        "input_hash": "e" * 64,
        "committed_at": datetime.utcnow(),
        "target_id": "a" * 32,
        "target_origin": "scheduled",
        "target_hash": snapshot["content_hash"],
        "protection_id": "b" * 32,
        "protection_hash": snapshot["content_hash"],
        "resulting_revision": snapshot["source_revision"],
        "retired_proposals": 0,
        "receipt_json": "{}",
        **changes,
    }


def seed_quick_history(engine: Engine, project_id: int, marker: str, *, global_status: bool = False) -> None:
    """Seed bookkeeping and real codec bytes, not a claimed applied restoration."""
    with Session(engine) as session:
        owner_id = session.get(Project, project_id).owner_id
    snapshots = [
        quick_snapshot_values(engine, source_project_id=project_id, label=marker, remark=marker),
        quick_snapshot_values(
            engine, source_project_id=project_id, id="b" * 32, capture_seq=2, origin="restore_protection", label=marker
        ),
    ]
    review = quick_review_values(engine, source_project_id=project_id, owner_id=owner_id)
    receipt = restore_request_values(engine, source_project_id=project_id, receipt_json=json.dumps({"marker": marker}))
    with engine.begin() as connection:
        connection.execute(
            insert(DesignQuickStatus).values(**quick_status_values(key=f"project:{project_id}", project_id=project_id))
        )
        for values in snapshots:
            connection.execute(insert(DesignQuickSnapshot).values(**values))
        connection.execute(insert(DesignQuickReview).values(**review))
        connection.execute(insert(DesignRestoreRequest).values(**receipt))
        if global_status:
            connection.execute(insert(DesignQuickStatus).values(key="round", round_status="completed"))
