"""Both final-purge callers cascade private quick state atomically, not on recycling."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session

from src.models import Base
from src.models.project import Project
from src.services.design_baseline_state_service import project_history_access
from src.services.design_quick_state_service import initialize_design_quick_history
from tests.quick_history_helpers import quick_status_values, seed_quick_history
from tests.test_design_baseline_purge import PurgeCase, _purge
from tests.test_design_baseline_purge import purge_case as purge_case

pytestmark = pytest.mark.integration
PRIVATE_TABLES = ("design_quick_review", "design_restore_request", "design_quick_snapshot", "design_quick_status")


@pytest.fixture
def quick_purge_case(purge_case: PurgeCase) -> PurgeCase:
    initialize_design_quick_history(purge_case.engine)
    seed_quick_history(purge_case.engine, 81, "quick-purge-test", global_status=True)
    with Session(purge_case.engine) as session:
        session.add(Project(id=82, name="保留项目", version="1", owner_id=71))
        session.flush()
        session.execute(
            insert(Base.metadata.tables["design_quick_status"]).values(
                **quick_status_values(key="project:82", project_id=82)
            )
        )
        session.commit()
    return purge_case


def _rows(case: PurgeCase) -> dict[str, list[Any]]:
    with case.engine.connect() as connection:
        return {
            name: connection.execute(select(Base.metadata.tables[name]).order_by(Base.metadata.tables[name].c[0])).all()
            for name in PRIVATE_TABLES
        }


@pytest.mark.parametrize("kind", ["admin", "scheduled-recycle"])
def test_should_purge_only_live_project_quick_history_through_both_existing_callers(
    quick_purge_case: PurgeCase, kind: str
) -> None:
    assert _purge(quick_purge_case, kind) == 204

    rows = _rows(quick_purge_case)
    assert all(not rows[name] for name in PRIVATE_TABLES if name != "design_quick_status")
    assert {row.key for row in rows["design_quick_status"]} == {"project:82", "round"}
    with Session(quick_purge_case.engine) as session:
        assert session.get(Project, 81) is None
        assert session.get(Project, 82).name == "保留项目"
    assert quick_purge_case.sealed.read_bytes() == b"independent self-contained sealed set"


@pytest.mark.parametrize("kind", ["admin", "scheduled-recycle"])
def test_should_rollback_every_quick_row_when_final_purge_commit_fails(
    quick_purge_case: PurgeCase, kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = _rows(quick_purge_case)
    original_commit = Session.commit

    def fail_deleted_project(session: Session) -> None:
        if session.scalar(select(Project.id).where(Project.id == 81)) is None:
            raise RuntimeError("synthetic quick purge commit failure")
        original_commit(session)

    monkeypatch.setattr(Session, "commit", fail_deleted_project)

    assert _purge(quick_purge_case, kind) != 204
    assert _rows(quick_purge_case) == before
    assert quick_purge_case.original.read_bytes() == b"synthetic-ecrf"
    assert quick_purge_case.sealed.read_bytes() == b"independent self-contained sealed set"


@pytest.mark.parametrize("kind", ["admin", "scheduled-recycle"])
def test_should_keep_all_quick_history_while_existing_history_lease_is_active(
    quick_purge_case: PurgeCase, kind: str
) -> None:
    before = _rows(quick_purge_case)

    with project_history_access(81):
        assert _purge(quick_purge_case, kind) == 409

    assert _rows(quick_purge_case) == before
    assert quick_purge_case.original.exists()


def test_should_keep_quick_history_when_project_is_only_moved_to_recycle_bin(quick_purge_case: PurgeCase) -> None:
    before = _rows(quick_purge_case)
    with Session(quick_purge_case.engine) as session:
        session.execute(update(Project).where(Project.id == 81).values(deleted_at=None))
        session.commit()

    response = quick_purge_case.client.post(
        "/api/admin/projects/batch-delete", headers=quick_purge_case.headers, json={"project_ids": [81]}
    )

    assert response.status_code == 204
    assert _rows(quick_purge_case) == before
    assert quick_purge_case.original.exists()
