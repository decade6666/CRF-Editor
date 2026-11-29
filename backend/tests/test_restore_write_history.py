"""C2 handoff proofs only: exclusive admission and existing publication defense."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.models.design_baseline import DesignBaselineCapture
from src.services import frozen_render_service as frozen
from src.services.design_baseline_state_service import project_history_access, project_history_removal
from src.services.design_revision_service import rotate_project_design_identity
from src.services.design_snapshot_service import SnapshotError
from test_design_baselines import BASE, ArchiveApi, _counts, _create, api, wal_api

pytestmark = pytest.mark.integration


def test_should_exclude_history_readers_from_synthetic_replacement_admission_and_release_on_failure(
    wal_api: ArchiveApi,
) -> None:
    with project_history_access(11):
        with pytest.raises(SnapshotError) as failure:
            with project_history_removal(11):
                pytest.fail("exclusive admission must not overlap a capture/read")
        assert failure.value.code == "BASELINE_BUSY"
    with project_history_removal(11):
        response = wal_api.client.get(BASE + "/capture-context", headers=wal_api.admin)
        assert response.status_code == 409 and response.json()["code"] == "BASELINE_BUSY"
        # No busy-state disclosure to a regular owner, even under exclusive admission.
        forbidden = wal_api.client.get(BASE + "/capture-context", headers=wal_api.owner)
        assert forbidden.status_code == 403
    assert wal_api.client.get(BASE + "/capture-context", headers=wal_api.admin).status_code == 200
    with pytest.raises(RuntimeError, match="synthetic caller failure"):
        with project_history_removal(11):
            raise RuntimeError("synthetic caller failure")
    with project_history_access(11):
        pass


def test_should_truthfully_refuse_c2_publication_when_identity_changes_during_render(
    wal_api: ArchiveApi, monkeypatch: Any
) -> None:
    original = frozen.render_frozen_pair

    def synthetic_bypass_of_future_c6_lease(*args: Any, **kwargs: Any) -> Any:
        artifacts = original(*args, **kwargs)
        # Defense-in-depth witness, deliberately bypassing the required exclusive
        # admission. This is not a restore engine or a lawful C6 integration.
        with Session(wal_api.engine) as synthetic:
            synthetic.connection().exec_driver_sql("BEGIN IMMEDIATE")
            rotate_project_design_identity(synthetic, 11)
            synthetic.commit()
        return artifacts

    monkeypatch.setattr(frozen, "render_frozen_pair", synthetic_bypass_of_future_c6_lease)
    response = _create(wal_api)
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "BASELINE_PROJECT_CHANGED"
    assert _counts(wal_api) == (0, 1)
    with Session(wal_api.engine) as observer:
        request = observer.scalars(select(DesignBaselineCapture)).one()
        assert request.status == "failed" and request.baseline_id is None
    # The failed capture must not leak its shared lease or publish a success DTO.
    with project_history_removal(11):
        pass
