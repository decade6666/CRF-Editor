"""Normal-suite checks for F2 observation validity, not performance measurements."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
import hashlib
import json
from pathlib import Path
import queue
import sqlite3
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from sqlalchemy.orm import Session

from tests import test_design_quick_scale as scale


@pytest.mark.integration
def test_should_start_the_competing_write_before_releasing_the_measured_writer(tmp_path: Path) -> None:
    engine = scale._engine(tmp_path / "probe-handshake.db")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE f2_probe(id INTEGER PRIMARY KEY,value INTEGER NOT NULL)")
            connection.exec_driver_sql("INSERT INTO f2_probe VALUES(1,0)")
        with scale._WriterSession(engine, tmp_path / "probe-handshake.db") as session:
            session.begin_measured()
            try:
                assert session.probe.ready.is_set()
                assert session.probe.thread.is_alive()
                assert "wait_seconds" not in session.probe.result
            finally:
                session.commit()
                measured = session.measurements()
            assert measured["probe"]["sqlite_busy"] is False
            assert "error_type" not in measured["probe"]
            assert 0 <= measured["probe"]["handshake_seconds"] <= measured["writer_hold_seconds"]
    finally:
        engine.dispose()


@pytest.mark.unit
def test_should_sample_on_deadlines_even_while_phase_commands_keep_arriving(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [0.0]
    samples: list[float] = []

    class Commands:
        def get(self, timeout: float) -> tuple[str, str | None]:
            now[0] += 0.004
            return ("stop", None) if now[0] >= 0.2 else ("phase", "strip")

    class Observations:
        def sample(self) -> None:
            samples.append(now[0])

        def result(self) -> dict[str, Any]:
            return {}

    monkeypatch.setattr(scale, "time", SimpleNamespace(perf_counter=lambda: now[0]))
    monkeypatch.setattr(scale, "_Samples", lambda *_args: Observations())
    scale._sampling_worker(
        Path("/unused"), 0, Commands(), SimpleNamespace(put=lambda _: None), SimpleNamespace(set=lambda: None)
    )

    assert max(after - before for before, after in zip(samples, samples[1:])) < 0.02


@pytest.mark.unit
@pytest.mark.parametrize("errors,gap", [(["OSError"], 0.01), ([], 0.100001)])
def test_should_refuse_invalid_observation_for_any_recorded_operation(errors: list[str], gap: float) -> None:
    report: dict[str, Any] = {"operations": {}}
    result = {"sampler_errors": errors, "actual_max_sample_gap_seconds": gap}

    with pytest.raises(AssertionError, match="F2 invalid"):
        scale._record_operation(report, "baseline-or-history", lambda: result, lambda _: [])


@pytest.mark.unit
def test_should_accept_the_exact_observation_interval_bound() -> None:
    report: dict[str, Any] = {"operations": {}}
    result = {"sampler_errors": [], "actual_max_sample_gap_seconds": 0.1}

    scale._record_operation(report, "baseline", lambda: result, lambda _: [])

    assert report["operations"]["baseline"] is result


@pytest.mark.unit
@pytest.mark.parametrize(
    "hold,wait,busy,stopped",
    [(4.999, 4.999, False, False), (5.0, 0.0, False, True), (0.0, 5.0, False, True), (0.0, 0.1, True, True)],
)
def test_should_keep_writer_and_probe_stops_at_five_seconds(
    hold: float, wait: float, busy: bool, stopped: bool
) -> None:
    result = {"writer_hold_seconds": hold, "probe": {"wait_seconds": wait, "sqlite_busy": busy}}

    reasons = scale._stop_for_writer(result)

    assert bool(reasons) is stopped


@pytest.mark.unit
@pytest.mark.parametrize(
    "seconds,peak,error,stopped",
    [(4.999, 150, None, False), (5.0, 150, None, True), (0.0, 151, None, True), (0.0, 0, "ExportError", True)],
)
def test_should_keep_export_time_failure_and_incremental_space_stops(
    seconds: float, peak: int, error: str | None, stopped: bool
) -> None:
    baseline = {"seconds": 0.0, "error_type": None, "peak_volume_free_delta_by_device": {"device": 1000}}
    history = {"seconds": seconds, "error_type": error, "peak_volume_free_delta_by_device": {"device": 1000 + peak}}

    reasons = scale._stop_for_export(baseline, history, 100)

    assert bool(reasons) is stopped


@pytest.mark.unit
@pytest.mark.parametrize("phase", ["connect", "pragma", "update", "commit"])
def test_should_record_nonbusy_probe_errors_without_publishing_a_clean_outcome(
    monkeypatch: pytest.MonkeyPatch, phase: str
) -> None:
    connection = MagicMock()
    connection.__enter__.return_value = connection
    error = sqlite3.OperationalError("disk I/O error")
    connect = MagicMock(return_value=connection)
    if phase == "connect":
        connect.side_effect = error
    elif phase == "commit":
        connection.commit.side_effect = error
    else:
        connection.execute.side_effect = [error] if phase == "pragma" else [None, error]
    monkeypatch.setattr(scale.sqlite3, "connect", connect)
    probe = scale._Probe(Path("/unused/probe.db"))

    probe._run()

    assert probe.result["error_type"] == "OperationalError"
    assert "sqlite_busy" not in probe.result
    assert probe.result["wait_seconds"] >= 0


@pytest.mark.unit
def test_should_refuse_a_failed_probe_instead_of_passing_the_writer_gate() -> None:
    result = {
        "writer_hold_seconds": 0.1,
        "probe": {"wait_seconds": 0.1, "sqlite_busy": False, "error_type": "OperationalError"},
    }

    with pytest.raises(AssertionError, match="F2 invalid.*probe"):
        scale._stop_for_writer(result)


@pytest.mark.unit
def test_should_keep_a_measured_stop_even_when_the_probe_is_also_invalid() -> None:
    result = {
        "writer_hold_seconds": 5.0,
        "probe": {"wait_seconds": 0.1, "error_type": "OperationalError"},
    }

    assert "writer hold >=5s" in scale._stop_for_writer(result)


@pytest.mark.unit
def test_should_sample_on_deadlines_while_the_command_queue_is_idle(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [0.0]
    samples: list[float] = []

    class Commands:
        def get(self, timeout: float) -> tuple[str, None]:
            now[0] += timeout
            if now[0] >= 0.05:
                return "stop", None
            raise queue.Empty

    class Observations:
        def sample(self) -> None:
            samples.append(now[0])

        def result(self) -> dict[str, Any]:
            return {}

    monkeypatch.setattr(scale, "time", SimpleNamespace(perf_counter=lambda: now[0]))
    monkeypatch.setattr(scale, "_Samples", lambda *_args: Observations())

    scale._sampling_worker(
        Path("/unused"), 0, Commands(), SimpleNamespace(put=lambda _: None), SimpleNamespace(set=lambda: None)
    )

    assert len(samples) >= 5
    assert max(after - before for before, after in zip(samples, samples[1:])) <= 0.010001


def _export_observation(**changes: Any) -> dict[str, Any]:
    return {
        "seconds": 0.1,
        "error_type": None,
        "sampler_errors": [],
        "actual_max_sample_gap_seconds": 0.01,
        "peak_volume_free_delta_by_device": {"device": 1000},
        **changes,
    }


@pytest.mark.unit
@pytest.mark.parametrize("changes", [{"sampler_errors": ["OSError"]}, {"actual_max_sample_gap_seconds": 0.11}])
def test_should_refuse_invalid_export_baselines_before_starting_history(changes: dict[str, Any]) -> None:
    history = MagicMock()
    report: dict[str, Any] = {"operations": {}}

    with pytest.raises(AssertionError, match="F2 invalid"):
        scale._record_export_pair(report, "full", 100, 100, lambda: _export_observation(**changes), history)

    history.assert_not_called()


@pytest.mark.unit
def test_should_stop_after_a_baseline_export_failure_without_starting_history() -> None:
    history = MagicMock()
    report: dict[str, Any] = {"operations": {}}

    with pytest.raises(pytest.fail.Exception, match="F2 STOP: export failure"):
        scale._record_export_pair(
            report, "user", 100, 100, lambda: _export_observation(error_type="ExportError"), history
        )

    history.assert_not_called()
    assert report["stop"]["operation"] == "user-baseline"


@pytest.mark.unit
@pytest.mark.parametrize("kind", ["full", "user", "project"])
def test_should_pair_each_history_export_with_its_own_kind_baseline(kind: str) -> None:
    before = _export_observation(seconds=10.0)
    after = _export_observation(seconds=11.0)
    report: dict[str, Any] = {"operations": {"other-kind-baseline": _export_observation(seconds=1.0)}}

    scale._record_export_pair(report, kind, 100, 100, lambda: before, lambda: after)

    assert report["operations"][f"{kind}-baseline"] is before
    assert report["operations"][f"{kind}-history"] is after
    assert after["time_increment_seconds"] == 1.0
    assert before["peak_over_baseline_live_db_ratio"] == 10.0


@pytest.mark.unit
def test_should_stop_for_a_baseline_export_error_in_the_paired_stop_classifier() -> None:
    before = _export_observation(error_type="ExportError")
    after = _export_observation()

    assert "export failure" in scale._stop_for_export(before, after, 100)


@pytest.mark.unit
@pytest.mark.parametrize("positive,stopped", [(150, False), (151, True)])
def test_should_sum_positive_device_increments_without_offsetting_them_by_negative_ones(
    positive: int, stopped: bool
) -> None:
    before = _export_observation(peak_volume_free_delta_by_device={"a": 1000, "b": 1000})
    after = _export_observation(peak_volume_free_delta_by_device={"a": 1000 + positive, "b": 0})

    reasons = scale._stop_for_export(before, after, 100)

    assert bool(reasons) is stopped


def _scratch_source(path: Path, *, product_rows: int = 40, private_name: str | None = None) -> Path:
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE TABLE project(id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
        connection.execute("CREATE INDEX ix_project_name ON project(name)")
        connection.executemany(
            "INSERT INTO project(name) VALUES (?)", [(f"product-{index:04d}" * 8,) for index in range(product_rows)]
        )
        if private_name is not None:
            connection.execute(f'CREATE TABLE "{private_name}"(id INTEGER PRIMARY KEY, payload BLOB NOT NULL)')
            connection.executemany(
                f'INSERT INTO "{private_name}"(payload) VALUES (?)', [(bytes(64 * 1024),) for _ in range(32)]
            )
        connection.commit()
    return path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _seeded_source(root: Path, private_rows: int) -> Path:
    source = root / "history.db"
    engine = scale._engine(source)
    try:
        scale._seed_product(engine)
        encoded, _codec = scale._codec_profile(engine, 250_000)
        with Session(engine) as session:
            revision = scale.read_design_revision(session, 2)
            session.rollback()
            scale.begin_snapshot(session, write=True)
            for _ in range(private_rows):
                scale.insert_quick_snapshot(session, 2, encoded, "scheduled", source_revision=revision)
            session.commit()
        scale._checkpoint(engine)
    finally:
        engine.dispose()
    return source


def _export_all_kinds(root: Path, source: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}
    try:
        for kind in ("full", "user", "project"):
            results[kind] = scale._export_component(root, source, kind, monkeypatch, guest_cold=True)
    finally:
        for result in results.values():
            if result["retained_output"]:
                for suffix in ("", "-wal", "-shm", "-journal"):
                    Path(result["retained_output"] + suffix).unlink(missing_ok=True)
    return results


@pytest.mark.unit
def test_should_count_only_schema_and_planned_product_table_pages_in_the_export_read_floor(tmp_path: Path) -> None:
    plain = _scratch_source(tmp_path / "plain.db")
    private = _scratch_source(tmp_path / "private.db", private_name="DESIGN_QUICK_SNAPSHOT")
    larger = _scratch_source(tmp_path / "larger.db", product_rows=400)
    digest = _sha256(private)

    floors = {path.stem: scale._product_read_floor(path) for path in (plain, private, larger)}

    measured = floors["private"]
    assert measured["basis"] == "product-read-floor"
    assert set(measured["table_bytes"]) == {"project"}
    assert measured["floor_bytes"] == measured["schema_bytes"] + measured["table_bytes"]["project"]
    assert measured["floor_bytes"] >= measured["page_size"] * (1 + len(measured["table_bytes"]))
    assert measured["floor_bytes"] == floors["plain"]["floor_bytes"]
    assert measured["floor_bytes"] * 10 < measured["source_bytes"] == private.stat().st_size
    assert measured["info_product_index_bytes"] > 0
    assert floors["larger"]["floor_bytes"] > floors["plain"]["floor_bytes"]
    assert _sha256(private) == digest


@pytest.mark.unit
@pytest.mark.parametrize("case", ["not-a-database", "wrong-schema-stat-name", "no-product-table"])
def test_should_refuse_an_unmeasurable_export_read_floor_before_the_operation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    source = tmp_path / "source.db"
    if case == "not-a-database":
        source.write_bytes(b"not a sqlite database" * 256)
    elif case == "wrong-schema-stat-name":
        _scratch_source(source)
        monkeypatch.setattr(scale, "_SCHEMA_STAT_NAME", "sqlite_master")
    else:
        with closing(sqlite3.connect(source)) as connection:
            connection.execute("CREATE TABLE design_quick_snapshot(id INTEGER PRIMARY KEY, payload BLOB)")
            connection.commit()

    with pytest.raises(pytest.fail.Exception, match="F2 invalid export read floor"):
        scale._product_read_floor(source)


@pytest.mark.integration
def test_should_pass_the_product_read_floor_as_each_export_cold_expectation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _seeded_source(tmp_path, private_rows=8)
    floor = scale._product_read_floor(source)["floor_bytes"]
    captured: list[int] = []

    @contextmanager
    def observe(_root: Path, _source: Path, expected: int, *, enabled: bool) -> Iterator[dict[str, Any]]:
        assert enabled is True
        captured.append(expected)
        yield {"status": "prepared"}

    monkeypatch.setattr(scale.cold, "observe_operation", observe)

    results = _export_all_kinds(tmp_path, source, monkeypatch)

    assert captured == [floor] * 3
    assert 0 < floor < source.stat().st_size
    for result in results.values():
        assert result["error_type"] is None
        assert result["cold_expectation"]["basis"] == "product-read-floor"
        assert result["cold_expectation"]["floor_bytes"] == floor


@pytest.mark.integration
def test_should_validate_real_guest_cold_product_exports_against_the_read_floor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, record_property: Callable[[str, Any], None]
) -> None:
    source = _seeded_source(tmp_path, private_rows=24)
    device = scale.cold.block_device(tmp_path)
    if device["status"] != "valid":
        with pytest.raises(AssertionError, match="F2 invalid cold preparation"):
            scale._export_component(tmp_path, source, "full", monkeypatch, guest_cold=True)
        record_property("kernel_io_evidence", json.dumps({"device": device}))
        return

    results = _export_all_kinds(tmp_path, source, monkeypatch)

    size = source.stat().st_size
    for result in results.values():
        observation, floor = result["cold"], result["cold_expectation"]["floor_bytes"]
        assert result["error_type"] is None
        assert observation["status"] == "valid", observation
        assert observation["process_read_bytes"] * 10 >= floor * 9
        assert observation["device_read_bytes"] >= observation["process_read_bytes"]
        assert observation["process_read_bytes"] * 10 < size * 9
    record_property("kernel_io_evidence", json.dumps({kind: result["cold"] for kind, result in results.items()}))
