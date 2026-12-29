"""C6 S3b-2b restore apply on real file-backed WAL: busy writer, preview during apply, apply during preview."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src import database
from src.services import design_baseline_state_service as baseline_state
from src.services import design_comparison_service as comparison
from src.services import design_restore_apply_service as apply
from src.services import design_restore_preview_service as preview
from src.services.design_snapshot_service import SnapshotError
from tests.quick_capture_helpers import hold_writer, open_quick_engine, release_writer
from tests.quick_history_helpers import configure_budgets
from tests.restore_apply_helpers import (
    ADMIN_2,
    PLENTY,
    REQUEST,
    drifted_review,
    receipts,
    review,
    run_apply,
    scope,
    seed,
    state,
    stored_review,
)

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _short_manual_slot_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(baseline_state, "MANUAL_SLOT_WAIT_SECONDS", 0.05)


@pytest.fixture
def wal_db(raw_client: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Engine, Path]]:
    path = tmp_path / "restore-apply.db"
    engine = open_quick_engine(path)
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA journal_mode=WAL").scalar_one() == "wal"
    monkeypatch.setattr(database, "get_engine", lambda: engine)
    database.init_db()
    seed(engine)
    configure_budgets(engine)
    monkeypatch.setattr(apply, "database_free_bytes", lambda _session: PLENTY)
    try:
        yield engine, path
    finally:
        engine.dispose()


def test_should_refuse_write_free_while_another_connection_holds_the_writer(wal_db: tuple[Engine, Path]) -> None:
    engine, path = wal_db
    target, pinned = drifted_review(engine)
    before = state(engine)
    holder = hold_writer(path)
    try:
        with pytest.raises(SnapshotError) as caught:
            run_apply(engine, target, pinned)
    finally:
        release_writer(holder)

    assert (caught.value.status_code, caught.value.code) == (409, "BASELINE_BUSY")
    assert caught.value.__context__ is None
    assert state(engine) == before
    assert run_apply(engine, target, pinned)["request_id"] == REQUEST


def test_should_hold_the_writer_and_refuse_a_preview_throughout_the_apply_dml(
    wal_db: tuple[Engine, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, path = wal_db
    target, pinned = drifted_review(engine)
    observed: list[str] = []
    park = apply._park

    def probing(connection: Any, *args: Any, **kwargs: Any) -> None:
        park(connection, *args, **kwargs)
        with closing(sqlite3.connect(path, timeout=0, isolation_level=None)) as probe:
            try:
                probe.execute("BEGIN IMMEDIATE")
                observed.append("writer acquired")
            except sqlite3.OperationalError:
                observed.append("writer busy")
        with Session(engine) as session:
            try:
                preview.preview_restore(scope(session, ADMIN_2), target)
            except SnapshotError as exc:
                observed.append(exc.code)

    monkeypatch.setattr(apply, "_park", probing)

    receipt = run_apply(engine, target, pinned)

    assert observed == ["writer busy", "BASELINE_BUSY"]
    assert receipt["request_id"] == REQUEST
    assert [row["request_id"] for row in receipts(engine)] == [REQUEST]


def test_should_refuse_an_apply_during_a_preview_and_still_pin_that_review(
    wal_db: tuple[Engine, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, _path = wal_db
    target, pinned = drifted_review(engine)
    outcomes: list[str] = []
    compare = comparison.compare_design_records

    def interleaved(*args: Any, **kwargs: Any) -> Any:
        try:
            run_apply(engine, target, pinned)
        except SnapshotError as exc:
            outcomes.append(exc.code)
        return compare(*args, **kwargs)

    monkeypatch.setattr(comparison, "compare_design_records", interleaved)

    second = review(engine, target, ADMIN_2)

    assert outcomes == ["BASELINE_BUSY"]
    assert stored_review(engine, second["id"])["consumed_at"] is None
    assert stored_review(engine, pinned["id"])["consumed_at"] is None
    assert receipts(engine) == []
