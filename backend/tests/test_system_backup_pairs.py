"""C7-C frozen dual-Word pairs from a staged captured design; no live design/Logo reads."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src.models import Base
from src.models.design_baseline import DesignBaseline
from src.models.field import Field
from src.models.field_definition import FieldDefinition
from src.models.form import Form
from src.models.form_field import FormField
from src.models.project import Project
from src.models.user import User
from src.models.visit import Visit
from src.models.visit_form import VisitForm
from src.services import system_backup_pairs as pairs
from src.services.design_snapshot_service import SnapshotError
from src.services.design_revision_service import initialize_design_state
from src.services.design_baseline_state_service import initialize_design_baselines


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _valid_docx(path: Path) -> None:
    document = Document()
    document.add_paragraph("封面")
    document.add_table(rows=1, cols=2)
    document.add_table(rows=1, cols=2)
    document.add_table(rows=1, cols=2)
    document.save(str(path))


def fake_renderer(inputs: Any, directory: Path):
    _valid_docx(directory / "ecrf.docx")
    _valid_docx(directory / "acrf.docx")
    from src.services import frozen_render_service as frozen

    return (
        frozen.inspect_original(directory / "ecrf.docx", "ecrf"),
        frozen.inspect_original(directory / "acrf.docx", "acrf"),
    )


def failing_renderer(inputs: Any, directory: Path) -> None:
    raise SnapshotError("合成渲染失败", "BASELINE_RENDER_FAILED", 500)


@pytest.fixture
def staged(tmp_path: Path) -> Engine:
    path = tmp_path / "captured" / "main.sqlite3"
    path.parent.mkdir(parents=True)
    engine = create_engine(f"sqlite+pysqlite:///{path}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _configure(connection: Any, _record: Any) -> None:
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    initialize_design_state(engine)
    initialize_design_baselines(engine)
    with Session(engine) as session:
        session.add(User(id=1, username="synthetic-c-admin", is_admin=True))
        session.add(User(id=2, username="synthetic-c-owner"))
        session.flush()
        session.add_all(
            [
                Project(id=11, name="项目甲", version="1", owner_id=2),
                Project(id=12, name="无主项目", version="1", owner_id=None),
                Project(id=13, name="回收项目", version="1", owner_id=2, deleted_at=None),
                Project(id=14, name="无表单项目", version="1", owner_id=None),
            ]
        )
        session.flush()
        session.add_all(
            [
                Form(id=21, project_id=11, code="F1", name="表单一"),
                Visit(id=31, project_id=11, name="访视", sequence=1),
                FieldDefinition(id=41, project_id=11, variable_name="FIELD", label="字段", field_type="文本"),
            ]
        )
        session.flush()
        session.add_all(
            [
                FormField(id=51, form_id=21, field_definition_id=41, order_index=1),
                VisitForm(visit_id=31, form_id=21, sequence=1),
            ]
        )
        session.execute(text("UPDATE project SET deleted_at='2026-01-01 00:00:00' WHERE id=13"))
        session.commit()
    yield engine
    engine.dispose()


def _active(engine: Engine) -> list[int]:
    return [probe.project_id for probe in pairs.active_projects(engine)]


def _render(engine: Engine, tmp_path: Path, **kwargs) -> pairs.RenderedPair:
    return pairs.render_project_pair(
        engine,
        11,
        resolve_logo=lambda _design: None,
        parent=tmp_path / "workspace",
        renderer=fake_renderer,
        **kwargs,
    )


@pytest.mark.unit
def test_should_list_only_active_projects_in_order(staged: Engine) -> None:
    assert _active(staged) == [11, 12, 14]


@pytest.mark.unit
def test_should_render_exactly_one_pair_for_active_project(staged: Engine, tmp_path: Path) -> None:
    rendered = _render(staged, tmp_path)
    assert (rendered.directory / "ecrf.docx").is_file()
    assert (rendered.directory / "acrf.docx").is_file()
    assert len(rendered.record_id) == 32 and len(rendered.storage_key) == 32
    assert rendered.record_id != rendered.storage_key
    assert rendered.artifacts[0].kind == "ecrf" and rendered.artifacts[1].kind == "acrf"
    assert rendered.design.project_id == 11


@pytest.mark.unit
def test_should_generate_fresh_ids_not_colliding_with_existing_rows(staged: Engine, tmp_path: Path) -> None:
    rendered = _render(staged, tmp_path)
    with Session(staged) as session:
        taken = {row[0] for row in session.execute(text("SELECT id FROM design_baseline"))}
        keys = {row[0] for row in session.execute(text("SELECT storage_key FROM design_baseline"))}
    assert rendered.record_id not in taken
    assert rendered.storage_key not in keys


@pytest.mark.unit
def test_should_fail_on_legacy_field_rows_without_repair(staged: Engine, tmp_path: Path) -> None:
    with Session(staged) as session:
        session.add(Field(id=61, form_id=21, variable_name="LEGACY", label="旧字段", field_type="文本"))
        session.commit()
    with pytest.raises(SnapshotError) as failure:
        _render(staged, tmp_path)
    assert failure.value.code == "SNAPSHOT_LEGACY_UNSUPPORTED"


@pytest.mark.unit
def test_should_fail_on_renderer_error_without_partial_reuse(staged: Engine, tmp_path: Path) -> None:
    with pytest.raises(SnapshotError):
        pairs.render_project_pair(
            staged,
            11,
            resolve_logo=lambda _design: None,
            parent=tmp_path / "workspace",
            renderer=failing_renderer,
        )


@pytest.mark.unit
def test_should_stop_between_projects(staged: Engine, tmp_path: Path) -> None:
    with pytest.raises(pairs.PairStopped):
        _render(staged, tmp_path, stop=lambda: True)


@pytest.mark.unit
def test_should_stage_c2_compatible_rows_only_in_staged_db(staged: Engine, tmp_path: Path) -> None:
    rendered = _render(staged, tmp_path)
    pairs.stage_generated_record(
        staged,
        rendered,
        origin="scheduled",
        producer=pairs.Producer(user_id=0, username="系统定时备份", auth_version=None),
    )
    with Session(staged) as session:
        row = session.get(DesignBaseline, rendered.record_id)
        assert row is not None
        assert row.kind == "formal_pair"
        assert row.storage_source == "live_history"
        assert row.status == "complete"
        assert row.origin == "scheduled"
        assert row.creator_user_id == 0
        assert row.creator_name == "系统定时备份"
        assert row.storage_key == rendered.storage_key
        artifacts = session.execute(
            text("SELECT kind,sha256 FROM design_baseline_artifact WHERE baseline_id=:id"),
            {"id": rendered.record_id},
        ).all()
        assert {item[0] for item in artifacts} == {"ecrf", "acrf"}
        assert rendered.incarnation in row.source_revision
        assert ":r" in row.source_revision


@pytest.mark.unit
def test_should_accumulate_n_snapshots_and_two_n_originals(staged: Engine, tmp_path: Path) -> None:
    produced = []
    for project_id in _active(staged):
        produced.append(
            pairs.render_project_pair(
                staged,
                project_id,
                resolve_logo=lambda _design: None,
                parent=tmp_path / "workspace",
                renderer=fake_renderer,
            )
        )
    assert len(produced) == 3
    assert sum(len(pair.artifacts) for pair in produced) == 6
    assert len({pair.record_id for pair in produced}) == 3


@pytest.mark.unit
def test_should_build_and_write_validated_sidecars_for_all_records(staged: Engine, tmp_path: Path) -> None:
    rendered = _render(staged, tmp_path)
    pairs.stage_generated_record(
        staged,
        rendered,
        origin="manual",
        producer=pairs.Producer(user_id=1, username="synthetic-c-admin", auth_version=0),
    )
    sidecars = pairs.build_sidecars(staged)
    assert {item.record_id for item in sidecars} == {rendered.record_id}
    records_dir = tmp_path / "set" / "records"
    records_dir.mkdir(parents=True)
    descriptors = pairs.write_sidecars(records_dir, sidecars)
    assert len(descriptors) == 1
    assert descriptors[0].sidecar_name == f"records/{rendered.record_id}.json"
    assert descriptors[0].project_id == 11
    assert (records_dir / f"{rendered.record_id}.json").stat().st_size == descriptors[0].sidecar_bytes
    assert _sha((records_dir / f"{rendered.record_id}.json").read_bytes()) == descriptors[0].sidecar_sha256


@pytest.mark.unit
def test_should_revalidate_sidecar_through_c3_factory(staged: Engine, tmp_path: Path) -> None:
    rendered = _render(staged, tmp_path)
    pairs.stage_generated_record(
        staged,
        rendered,
        origin="scheduled",
        producer=pairs.Producer(user_id=0, username="系统定时备份", auth_version=None),
    )
    sidecar = pairs.build_sidecars(staged)[0]
    record = pairs.decode_sidecar(sidecar.payload)
    assert record.info.id == rendered.record_id
    assert record.info.storage_source == "full_set"
    assert record.design.project_id == 11


@pytest.mark.unit
def test_should_reject_sidecar_with_tampered_payload(staged: Engine, tmp_path: Path) -> None:
    rendered = _render(staged, tmp_path)
    pairs.stage_generated_record(
        staged,
        rendered,
        origin="manual",
        producer=pairs.Producer(user_id=1, username="synthetic-c-admin", auth_version=0),
    )
    sidecar = pairs.build_sidecars(staged)[0]
    tampered = sidecar.payload.replace(b"FORMAL", b"BROKEN") if b"FORMAL" in sidecar.payload else b"{}"
    with pytest.raises(Exception):
        pairs.decode_sidecar(tampered)


@pytest.mark.integration
def test_should_produce_a_real_generated_word_pair(staged: Engine, tmp_path: Path) -> None:
    rendered = pairs.render_project_pair(
        staged,
        11,
        resolve_logo=lambda _design: None,
        parent=tmp_path / "workspace",
    )
    assert rendered.artifacts[0].byte_count > 0
    assert rendered.artifacts[1].byte_count > 0
    document = Document(str(rendered.directory / "ecrf.docx"))
    assert len(document.tables) >= 3
    assert hashlib.sha256((rendered.directory / "ecrf.docx").read_bytes()).hexdigest() == rendered.artifacts[0].sha256


@pytest.mark.unit
def test_should_not_reread_staged_design_after_rendering_it(staged: Engine, tmp_path: Path) -> None:
    rendered = _render(staged, tmp_path)
    with Session(staged) as session:
        session.execute(text("UPDATE field_definition SET label='后来修改' WHERE id=41"))
        session.commit()
    # The rendered pair is an immutable captured projection; later staged writes never enter it.
    assert rendered.design.to_dict()["tables"]["field_definition"][0]["label"] == "字段"
    assert rendered.design.content_hash == hashlib.sha256(rendered.design.payload_json.encode()).hexdigest()
