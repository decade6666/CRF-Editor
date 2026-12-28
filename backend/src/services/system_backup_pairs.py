"""C7-C frozen dual-Word pair production from a staged captured database.

Every captured ``deleted_at IS NULL`` project (including unowned rows) gets one
fresh formal snapshot and two real originals rendered from the *staged* captured
design and asset bytes. This module never re-reads the live design/Logo, never
calls the live C2 capture/publication adapters and never repairs source rows.

Generated C2-compatible rows and sidecars exist only in the staged recovery image;
the package reader projects ``storage_source='full_set'``.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import create_engine, event, insert, text
from sqlalchemy.engine import URL, Engine
from sqlalchemy.orm import Session

from src.models.design_baseline import DesignBaseline, DesignBaselineArtifact
from src.services import frozen_render_service as frozen
from src.services.design_baseline_state_service import RENDER_CONTRACT_VERSION
from src.services.design_history_reader import CapturedDesignRecord, make_captured_record
from src.services.design_snapshot_service import (
    SNAPSHOT_SCHEMA_VERSION,
    FrozenProjectDesign,
    SnapshotError,
    assert_formal_renderable,
    capture_project_design,
    decode_project_design,
)
from src.services.system_backup_errors import SYSTEM_BACKUP_INTEGRITY_FAILED, SystemBackupError

MAX_ACTIVE_PROJECTS = 10000


class PairStopped(Exception):
    """Cooperative stop observed between projects."""


@dataclass(frozen=True)
class Producer:
    """C2-compatible provenance for a generated row; never an authorization principal."""

    user_id: int
    username: str
    auth_version: int | None


@dataclass(frozen=True)
class RenderedPair:
    project_id: int
    incarnation: str
    record_id: str
    storage_key: str
    directory: Path
    design: FrozenProjectDesign
    layout_json: str
    layout_hash: str
    asset_hash: str | None
    label: str
    created_at: str
    artifacts: tuple[frozen.OriginalArtifact, ...]

    @property
    def byte_count(self) -> int:
        return sum(item.byte_count for item in self.artifacts)


@dataclass(frozen=True)
class Sidecar:
    record_id: str
    project_id: int
    payload: bytes
    sha256: str
    byte_count: int


@dataclass(frozen=True)
class SidecarDescriptor:
    record_id: str
    project_id: int
    sidecar_name: str
    sidecar_sha256: str
    sidecar_bytes: int


def _connect(database: Path) -> Engine:
    path = Path(database)
    if not path.is_file() or path.is_symlink():
        raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "备份数据库不可读取", 422)
    engine = create_engine(URL.create("sqlite+pysqlite", database=str(path)), connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _configure(connection: Any, _record: Any) -> None:
        connection.execute("PRAGMA foreign_keys=ON")

    return engine


@dataclass(frozen=True)
class ActiveProject:
    project_id: int
    incarnation: str


def active_projects(engine: Engine) -> list[ActiveProject]:
    """Read-only ordering of captured active projects (including unowned rows)."""
    with Session(engine) as session:
        rows = session.execute(
            text(
                "SELECT p.id AS id, s.incarnation AS incarnation "
                "FROM project p JOIN project_design_state s ON s.project_id = p.id "
                "WHERE p.deleted_at IS NULL ORDER BY p.id"
            )
        ).all()
    if len(rows) > MAX_ACTIVE_PROJECTS:
        raise SnapshotError("活动项目数量超出上限", "SNAPSHOT_LIMIT_EXCEEDED", 413)
    return [ActiveProject(project_id=int(row[0]), incarnation=row[1]) for row in rows]


def _revision(session: Session, project_id: int) -> tuple[str, str]:
    row = session.execute(
        text("SELECT incarnation,revision FROM project_design_state WHERE project_id=:id"), {"id": project_id}
    ).one_or_none()
    if row is None:
        raise SnapshotError("项目在线设计状态缺失", "SNAPSHOT_INVALID", 422)
    incarnation, revision = row[0], row[1]
    return incarnation, f'"crf-design-v1:p{project_id}:{incarnation}:r{revision}"'


def _utc(value: Any) -> str:
    if hasattr(value, "isoformat"):
        return value.isoformat(timespec="microseconds") + "Z"
    return str(value)


RENDER_SLOT_WAIT_SECONDS = 330.0


def _default_renderer(
    inputs: frozen.FrozenRenderInput, directory: Path, *, stop: Callable[[], bool] | None = None
) -> tuple[frozen.OriginalArtifact, ...]:
    return frozen.render_frozen_pair(inputs, directory, slot_wait=RENDER_SLOT_WAIT_SECONDS, stop=stop)


def render_project_pair(
    engine: Engine,
    project_id: int,
    *,
    resolve_logo: Callable[[FrozenProjectDesign], bytes | None],
    parent: Path,
    renderer: Callable[[frozen.FrozenRenderInput, Path], Any] | None = None,
    stop: Callable[[], bool] | None = None,
    label: str | None = None,
) -> RenderedPair:
    """Render one frozen pair from the staged captured design; label defaults to captured CRF version."""
    if stop is not None and stop():
        raise PairStopped()
    with Session(engine) as session:
        design = capture_project_design(session, project_id)
        assert_formal_renderable(design)
        incarnation, revision = _revision(session, project_id)
        project = session.execute(
            text("SELECT name, crf_version FROM project WHERE id=:id"), {"id": project_id}
        ).one_or_none()
        project_name, crf_version = (project[0], project[1]) if project is not None else ("", None)
    logo = resolve_logo(design)
    inputs = frozen.freeze_render_input(design, {}, logo)
    Path(parent).mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="pair-", dir=parent))
    if renderer is None:
        artifacts = tuple(_default_renderer(inputs, directory, stop=stop))
    else:
        artifacts = tuple(renderer(inputs, directory))
    if len(artifacts) != 2 or {item.kind for item in artifacts} != {"ecrf", "acrf"}:
        raise SnapshotError("正式原件生成不完整", "BASELINE_RENDER_FAILED", 500)
    if stop is not None and stop():
        raise PairStopped()
    captured_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    chosen_label = (label or crf_version or f"系统全量备份 {captured_at[:10]}")[:100]
    return RenderedPair(
        project_id=project_id,
        incarnation=incarnation,
        record_id=os.urandom(16).hex(),
        storage_key=os.urandom(16).hex(),
        directory=directory,
        design=inputs.design,
        layout_json=inputs.layout_json,
        layout_hash=inputs.layout_hash,
        asset_hash=inputs.asset_hash,
        label=chosen_label or project_name[:100],
        created_at=captured_at,
        artifacts=artifacts,
    )


def stage_generated_record(
    engine: Engine,
    rendered: RenderedPair,
    *,
    origin: str,
    producer: Producer,
    source_revision: str | None = None,
    app_version: str = "system-backup",
) -> None:
    """Insert one generated C2-compatible completed pair into the staged DB only."""
    if origin not in {"manual", "scheduled"}:
        raise SnapshotError("备份生成来源不合法", "SNAPSHOT_INVALID", 422)
    with Session(engine) as session:
        with session.begin():
            if source_revision is None:
                _, source_revision = _revision(session, rendered.project_id)
            for artifact in rendered.artifacts:
                session.execute(
                    insert(DesignBaselineArtifact).values(
                        baseline_id=rendered.record_id,
                        kind=artifact.kind,
                        relative_name=f"{artifact.kind}.docx",
                        byte_count=artifact.byte_count,
                        sha256=artifact.sha256,
                    )
                )
            session.execute(
                insert(DesignBaseline).values(
                    id=rendered.record_id,
                    project_id=rendered.project_id,
                    creator_user_id=producer.user_id,
                    creator_name=producer.username,
                    created_at=_parse_created(rendered.created_at),
                    label=rendered.label,
                    remark="",
                    source_revision=source_revision,
                    snapshot_schema=SNAPSHOT_SCHEMA_VERSION,
                    snapshot_json=rendered.design.payload_json,
                    content_hash=rendered.design.content_hash,
                    layout_json=rendered.layout_json,
                    layout_hash=rendered.layout_hash,
                    asset_hash=rendered.asset_hash,
                    storage_key=rendered.storage_key,
                    app_version=app_version[:64],
                    render_version=RENDER_CONTRACT_VERSION,
                    kind="formal_pair",
                    origin=origin,
                    storage_source="live_history",
                    status="complete",
                )
            )


def _parse_created(value: str):
    from datetime import datetime

    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")


def _record_payload(row: Any, artifacts: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "record_id": row.id,
        "project_id": row.project_id,
        "storage_key": row.storage_key,
        "label": row.label,
        "created_at": _utc(row.created_at),
        "kind": row.kind,
        "origin": row.origin,
        "column_widths": json.loads(row.layout_json),
        "asset_hash": row.asset_hash,
        "artifacts": artifacts,
        "snapshot": json.loads(row.snapshot_json),
    }


def _canonical(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def build_sidecars(engine: Engine) -> list[Sidecar]:
    """Normalize every completed formal record (captured + generated) into a bounded sidecar."""
    sidecars: list[Sidecar] = []
    with Session(engine) as session:
        rows = session.execute(
            text("SELECT * FROM design_baseline WHERE status='complete' ORDER BY created_at, id")
        ).all()
        for row in rows:
            artifacts = [
                {"kind": item[0], "byte_count": item[1], "sha256": item[2]}
                for item in session.execute(
                    text("SELECT kind,byte_count,sha256 FROM design_baseline_artifact WHERE baseline_id=:id"),
                    {"id": row.id},
                ).all()
            ]
            payload = _canonical(_record_payload(row, artifacts))
            import hashlib

            sidecars.append(
                Sidecar(
                    record_id=row.id,
                    project_id=row.project_id,
                    payload=payload,
                    sha256=hashlib.sha256(payload).hexdigest(),
                    byte_count=len(payload),
                )
            )
    return sidecars


def write_sidecars(records_dir: Path, sidecars: list[Sidecar]) -> list[SidecarDescriptor]:
    """Write each sidecar as an exclusive regular file; return manifest descriptors."""
    records_dir = Path(records_dir)
    records_dir.mkdir(parents=True, exist_ok=True)
    descriptors: list[SidecarDescriptor] = []
    for sidecar in sidecars:
        name = f"{sidecar.record_id}.json"
        path = records_dir / name
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        descriptor = os.open(path, flags, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(sidecar.payload)
        descriptors.append(
            SidecarDescriptor(
                record_id=sidecar.record_id,
                project_id=sidecar.project_id,
                sidecar_name=f"records/{name}",
                sidecar_sha256=sidecar.sha256,
                sidecar_bytes=sidecar.byte_count,
            )
        )
    return descriptors


def decode_sidecar(payload: bytes) -> CapturedDesignRecord:
    """Re-validate a sidecar through the pure C3 factory; never execute captured SQL."""
    try:
        data = json.loads(bytes(payload).decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise SnapshotError("备份记录侧车不合法", "SNAPSHOT_INVALID", 422) from exc
    if not isinstance(data, dict):
        raise SnapshotError("备份记录侧车不合法", "SNAPSHOT_INVALID", 422)
    required = {
        "record_id",
        "project_id",
        "storage_key",
        "label",
        "created_at",
        "kind",
        "origin",
        "column_widths",
        "asset_hash",
        "artifacts",
        "snapshot",
    }
    if set(data) != required:
        raise SnapshotError("备份记录侧车不合法", "SNAPSHOT_INVALID", 422)
    design = decode_project_design(json.dumps(data["snapshot"], ensure_ascii=False))
    if design.project_id != data["project_id"]:
        raise SnapshotError("备份记录侧车不合法", "SNAPSHOT_INVALID", 422)
    return make_captured_record(
        design,
        record_id=data["record_id"],
        label=data["label"],
        created_at=data["created_at"],
        kind=data["kind"],
        origin=data["origin"],
        storage_source="full_set",
        column_widths=data["column_widths"],
        asset_hash=data["asset_hash"],
        artifacts=data["artifacts"],
    )
