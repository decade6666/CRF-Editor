"""A restore A->B->A cycle never revives Agent proposals retired by the first restore."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src.agent_dependencies import AgentToolError
from src.models.agent_access import AgentCredential, AgentOperation
from src.models.project import Project
from src.models.user import User
from src.schemas.agent_tools import AGENT_CONTRACT_VERSION, ApplySharedDefinitionChangeInput
from src.services import agent_access_service, agent_shared_change_service
from src.services.agent_state_service import compute_project_fingerprint
from tests.restore_apply_helpers import (
    PROJECT,
    credential,
    current_design,
    proposals,
    restore_db,  # noqa: F401
    review,
    run_apply,
    snapshot,
    sql,
)

pytestmark = pytest.mark.integration
OLD = datetime(2026, 1, 1)
EXPIRES = datetime(2027, 1, 1)
EARLIER = EXPIRES - timedelta(days=1)


class _Earlier(datetime):
    """A clock stepped back before the proposal expiry: only the rejection can refuse now."""

    @classmethod
    def now(cls, tz: Any = None) -> datetime:  # type: ignore[override]
        assert tz is None
        return EARLIER


def _proposal_specs(base_fingerprint: str) -> list[dict[str, Any]]:
    common = {
        "base_fingerprint": base_fingerprint,
        "contract_version": AGENT_CONTRACT_VERSION,
        "definition_id": 401,
        "normalized_command_json": '{"definition_id":401,"patch":{"label":"新标签"}}',
        "impact_json": "{}",
        "proposal_digest": "a" * 64,
        "result_json": "{}",
        "expires_at": EXPIRES,
    }
    return [
        {**common, "approval_state": "approved", "approved_by": 2, "approved_at": OLD},
        {**common, "approval_state": "pending", "approved_by": None, "approved_at": None},
    ]


def _states(engine: Engine, identities: list[int]) -> dict[int, str | None]:
    table = AgentOperation.__table__
    with engine.connect() as connection:
        rows = connection.execute(select(table.c.id, table.c.approval_state).where(table.c.id.in_(identities))).all()
    return {row.id: row.approval_state for row in rows}


def _assert_still_rejected(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    credential_id: int,
    pending_id: int,
    approved_id: int,
) -> None:
    assert _states(engine, [pending_id, approved_id]) == {pending_id: "rejected", approved_id: "rejected"}
    with monkeypatch.context() as patch:
        patch.setattr(agent_access_service, "datetime", _Earlier)
        patch.setattr(agent_shared_change_service, "datetime", _Earlier)
        with Session(engine) as session:
            project = session.get(Project, PROJECT)
            owner = session.get(User, 2)
            credential_row = session.get(AgentCredential, credential_id)
            with pytest.raises(AgentToolError) as decided:
                agent_access_service.decide_change(session, project, owner, pending_id, True, None)
            with pytest.raises(AgentToolError) as applied:
                agent_shared_change_service.apply_shared_definition_change(
                    session,
                    credential_row,
                    project,
                    ApplySharedDefinitionChangeInput(project_id=PROJECT, change_id=approved_id),
                )
            session.rollback()
    assert (decided.value.status_code, decided.value.domain_code) == (409, "APPROVAL_REJECTED")
    assert (applied.value.status_code, applied.value.domain_code) == (409, "APPROVAL_REJECTED")


def compute_project_fingerprint_of(engine: Engine) -> str:
    with Session(engine) as session:
        return compute_project_fingerprint(session, PROJECT)


def test_should_keep_restore_retired_proposals_rejected_across_an_a_b_a_cycle(
    restore_db: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    a = snapshot(restore_db)
    with Session(restore_db) as session:
        base = compute_project_fingerprint(session, PROJECT)
    approved_id, pending_id = proposals(restore_db, _proposal_specs(base))
    credential_id = credential(restore_db, PROJECT)
    sql(restore_db, "UPDATE form SET name='B 版表单' WHERE id=501")
    b_design = current_design(restore_db)

    first = run_apply(restore_db, a, review(restore_db, a), request_id="1" * 32)
    a_design = current_design(restore_db)
    assert first["retired_proposals"] == 2
    assert compute_project_fingerprint_of(restore_db) == base
    _assert_still_rejected(restore_db, monkeypatch, credential_id, pending_id, approved_id)

    protection = first["protection"]["id"]
    run_apply(restore_db, protection, review(restore_db, protection), request_id="2" * 32)
    assert current_design(restore_db) == b_design
    assert compute_project_fingerprint_of(restore_db) != base
    _assert_still_rejected(restore_db, monkeypatch, credential_id, pending_id, approved_id)

    run_apply(restore_db, a, review(restore_db, a), request_id="3" * 32)
    assert current_design(restore_db) == a_design
    assert compute_project_fingerprint_of(restore_db) == base
    _assert_still_rejected(restore_db, monkeypatch, credential_id, pending_id, approved_id)
