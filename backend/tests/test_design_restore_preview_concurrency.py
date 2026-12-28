"""C6 S3a-2 preview on real file-backed WAL: no writer during C3, write-free busy, S2 cleanup honors the pin."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.config import AppConfig, QuickHistoryPolicy
from src.models.design_quick import DesignQuickReview, DesignQuickSnapshot
from src.services import design_comparison_service as comparison
from src.services import design_restore_preview_service as preview
from src.services.auth_service import create_access_token
from src.services.design_baseline_access_service import AdminArchiveScope
from src.services.design_snapshot_service import SnapshotError
from tests.quick_capture_helpers import (
    NOW,
    PROJECT,
    QuickDb,
    bookkeeping,
    current_encoded,
    execute,
    hold_writer,
    insert_rows,
    quick_db,
    release_writer,
    rename_form,
    rows,
    run_unit,
)

pytestmark = pytest.mark.integration


def _scope(session: Session) -> AdminArchiveScope:
    token = create_access_token(1, "synthetic-quick-admin", 0)
    return AdminArchiveScope(session, 1, "synthetic-quick-admin", AppConfig(), token, PROJECT)


def _preview(db: QuickDb, target: str) -> dict[str, Any]:
    with Session(db.engine) as session:
        return preview.preview_restore(_scope(session), target)


def _reviews(db: QuickDb) -> list[tuple[str, str]]:
    table = DesignQuickReview.__table__
    with db.engine.connect() as connection:
        return [tuple(row) for row in connection.execute(select(table.c.id, table.c.target_id))]


def _snapshot_ids(db: QuickDb) -> set[str]:
    table = DesignQuickSnapshot.__table__
    with db.engine.connect() as connection:
        return set(connection.execute(select(table.c.id).where(table.c.project_id == PROJECT)).scalars())


def test_should_compute_the_diff_while_another_connection_can_take_the_writer(
    raw_client: Any, quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    [target] = insert_rows(quick_db, [(current_encoded(quick_db), NOW)])
    rename_form(quick_db, "改后表单")
    compare = comparison.compare_design_records
    probes: list[str] = []

    def probing(*args: Any, **kwargs: Any) -> Any:
        with closing(sqlite3.connect(quick_db.path, timeout=0, isolation_level=None)) as probe:
            probe.execute("BEGIN IMMEDIATE")
            probes.append("writer acquired")
            probe.execute("ROLLBACK")
        return compare(*args, **kwargs)

    monkeypatch.setattr(comparison, "compare_design_records", probing)

    result = _preview(quick_db, target)

    assert probes == ["writer acquired"]
    assert _reviews(quick_db) == [(result["review"]["id"], target)]


def test_should_refuse_write_free_when_the_review_writer_is_busy(raw_client: Any, quick_db: QuickDb) -> None:
    [target] = insert_rows(quick_db, [(current_encoded(quick_db), NOW)])
    before = bookkeeping(quick_db), rows(quick_db)
    holder = hold_writer(quick_db.path)
    try:
        with pytest.raises(SnapshotError) as caught:
            _preview(quick_db, target)
    finally:
        release_writer(holder)

    assert (caught.value.code, caught.value.status_code) == ("BASELINE_BUSY", 409)
    assert caught.value.__context__ is None
    assert _reviews(quick_db) == [] and (bookkeeping(quick_db), rows(quick_db)) == before
    assert _preview(quick_db, target)["review"]["id"]


def test_should_keep_a_reviewed_target_through_an_s2_cleanup_unit(raw_client: Any, quick_db: QuickDb) -> None:
    encoded = current_encoded(quick_db)
    reviewed, unreviewed, latest = insert_rows(
        quick_db,
        [(encoded, NOW - timedelta(days=20)), (encoded, NOW - timedelta(days=19)), (encoded, NOW - timedelta(days=1))],
    )
    _preview(quick_db, reviewed)

    pinned = run_unit(quick_db, policy=QuickHistoryPolicy())

    assert _snapshot_ids(quick_db) == {reviewed, latest}
    assert unreviewed not in _snapshot_ids(quick_db) and pinned.deleted_rows == 1
    execute(quick_db, "DELETE FROM design_quick_review")
    released = run_unit(quick_db, policy=QuickHistoryPolicy())
    assert _snapshot_ids(quick_db) == {latest} and released.deleted_rows == 1
