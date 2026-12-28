"""C8 K2: finish a rollback that died inside or after its database transaction."""

from __future__ import annotations

import hashlib
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest

import src.services.system_recovery_control as recovery_control_module
import src.services.system_recovery_rollback_proof as proof_module
import src.services.system_recovery_service as recovery_service_module
import src.services.system_recovery_storage as storage_module
import tests.test_system_recovery_switch as switch_tests
from src.services.system_recovery_errors import SystemRecoveryError
from src.services.system_recovery_service import resume_incomplete_recovery
from tests.recovery_storage_helpers import read_sqlite
from tests.test_system_recovery_crash_files import (
    _apply,
    _child,
    _identity,
    _kill_after_switch,
    _kill_in_activation,
    _ready,
)
from tests.test_system_recovery_switch import _close_case, _prepare_service_case, _startup_context

pytestmark = pytest.mark.integration

SUFFIXES = ("", "-wal", "-shm", "-journal")
JOURNAL_MAGIC = bytes.fromhex("d9d505f920a163d7")


def _build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str) -> SimpleNamespace:
    monkeypatch.setattr(
        recovery_control_module, "current_process_instance_id", recovery_control_module.current_process_instance_id
    )
    config, _current, _source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    writer = sqlite3.connect(config.db_path, isolation_level=None)
    try:
        if mode == "wal":
            assert writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        writer.execute("UPDATE user SET username=username WHERE id=1")
    finally:
        writer.close()
    return SimpleNamespace(
        config=config,
        snapshot=snapshot,
        session=session,
        control=control,
        service=service,
        request_id=request_id,
        actor=actor,
        proof=proof,
        mode=mode,
        live=Path(config.db_path),
    )


@pytest.fixture(params=["delete", "wal"])
def case(request, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    built = _build(tmp_path, monkeypatch, request.param)
    try:
        yield built
    finally:
        _close_case(built.session, built.control)


def _remove_projects(monkeypatch: pytest.MonkeyPatch) -> None:
    """Seed the live installation without any project; the restore source keeps its two."""
    real_seed = switch_tests.seed_business_database
    seen: list[int] = []

    def seed(config: Any, **kwargs: Any) -> Any:
        fixture = real_seed(config, **kwargs)
        seen.append(1)
        if len(seen) == 1:
            connection = sqlite3.connect(config.db_path, isolation_level=None)
            try:
                connection.execute("PRAGMA foreign_keys=OFF")
                triggers = connection.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger'").fetchall()
                for name, _sql in triggers:
                    connection.execute(f'DROP TRIGGER "{name}"')
                project_tables = [
                    table
                    for (table,) in connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                    if table not in {"user", "organization_preset", "design_quick_safety_state"}
                ]
                for table in project_tables:
                    connection.execute(f'DELETE FROM "{table}"')
                connection.execute(
                    "UPDATE design_quick_safety_state SET "
                    + ", ".join(f'"{name}"=0' for name in _usage_columns(connection))
                ) if _usage_columns(connection) else None
                for _name, sql in triggers:
                    connection.execute(sql)
                assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
            finally:
                connection.close()
        return fixture

    monkeypatch.setattr(switch_tests, "seed_business_database", seed)


def _usage_columns(connection: sqlite3.Connection) -> list[str]:
    names = [row[1] for row in connection.execute("PRAGMA table_info(design_quick_safety_state)")]
    return [name for name in names if "usage" in name or "total" in name]


def _resume(case: SimpleNamespace, letter: str) -> Any:
    _identity(letter)
    return resume_incomplete_recovery(
        _startup_context(case.config), callbacks=case.service._callbacks, process_instance_id=letter * 32
    )


def _dump(path: Path) -> dict[str, list[Any]]:
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        tables = [row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        return {
            table: connection.execute(f'SELECT rowid, * FROM "{table}" ORDER BY rowid').fetchall() for table in tables
        }
    finally:
        connection.close()


def _files(live: Path) -> dict[str, bytes]:
    return {suffix: Path(f"{live}{suffix}").read_bytes() for suffix in SUFFIXES if Path(f"{live}{suffix}").exists()}


def _scratch(case: SimpleNamespace) -> list[Path]:
    root = Path(case.config.system_backup_root) / "recovery" / "scratch"
    return sorted(root.iterdir()) if root.exists() else []


def _die_before_the_switch(case: SimpleNamespace) -> None:
    """Fence committed, the live database never moved."""
    recovery_service_module.SystemRecoveryService._write_activation_intent = lambda *_a, **_k: os._exit(9)
    _apply(case)


def _die_after_the_switch(case: SimpleNamespace) -> None:
    _kill_after_switch()
    _apply(case)


def _die_before_the_first_rename(case: SimpleNamespace) -> None:
    """``db-main-park`` is recorded but the live database is never renamed."""
    storage_module.rename_durable = _exit_on_live_rename(case.live)
    _apply(case)


def _exit_on_live_rename(live: Path) -> Callable[..., None]:
    real = storage_module.rename_durable

    def run(source: Any, target: Any, *args: Any, **kwargs: Any) -> None:
        if Path(source) == live:
            os._exit(9)
        real(source, target, *args, **kwargs)

    return run


def _die_before_activating_the_target(case: SimpleNamespace) -> None:
    """``db-main-activate`` is recorded, the live database is parked and nothing took its place."""
    real = storage_module.rename_durable

    def run(source: Any, target: Any, *args: Any, **kwargs: Any) -> None:
        if Path(target) == case.live:
            os._exit(9)
        real(source, target, *args, **kwargs)

    storage_module.rename_durable = run
    _apply(case)


FORWARD = {
    "activate-recorded": _die_before_activating_the_target,
    "not-switched": _die_before_the_switch,
    "switched": _die_after_the_switch,
    "park-recorded": _die_before_the_first_rename,
}


def _spill_and_die() -> None:
    """Uncommitted pages reach the main file or the WAL before the process dies."""
    real = recovery_service_module.apply_fixed_activation_plan

    def run(path: Any, plan: Any, hook: Any, *, expected_plan_sha256: str) -> Any:
        def dying(connection: sqlite3.Connection) -> None:
            hook(connection)
            connection.execute("PRAGMA cache_size=1")
            connection.execute("PRAGMA cache_spill=1")
            connection.execute("CREATE TABLE synthetic_spill(value)")
            connection.executemany("INSERT INTO synthetic_spill VALUES(?)", [(os.urandom(3000),) for _ in range(400)])
            os._exit(9)

        return real(path, plan, dying, expected_plan_sha256=expected_plan_sha256)

    recovery_service_module.apply_fixed_activation_plan = run


def _commit_and_die() -> None:
    real = recovery_service_module.apply_fixed_activation_plan

    def run(*args: Any, **kwargs: Any) -> None:
        real(*args, **kwargs)
        os._exit(9)

    recovery_service_module.apply_fixed_activation_plan = run


def _commit_and_die_before_close() -> None:
    real_apply, real_connect = recovery_service_module.apply_fixed_activation_plan, sqlite3.connect

    class Late(sqlite3.Connection):
        def execute(self, sql: str, *args: Any) -> Any:
            result = super().execute(sql, *args)
            if sql == "COMMIT":
                os._exit(9)
            return result

    def run(*args: Any, **kwargs: Any) -> Any:
        sqlite3.connect = lambda *a, **k: real_connect(*a, **{**k, "factory": Late})
        return real_apply(*args, **kwargs)

    recovery_service_module.apply_fixed_activation_plan = run


ROLLBACK = {
    "in-transaction": lambda: _kill_in_activation("rollback"),
    "spilled": _spill_and_die,
    "committed": _commit_and_die,
    "committed-open": _commit_and_die_before_close,
}


def _interrupt(case: SimpleNamespace, forward: str, rollback: str) -> None:
    _ready(case)
    assert _child(lambda: FORWARD[forward](case)) == 9

    def second() -> None:
        ROLLBACK[rollback]()
        _resume(case, "b")

    assert _child(second) == 9
    attempts = case.control.list_attempts(case.request_id)
    assert [item.attempt_no for item in attempts] == [1]


def _expected_rows(case: SimpleNamespace, before: dict[str, list[Any]]) -> dict[str, list[Any]]:
    plan = case.service._load_plan_pair(case.request_id).rollback
    states = {item.project_id: (item.incarnation, item.revision) for item in plan.states}
    expected = dict(before)
    connection = sqlite3.connect(f"file:{case.live}?mode=ro", uri=True)
    try:
        columns = {
            table: ["rowid", *(row[1] for row in connection.execute(f"PRAGMA table_info({table})"))]
            for table in ("project_design_state", "agent_credential")
        }
    finally:
        connection.close()
    rows = []
    for row in before["project_design_state"]:
        value = dict(zip(columns["project_design_state"], row))
        value["incarnation"], value["revision"] = states[value["project_id"]]
        rows.append(tuple(value[name] for name in columns["project_design_state"]))
    expected["project_design_state"] = rows
    revoked = columns["agent_credential"].index("revoked")
    expected["agent_credential"] = [(*row[:revoked], 1, *row[revoked + 1 :]) for row in before["agent_credential"]]
    return expected


@pytest.mark.parametrize("rollback", list(ROLLBACK))
@pytest.mark.parametrize("forward", list(FORWARD))
def test_next_start_should_finish_a_rollback_that_died_in_its_transaction(
    case: SimpleNamespace, forward: str, rollback: str
) -> None:
    before = _dump(case.live)
    assert before["project"] and before["agent_credential"]
    _interrupt(case, forward, rollback)
    outcome = _resume(case, "c")
    assert (outcome.direction, outcome.detail_code) == ("rollback", "rolled_back")
    assert case.control.get_request(case.request_id).phase == "rolled_back"
    assert _dump(case.live) == _expected_rows(case, before)
    assert _scratch(case) == []


@pytest.mark.parametrize("mode", ["delete", "wal"])
def test_ordinary_rollback_should_work_without_any_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    _remove_projects(monkeypatch)
    case = _build(tmp_path, monkeypatch, mode)
    try:
        before = _dump(case.live)
        assert before["project"] == []
        _ready(case)
        assert _child(lambda: _die_after_the_switch(case)) == 9
        assert _resume(case, "b").detail_code == "rolled_back"
        assert _dump(case.live) == before
    finally:
        _close_case(case.session, case.control)


@pytest.mark.parametrize("rollback", ["in-transaction", "committed-open"])
@pytest.mark.parametrize("mode", ["delete", "wal"])
def test_interrupted_rollback_should_finish_without_any_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, rollback: str
) -> None:
    _remove_projects(monkeypatch)
    case = _build(tmp_path, monkeypatch, mode)
    try:
        before = _dump(case.live)
        _interrupt(case, "not-switched", rollback)
        assert _resume(case, "c").detail_code == "rolled_back"
        assert _dump(case.live) == before
    finally:
        _close_case(case.session, case.control)


def _edit(live: Path, sql: str) -> None:
    connection = sqlite3.connect(live, isolation_level=None)
    try:
        connection.execute(sql)
    finally:
        connection.close()


DAMAGE = {
    "other-row": "UPDATE project SET name=name || ' changed' WHERE id=1",
    "other-type": "UPDATE user SET auth_version='seven' WHERE id=1",
    "text-as-blob": "UPDATE project SET name=CAST(name AS BLOB) WHERE id=1",
    "missing-row": "DELETE FROM organization_preset",
    "extra-row": "INSERT INTO organization_preset(id,name) VALUES(77,'Extra')",
    "mixed-state": "UPDATE agent_credential SET revoked=0",
    "foreign-state": "UPDATE project_design_state SET revision=revision+40",
    "schema": "CREATE TABLE synthetic_extra(value)",
    # No table differs, so only the comparison of the schemas can notice this one.
    "index": "CREATE INDEX synthetic_extra_index ON project(name)",
    "user-version": "PRAGMA user_version=91",
}


@pytest.mark.parametrize("damage", list(DAMAGE))
def test_changed_database_should_be_refused_without_touching_the_live_files(case: SimpleNamespace, damage: str) -> None:
    _interrupt(case, "not-switched", "committed")
    _edit(case.live, DAMAGE[damage])
    before = _files(case.live)
    with pytest.raises(SystemRecoveryError):
        _resume(case, "c")
    assert _files(case.live) == before
    assert _scratch(case) == []
    assert case.control.get_request(case.request_id).phase == "blocked"


@pytest.mark.parametrize("damage", ["other-row", "extra-row"])
def test_change_left_only_in_the_wal_should_be_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, damage: str
) -> None:
    case = _build(tmp_path, monkeypatch, "wal")
    try:
        _interrupt(case, "not-switched", "committed")

        def edit_and_die() -> None:
            connection = sqlite3.connect(case.live, isolation_level=None)
            connection.execute(DAMAGE[damage])
            # Still open here: closing the last connection would copy the WAL into the main file.
            assert connection and Path(f"{case.live}-wal").stat().st_size
            os._exit(9)

        main_file = case.live.read_bytes()
        assert _child(edit_and_die) == 9
        before = _files(case.live)
        # The main file alone still looks like the rolled-back state.
        assert before[""] == main_file and before["-wal"]
        with pytest.raises(SystemRecoveryError, match="记录"):
            _resume(case, "c")
        assert _files(case.live) == before
        assert _scratch(case) == []
    finally:
        _close_case(case.session, case.control)


@pytest.mark.parametrize("change", ["missing", "other-plan"])
def test_changed_database_should_not_be_trusted_without_its_rollback_intent(case: SimpleNamespace, change: str) -> None:
    before_rows = _dump(case.live)
    _interrupt(case, "not-switched", "committed-open")
    path = Path(case.config.system_backup_root) / "recovery" / "plans" / f"intent-{case.request_id}-rollback.json"
    if change == "missing":
        path.unlink()
    else:
        plan = case.service._load_plan_pair(case.request_id).rollback
        data = path.read_bytes()
        assert data.count(plan.sha256.encode()) == 1
        path.write_bytes(data.replace(plan.sha256.encode(), b"0" * 64))
    before = _files(case.live)
    if change == "missing" and set(before) == {""}:
        # Nothing is left beside the main file, and applying the same plan again gives the same rows.
        assert _resume(case, "c").detail_code == "rolled_back"
        assert _dump(case.live) == _expected_rows(case, before_rows)
        return
    with pytest.raises(SystemRecoveryError):
        _resume(case, "c")
    assert _files(case.live) == before
    assert case.control.get_request(case.request_id).phase != "rolled_back"


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("UPDATE item SET value=CAST(value AS BLOB)", "记录"),
        ("UPDATE item SET value=1.0 WHERE id=2", "记录"),
        ("CREATE INDEX synthetic_index ON item(value)", "结构"),
    ],
    ids=["text-as-blob", "integer-as-real", "index"],
)
def test_comparison_should_notice_a_changed_type_or_schema(tmp_path: Path, statement: str, message: str) -> None:
    # Direct: later checks of the application tables could hide a comparison that is too weak.
    paths = [tmp_path / "live.sqlite3", tmp_path / "protection.sqlite3"]
    for path in paths:
        _edit(path, "CREATE TABLE item(id INTEGER PRIMARY KEY, value)")
        _edit(path, "INSERT INTO item VALUES(1, 'text'), (2, 1)")
    plan = SimpleNamespace(states=())
    guard = storage_module.phase_guard("verify")
    assert proof_module.compare_with_protection(*paths, plan, guard).previous
    _edit(paths[0], statement)
    with pytest.raises(SystemRecoveryError, match=message):
        proof_module.compare_with_protection(*paths, plan, guard)


def _foreign_companion(case: SimpleNamespace, kind: str) -> None:
    page_size = int.from_bytes(case.live.read_bytes()[16:18], "big")
    wal_header = bytes.fromhex("377f0682") + (3007000).to_bytes(4, "big")
    name, data = {
        "garbage-wal": ("-wal", b"synthetic-unplanned-wal"),
        "other-page-size-wal": ("-wal", wal_header + (page_size * 2).to_bytes(4, "big") + bytes(20)),
        "garbage-journal": ("-journal", b"synthetic-unplanned-journal"),
        "super-journal": (
            "-journal",
            JOURNAL_MAGIC + bytes(16) + page_size.to_bytes(4, "big") + bytes(484) + JOURNAL_MAGIC,
        ),
        "wrong-mode": (
            ("-journal", JOURNAL_MAGIC + bytes(16) + page_size.to_bytes(4, "big") + bytes(484))
            if case.mode == "wal"
            else ("-wal", b"")
        ),
    }[kind]
    path = Path(f"{case.live}{name}")
    path.write_bytes(data)
    path.chmod(0o600)


@pytest.mark.parametrize(
    "kind", ["garbage-wal", "other-page-size-wal", "garbage-journal", "super-journal", "wrong-mode"]
)
def test_foreign_companion_should_be_refused_without_touching_the_live_files(case: SimpleNamespace, kind: str) -> None:
    _interrupt(case, "not-switched", "committed")
    _foreign_companion(case, kind)
    before = _files(case.live)
    with pytest.raises(SystemRecoveryError):
        _resume(case, "c")
    assert _files(case.live) == before
    assert _scratch(case) == []
    # Refused before the attempt is counted: removing the file lets the next start finish.
    assert len(case.control.list_attempts(case.request_id)) == 1
    assert case.control.get_request(case.request_id).phase == "rolling_back"


def test_companion_recorded_before_the_switch_should_be_accepted_only_unchanged(case: SimpleNamespace) -> None:
    _foreign_companion(case, "wrong-mode")
    suffix = "-journal" if case.mode == "wal" else "-wal"
    path = Path(f"{case.live}{suffix}")
    recorded = {suffix: hashlib.sha256(path.read_bytes()).hexdigest()}
    guard = storage_module.WorkGuard()
    assert proof_module.check_interrupted_files(case.live, recorded, guard) >= case.live.stat().st_size
    path.write_bytes(path.read_bytes() + b"changed")
    with pytest.raises(SystemRecoveryError):
        proof_module.check_interrupted_files(case.live, recorded, guard)


def test_missing_scratch_space_should_not_use_an_attempt(
    case: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _interrupt(case, "not-switched", "in-transaction")
    before = _files(case.live)
    with monkeypatch.context() as patch:
        patch.setattr(recovery_service_module, "directory_free_bytes", lambda _path: 1 << 20)
        with pytest.raises(SystemRecoveryError):
            _resume(case, "c")
    assert "scratch_space_missing" in caplog.text
    assert _files(case.live) == before
    assert len(case.control.list_attempts(case.request_id)) == 1
    assert _resume(case, "d").detail_code == "rolled_back"


def test_copy_left_by_a_killed_proof_should_be_removed_on_the_next_start(case: SimpleNamespace) -> None:
    _interrupt(case, "not-switched", "in-transaction")
    before = _files(case.live)

    def third() -> None:
        recovery_service_module.prove_interrupted_rollback.__globals__["compare_with_protection"] = (
            lambda *_args, **_kwargs: os._exit(9)
        )
        _resume(case, "c")

    assert _child(third) == 9
    assert [path.name for path in _scratch(case)] == [case.request_id]
    assert _files(case.live) == before
    with pytest.raises(SystemRecoveryError):
        _resume(case, "d")
    assert _scratch(case) == []
    assert _files(case.live) == before
    assert case.control.get_request(case.request_id).phase == "blocked"


def test_named_pipe_beside_the_database_should_be_refused_without_waiting(case: SimpleNamespace) -> None:
    _interrupt(case, "not-switched", "committed")
    path = Path(f"{case.live}-wal")
    path.unlink(missing_ok=True)
    os.mkfifo(path, 0o600)
    with pytest.raises(SystemRecoveryError):
        _resume(case, "c")
    assert len(case.control.list_attempts(case.request_id)) == 1


def test_first_attempt_should_not_need_scratch_space(case: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    _ready(case)
    assert _child(lambda: _die_after_the_switch(case)) == 9
    monkeypatch.setattr(recovery_service_module, "directory_free_bytes", lambda _path: 0)
    assert _resume(case, "b").detail_code == "rolled_back"


def test_rolled_back_rows_should_stay_readable_by_project(case: SimpleNamespace) -> None:
    _interrupt(case, "switched", "in-transaction")
    _resume(case, "c")
    assert [tuple(row) for row in read_sqlite(case.live, "SELECT COUNT(*) FROM agent_credential WHERE revoked=0")] == [
        (0,)
    ]


def test_every_table_should_be_comparable_by_rowid(case: SimpleNamespace) -> None:
    """The proof reads ``rowid``: a WITHOUT ROWID table or a column of that name would break it."""
    connection = sqlite3.connect(f"file:{case.live}?mode=ro", uri=True)
    try:
        for name, sql in connection.execute("SELECT name, sql FROM sqlite_master WHERE type='table'").fetchall():
            assert "without rowid" not in (sql or "").lower(), name
            columns = {row[1].lower() for row in connection.execute(f'PRAGMA table_info("{name}")')}
            assert not columns & {"rowid", "_rowid_", "oid"}, name
    finally:
        connection.close()


@pytest.mark.parametrize("kind", ["empty", "foreign-frames"])
def test_harmless_companion_should_not_change_the_result(case: SimpleNamespace, kind: str) -> None:
    """Empty files are normal leftovers; frames without a matching checksum are ignored by SQLite."""
    before = _dump(case.live)
    _interrupt(case, "not-switched", "committed")
    page_size = int.from_bytes(case.live.read_bytes()[16:18], "big")
    data = b""
    if kind == "foreign-frames" and case.mode == "wal":
        data = bytes.fromhex("377f0682") + (3007000).to_bytes(4, "big") + page_size.to_bytes(4, "big")
        data += bytes(20) + os.urandom(24 + page_size)
    elif kind == "foreign-frames":
        data = bytes(24) + page_size.to_bytes(4, "big") + bytes(484) + os.urandom(page_size)
    path = Path(f"{case.live}{'-wal' if case.mode == 'wal' else '-journal'}")
    path.write_bytes(data)
    path.chmod(0o600)
    assert _resume(case, "c").detail_code == "rolled_back"
    assert _dump(case.live) == _expected_rows(case, before)


def test_damage_behind_a_hot_journal_should_be_refused(case: SimpleNamespace) -> None:
    """Recovery must not hide a change made before the interrupted transaction started."""
    _ready(case)
    assert _child(lambda: _die_before_the_switch(case)) == 9

    def second() -> None:
        _spill_and_die()
        dying = recovery_service_module.apply_fixed_activation_plan

        def damaged(path: Any, *args: Any, **kwargs: Any) -> Any:
            _edit(Path(path), DAMAGE["other-row"])
            return dying(path, *args, **kwargs)

        recovery_service_module.apply_fixed_activation_plan = damaged
        _resume(case, "b")

    assert _child(second) == 9
    before = _files(case.live)
    assert len(before) > 1
    with pytest.raises(SystemRecoveryError):
        _resume(case, "c")
    assert _files(case.live) == before


def test_comparison_out_of_time_should_not_be_reported_as_a_difference(case: SimpleNamespace) -> None:
    _interrupt(case, "not-switched", "committed")
    layout = storage_module.build_layout(case.config)
    plan = case.service._load_plan_pair(case.request_id).rollback
    assert case.service._active_matches_rollback_states(layout, plan)
    ticks = iter(range(1000))
    guard = storage_module.WorkGuard(deadline=0.5, clock=lambda: float(next(ticks)))
    with pytest.raises(SystemRecoveryError, match="超时"):
        case.service._active_matches_rollback_states(layout, plan, guard)
