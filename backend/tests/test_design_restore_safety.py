"""H2 safety gates for new repair: replay-first, NULL/exhausted refusal and exact protection p."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.models.design_quick import DesignQuickSnapshot, DesignQuickReview, DesignRestoreRequest
from src.services import design_restore_preview_service as preview
from src.services.design_snapshot_service import SnapshotError
from tests.quick_history_helpers import SAFETY, configure_budgets
from tests.restore_apply_helpers import (
    PROJECT,
    REQUEST,
    restore_db as restore_db,
    review,
    run_apply,
    scope,
    snapshot,
    state,
)

pytestmark = pytest.mark.integration
MIB = 1024 * 1024


def _null_budgets(engine: Any) -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "UPDATE design_quick_safety_state SET scheduled_limit_bytes=NULL,protection_limit_bytes=NULL WHERE id=1"
        )


def _protection_usage(engine: Any) -> int:
    with engine.connect() as connection:
        return connection.exec_driver_sql(
            "SELECT protection_stored_bytes FROM design_quick_safety_state WHERE id=1"
        ).scalar_one()


def _add_protection_usage(engine: Any) -> int:
    """Insert one real protection row; return the exact usage the installed guards recorded."""
    from src.services.design_baseline_access_service import begin_snapshot
    from src.services.design_quick_codec import encode_quick_design
    from src.services.design_quick_storage_service import insert_quick_snapshot
    from src.services.design_revision_service import read_design_revision
    from src.services.design_snapshot_service import capture_project_design

    with Session(engine) as session:
        begin_snapshot(session, write=True)
        encoded = encode_quick_design(capture_project_design(session, PROJECT))
        insert_quick_snapshot(
            session, PROJECT, encoded, "restore_protection", source_revision=read_design_revision(session, PROJECT)
        )
        session.commit()
    with engine.connect() as connection:
        return connection.exec_driver_sql(
            "SELECT protection_stored_bytes FROM design_quick_safety_state WHERE id=1"
        ).scalar_one()


def _counts(engine: Any) -> tuple[int, int, int]:
    with engine.connect() as connection:
        return tuple(
            connection.execute(select(table)).all().__len__()
            for table in (
                DesignQuickSnapshot.__table__,
                DesignQuickReview.__table__,
                DesignRestoreRequest.__table__,
            )
        )


def _refusal(engine: Any, action: Any) -> tuple[int, str]:
    try:
        action()
    except SnapshotError as exc:
        return exc.status_code, exc.code
    raise AssertionError("expected a coded refusal")


def test_should_refuse_a_new_preview_when_budgets_are_null(restore_db: Any) -> None:
    target = snapshot(restore_db)
    _null_budgets(restore_db)
    before = _counts(restore_db)

    with Session(restore_db) as session:
        status, code = _refusal(restore_db, lambda: preview.preview_restore(scope(session), target))

    assert (status, code) == (409, "QUICK_SAFETY_UNCONFIGURED")
    assert _counts(restore_db) == before


def test_should_keep_a_configured_exhausted_preview_advisory(restore_db: Any) -> None:
    """Configured protection usage already AT the limit: preview pins a review, apply refuses."""
    from src.services.design_quick_codec import encode_quick_design
    from src.services.design_quick_safety_service import protection_refusal, read_safety_state
    from src.services.design_snapshot_service import capture_project_design

    target = snapshot(restore_db)
    with Session(restore_db) as session:
        payload = encode_quick_design(capture_project_design(session, PROJECT)).stored_bytes
    used = _add_protection_usage(restore_db)
    # Configured and already exhausted: usage == limit R>0, so any exact p cannot fit apply.
    configure_budgets(restore_db, scheduled=SAFETY, protection=used)
    with Session(restore_db) as session:
        state_before = read_safety_state(session)
        assert state_before.protection_stored_bytes == used == state_before.protection_limit
        assert protection_refusal(state_before, payload, 1 << 40) == "protection_limit"
        reviewed = preview.preview_restore(scope(session), target)

    assert reviewed["review"]["id"]
    assert reviewed["target"]["id"] == target


def test_should_refuse_a_new_apply_when_budgets_became_null_after_preview(restore_db: Any) -> None:
    target = snapshot(restore_db)
    pinned = review(restore_db, target)
    _null_budgets(restore_db)
    before = state(restore_db)

    with Session(restore_db) as session:
        status, code = _refusal(
            restore_db,
            lambda: run_apply(restore_db, target, pinned, session=session),
        )

    assert (status, code) == (409, "QUICK_SAFETY_UNCONFIGURED")
    assert state(restore_db) == before


def test_should_refuse_new_apply_when_the_exact_protection_payload_overflows(restore_db: Any) -> None:
    target = snapshot(restore_db)
    pinned = review(restore_db, target)
    with Session(restore_db) as session:
        from src.services.design_quick_codec import encode_quick_design
        from src.services.design_snapshot_service import capture_project_design

        payload = encode_quick_design(capture_project_design(session, PROJECT)).stored_bytes
    # R = p - 1 with zero usage: the exact pre-state p is one byte short of the limit.
    configure_budgets(restore_db, scheduled=SAFETY, protection=payload - 1)
    assert payload - 1 >= 1
    before = state(restore_db)

    with Session(restore_db) as session:
        status, code = _refusal(restore_db, lambda: run_apply(restore_db, target, pinned, session=session))

    assert (status, code) == (409, "QUICK_SAFETY_PROTECTION_LIMIT")
    assert state(restore_db) == before


def test_should_admit_a_new_apply_at_the_exact_protection_limit_equality(restore_db: Any) -> None:
    target = snapshot(restore_db)
    pinned = review(restore_db, target)
    with Session(restore_db) as session:
        from src.services.design_quick_codec import encode_quick_design
        from src.services.design_snapshot_service import capture_project_design

        payload = encode_quick_design(capture_project_design(session, PROJECT)).stored_bytes
    # usage 0, limit R = p: equality admits exactly the actual pre-state payload.
    configure_budgets(restore_db, scheduled=SAFETY, protection=payload)

    receipt = run_apply(restore_db, target, pinned)

    assert receipt["request_id"] == REQUEST
    assert _protection_usage(restore_db) == payload


def test_should_replay_a_committed_request_while_budgets_are_null(restore_db: Any) -> None:
    target = snapshot(restore_db)
    pinned = review(restore_db, target)
    first = run_apply(restore_db, target, pinned)
    _null_budgets(restore_db)

    with Session(restore_db) as session:
        replay = run_apply(restore_db, target, pinned, session=session)

    assert replay["request_id"] == first["request_id"]
    assert replay["target"]["id"] == target
    # A replay touches nothing but the ledger read; no new protection/design work happened.
    assert _counts(restore_db)[0] == 2


def test_should_not_replay_a_mismatched_request_while_budgets_are_null(restore_db: Any) -> None:
    target = snapshot(restore_db)
    pinned = review(restore_db, target)
    run_apply(restore_db, target, pinned)
    _null_budgets(restore_db)

    with Session(restore_db) as session:
        status, code = _refusal(
            restore_db,
            lambda: run_apply(restore_db, target, {**pinned, "token": "0" * 64}, session=session),
        )

    # Replay admission is decided before any budget gate: mismatched input is a definite conflict.
    assert (status, code) == (409, "RESTORE_REQUEST_CONFLICT")


def test_should_leave_design_and_receipt_untouched_when_accounting_is_unavailable(restore_db: Any) -> None:
    target = snapshot(restore_db)
    pinned = review(restore_db, target)
    with restore_db.begin() as connection:
        connection.exec_driver_sql("PRAGMA ignore_check_constraints=ON")
        connection.exec_driver_sql("UPDATE design_quick_safety_state SET scheduled_limit_bytes=0")
        connection.exec_driver_sql("PRAGMA ignore_check_constraints=OFF")
    before = state(restore_db)

    with Session(restore_db) as session:
        status, code = _refusal(restore_db, lambda: run_apply(restore_db, target, pinned, session=session))

    assert (status, code) == (409, "QUICK_SAFETY_ACCOUNTING_UNAVAILABLE")
    assert state(restore_db) == before


def test_should_not_resurrect_a_consumed_review_when_the_budget_is_then_null(restore_db: Any) -> None:
    target = snapshot(restore_db)
    pinned = review(restore_db, target)
    run_apply(restore_db, target, pinned)
    _null_budgets(restore_db)

    with Session(restore_db) as session:
        status, code = _refusal(
            restore_db,
            lambda: run_apply(restore_db, target, pinned, request_id="0" * 32, session=session),
        )

    assert status == 409


def test_should_keep_the_advisory_preview_dto_unchanged_when_configured(restore_db: Any) -> None:
    target = snapshot(restore_db)
    with Session(restore_db) as session:
        reviewed = preview.preview_restore(scope(session), target)

    assert "headroom" not in reviewed
    assert "safety" not in reviewed
    assert reviewed["target"]["id"] == target
    assert reviewed["tables"]
