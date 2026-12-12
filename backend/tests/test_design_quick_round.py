"""Automatic quick rounds visit every project once, isolate failures and record a best-effort round row."""

from __future__ import annotations

import itertools
import logging
import threading
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

import src.config as cfg
from src.config import QuickHistoryPolicy
from src.models.design_quick import DesignQuickStatus
from src.models.project import Project
from src.services import design_quick_round_service as rounds
from src.services.design_quick_capture_service import QuickUnitResult
from src.services.design_snapshot_service import SnapshotError
from tests.quick_capture_helpers import BARE, NOW, PLENTY, PROJECT, RECYCLED, UNOWNED, QuickDb, quick_db, status

pytestmark = pytest.mark.integration
SEEDED = [PROJECT, RECYCLED, UNOWNED, BARE]


class FakeUnits:
    """Records each unit call; optional per-project result, exception or side effect."""

    def __init__(
        self,
        results: dict[int, QuickUnitResult] | None = None,
        errors: dict[int, Exception] | None = None,
        on_call: Callable[[int], None] | None = None,
    ) -> None:
        self.results = results or {}
        self.errors = errors or {}
        self.on_call = on_call
        self.calls: list[int] = []
        self.options: list[dict[str, Any]] = []

    def __call__(self, project_id: int, **options: Any) -> QuickUnitResult:
        self.calls.append(project_id)
        self.options.append(options)
        if self.on_call is not None:
            self.on_call(project_id)
        if project_id in self.errors:
            raise self.errors[project_id]
        return self.results.get(project_id, QuickUnitResult(project_id, capture_status="unchanged", persisted=True))


def _round(db: QuickDb, *, session_class: type[Session] = Session, **options: Any) -> rounds.QuickRoundResult:
    options.setdefault("policy_loader", QuickHistoryPolicy)
    options.setdefault("now", lambda: NOW)
    options.setdefault("free_bytes", lambda _session: PLENTY)
    return rounds.run_quick_round(session_factory=lambda: session_class(db.engine), **options)


def _round_row(db: QuickDb) -> dict[str, Any] | None:
    table = DesignQuickStatus.__table__
    with db.engine.connect() as connection:
        row = connection.execute(select(table).where(table.c.key == "round")).mappings().one_or_none()
    return dict(row) if row is not None else None


def _status_rows(db: QuickDb) -> int:
    with db.engine.connect() as connection:
        return connection.execute(select(func.count()).select_from(DesignQuickStatus.__table__)).scalar_one()


def _add_projects(db: QuickDb, ids: range) -> None:
    with db.engine.begin() as connection:
        connection.execute(
            insert(Project.__table__),
            [{"id": project_id, "name": f"批量项目{project_id}", "version": "1", "owner_id": 2} for project_id in ids],
        )


def _count_pages(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, ...]]:
    """Record every project page the round reads."""
    pages: list[tuple[int, ...]] = []
    real_page = rounds._project_page

    def counted(*args: Any) -> list[int]:
        page = real_page(*args)
        pages.append(tuple(page))
        return page

    monkeypatch.setattr(rounds, "_project_page", counted)
    return pages


def _round_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.name == rounds.__name__]


def _assert_codes_only(records: list[logging.LogRecord]) -> None:
    """Round logs carry IDs, types and codes; never an exception message or traceback."""
    assert records
    assert all("synthetic" not in record.getMessage() and record.exc_info is None for record in records)


@pytest.fixture
def policy_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    """A private config file; the shared ``get_config`` cache is cleared on both sides of the test."""
    path = tmp_path / "config.yaml"
    monkeypatch.setattr(cfg, "CONFIG_FILE", path)
    cfg.get_config.cache_clear()
    yield path
    cfg.get_config.cache_clear()


def _write_age_rule(path: Path, *, enabled: bool, days: int) -> None:
    rule = f"{{enabled: {str(enabled).lower()}, days: {days}}}"
    path.write_text(f"design_history:\n  quick:\n    age: {rule}\n", encoding="utf-8")


def _default_round(db: QuickDb, units: FakeUnits) -> rounds.QuickRoundResult:
    return rounds.run_quick_round(session_factory=lambda: Session(db.engine), now=lambda: NOW, unit=units)


def test_should_apply_the_saved_policy_file_even_when_the_cached_config_is_stale(
    quick_db: QuickDb, policy_file: Path
) -> None:
    _write_age_rule(policy_file, enabled=True, days=7)
    assert cfg.get_config().design_history.quick.age.enabled is True
    _write_age_rule(policy_file, enabled=False, days=30)  # P2: the cache never learns about this save
    units = FakeUnits()

    _default_round(quick_db, units)

    assert {options["policy"].age.model_dump_json() for options in units.options} == {'{"enabled":false,"days":30}'}


def test_should_fail_closed_when_the_policy_file_cannot_be_loaded(quick_db: QuickDb, policy_file: Path) -> None:
    policy_file.write_text("design_history:\n  quick:\n    age: {enabled: maybe}\n", encoding="utf-8")
    units = FakeUnits()

    result = _default_round(quick_db, units)

    assert (units.calls, result.status, _round_row(quick_db)["round_status"]) == (
        [],
        "failed_internal",
        "failed_internal",
    )


def test_should_visit_every_project_once_and_record_a_completed_round(quick_db: QuickDb) -> None:
    result = _round(quick_db)

    assert (result.status, result.units, result.captured, result.failed, result.persisted) == (
        "completed",
        4,
        2,
        0,
        True,
    )
    assert {project_id: status(quick_db, project_id)["capture_status"] for project_id in SEEDED} == {
        PROJECT: "captured",
        RECYCLED: "skipped_recycled",
        UNOWNED: "skipped_unowned",
        BARE: "captured",
    }
    row = _round_row(quick_db)
    assert (row["round_status"], row["checked_at"], row["project_id"], row["last_capture_seq"]) == (
        "completed",
        NOW,
        None,
        0,
    )
    assert (row["capture_status"], row["cleanup_status"]) == (None, None)


def test_should_update_one_round_row_on_later_rounds(quick_db: QuickDb) -> None:
    _round(quick_db)
    rows_after_first = _status_rows(quick_db)

    later = _round(quick_db, now=lambda: NOW + timedelta(minutes=5))

    assert (later.status, later.units, later.captured) == ("completed", 4, 0)
    assert _status_rows(quick_db) == rows_after_first
    assert _round_row(quick_db)["checked_at"] == NOW + timedelta(minutes=5)


def test_should_page_projects_by_keyset_in_ascending_order(quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch) -> None:
    _add_projects(quick_db, range(100, 301))
    pages = _count_pages(monkeypatch)
    units = FakeUnits()

    result = _round(quick_db, unit=units)

    assert units.calls == sorted(SEEDED + list(range(100, 301)))
    assert [len(page) for page in pages] == [100, 100, 5]
    assert (result.status, result.units) == ("completed", 205)


def test_should_not_visit_a_project_deleted_before_its_page(quick_db: QuickDb) -> None:
    def purge_bare(project_id: int) -> None:
        if project_id == PROJECT:
            with quick_db.engine.begin() as connection:
                connection.execute(Project.__table__.delete().where(Project.__table__.c.id == BARE))

    units = FakeUnits(on_call=purge_bare)

    result = _round(quick_db, unit=units, page_size=1)

    assert units.calls == [PROJECT, RECYCLED, UNOWNED]
    assert result.status == "completed"


def test_should_stop_between_projects(quick_db: QuickDb) -> None:
    stop = threading.Event()
    units = FakeUnits(on_call=lambda project_id: stop.set() if project_id == RECYCLED else None)

    result = _round(quick_db, unit=units, stop=stop)

    assert units.calls == [PROJECT, RECYCLED]
    assert (result.status, result.units) == ("stopped", 2)


def test_should_not_visit_any_project_once_stop_is_set(quick_db: QuickDb) -> None:
    stop = threading.Event()
    stop.set()
    units = FakeUnits()

    result = _round(quick_db, unit=units, stop=stop)

    assert (units.calls, result.status, result.units) == ([], "stopped", 0)


@pytest.mark.parametrize(
    "outcome",
    [
        QuickUnitResult(max(SEEDED), stopped=True),
        QuickUnitResult(max(SEEDED), capture_status="failed_storage"),
        QuickUnitResult(max(SEEDED), capture_status="captured", persisted=True),
    ],
    ids=["interrupted", "record-suppressed", "finished"],
)
def test_should_record_stopped_when_stop_arrives_during_the_last_unit(
    quick_db: QuickDb, outcome: QuickUnitResult
) -> None:
    stop = threading.Event()
    last = max(SEEDED)
    units = FakeUnits(results={last: outcome}, on_call=lambda project_id: stop.set() if project_id == last else None)

    result = _round(quick_db, unit=units, stop=stop)

    assert (units.calls, result.status, _round_row(quick_db)["round_status"]) == (SEEDED, "stopped", "stopped")


def test_should_not_read_another_page_once_stop_is_set(quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch) -> None:
    pages = _count_pages(monkeypatch)
    stop = threading.Event()
    units = FakeUnits(on_call=lambda project_id: stop.set() if project_id == max(SEEDED) else None)

    result = _round(quick_db, unit=units, stop=stop, page_size=len(SEEDED))

    assert (pages, result.status) == ([tuple(SEEDED)], "stopped")


def test_should_isolate_a_failing_project_and_finish_the_round(
    quick_db: QuickDb, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger=rounds.__name__)
    units = FakeUnits(errors={RECYCLED: SnapshotError("synthetic", "SNAPSHOT_INVALID", 422)})

    result = _round(quick_db, unit=units)

    assert units.calls == SEEDED
    assert (result.status, result.units, result.failed) == ("completed", 4, 1)
    messages = [record.getMessage() for record in _round_records(caplog)]
    assert any(
        f"project_id={RECYCLED}" in message
        and "exception=SnapshotError" in message
        and "code=SNAPSHOT_INVALID" in message
        for message in messages
    )
    _assert_codes_only(_round_records(caplog))


@pytest.mark.parametrize("broken", ["policy", "enumeration"])
def test_should_record_failed_internal_when_the_round_cannot_start_or_enumerate(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, broken: str
) -> None:
    caplog.set_level(logging.WARNING, logger=rounds.__name__)

    def fail(*_args: Any) -> Any:
        raise RuntimeError("synthetic")

    options: dict[str, Any] = {}
    if broken == "policy":
        options["policy_loader"] = fail
    else:
        monkeypatch.setattr(rounds, "_project_page", fail)
    units = FakeUnits()

    result = _round(quick_db, unit=units, **options)

    assert (units.calls, result.status, result.persisted) == ([], "failed_internal", True)
    assert _round_row(quick_db)["round_status"] == "failed_internal"
    assert any("exception=RuntimeError" in record.getMessage() for record in _round_records(caplog))
    _assert_codes_only(_round_records(caplog))


def test_should_load_the_policy_once_and_hand_it_to_every_unit(quick_db: QuickDb) -> None:
    policy = QuickHistoryPolicy()
    loads: list[QuickHistoryPolicy] = []

    def loader() -> QuickHistoryPolicy:
        loads.append(policy)
        return policy

    units = FakeUnits()

    _round(quick_db, unit=units, policy_loader=loader)

    assert len(loads) == 1
    assert all(options["policy"] is policy for options in units.options)


def test_should_hand_each_unit_the_stop_event_and_test_seams(quick_db: QuickDb) -> None:
    stop = threading.Event()
    probe = lambda _session: PLENTY  # noqa: E731 - identity is what the assertion checks
    units = FakeUnits()

    _round(quick_db, unit=units, stop=stop, free_bytes=probe)

    assert all(options["stop"] is stop and options["free_bytes"] is probe for options in units.options)


def test_should_give_each_unit_a_fresh_clock_value(quick_db: QuickDb) -> None:
    ticks = (NOW + timedelta(seconds=second) for second in itertools.count())

    _round(quick_db, now=lambda: next(ticks))

    checked = [status(quick_db, project_id)["checked_at"] for project_id in SEEDED]
    assert checked == [NOW + timedelta(seconds=second) for second in range(4)]
    assert _round_row(quick_db)["checked_at"] == NOW + timedelta(seconds=4)


def test_should_total_unit_outcomes(quick_db: QuickDb) -> None:
    units = FakeUnits(
        results={
            PROJECT: QuickUnitResult(PROJECT, capture_status="captured", deleted_rows=2, deleted_bytes=30),
            RECYCLED: QuickUnitResult(RECYCLED, capture_status="skipped_busy"),
            UNOWNED: QuickUnitResult(UNOWNED, capture_status="failed_storage"),
            BARE: QuickUnitResult(BARE, capture_status="deadline_exceeded", deleted_rows=1, deleted_bytes=5),
        }
    )

    result = _round(quick_db, unit=units)

    assert (result.units, result.captured, result.busy, result.failed) == (4, 1, 1, 2)
    assert (result.deleted_rows, result.deleted_bytes) == (3, 35)


_CLEANUP_FAULT = QuickUnitResult(BARE, capture_status="unchanged", cleanup_reason="cleanup_failed", persisted=True)
# A cached failure whose cleanup also fails carries both causes; it is still one failed unit.
_FAILURE_WITH_CLEANUP_FAULT = QuickUnitResult(BARE, capture_status="failed_storage", cleanup_reason="cleanup_failed")


@pytest.mark.parametrize(
    ("outcome", "failed"),
    [
        *((QuickUnitResult(BARE, capture_status=code), 1) for code in ("deadline_exceeded", "failed_limit")),
        *((QuickUnitResult(BARE, capture_status=code), 1) for code in ("failed_invalid", "failed_storage")),
        (QuickUnitResult(BARE, capture_status="failed_internal"), 1),
        (_CLEANUP_FAULT, 1),
        pytest.param(_FAILURE_WITH_CLEANUP_FAULT, 1, id="failed_storage+cleanup_failed-1"),
        *((QuickUnitResult(BARE, capture_status=code), 0) for code in ("captured", "unchanged", "checked")),
        *((QuickUnitResult(BARE, capture_status=code), 0) for code in ("skipped_busy", "skipped_changed")),
        *((QuickUnitResult(BARE, capture_status=code), 0) for code in ("skipped_recycled", "skipped_unowned")),
    ],
    ids=lambda value: (value.cleanup_reason or value.capture_status) if isinstance(value, QuickUnitResult) else None,
)
def test_should_count_failure_codes_and_cleanup_faults_as_failed_units(
    quick_db: QuickDb, outcome: QuickUnitResult, failed: int
) -> None:
    result = _round(quick_db, unit=FakeUnits(results={BARE: outcome}))

    assert result.failed == failed


def test_should_log_a_round_whose_only_event_is_a_cleanup_fault_at_info(
    quick_db: QuickDb, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger=rounds.__name__)

    _round(quick_db, unit=FakeUnits(results={BARE: _CLEANUP_FAULT}))

    assert [record.levelno for record in _round_records(caplog)] == [logging.INFO]


def test_should_report_an_unwritable_round_row_without_raising(
    quick_db: QuickDb, caplog: pytest.LogCaptureFixture
) -> None:
    class BrokenCommit(Session):
        def commit(self) -> None:
            raise RuntimeError("synthetic")

    caplog.set_level(logging.DEBUG, logger=rounds.__name__)

    result = _round(quick_db, unit=FakeUnits(), session_class=BrokenCommit)

    assert (result.status, result.persisted) == ("completed", False)
    assert _round_row(quick_db) is None
    records = _round_records(caplog)
    assert any("round status not recorded" in record.getMessage() for record in records)
    summary = [record.levelno for record in records if record.getMessage().startswith("Quick history round status=")]
    assert summary == [logging.INFO]  # an unrecorded round is never quiet
    _assert_codes_only(records)


def test_should_log_quiet_rounds_at_debug_and_eventful_rounds_at_info(
    quick_db: QuickDb, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger=rounds.__name__)

    _round(quick_db)
    eventful = {record.levelno for record in caplog.records if record.name == rounds.__name__}
    caplog.clear()
    _round(quick_db, now=lambda: NOW + timedelta(minutes=5))
    quiet = {record.levelno for record in caplog.records if record.name == rounds.__name__}

    assert (eventful, quiet) == ({logging.INFO}, {logging.DEBUG})
