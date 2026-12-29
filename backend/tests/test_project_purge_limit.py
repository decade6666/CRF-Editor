"""H3 final-purge quick-history limit: manual and automatic callers refuse atomically."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

import pytest
from sqlalchemy import insert, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src.config import (
    AppConfig,
    DatabaseConfig,
    RecycleBinAgeRule,
    RecycleBinConfig,
    RecycleBinSizeRule,
    StorageConfig,
)
from src.models.design_baseline import DesignBaseline, DesignBaselineArtifact
from src.models.design_quick import (
    DesignQuickReview,
    DesignQuickSafetyState,
    DesignQuickSnapshot,
    DesignQuickStatus,
    DesignRestoreRequest,
)
from src.models.form import Form
from src.models.project import Project
from src.models.user import User
from src.routers import admin as admin_routes
from src.services import design_baseline_storage_service as history_storage
from src.services import logo_storage_service
from src.services import project_purge_service
from src.services import project_size_service
from src.services import recycle_bin_cleanup_service as recycle
from src.services.auth_service import create_access_token
from src.services.design_baseline_access_service import begin_snapshot
from src.services.design_baseline_state_service import initialize_design_baselines
from src.services.design_quick_codec import encode_quick_design
from src.services.design_quick_state_service import initialize_design_quick_history
from src.services.design_quick_storage_service import insert_quick_snapshot
from src.services.design_revision_service import read_design_revision
from src.services.design_snapshot_service import capture_project_design
from src.services.project_purge_service import PurgeWork
from src.services.recycle_bin_cleanup_service import build_cleanup_plan
from tests.quick_history_helpers import quick_review_values, restore_request_values

pytestmark = pytest.mark.integration
STANDARD_MESSAGE = "该项目的快速历史过大，需先清理快速历史后再彻底删除"
RECEIPTS_MESSAGE = "该项目的恢复回执数量超过上限，清理快速历史无法解决"
NOW = datetime(2026, 11, 20)
OLD = datetime(2026, 1, 1)


@dataclass(frozen=True)
class PurgeLimitCase:
    client: Any
    engine: Engine
    config: AppConfig
    headers: dict[str, str]


@pytest.fixture
def purge_limit_case(
    raw_client: Any, engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> PurgeLimitCase:
    initialize_design_baselines(engine)
    initialize_design_quick_history(engine)
    config = AppConfig(
        database=DatabaseConfig(path=str(tmp_path / "data.db")),
        storage=StorageConfig(upload_path=str(tmp_path / "uploads")),
    )
    monkeypatch.setattr(admin_routes, "get_config", lambda: config)
    monkeypatch.setattr(recycle, "get_config", lambda: config)
    monkeypatch.setattr(project_size_service, "get_config", lambda: config)
    monkeypatch.setattr(logo_storage_service, "get_config", lambda: config)
    with Session(engine) as session:
        session.add(User(id=1, username="synthetic-h3-admin", is_admin=True))
        session.flush()
        session.add(Project(id=81, name="回收项目", version="1", owner_id=1, deleted_at=OLD))
        session.commit()
    headers = {"Authorization": "Bearer " + create_access_token(1, "synthetic-h3-admin", 0)}
    return PurgeLimitCase(raw_client, engine, config, headers)


def _add_project(case: PurgeLimitCase, project_id: int, name: str, *, deleted_at: datetime | None) -> None:
    with Session(case.engine) as session:
        session.add(Project(id=project_id, name=name, version="1", owner_id=1, deleted_at=deleted_at))
        session.commit()


def _seed_quick(
    case: PurgeLimitCase, project_id: int, *, snapshots: int = 2, reviews: int = 1, receipts: int = 1
) -> list[str]:
    with Session(case.engine) as session:
        begin_snapshot(session, write=False)
        design = capture_project_design(session, project_id)
        revision = read_design_revision(session, project_id)
        encoded = encode_quick_design(design)
        session.rollback()
    snapshot_ids: list[str] = []
    with Session(case.engine) as session:
        begin_snapshot(session, write=True)
        for index in range(snapshots):
            origin = "restore_protection" if snapshots > 1 and index == snapshots - 1 else "scheduled"
            identity = insert_quick_snapshot(
                session, project_id, encoded, origin, source_revision=revision, label=f"h3-{project_id}"
            )
            snapshot_ids.append(identity.id)
        session.commit()
    for index in range(reviews):
        values = quick_review_values(
            case.engine,
            source_project_id=project_id,
            id=f"{project_id:04x}" + f"{index + 1:028x}",
            token_hash=f"{project_id:04x}" + f"{index + 1:060x}",
            target_id=snapshot_ids[index % len(snapshot_ids)],
            actor_user_id=8 + index,
        )
        with case.engine.begin() as connection:
            connection.execute(insert(DesignQuickReview.__table__).values(**values))
    for index in range(receipts):
        _add_receipt(case, project_id, f"{project_id:04x}" + f"{index + 1:028x}")
    return snapshot_ids


def _work(case: PurgeLimitCase, project_id: int) -> PurgeWork:
    with Session(case.engine) as session:
        return project_purge_service.measure_purge_work(session, [project_id])[project_id]


def _set_limits(monkeypatch: pytest.MonkeyPatch, *, rows: int, stored_bytes: int) -> None:
    monkeypatch.setattr(project_purge_service, "PURGE_MAX_HISTORY_ROWS", rows)
    monkeypatch.setattr(project_purge_service, "PURGE_MAX_HISTORY_BYTES", stored_bytes)


def _add_receipt(case: PurgeLimitCase, project_id: int, request_id: str) -> None:
    values = restore_request_values(case.engine, source_project_id=project_id, request_id=request_id, actor_user_id=8)
    with case.engine.begin() as connection:
        connection.execute(insert(DesignRestoreRequest.__table__).values(**values))


def _seed_files(case: PurgeLimitCase, project_id: int) -> dict[Path, bytes]:
    """Create one formal archive original pair and one project Logo file."""
    stage = history_storage.prepare_stage(case.config)
    files: dict[Path, bytes] = {}
    for kind in ("ecrf", "acrf"):
        payload = f"synthetic-{kind}-original".encode()
        (stage.directory / f"{kind}.docx").write_bytes(payload)
    directory = history_storage.publish_stage(stage)
    for kind in ("ecrf", "acrf"):
        files[directory / f"{kind}.docx"] = (directory / f"{kind}.docx").read_bytes()
    with Session(case.engine) as session:
        for kind in ("ecrf", "acrf"):
            session.execute(
                insert(DesignBaselineArtifact).values(
                    baseline_id="a" * 32, kind=kind, relative_name=f"{kind}.docx", byte_count=1, sha256="e" * 64
                )
            )
        session.execute(
            insert(DesignBaseline).values(
                id="a" * 32,
                project_id=project_id,
                creator_user_id=1,
                creator_name="synthetic-h3-admin",
                label="purge-limit-test",
                remark="",
                source_revision='"test"',
                snapshot_schema=1,
                snapshot_json="{}",
                content_hash="c" * 64,
                layout_json="{}",
                layout_hash="d" * 64,
                storage_key=stage.key,
                app_version="test",
                render_version="frozen-word-v1",
            )
        )
        project = session.get(Project, project_id)
        assert project is not None
        project.company_logo_path = "logo_h3.png"
        session.commit()
    logo_dir = Path(case.config.upload_path) / "logos"
    logo_dir.mkdir(parents=True, exist_ok=True)
    logo_path = logo_dir / "logo_h3.png"
    logo_path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"synthetic-logo")
    files[logo_path] = logo_path.read_bytes()
    return files


def _observed_state(case: PurgeLimitCase, files: dict[Path, bytes]) -> tuple[list[Any], dict[Path, bytes | None]]:
    tables = (
        Project.__table__,
        Form.__table__,
        DesignBaseline.__table__,
        DesignBaselineArtifact.__table__,
        DesignQuickSnapshot.__table__,
        DesignQuickReview.__table__,
        DesignRestoreRequest.__table__,
        DesignQuickStatus.__table__,
        DesignQuickSafetyState.__table__,
    )
    rows: list[Any] = []
    with case.engine.connect() as connection:
        for table in tables:
            order = list(table.primary_key.columns)
            rows.append(tuple(connection.execute(select(table).order_by(*order)).all()))
    observed_files = {path: (path.read_bytes() if path.exists() else None) for path in files}
    return rows, observed_files


def _policy(*, age: bool = True, size_mb: int | None = None, min_retain_hours: int = 0) -> RecycleBinConfig:
    return RecycleBinConfig(
        interval_minutes=60,
        min_retain_hours=min_retain_hours,
        age=RecycleBinAgeRule(enabled=age, value=1, unit="day"),
        size=RecycleBinSizeRule(enabled=size_mb is not None, value=size_mb or 1, unit="MB"),
    )


def _run_cleanup(case: PurgeLimitCase, policy: RecycleBinConfig) -> dict[str, object]:
    with Session(case.engine) as session:
        return recycle.run_recycle_bin_cleanup(session, policy=policy, now=NOW)


def _admin_delete(case: PurgeLimitCase, project_id: int = 81) -> Any:
    return case.client.delete(f"/api/admin/projects/{project_id}/hard-delete", headers=case.headers)


# ── manual caller ──────────────────────────────────────────


@pytest.mark.parametrize("reason", ["history_rows", "history_bytes"])
def test_should_refuse_manual_purge_over_limit_and_leave_state_byte_equal(
    purge_limit_case: PurgeLimitCase, monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    _seed_quick(purge_limit_case, 81)
    work = _work(purge_limit_case, 81)
    files = _seed_files(purge_limit_case, 81)
    before = _observed_state(purge_limit_case, files)
    if reason == "history_rows":
        _set_limits(monkeypatch, rows=work.snapshots + work.reviews + work.receipts - 1, stored_bytes=work.stored_bytes)
    else:
        _set_limits(monkeypatch, rows=work.snapshots + work.reviews + work.receipts, stored_bytes=work.stored_bytes - 1)

    response = _admin_delete(purge_limit_case)

    assert response.status_code == 409
    assert response.json() == {"detail": {"code": "PURGE_HISTORY_LIMIT", "message": STANDARD_MESSAGE}}
    assert _observed_state(purge_limit_case, files) == before
    assert all(path.exists() for path in files)


def test_should_allow_manual_purge_at_limit_and_clean_files_after_commit(
    purge_limit_case: PurgeLimitCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_quick(purge_limit_case, 81)
    work = _work(purge_limit_case, 81)
    files = _seed_files(purge_limit_case, 81)
    _set_limits(monkeypatch, rows=work.snapshots + work.reviews + work.receipts, stored_bytes=work.stored_bytes)

    response = _admin_delete(purge_limit_case)

    assert response.status_code == 204
    with Session(purge_limit_case.engine) as session:
        assert session.get(Project, 81) is None
        assert session.scalars(select(DesignQuickSnapshot)).all() == []
        assert session.scalars(select(DesignRestoreRequest)).all() == []
    assert all(not path.exists() for path in files)


def test_should_explain_when_receipts_alone_exceed_the_row_limit(
    purge_limit_case: PurgeLimitCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_quick(purge_limit_case, 81)
    _add_receipt(purge_limit_case, 81, "1" * 32)
    _add_receipt(purge_limit_case, 81, "2" * 32)
    work = _work(purge_limit_case, 81)
    assert work.receipts == 3
    _set_limits(monkeypatch, rows=work.receipts - 1, stored_bytes=10**9)

    response = _admin_delete(purge_limit_case)

    assert response.status_code == 409
    assert response.json() == {"detail": {"code": "PURGE_HISTORY_LIMIT", "message": RECEIPTS_MESSAGE}}
    with Session(purge_limit_case.engine) as session:
        assert session.get(Project, 81) is not None
        assert len(session.scalars(select(DesignQuickSnapshot)).all()) == 2


def test_should_recheck_manual_deleted_at_under_the_write_lock(
    purge_limit_case: PurgeLimitCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_quick(purge_limit_case, 81)
    original = project_purge_service.reserve_project_history_purge

    @contextmanager
    def restore_before_lock(session: Session, project_id: int, config: AppConfig) -> Iterator[Any]:
        session.execute(update(Project).where(Project.id == project_id).values(deleted_at=None))
        session.commit()
        with original(session, project_id, config) as files:
            yield files

    monkeypatch.setattr(project_purge_service, "reserve_project_history_purge", restore_before_lock)

    response = _admin_delete(purge_limit_case)

    assert response.status_code == 400
    with Session(purge_limit_case.engine) as session:
        project = session.get(Project, 81)
        assert project is not None and project.deleted_at is None
        assert len(session.scalars(select(DesignQuickSnapshot)).all()) == 2


def test_should_check_manual_limit_inside_begin_immediate_and_rollback_refusals(
    purge_limit_case: PurgeLimitCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_quick(purge_limit_case, 81)
    work = _work(purge_limit_case, 81)
    original = project_purge_service.measure_purge_work
    observed: list[bool] = []

    def probe(session: Session, project_ids: Any) -> dict[int, PurgeWork]:
        connection = session.connection()
        observed.append(bool(connection.connection.driver_connection.in_transaction))
        return original(session, project_ids)

    monkeypatch.setattr(project_purge_service, "measure_purge_work", probe)
    _set_limits(monkeypatch, rows=work.snapshots + work.reviews + work.receipts - 1, stored_bytes=work.stored_bytes)

    refused = _admin_delete(purge_limit_case)
    assert refused.status_code == 409
    assert observed == [True]

    _set_limits(monkeypatch, rows=work.snapshots + work.reviews + work.receipts, stored_bytes=work.stored_bytes)
    assert _admin_delete(purge_limit_case).status_code == 204


# ── automatic caller ───────────────────────────────────────


@pytest.mark.parametrize("reason", ["history_rows", "history_bytes"])
def test_should_refuse_automatic_cleanup_over_limit_and_leave_state_byte_equal(
    purge_limit_case: PurgeLimitCase, monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    _seed_quick(purge_limit_case, 81)
    work = _work(purge_limit_case, 81)
    files = _seed_files(purge_limit_case, 81)
    before = _observed_state(purge_limit_case, files)
    if reason == "history_rows":
        _set_limits(monkeypatch, rows=work.snapshots + work.reviews + work.receipts - 1, stored_bytes=work.stored_bytes)
    else:
        _set_limits(monkeypatch, rows=work.snapshots + work.reviews + work.receipts, stored_bytes=work.stored_bytes - 1)

    report = _run_cleanup(purge_limit_case, _policy())

    assert report["purged_count"] == 0
    assert report["blocked_count"] == 1
    assert _observed_state(purge_limit_case, files) == before
    assert all(path.exists() for path in files)


def test_should_allow_automatic_cleanup_at_limit(
    purge_limit_case: PurgeLimitCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_quick(purge_limit_case, 81)
    work = _work(purge_limit_case, 81)
    _set_limits(monkeypatch, rows=work.snapshots + work.reviews + work.receipts, stored_bytes=work.stored_bytes)

    report = _run_cleanup(purge_limit_case, _policy())

    assert report["purged_count"] == 1
    assert report["blocked_count"] == 0
    with Session(purge_limit_case.engine) as session:
        assert session.get(Project, 81) is None
        assert session.scalars(select(DesignQuickSnapshot)).all() == []
    with purge_limit_case.engine.connect() as connection:
        ledger = connection.execute(select(DesignQuickSafetyState.__table__)).mappings().one()
    assert ledger["scheduled_snapshot_count"] == 0 and ledger["protection_snapshot_count"] == 0


def test_should_purge_other_eligible_projects_when_one_is_blocked(
    purge_limit_case: PurgeLimitCase,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _add_project(purge_limit_case, 82, "可清项目", deleted_at=OLD + timedelta(days=1))
    _seed_quick(purge_limit_case, 81)
    _add_receipt(purge_limit_case, 81, "1" * 32)
    _seed_quick(purge_limit_case, 82)
    blocked_work = _work(purge_limit_case, 81)
    eligible_work = _work(purge_limit_case, 82)
    assert blocked_work.snapshots + blocked_work.reviews + blocked_work.receipts == 5
    assert eligible_work.snapshots + eligible_work.reviews + eligible_work.receipts == 4
    _set_limits(monkeypatch, rows=4, stored_bytes=10**9)
    caplog.clear()
    caplog.set_level(logging.INFO, logger="src.services.recycle_bin_cleanup_service")

    report = _run_cleanup(purge_limit_case, _policy())

    assert report["purged_count"] == 1
    assert report["age_purged"] == 1
    assert report["blocked_count"] == 1
    with Session(purge_limit_case.engine) as session:
        assert session.get(Project, 81) is not None
        assert session.get(Project, 82) is None
    blocked_records = [
        record for record in caplog.records if "81" in record.getMessage() and "history_rows" in record.getMessage()
    ]
    assert len(blocked_records) == 1
    assert blocked_records[0].name == "src.services.recycle_bin_cleanup_service"


def test_should_not_replace_a_blocked_size_target_with_a_newer_project(
    purge_limit_case: PurgeLimitCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    _add_project(purge_limit_case, 82, "较新小项目", deleted_at=OLD + timedelta(days=2))
    with Session(purge_limit_case.engine) as session:
        session.add(Form(project_id=81, name="大表单", code="BIG", order_index=1, design_notes="x" * 2_000_000))
        session.add(Form(project_id=82, name="小表单", code="SMALL", order_index=1, design_notes="y" * 100_000))
        session.commit()
    _seed_quick(purge_limit_case, 81)
    _add_receipt(purge_limit_case, 81, "1" * 32)
    _set_limits(monkeypatch, rows=4, stored_bytes=10**9)
    policy = _policy(age=False, size_mb=1, min_retain_hours=0)

    with Session(purge_limit_case.engine) as session:
        plan = build_cleanup_plan(session, policy=policy, now=NOW)
        sizes = project_size_service.estimate_project_sizes(session, [81, 82])

    assert plan.size_ids == []
    assert plan.age_ids == []
    assert plan.blocked_ids == [81]
    assert plan.matched_rules_for(81) == ["size"]
    assert plan.matched_rules_for(82) == []
    assert plan.all_target_ids == ()
    assert plan.total_bytes_after == plan.total_bytes_before == sum(sizes.values())
    assert plan.total_bytes_after > 1024**2
    assert plan.would_converge is False

    report = _run_cleanup(purge_limit_case, policy)
    assert report["purged_count"] == 0
    assert report["blocked_count"] == 1
    with Session(purge_limit_case.engine) as session:
        assert session.get(Project, 81) is not None and session.get(Project, 82) is not None


def test_should_recheck_automatic_limit_under_the_write_lock(
    purge_limit_case: PurgeLimitCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_quick(purge_limit_case, 81)
    original = project_purge_service.measure_purge_work
    calls: list[bool] = []

    def second_call_blocked(session: Session, project_ids: Any) -> dict[int, PurgeWork]:
        in_transaction = bool(session.connection().connection.driver_connection.in_transaction)
        calls.append(in_transaction)
        if len(calls) == 1:
            return original(session, project_ids)
        return {81: PurgeWork(stored_bytes=10**9, snapshots=0, reviews=0, receipts=0)}

    monkeypatch.setattr(project_purge_service, "measure_purge_work", second_call_blocked)

    report = _run_cleanup(purge_limit_case, _policy())

    assert calls == [False, True]
    assert report["purged_count"] == 0
    assert report["blocked_count"] == 1
    with Session(purge_limit_case.engine) as session:
        assert session.get(Project, 81) is not None
        assert len(session.scalars(select(DesignQuickSnapshot)).all()) == 2


def test_should_rollback_a_restored_skip_and_continue_with_the_next_project(
    purge_limit_case: PurgeLimitCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    _add_project(purge_limit_case, 82, "下一项目", deleted_at=OLD + timedelta(days=1))
    original = project_purge_service.reserve_project_history_purge

    @contextmanager
    def restore_first(session: Session, project_id: int, config: AppConfig) -> Iterator[Any]:
        if project_id == 81:
            session.execute(update(Project).where(Project.id == 81).values(deleted_at=None))
            session.commit()
        with original(session, project_id, config) as files:
            yield files

    monkeypatch.setattr(recycle, "reserve_project_history_purge", restore_first)

    report = _run_cleanup(purge_limit_case, _policy())

    assert report["purged_count"] == 1
    assert report["blocked_count"] == 0
    with Session(purge_limit_case.engine) as session:
        first = session.get(Project, 81)
        assert first is not None and first.deleted_at is None
        assert session.get(Project, 82) is None


# ── recycle-bin list and cleanup preview fields ────────────


def test_should_expose_quick_history_fields_in_recycle_bin_and_preview(
    purge_limit_case: PurgeLimitCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    _add_project(purge_limit_case, 82, "未超限项目", deleted_at=OLD + timedelta(days=1))
    _seed_quick(purge_limit_case, 81)
    _add_receipt(purge_limit_case, 81, "1" * 32)
    _seed_quick(purge_limit_case, 82)
    _set_limits(monkeypatch, rows=4, stored_bytes=10**9)
    work_blocked = _work(purge_limit_case, 81)
    work_ok = _work(purge_limit_case, 82)
    assert work_blocked.snapshots + work_blocked.reviews + work_blocked.receipts == 5
    assert work_ok.snapshots + work_ok.reviews + work_ok.receipts == 4

    listed = purge_limit_case.client.get("/api/admin/projects/recycle-bin", headers=purge_limit_case.headers)
    assert listed.status_code == 200
    rows = {item["id"]: item for item in listed.json()}
    assert rows[81]["quick_history_bytes"] == work_blocked.stored_bytes
    assert rows[81]["quick_history_count"] == 5
    assert rows[81]["purge_block_reason"] == "history_rows"
    assert rows[82]["quick_history_bytes"] == work_ok.stored_bytes
    assert rows[82]["quick_history_count"] == 4
    assert rows[82]["purge_block_reason"] is None

    policy_config = purge_limit_case.config.model_copy(deep=True)
    policy_config.recycle_bin = _policy()
    monkeypatch.setattr(admin_routes, "get_config", lambda: policy_config)
    monkeypatch.setattr(recycle, "get_config", lambda: policy_config)
    preview = purge_limit_case.client.post("/api/admin/recycle-bin/cleanup/preview", headers=purge_limit_case.headers)
    assert preview.status_code == 200, preview.text
    items = {item["id"]: item for item in preview.json()}
    assert items[81]["purge_block_reason"] == "history_rows"
    assert items[81]["matched_rules"] == ["age"]
    assert items[82]["purge_block_reason"] is None
    assert items[82]["matched_rules"] == ["age"]
    assert all("estimated_size_bytes" in item for item in items.values())
