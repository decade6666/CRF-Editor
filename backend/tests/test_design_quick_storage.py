"""Policy-free storage components obey caller transactions and deletion budgets."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

import pytest
from sqlalchemy import func, insert, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.models.design_quick import DesignQuickReview, DesignQuickSnapshot, DesignQuickStatus
from src.models.project import Project
from src.services.agent_state_service import compute_project_fingerprint
from src.services.design_baseline_access_service import begin_snapshot
from src.services.design_quick_codec import EncodedQuickDesign, encode_quick_design
from src.services.design_quick_state_service import initialize_design_quick_history
from src.services import design_quick_storage_service as storage
from src.services.design_revision_service import read_design_revision
from src.services.design_snapshot_service import SnapshotError, capture_project_design
from tests.quick_history_helpers import quick_review_values, seed_quick_projects

pytestmark = pytest.mark.integration


@pytest.fixture
def storage_engine(engine: Engine) -> Engine:
    initialize_design_quick_history(engine)
    seed_quick_projects(engine)
    return engine


@pytest.fixture
def encoded(storage_engine: Engine) -> EncodedQuickDesign:
    with Session(storage_engine) as session:
        return encode_quick_design(capture_project_design(session, 1))


def _insert(
    session: Session, encoded: EncodedQuickDesign, *, project_id: int = 1, **values: object
) -> storage.QuickSnapshotIdentity:
    return storage.insert_quick_snapshot(
        session,
        project_id,
        encoded,
        values.pop("origin", "scheduled"),
        source_revision=read_design_revision(session, project_id),
        **values,
    )


def test_should_allocate_both_origins_from_persistent_highwater_in_one_writer(
    storage_engine: Engine, encoded: EncodedQuickDesign
) -> None:
    with Session(storage_engine) as session:
        begin_snapshot(session, write=True)

        first = _insert(session, encoded)
        second = _insert(session, encoded, origin="restore_protection")

        assert (first.capture_seq, second.capture_seq) == (1, 2)
        assert first.id != second.id
        assert session.scalar(select(DesignQuickStatus.last_capture_seq)) == 2


def test_should_not_reuse_a_cached_status_value_for_a_second_insert(
    storage_engine: Engine, encoded: EncodedQuickDesign
) -> None:
    with Session(storage_engine) as session:
        begin_snapshot(session, write=True)
        _insert(session, encoded)
        session.scalars(select(DesignQuickStatus)).one()

        second = _insert(session, encoded)

        assert second.capture_seq == 2


def test_should_preserve_caller_provenance_and_naive_capture_time(
    storage_engine: Engine, encoded: EncodedQuickDesign
) -> None:
    when = datetime(2026, 11, 30)
    with Session(storage_engine) as session:
        begin_snapshot(session, write=True)
        result = _insert(
            session,
            encoded,
            creator_user_id=81,
            creator_name="synthetic",
            label="存储分量",
            remark="仅测试",
            created_at=when,
        )
        row = session.get(DesignQuickSnapshot, result.id)

        assert (row.created_at, row.creator_user_id, row.creator_name, row.label, row.remark) == (
            when,
            81,
            "synthetic",
            "存储分量",
            "仅测试",
        )
        assert row.payload == encoded.payload


def test_should_leave_insert_and_initial_status_commit_to_the_caller(
    storage_engine: Engine, encoded: EncodedQuickDesign
) -> None:
    with Session(storage_engine) as session:
        begin_snapshot(session, write=True)
        _insert(session, encoded)

        session.rollback()

    with Session(storage_engine) as session:
        assert session.scalar(select(func.count()).select_from(DesignQuickSnapshot)) == 0
        assert session.scalar(select(func.count()).select_from(DesignQuickStatus)) == 0


def test_should_not_autoflush_unrelated_caller_design_work(storage_engine: Engine, encoded: EncodedQuickDesign) -> None:
    with Session(storage_engine) as session:
        begin_snapshot(session, write=True)
        pending = Project(id=3, name="尚未保存", version="1")
        session.add(pending)

        _insert(session, encoded)

        assert pending in session.new
        assert session.connection().execute(select(Project.id).where(Project.id == 3)).first() is None


def test_should_delete_only_selected_rows_and_report_actual_stored_bytes(
    storage_engine: Engine, encoded: EncodedQuickDesign
) -> None:
    with Session(storage_engine) as session:
        begin_snapshot(session, write=True)
        first, second = _insert(session, encoded), _insert(session, encoded)

        removed = storage.delete_quick_snapshots(session, 1, [first.id])

        assert removed == (1, encoded.stored_bytes)
        assert session.scalars(select(DesignQuickSnapshot.id)).all() == [second.id]


def test_should_keep_sequence_after_helper_deletes_all_payloads(
    storage_engine: Engine, encoded: EncodedQuickDesign
) -> None:
    with Session(storage_engine) as session:
        begin_snapshot(session, write=True)
        first, second = _insert(session, encoded), _insert(session, encoded)
        storage.delete_quick_snapshots(session, 1, [first.id, second.id])

        third = _insert(session, encoded)

        assert third.capture_seq == 3


def test_should_rollback_deletion_and_replacement_capture_together(
    storage_engine: Engine, encoded: EncodedQuickDesign
) -> None:
    with Session(storage_engine) as session:
        begin_snapshot(session, write=True)
        first = _insert(session, encoded)
        session.commit()
        begin_snapshot(session, write=True)
        storage.delete_quick_snapshots(session, 1, [first.id])
        _insert(session, encoded)

        session.rollback()

        assert session.scalars(select(DesignQuickSnapshot.id)).all() == [first.id]
        assert session.scalar(select(DesignQuickStatus.last_capture_seq)) == 1


@pytest.mark.parametrize("foreign", [False, True])
def test_should_refuse_a_partial_delete_when_any_identity_is_missing_or_foreign(
    storage_engine: Engine, encoded: EncodedQuickDesign, foreign: bool
) -> None:
    with Session(storage_engine) as session:
        other_encoded = encode_quick_design(capture_project_design(session, 2))
    with Session(storage_engine) as session:
        begin_snapshot(session, write=True)
        first = _insert(session, encoded)
        other = _insert(session, other_encoded, project_id=2)
        bad_id = other.id if foreign else "0" * 32

        with pytest.raises(SnapshotError) as caught:
            storage.delete_quick_snapshots(session, 1, [first.id, bad_id])

        assert caught.value.status_code == 404
        assert set(session.scalars(select(DesignQuickSnapshot.id))) == {first.id, other.id}


def test_should_refuse_deleting_more_than_500_requested_identities_before_mutation(
    storage_engine: Engine, encoded: EncodedQuickDesign
) -> None:
    with Session(storage_engine) as session:
        begin_snapshot(session, write=True)
        first = _insert(session, encoded)
        ids = [first.id, *(f"{i:032x}" for i in range(500))]

        with pytest.raises(SnapshotError) as caught:
            storage.delete_quick_snapshots(session, 1, ids)

        assert caught.value.code == "SNAPSHOT_LIMIT_EXCEEDED"
        assert session.scalar(select(func.count()).select_from(DesignQuickSnapshot)) == 1


def test_should_refuse_an_over_byte_budget_delete_without_partial_progress(
    storage_engine: Engine, encoded: EncodedQuickDesign, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(storage, "MAX_DELETE_BYTES", encoded.stored_bytes)
    with Session(storage_engine) as session:
        begin_snapshot(session, write=True)
        first, second = _insert(session, encoded), _insert(session, encoded)

        with pytest.raises(SnapshotError) as caught:
            storage.delete_quick_snapshots(session, 1, [first.id, second.id])

        assert caught.value.code == "SNAPSHOT_LIMIT_EXCEEDED"
        assert session.scalar(select(func.count()).select_from(DesignQuickSnapshot)) == 2


def test_should_apply_no_delete_for_an_empty_batch(storage_engine: Engine) -> None:
    with Session(storage_engine) as session:
        assert storage.delete_quick_snapshots(session, 1, []) == (0, 0)
        assert not session.in_transaction()


@pytest.mark.parametrize("pinned_index", [0, 1])
def test_should_preserve_every_row_before_rollback_when_any_delete_target_is_pinned(
    storage_engine: Engine, encoded: EncodedQuickDesign, pinned_index: int
) -> None:
    review = quick_review_values(storage_engine)
    with Session(storage_engine) as session:
        begin_snapshot(session, write=True)
        first, second = _insert(session, encoded), _insert(session, encoded)
        pinned = (first, second)[pinned_index]
        session.execute(insert(DesignQuickReview).values(**{**review, "target_id": pinned.id}))
        session.commit()
        begin_snapshot(session, write=True)

        with pytest.raises(IntegrityError, match="pinned quick snapshot"):
            storage.delete_quick_snapshots(session, 1, [first.id, second.id])
        assert set(session.scalars(select(DesignQuickSnapshot.id))) == {first.id, second.id}
        assert session.scalar(select(DesignQuickReview.target_id)) == pinned.id
        assert session.in_transaction()
        session.rollback()

        assert set(session.scalars(select(DesignQuickSnapshot.id))) == {first.id, second.id}


def test_should_refuse_bad_stored_integrity_before_creating_progress(
    storage_engine: Engine, encoded: EncodedQuickDesign
) -> None:
    damaged = replace(encoded, stored_hash="f" * 64)
    with Session(storage_engine) as session:
        begin_snapshot(session, write=True)
        with pytest.raises(SnapshotError):
            _insert(session, damaged)

        assert session.scalar(select(func.count()).select_from(DesignQuickStatus)) == 0


def test_should_fail_cleanly_when_sqlite_sequence_space_is_exhausted(
    storage_engine: Engine, encoded: EncodedQuickDesign
) -> None:
    with Session(storage_engine) as session:
        begin_snapshot(session, write=True)
        session.execute(insert(DesignQuickStatus).values(key="project:1", project_id=1, last_capture_seq=2**63 - 1))

        with pytest.raises(SnapshotError) as caught:
            _insert(session, encoded)

        assert caught.value.code == "SNAPSHOT_LIMIT_EXCEEDED"
        assert session.scalar(select(func.count()).select_from(DesignQuickSnapshot)) == 0


def test_should_preserve_revision_and_agent_fingerprint_across_storage_components(
    storage_engine: Engine, encoded: EncodedQuickDesign
) -> None:
    with Session(storage_engine) as session:
        begin_snapshot(session, write=True)
        before = read_design_revision(session, 1), compute_project_fingerprint(session, 1)

        inserted = _insert(session, encoded)
        storage.delete_quick_snapshots(session, 1, [inserted.id])

        assert (read_design_revision(session, 1), compute_project_fingerprint(session, 1)) == before


@pytest.mark.parametrize("operation", ["insert", "delete"])
def test_should_refuse_storage_dml_without_a_caller_physical_transaction(
    storage_engine: Engine, encoded: EncodedQuickDesign, operation: str
) -> None:
    with Session(storage_engine) as session:
        with pytest.raises(RuntimeError, match="调用方先建立物理事务"):
            if operation == "insert":
                storage.insert_quick_snapshot(session, 1, encoded, "scheduled", source_revision='"synthetic"')
            else:
                storage.delete_quick_snapshots(session, 1, ["a" * 32])

        assert session.scalar(select(func.count()).select_from(DesignQuickSnapshot)) == 0
        assert session.scalar(select(func.count()).select_from(DesignQuickStatus)) == 0


@pytest.mark.unit
@pytest.mark.parametrize(
    "sizes,expected",
    [
        ([], 0),
        ([32 * 1024 * 1024] * 2, 2),
        ([31 * 1024 * 1024, 32 * 1024 * 1024, 2 * 1024 * 1024, 1 * 1024 * 1024], 2),
        ([1] * 501, 500),
    ],
)
def test_should_stop_before_either_budget_without_skipping_a_large_row(sizes: list[int], expected: int) -> None:
    rows = [storage.QuickDeletionCandidate(f"{i:032x}", i, size) for i, size in enumerate(sizes, 1)]

    batch = storage.take_deletion_batch(rows)

    assert batch == tuple(rows[:expected])
    assert len(batch) <= 500
    assert sum(row.stored_bytes for row in batch) <= 64 * 1024 * 1024


def test_should_keep_the_frozen_deletion_limits() -> None:
    assert storage.MAX_DELETE_ROWS == 500
    assert storage.MAX_DELETE_BYTES == 64 * 1024 * 1024
