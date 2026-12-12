"""Online quick-history guards preserve immutable identities and deletion-independent sequence."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import delete, func, insert, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src import database
from src.models import Base
from src.models.project import Project
from src.services.agent_state_service import compute_project_fingerprint
from src.services.design_revision_service import read_design_revision
from tests.quick_history_helpers import (
    quick_review_values,
    quick_snapshot_values,
    quick_status_values,
    restore_request_values,
    seed_quick_projects,
)

pytestmark = pytest.mark.integration


def _table(name: str) -> Any:
    return Base.metadata.tables[name]


@pytest.fixture
def guarded_engine(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Engine:
    monkeypatch.setattr(database, "get_engine", lambda: engine)
    database.init_db()
    seed_quick_projects(engine)
    return engine


def _seed_history(
    engine: Engine, *, review: bool = False, receipt: bool = False, review_changes: dict[str, Any] | None = None
) -> None:
    snapshots = [
        quick_snapshot_values(engine),
        quick_snapshot_values(engine, id="b" * 32, capture_seq=2, origin="restore_protection"),
    ]
    review_row = quick_review_values(engine, **(review_changes or {})) if review else None
    receipt_row = restore_request_values(engine) if receipt else None
    with engine.begin() as connection:
        connection.execute(
            insert(_table("design_quick_status")).values(
                **quick_status_values(capture_status=None, cleanup_status=None)
            )
        )
        for values in snapshots:
            connection.execute(insert(_table("design_quick_snapshot")).values(**values))
        if review_row is not None:
            connection.execute(insert(_table("design_quick_review")).values(**review_row))
        if receipt_row is not None:
            connection.execute(insert(_table("design_restore_request")).values(**receipt_row))


def _last_sequence(engine: Engine) -> int:
    status = _table("design_quick_status")
    with engine.connect() as connection:
        return connection.execute(select(status.c.last_capture_seq).where(status.c.project_id == 1)).scalar_one()


@pytest.mark.parametrize("column", list(_table("design_quick_snapshot").columns.keys()))
def test_should_reject_every_sql_update_to_snapshot_metadata(guarded_engine: Engine, column: str) -> None:
    _seed_history(guarded_engine)
    snapshot = _table("design_quick_snapshot")

    with pytest.raises(IntegrityError), guarded_engine.begin() as connection:
        connection.execute(snapshot.update().where(snapshot.c.id == "a" * 32).values({column: snapshot.c[column]}))


@pytest.mark.parametrize("column", list(_table("design_restore_request").columns.keys()))
def test_should_reject_every_sql_update_to_committed_receipt(guarded_engine: Engine, column: str) -> None:
    _seed_history(guarded_engine, receipt=True)
    request = _table("design_restore_request")

    with pytest.raises(IntegrityError), guarded_engine.begin() as connection:
        connection.execute(request.update().values({column: request.c[column]}))


def test_should_advance_sequence_for_scheduled_and_protection_insertions(guarded_engine: Engine) -> None:
    _seed_history(guarded_engine)

    assert _last_sequence(guarded_engine) == 2


def test_should_keep_sequence_highwater_after_all_payloads_are_explicitly_deleted(guarded_engine: Engine) -> None:
    _seed_history(guarded_engine)
    snapshot = _table("design_quick_snapshot")
    with guarded_engine.begin() as connection:
        connection.execute(delete(snapshot))

    assert _last_sequence(guarded_engine) == 2
    values = quick_snapshot_values(guarded_engine, id="e" * 32, capture_seq=3)
    with guarded_engine.begin() as connection:
        connection.execute(insert(snapshot).values(**values))
    assert _last_sequence(guarded_engine) == 3


def test_should_refuse_reusing_a_sequence_even_after_payload_deletion(guarded_engine: Engine) -> None:
    _seed_history(guarded_engine)
    snapshot = _table("design_quick_snapshot")
    with guarded_engine.begin() as connection:
        connection.execute(delete(snapshot))
    values = quick_snapshot_values(guarded_engine, id="e" * 32, capture_seq=1)

    with pytest.raises(IntegrityError), guarded_engine.begin() as connection:
        connection.execute(insert(snapshot).values(**values))


def test_should_refuse_replacing_an_existing_snapshot_with_a_new_sequence(guarded_engine: Engine) -> None:
    _seed_history(guarded_engine)
    values = quick_snapshot_values(guarded_engine, capture_seq=3)

    with pytest.raises(IntegrityError), guarded_engine.begin() as connection:
        connection.execute(insert(_table("design_quick_snapshot")).prefix_with("OR REPLACE").values(**values))


def test_should_rollback_payload_and_sequence_as_one_caller_transaction(guarded_engine: Engine) -> None:
    _seed_history(guarded_engine)
    snapshot = _table("design_quick_snapshot")
    values = quick_snapshot_values(guarded_engine, id="e" * 32, capture_seq=3)
    with pytest.raises(RuntimeError, match="late synthetic fault"), guarded_engine.begin() as connection:
        connection.execute(insert(snapshot).values(**values))
        raise RuntimeError("late synthetic fault")

    with guarded_engine.connect() as connection:
        assert connection.execute(select(func.count()).select_from(snapshot)).scalar_one() == 2
    assert _last_sequence(guarded_engine) == 2


@pytest.mark.parametrize("operation", ["decrease", "delete", "replace", "rebind"])
def test_should_prevent_resetting_or_moving_a_live_project_highwater(guarded_engine: Engine, operation: str) -> None:
    _seed_history(guarded_engine)
    status = _table("design_quick_status")
    statements = {
        "decrease": status.update().where(status.c.project_id == 1).values(last_capture_seq=0),
        "delete": delete(status).where(status.c.project_id == 1),
        "replace": insert(status).prefix_with("OR REPLACE").values(**quick_status_values()),
        "rebind": status.update().where(status.c.project_id == 1).values(key="project:2", project_id=2),
    }

    with pytest.raises(IntegrityError), guarded_engine.begin() as connection:
        connection.execute(statements[operation])


def test_should_allow_progress_fields_without_lowering_the_highwater(guarded_engine: Engine) -> None:
    _seed_history(guarded_engine)
    status = _table("design_quick_status")
    with guarded_engine.begin() as connection:
        connection.execute(
            status.update()
            .where(status.c.project_id == 1)
            .values(
                checked_at=datetime.utcnow(),
                capture_status="checked",
                cleanup_status="cleanup_suspended",
                cleanup_reason="latest_unusable",
            )
        )
        row = connection.execute(select(status).where(status.c.project_id == 1)).mappings().one()

    assert row["capture_status"] == "checked"
    assert row["cleanup_status"] == "cleanup_suspended"
    assert row["last_capture_seq"] == 2


@pytest.mark.parametrize(
    "field", [name for name in _table("design_quick_review").columns.keys() if name != "consumed_at"]
)
def test_should_preserve_every_review_binding_column(guarded_engine: Engine, field: str) -> None:
    _seed_history(guarded_engine, review=True)
    review = _table("design_quick_review")
    with guarded_engine.connect() as connection:
        old = connection.execute(select(review.c[field])).scalar_one()
    if isinstance(old, datetime):
        value = old + timedelta(seconds=1)
    elif old is None or isinstance(old, int):
        value = (old or 0) + 1
    else:
        value = ("1" if old.startswith("0") else "0") + old[1:]

    with pytest.raises(IntegrityError, match="immutable quick review binding"), guarded_engine.begin() as connection:
        connection.execute(review.update().values(**{field: value}))


@pytest.mark.parametrize("identity", ["id", "token_hash"])
def test_should_refuse_replacing_a_review_by_either_unique_identity(guarded_engine: Engine, identity: str) -> None:
    _seed_history(guarded_engine, review=True)
    review = _table("design_quick_review")
    changes = {"token_hash": "e" * 64} if identity == "id" else {"id": "e" * 32}
    values = quick_review_values(guarded_engine, **changes)

    with pytest.raises(IntegrityError, match="existing quick review identity"), guarded_engine.begin() as connection:
        connection.execute(insert(review).prefix_with("OR REPLACE").values(**values))

    with guarded_engine.connect() as connection:
        assert connection.execute(select(review.c.id, review.c.token_hash)).all() == [("c" * 32, "d" * 64)]


def test_should_allow_review_consumption_but_never_revive_it(guarded_engine: Engine) -> None:
    _seed_history(guarded_engine, review=True)
    review = _table("design_quick_review")
    with guarded_engine.begin() as connection:
        connection.execute(review.update().values(consumed_at=datetime.utcnow()))

    with pytest.raises(IntegrityError), guarded_engine.begin() as connection:
        connection.execute(review.update().values(consumed_at=None))


def test_should_refuse_deleting_an_unexpired_unconsumed_review_target(guarded_engine: Engine) -> None:
    _seed_history(guarded_engine, review=True)
    snapshot = _table("design_quick_snapshot")

    with pytest.raises(IntegrityError), guarded_engine.begin() as connection:
        connection.execute(delete(snapshot).where(snapshot.c.id == "a" * 32))


@pytest.mark.parametrize("changes", [{"expires_at": datetime(2000, 1, 1)}, {"consumed_at": datetime(2000, 1, 1)}])
def test_should_allow_payload_deletion_after_review_expiry_or_consumption(
    guarded_engine: Engine, changes: dict[str, Any]
) -> None:
    _seed_history(guarded_engine, review=True, review_changes=changes)
    snapshot = _table("design_quick_snapshot")
    with guarded_engine.begin() as connection:
        connection.execute(delete(snapshot).where(snapshot.c.id == "a" * 32))
        remaining = connection.execute(select(snapshot.c.id)).scalars().all()

    assert remaining == ["b" * 32]


def test_should_keep_request_identity_after_target_and_protection_payload_loss(guarded_engine: Engine) -> None:
    _seed_history(guarded_engine, receipt=True)
    with guarded_engine.begin() as connection:
        connection.execute(delete(_table("design_quick_snapshot")))
        count = connection.execute(select(func.count()).select_from(_table("design_restore_request"))).scalar_one()

    assert count == 1
    assert _last_sequence(guarded_engine) == 2


def test_should_refuse_deleting_a_live_project_committed_request_identity(guarded_engine: Engine) -> None:
    _seed_history(guarded_engine, receipt=True)

    with pytest.raises(IntegrityError), guarded_engine.begin() as connection:
        connection.execute(delete(_table("design_restore_request")))


def test_should_refuse_replacing_a_committed_request_identity(guarded_engine: Engine) -> None:
    _seed_history(guarded_engine, receipt=True)
    values = restore_request_values(guarded_engine, id=99, input_hash="f" * 64)

    with pytest.raises(IntegrityError), guarded_engine.begin() as connection:
        connection.execute(insert(_table("design_restore_request")).prefix_with("OR REPLACE").values(**values))


def test_should_preserve_online_revision_and_agent_fingerprint_during_private_writes(guarded_engine: Engine) -> None:
    with Session(guarded_engine) as session:
        before = read_design_revision(session, 1), compute_project_fingerprint(session, 1)
    _seed_history(guarded_engine, review=True, receipt=True)
    with Session(guarded_engine) as session:
        after = read_design_revision(session, 1), compute_project_fingerprint(session, 1)

    assert after == before


def test_should_allow_whole_project_cascade_but_keep_other_project_and_global_progress(guarded_engine: Engine) -> None:
    _seed_history(guarded_engine, review=True, receipt=True)
    status = _table("design_quick_status")
    with guarded_engine.begin() as connection:
        connection.execute(
            insert(status).values(key="round", project_id=None, last_capture_seq=0, round_status="completed")
        )
        connection.execute(delete(Project).where(Project.id == 1))
        for name in ("design_quick_snapshot", "design_quick_review", "design_restore_request"):
            assert connection.execute(select(func.count()).select_from(_table(name))).scalar_one() == 0
        assert connection.execute(select(status.c.key)).scalars().all() == ["round"]
        assert connection.execute(select(Project.id)).scalars().all() == [2]


def test_should_reinitialize_quick_guards_without_rewriting_records(guarded_engine: Engine) -> None:
    from src.services.design_quick_state_service import initialize_design_quick_history

    _seed_history(guarded_engine, review=True, receipt=True)
    with guarded_engine.connect() as connection:
        before = connection.execute(select(_table("design_quick_snapshot"))).all()
    initialize_design_quick_history(guarded_engine)
    with guarded_engine.connect() as connection:
        after = connection.execute(select(_table("design_quick_snapshot"))).all()

    assert after == before
