"""C7-C sealed full-system capture, frozen pairs and publication.

One run consumes an already-claimed durable control run and:

1. holds managed-file removal protection from *before* the coherent SQLite snapshot
   until every captured referenced file is copied (ordinary DB writes continue);
2. captures a faithful whole-database image through the SQLite backup API (never a
   main-file copy or live WAL transplant);
3. inventories and copies only captured project/organization Logos and existing
   completed formal objects;
4. releases protection, then renders one fresh frozen snapshot and two real
   originals for every captured active project from the *staged* image/assets;
5. stages C2-compatible generated rows and canonical files inside the recovery image
   and normalizes captured+generated records into bounded sidecars;
6. verifies integrity/FKs/members, seals the closed manifest and moves the staging
   directory into ``sets/<set_id>`` before catalog completion.

It never starts threads/schedulers, never reads live design/Logo for rendering, never
repairs source rows and never deletes an older set.
"""

from __future__ import annotations

import errno
import hashlib
import json
import logging
import os
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import create_engine, event
from sqlalchemy.engine import URL, Engine

from src.config import AppConfig
from src.services import system_backup_inventory as inventory
from src.services import system_backup_manifest as manifest_module
from src.services import system_backup_pairs as pairs
from src.services import system_backup_storage as storage
from src.services.system_backup_control import ControlStore, DueRecord, RunView
from src.services.system_backup_errors import (
    SYSTEM_BACKUP_INTERNAL,
    SYSTEM_BACKUP_INTEGRITY_FAILED,
    SYSTEM_BACKUP_INVALID_INPUT,
    SYSTEM_BACKUP_STORAGE_FULL,
    SYSTEM_BACKUP_UNSUPPORTED,
    SystemBackupError,
)
from src.services.system_backup_guard import CaptureBlocked, capture_protection
from src.services.system_backup_types import MAX_MANIFEST_BYTES, BackupLimits, SetDescriptor
from src.utils import readonly_uri

logger = logging.getLogger("src.services.system_backup_service")
SYSTEM_PRODUCER = pairs.Producer(user_id=0, username="系统定时备份", auth_version=None)
_SCHEMA_FINGERPRINT_QUERY = "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name"
_QUICK_ACCOUNTING_MAX = 2**63 - 1
# Approved normalized formal-record ceiling; private, not a public limit or config knob.
_MAX_FORMAL_RECORDS = 100000


def _occurred_at() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _sha_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    total = 0
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    with os.fdopen(descriptor, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
            total += len(chunk)
    return digest.hexdigest(), total


def _fsync_file(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _fsync_dir(path: Path) -> None:
    """Sync one directory descriptor; a platform/IO error is left to the caller.

    Supported platform directory-sync errors (EIO/ENOSPC/EDQUOT/ESTALE/...) must not be
    silently swallowed: only genuine capability-absence is classified at the call site.
    """
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


_UNSUPPORTED_SYNC_ERRNOS = frozenset(
    value
    for value in (
        getattr(errno, "ENOSYS", None),
        getattr(errno, "ENOTSUP", None),
        getattr(errno, "EOPNOTSUPP", None),
        getattr(errno, "ENOTSUPP", None),
    )
    if value is not None
)


def _sync_failure(exc: OSError) -> SystemBackupError:
    """Classify a directory/file durability error; unsupported never becomes success."""
    if exc.errno in _UNSUPPORTED_SYNC_ERRNOS:
        return SystemBackupError(SYSTEM_BACKUP_UNSUPPORTED, "当前平台不支持安全的备份持久化，未完成", 422)
    if exc.errno in (errno.ENOSPC, errno.EDQUOT):
        return SystemBackupError(SYSTEM_BACKUP_STORAGE_FULL, "备份存储空间不足，未完成且未删除既有备份", 507)
    return SystemBackupError(SYSTEM_BACKUP_INTERNAL, "备份持久化失败，未完成", 500)


def _fsync_directories(leaves: Any, stop: Path) -> None:
    """Sync every leaf and its ancestor chain bottom-up, stopping at the private root.

    Never fsyncs an ancestor above ``stop`` (the private backup root).
    """
    stop = Path(os.path.abspath(stop))
    done: set[Path] = set()
    for leaf in sorted(
        {Path(os.path.abspath(item)) for item in leaves}, key=lambda path: len(path.parts), reverse=True
    ):
        current = leaf
        while current not in done:
            if not current.is_relative_to(stop):
                raise SystemBackupError(SYSTEM_BACKUP_INTERNAL, "备份持久化路径不在私有根内", 500)
            _fsync_dir(current)
            done.add(current)
            if current == stop:
                break
            current = current.parent


def _app_version() -> str:
    try:
        blob = (Path(__file__).resolve().parents[3] / "frontend" / "package.json").read_text(encoding="utf-8")
        value = json.loads(blob)["version"]
        if isinstance(value, str) and 0 < len(value) <= 64:
            return value
    except (OSError, KeyError, TypeError, ValueError):
        pass
    return "unavailable"


def _installation_id(config: AppConfig) -> str:
    """Stable opaque installation identity derived from this deployment's private root.

    No raw path is stored in the manifest — only a one-way digest.
    """
    return hashlib.sha256(os.path.abspath(config.system_backup_root).encode("utf-8")).hexdigest()[:32]


def _schema_fingerprint(database: Path) -> str:
    connection = sqlite3.connect(readonly_uri(database), uri=True)
    try:
        rows = connection.execute(_SCHEMA_FINGERPRINT_QUERY).fetchall()
    finally:
        connection.close()
    payload = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class _Deadline:
    def __init__(self, stop: Callable[[], bool] | None, absolute: float, clock: Callable[[], float]) -> None:
        self._stop = stop
        self._absolute = absolute
        self._clock = clock

    def check(self) -> None:
        if self._stop is not None and self._stop():
            raise inventory.BackupStopped()
        if self._clock() > self._absolute:
            raise inventory.CaptureDeadline()


def _reserve_check(config: AppConfig, target: Path, upcoming: int, limits: BackupLimits) -> None:
    """Preserve the approved floor + 2x unused C6 protection headroom on the same device.

    An unconfirmable target/database device identity fails closed, never as a silent
    "not same device" that would drop the C6 reserve requirement.
    """
    try:
        stats = os.statvfs(str(target))
        free = stats.f_bavail * stats.f_frsize
    except OSError as exc:
        raise SystemBackupError(SYSTEM_BACKUP_STORAGE_FULL, "备份存储空间不可确认，未执行备份", 507) from exc
    try:
        same_device = _device_id(target) == _device_id(Path(config.db_path).parent)
    except OSError as exc:
        raise SystemBackupError(SYSTEM_BACKUP_INTERNAL, "备份存储设备不可确认，未执行备份", 500) from exc
    reserve = 2 * _protection_headroom(config) if same_device else 0
    if free < (1 << 30) + reserve + max(upcoming, 0):
        raise SystemBackupError(SYSTEM_BACKUP_STORAGE_FULL, "备份存储空间不足，未删除任何既有备份", 507)


_SAFETY_COLUMNS = (
    "accounting_version, scheduled_limit_bytes, protection_limit_bytes, scheduled_stored_bytes,"
    " protection_stored_bytes, scheduled_snapshot_count, protection_snapshot_count"
)


def _device_id(path: Path) -> int:
    """Device id of an existing path; an unconfirmable identity is an error, not False."""
    return os.stat(os.path.abspath(path)).st_dev


def _protection_headroom(config: AppConfig) -> int:
    """Read the validated live C6 accounting read-only; unknown/broken state fails closed.

    A missing table/row/column, a query failure, an untrusted accounting version, a
    broken paired budget or an out-of-range counter is NEVER treated as a zero reserve;
    only an explicit ``(NULL, NULL)`` configured-unconfigured ledger yields zero.
    """
    try:
        connection = sqlite3.connect(readonly_uri(config.db_path), uri=True)
    except sqlite3.Error as exc:
        raise SystemBackupError(SYSTEM_BACKUP_INTERNAL, "无法确认安全存储预算，未执行备份", 500) from exc
    try:
        row = connection.execute(f"SELECT {_SAFETY_COLUMNS} FROM design_quick_safety_state WHERE id=1").fetchone()
    except sqlite3.Error as exc:
        raise SystemBackupError(SYSTEM_BACKUP_INTERNAL, "安全存储预算不可信，未执行备份", 500) from exc
    finally:
        connection.close()
    if row is None:
        raise SystemBackupError(SYSTEM_BACKUP_INTERNAL, "安全存储预算不可信，未执行备份", 500)
    version, scheduled_limit, protection_limit, scheduled_stored, protection_stored, count_a, count_b = row
    if type(version) is not int or version != 1:
        raise SystemBackupError(SYSTEM_BACKUP_INTERNAL, "安全存储预算不可信，未执行备份", 500)
    if not _valid_limits(scheduled_limit, protection_limit):
        raise SystemBackupError(SYSTEM_BACKUP_INTERNAL, "安全存储预算不可信，未执行备份", 500)
    counters = (scheduled_stored, protection_stored, count_a, count_b)
    if not all(type(value) is int and 0 <= value <= _QUICK_ACCOUNTING_MAX for value in counters):
        raise SystemBackupError(SYSTEM_BACKUP_INTERNAL, "安全存储预算不可信，未执行备份", 500)
    if protection_limit is None:
        return 0  # explicit configured-unconfigured ledger, a known zero reserve
    return max(protection_limit - protection_stored, 0)


def _valid_limits(scheduled: object, protection: object) -> bool:
    if scheduled is None and protection is None:
        return True
    return all(type(value) is int and 1 <= value <= _QUICK_ACCOUNTING_MAX for value in (scheduled, protection))


@dataclass
class _Context:
    config: AppConfig
    run: RunView
    run_id: str
    origin: str
    limits: BackupLimits
    root: Path
    stage: Path
    database: Path
    set_id: str
    deadline: _Deadline
    capture_deadline: float
    clock: Callable[[], float]


def _open_engine(database: Path) -> Engine:
    engine = create_engine(
        URL.create("sqlite+pysqlite", database=str(database)), connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine, "connect")
    def _configure(connection: Any, _record: Any) -> None:
        connection.execute("PRAGMA foreign_keys=ON")

    return engine


_BACKUP_PAGES = 128
_BACKUP_RETRY_SLEEP = 0.01
# Bounded SQLite busy wait for the source/destination connections used by the snapshot.
_BACKUP_BUSY_TIMEOUT = 0.05


def _capture_progress(context: "_Context") -> Callable[[int, int, int], None]:
    """Per-step stop/remaining-budget check inside the SQLite backup loop.

    Raising from this callback aborts the in-progress ``Connection.backup`` call; the
    exception then unwinds through the caller, which closes both handles before the
    capture protection context exits.
    """

    def check(_status: int, _remaining: int, _total: int) -> None:
        if context.deadline._stop is not None and context.deadline._stop():
            raise inventory.BackupStopped()
        if context.clock() > context.capture_deadline:
            raise inventory.CaptureDeadline()

    return check


def _capture_database(context: _Context) -> tuple[int, int]:
    """Faithful bounded-step SQLite backup of the live DB into staging; never a file copy."""
    context.database.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _reserve_check(context.config, context.root, os.path.getsize(context.config.db_path), context.limits)
    source = sqlite3.connect(context.config.db_path, timeout=_BACKUP_BUSY_TIMEOUT)
    try:
        destination = sqlite3.connect(context.database, timeout=_BACKUP_BUSY_TIMEOUT)
        try:
            source.backup(
                destination,
                pages=_BACKUP_PAGES,
                progress=_capture_progress(context),
                sleep=_BACKUP_RETRY_SLEEP,
            )
            destination.execute("PRAGMA journal_mode=DELETE")
            check = destination.execute("PRAGMA integrity_check").fetchone()
            if not check or check[0] != "ok":
                raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "备份数据库完整性校验失败", 422)
        finally:
            destination.close()
    finally:
        source.close()
    return _sha_file(context.database)


def _copy_captured_files(context: _Context, files: tuple[inventory.InventoryFile, ...]) -> None:
    for item in files:
        context.deadline.check()
        destination = context.stage / item.logical_name
        destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        storage.copy_file_verified(
            item.source,
            destination,
            expected_sha256=item.sha256,
            expected_bytes=item.byte_count,
            deadline=context.capture_deadline,
            clock=context.clock,
        )
    if context.clock() > context.capture_deadline:
        raise inventory.CaptureDeadline()


def _capture_phase(context: _Context, authorize: Callable[[], None]) -> tuple[inventory.Inventory, tuple[int, int]]:
    """Protection-held capture: authorize, snapshot, capture DB hash, inventory, copy."""
    try:
        with capture_protection(timeout=context.limits.capture_deadline_seconds, stop=context.deadline._stop):
            if context.origin == "manual":
                authorize()
            source_hash, source_bytes = _capture_database(context)
            inventory_result = inventory.capture_inventory(
                context.database,
                context.config,
                limits=context.limits,
                stop=context.deadline._stop,
                deadline=context.capture_deadline,
                clock=context.clock,
            )
            _copy_captured_files(context, inventory_result.files)
            return inventory_result, (source_hash, source_bytes)
    except CaptureBlocked as exc:
        raise inventory.BackupStopped() from exc


def _resolve_logo_from_stage(stage: Path, name: str) -> bytes:
    return (stage / "logos" / name).read_bytes()


def _render_pairs(
    context: _Context,
    engine: Engine,
    inv: inventory.Inventory,
    render_workspace: Path,
) -> list[pairs.RenderedPair]:
    rendered: list[pairs.RenderedPair] = []
    logo_by_project = _project_logo_paths(engine)
    for project in inv.projects:
        if project.deleted:
            continue
        context.deadline.check()
        logo_name = logo_by_project.get(project.project_id)
        logo = _resolve_logo_from_stage(context.stage, logo_name) if logo_name else None
        _reserve_check(context.config, context.root, 128 * 1024 * 1024, context.limits)
        rendered.append(
            pairs.render_project_pair(
                engine,
                project.project_id,
                resolve_logo=lambda _design, _logo=logo: _logo,
                parent=render_workspace,
                stop=context.deadline._stop,
            )
        )
    return rendered


def _project_logo_paths(engine: Engine) -> dict[int, str | None]:
    from sqlalchemy import text
    from sqlalchemy.orm import Session

    with Session(engine) as session:
        rows = session.execute(text("SELECT id, company_logo_path FROM project")).all()
    return {int(row[0]): row[1] for row in rows}


def _project_logo_paths(engine: Engine) -> dict[int, str | None]:
    from sqlalchemy import text
    from sqlalchemy.orm import Session

    with Session(engine) as session:
        rows = session.execute(text("SELECT id, company_logo_path FROM project")).all()
    return {int(row[0]): row[1] for row in rows}


def _install_rendered(
    context: _Context,
    engine: Engine,
    rendered: pairs.RenderedPair,
    *,
    origin: str,
    producer: pairs.Producer,
) -> list[manifest_module.ManifestEntry]:
    target = context.stage / "history" / "objects" / rendered.storage_key
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    entries: list[manifest_module.ManifestEntry] = []
    for artifact in rendered.artifacts:
        source = rendered.directory / f"{artifact.kind}.docx"
        storage.copy_file_verified(
            source,
            target / f"{artifact.kind}.docx",
            expected_sha256=artifact.sha256,
            expected_bytes=artifact.byte_count,
        )
        entries.append(
            manifest_module.ManifestEntry(
                logical_name=f"history/objects/{rendered.storage_key}/{artifact.kind}.docx",
                byte_count=artifact.byte_count,
                sha256=artifact.sha256,
            )
        )
    if rendered.asset_hash is not None:
        logo_name = _project_logo_paths(engine).get(rendered.project_id)
        logo = _resolve_logo_from_stage(context.stage, logo_name) if logo_name else None
        if logo is None or hashlib.sha256(logo).hexdigest() != rendered.asset_hash:
            raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "冻结 Logo 与被捕获文件不一致", 422)
        (target / "logo.bitmap").write_bytes(logo)
        _fsync_file(target / "logo.bitmap")
        entries.append(
            manifest_module.ManifestEntry(
                logical_name=f"history/objects/{rendered.storage_key}/logo.bitmap",
                byte_count=len(logo),
                sha256=rendered.asset_hash,
            )
        )
    pairs.stage_generated_record(engine, rendered, origin=origin, producer=producer)
    return entries


def _finalize_database(context: _Context, engine: Engine) -> tuple[str, int]:
    engine.dispose()
    connection = sqlite3.connect(context.database)
    try:
        connection.execute("PRAGMA journal_mode=DELETE")
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        integrity = connection.execute("PRAGMA integrity_check").fetchone()
        if not integrity or integrity[0] != "ok":
            raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "恢复数据库完整性校验失败", 422)
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "恢复数据库外键校验失败", 422)
    finally:
        connection.close()
    for suffix in ("-wal", "-shm", "-journal"):
        if os.path.exists(str(context.database) + suffix):
            raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "恢复数据库仍包含临时日志", 422)
    return _sha_file(context.database)


def _claim_due_provenance(control: ControlStore, run_id: str) -> DueRecord | None:
    due = control.get_last_due()
    if due is None or due.run_id != run_id:
        return None
    return due


def _provenance(
    context: _Context,
    control: ControlStore,
    inv: inventory.Inventory,
    record_counts: dict[int, int],
    base_hash: str,
    base_bytes: int,
) -> manifest_module.Provenance:
    run = context.run
    if context.origin == "manual":
        if run.actor_user_id is None or run.actor_username is None or run.auth_version is None:
            raise SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, "手动备份缺少操作者身份", 422)
        return manifest_module.Provenance(
            installation_id=_installation_id(context.config),
            renderer_version="frozen-word-v1",
            actor_kind="manual",
            actor_user_id=int(run.actor_user_id),
            actor_username=run.actor_username,
            auth_version=int(run.auth_version),
            schedule_local_date=None,
            schedule_time=None,
            schedule_zone=None,
            schedule_offset_minutes=None,
            capture_started_at=run.capture_started_at or _occurred_at(),
            source_database_sha256=base_hash,
            source_database_bytes=base_bytes,
            projects=tuple(
                manifest_module.ProjectProvenance(
                    project_id=item.project_id,
                    deleted=item.deleted,
                    incarnation=item.incarnation,
                    records_count=record_counts.get(item.project_id, 0),
                )
                for item in inv.projects
            ),
        )
    due = _claim_due_provenance(control, context.run_id)
    if due is None:
        raise SystemBackupError(SYSTEM_BACKUP_INTERNAL, "计划备份缺少计划来源", 500)
    if run.actor_user_id is not None or run.actor_username is not None:
        raise SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, "系统备份不得绑定真实账号", 422)
    return manifest_module.Provenance(
        installation_id=_installation_id(context.config),
        renderer_version="frozen-word-v1",
        actor_kind="system",
        actor_user_id=None,
        actor_username=None,
        auth_version=None,
        schedule_local_date=due.local_date,
        schedule_time=due.time,
        schedule_zone=due.zone,
        schedule_offset_minutes=due.offset_minutes,
        capture_started_at=run.capture_started_at or _occurred_at(),
        source_database_sha256=base_hash,
        source_database_bytes=base_bytes,
        projects=tuple(
            manifest_module.ProjectProvenance(
                project_id=item.project_id,
                deleted=item.deleted,
                incarnation=item.incarnation,
                records_count=record_counts.get(item.project_id, 0),
            )
            for item in inv.projects
        ),
    )


def _record_counts(sidecars: list[pairs.Sidecar]) -> dict[int, int]:
    counts: dict[int, int] = {}
    for item in sidecars:
        counts[item.project_id] = counts.get(item.project_id, 0) + 1
    return counts


def _check_record_count(count: int, *, limit: int = _MAX_FORMAL_RECORDS) -> None:
    """Refuse a set whose final normalized formal descriptors exceed the record ceiling.

    ``limit`` is a per-call internal threshold (tests may pass a tighter one); production
    always uses the approved default.
    """
    if count > limit:
        raise SystemBackupError(SYSTEM_BACKUP_STORAGE_FULL, "备份正式记录数量超出上限，未完成", 507)


def _write_project_index(context: _Context) -> manifest_module.ManifestEntry:
    """Stream a closed captured-project index into the private staging tree.

    Check source name sizes before fetching their text; bound the encoded output
    while writing. This reads the staged image, not live project data.
    """
    from src.services.system_backup_reader import MAX_PROJECT_INDEX_BYTES, PROJECT_INDEX_NAME

    path = context.stage / PROJECT_INDEX_NAME
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    digest = hashlib.sha256()
    count = 0
    connection = sqlite3.connect(readonly_uri(context.database), uri=True)
    try:
        sizes = connection.execute("SELECT COALESCE(SUM(length(CAST(name AS BLOB))),0) FROM project").fetchone()
        if sizes[0] > MAX_PROJECT_INDEX_BYTES:
            raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "备份项目索引超出大小上限", 422)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags, 0o600)
        with os.fdopen(descriptor, "wb") as stream:

            def write(blob: bytes) -> None:
                nonlocal count
                context.deadline.check()
                count += len(blob)
                if count > MAX_PROJECT_INDEX_BYTES:
                    raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "备份项目索引超出大小上限", 422)
                stream.write(blob)
                digest.update(blob)

            write(b'{"projects":[')
            first = True
            for project_id, name in connection.execute("SELECT id,name FROM project ORDER BY id"):
                if not first:
                    write(b",")
                first = False
                write(
                    json.dumps(
                        {"project_id": project_id, "name": name},
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    ).encode("utf-8")
                )
            write(b'],"version":1}')
    finally:
        connection.close()
    return manifest_module.ManifestEntry(logical_name=PROJECT_INDEX_NAME, byte_count=count, sha256=digest.hexdigest())


def _seal(
    context: _Context,
    control: ControlStore,
    inv: inventory.Inventory,
    base: tuple[str, int],
    final: tuple[str, int],
    sidecar_descriptors: list[pairs.SidecarDescriptor],
    record_counts: dict[int, int],
    generated_entries: list[manifest_module.ManifestEntry],
    *,
    app_version: str | None = None,
) -> SetDescriptor:
    entries = [
        manifest_module.ManifestEntry(logical_name=item.logical_name, byte_count=item.byte_count, sha256=item.sha256)
        for item in inv.files
    ]
    entries.extend(generated_entries)
    entries.append(
        manifest_module.ManifestEntry(logical_name="database/main.sqlite3", byte_count=final[1], sha256=final[0])
    )
    for descriptor in sidecar_descriptors:
        entries.append(
            manifest_module.ManifestEntry(
                logical_name=descriptor.sidecar_name,
                byte_count=descriptor.sidecar_bytes,
                sha256=descriptor.sidecar_sha256,
            )
        )
    project_index = _write_project_index(context)
    entries.append(project_index)
    # Final whole-set admission BEFORE the manifest exists: every member once + manifest.
    if len(entries) + 1 > context.limits.max_files:
        raise SystemBackupError(SYSTEM_BACKUP_STORAGE_FULL, "备份文件数量超出上限，未完成", 507)
    _check_record_count(len(sidecar_descriptors))
    records = tuple(
        manifest_module.RecordDescriptor(
            record_id=item.record_id,
            project_id=item.project_id,
            sidecar_name=item.sidecar_name,
            sidecar_sha256=item.sidecar_sha256,
            sidecar_bytes=item.sidecar_bytes,
        )
        for item in sidecar_descriptors
    )
    built = manifest_module.build_manifest(
        set_id=context.set_id,
        run_id=context.run_id,
        origin=context.origin,
        captured_at=context.run.capture_started_at or _occurred_at(),
        completed_at=_occurred_at(),
        app_version=_app_version() if app_version is None else app_version,
        schema_fingerprint=_schema_fingerprint(context.database),
        database_entry="database/main.sqlite3",
        database_sha256=final[0],
        database_bytes=final[1],
        entries=tuple(entries),
        records=records,
        provenance=_provenance(context, control, inv, record_counts, base[0], base[1]),
    )
    if final[1] > context.limits.max_db_bytes:
        raise SystemBackupError(SYSTEM_BACKUP_STORAGE_FULL, "备份数据库超出大小上限", 507)
    manifest_module.verify_members(context.stage, built)
    blob = built.to_bytes()
    # The exact canonical bytes that would be written; equality is admitted.
    if len(blob) > context.limits.max_manifest_bytes:
        raise SystemBackupError(SYSTEM_BACKUP_STORAGE_FULL, "备份清单超出大小上限，未完成", 507)
    total = sum(entry.byte_count for entry in entries) + len(blob)
    if total > context.limits.max_set_bytes:
        raise SystemBackupError(SYSTEM_BACKUP_STORAGE_FULL, "备份集超出大小上限", 507)
    (context.stage / "manifest.json").write_bytes(blob)
    sync_files = [context.stage / "manifest.json", context.database, context.stage / project_index.logical_name]
    sync_files.extend(context.stage / item.logical_name for item in inv.files)
    for entry in generated_entries:
        sync_files.append(context.stage / entry.logical_name)
    for descriptor in sidecar_descriptors:
        sync_files.append(context.stage / descriptor.sidecar_name)
    try:
        for path in sync_files:
            _fsync_file(path)
        _fsync_directories({path.parent for path in sync_files}, context.root)
    except OSError as exc:
        raise _sync_failure(exc) from exc
    manifest_sha256 = hashlib.sha256(blob).hexdigest()
    return SetDescriptor(
        set_id=context.set_id,
        run_id=context.run_id,
        origin=context.origin,
        captured_at=built.captured_at,
        completed_at=built.completed_at,
        byte_count=total,
        project_count=len(inv.projects),
        active_project_count=sum(1 for item in inv.projects if not item.deleted),
        manifest_sha256=manifest_sha256,
        usable=True,
    )


def _publish(context: _Context, descriptor: SetDescriptor) -> None:
    sets = context.root / "sets"
    target = sets / context.set_id
    if os.path.lexists(target):
        raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "备份集目标已存在", 422)
    _reserve_check(context.config, context.root, descriptor.byte_count, context.limits)
    # The staged tree's directory chain is durable before the move makes it live.
    try:
        _fsync_directories({context.stage}, context.root)
    except OSError as exc:
        raise _sync_failure(exc) from exc
    try:
        os.rename(context.stage, target)
    except OSError as exc:
        raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "备份集发布失败，未完成", 422) from exc
    # Sync both affected parents (staging + sets, up to the private root) before catalog.
    try:
        _fsync_directories({sets, context.stage.parent, context.root}, context.root)
    except OSError as exc:
        raise _sync_failure(exc) from exc


def _error_code(exc: BaseException) -> tuple[str, str, str]:
    if isinstance(exc, inventory.BackupStopped) or isinstance(exc, pairs.PairStopped):
        return "interrupted", "SYSTEM_BACKUP_INTERRUPTED", "备份已停止，未完成"
    if isinstance(exc, inventory.CaptureDeadline):
        return "failed", "SYSTEM_BACKUP_CAPTURE_TIMEOUT", "备份捕获超时，未完成"
    if isinstance(exc, SystemBackupError):
        return "failed", exc.code, exc.detail
    from src.services.design_snapshot_service import SnapshotError

    if isinstance(exc, SnapshotError):
        return "failed", exc.code, "备份内正式原件生成失败，未完成"
    return "failed", SYSTEM_BACKUP_INTERNAL, "备份未完成"


def run_full_backup(
    config: AppConfig,
    run_id: str,
    *,
    stop: Callable[[], bool] | None,
    control: ControlStore,
    authorize_manual: Callable[[], Any] | None = None,
    limits: BackupLimits | None = None,
) -> SetDescriptor:
    """Consume one claimed durable run and produce a verified sealed set (or a safe failure)."""
    limits = limits or BackupLimits()
    clock = time.monotonic
    run = control.get_run(run_id)
    if run.status not in {"accepted", "capturing"}:
        raise SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, "备份任务当前不可执行", 409)
    if run.origin == "manual" and authorize_manual is None:
        control.transition(
            run_id, to="failed", error_code="SYSTEM_BACKUP_INVALID_INPUT", error_detail="手动备份缺少当前管理员授权"
        )
        raise SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, "手动备份缺少当前管理员授权", 403)

    def authorize() -> None:
        if authorize_manual is None:
            raise SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, "手动备份缺少当前管理员授权", 403)
        if not authorize_manual():
            raise SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, "手动备份授权已失效", 403)

    root = storage.backup_root(config)
    set_id = os.urandom(16).hex()
    stage = storage.stage_directory(config, set_id)
    if os.path.lexists(stage):
        raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "备份暂存目录已存在", 422)
    stage.mkdir(mode=0o700)
    database = stage / "database" / "main.sqlite3"
    run_deadline = clock() + limits.run_deadline_seconds
    context = _Context(
        config=config,
        run=run,
        run_id=run_id,
        origin=run.origin,
        limits=limits,
        root=root,
        stage=stage,
        database=database,
        set_id=set_id,
        deadline=_Deadline(stop, run_deadline, clock),
        capture_deadline=clock() + limits.capture_deadline_seconds,
        clock=clock,
    )
    render_workspace = root / "staging" / f"{set_id}-render"
    engine: Engine | None = None
    try:
        control.transition(run_id, to="capturing")
        # Refresh the run so the manifest uses the REAL capture start (set by this
        # transition), not a stale 'accepted' view or the later seal time.
        context.run = control.get_run(run_id)
        if context.run.capture_started_at is None:
            raise SystemBackupError(SYSTEM_BACKUP_INTERNAL, "备份捕获开始时间缺失，未完成", 500)
        inv, base = _capture_phase(context, authorize)
        context.deadline.check()
        control.transition(run_id, to="rendering")
        engine = _open_engine(database)
        render_workspace.mkdir(mode=0o700)
        generated_entries: list[manifest_module.ManifestEntry] = []
        try:
            rendered_pairs = _render_pairs(context, engine, inv, render_workspace)
            producer = _producer(run)
            for rendered in rendered_pairs:
                context.deadline.check()
                generated_entries.extend(
                    _install_rendered(context, engine, rendered, origin=run.origin, producer=producer)
                )
            sidecars = pairs.build_sidecars(engine)
            descriptors = pairs.write_sidecars(stage / "records", sidecars) if sidecars else []
        finally:
            import shutil

            shutil.rmtree(render_workspace, ignore_errors=True)
        final = _finalize_database(context, engine)
        engine = None
        control.transition(run_id, to="verifying")
        app_version = _app_version()
        descriptor = _seal(
            context,
            control,
            inv,
            base,
            final,
            descriptors,
            _record_counts(sidecars),
            generated_entries,
            app_version=app_version,
        )
        if run.origin == "manual":
            authorize()
        control.transition(run_id, to="publishing", set_id=set_id)
        _publish(context, descriptor)
        control.register_set(descriptor)
        if app_version == "unavailable":
            logger.warning(
                "system backup recorded without app version: this backup cannot be restored in the application"
            )
        control.transition(run_id, to="complete", set_id=set_id)
        return descriptor
    except BaseException as exc:
        if engine is not None:
            engine.dispose()
        state, code, detail = _error_code(exc)
        try:
            control.transition(
                run_id, to="interrupted" if state == "interrupted" else "failed", error_code=code, error_detail=detail
            )
        except SystemBackupError:
            pass
        if isinstance(exc, SystemBackupError):
            raise
        raise


def _producer(run: RunView) -> pairs.Producer:
    if run.origin == "manual":
        if run.actor_user_id is None or run.actor_username is None or run.auth_version is None:
            raise SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, "手动备份缺少操作者身份", 422)
        return pairs.Producer(
            user_id=int(run.actor_user_id), username=run.actor_username, auth_version=int(run.auth_version)
        )
    return SYSTEM_PRODUCER


def _catalog_contains(control: ControlStore, set_id: str) -> bool:
    """Page the whole catalog; never stop at the first page of sets."""
    page = 1
    limit = 100
    while True:
        chunk = control.list_sets(page=page, limit=limit)
        if any(item.set_id == set_id for item in chunk.items):
            return True
        if page * limit >= chunk.total:
            return False
        page += 1


def _verify_sealed_identity(run: RunView, manifest: manifest_module.BackupManifest) -> None:
    """Strict manifest/run/set/actor bindings; a mismatch is never a usable set."""
    if manifest.set_id != run.set_id or manifest.run_id != run.run_id:
        raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "发布备份集身份不匹配", 422)
    if manifest.origin != run.origin:
        raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "发布备份集身份不匹配", 422)
    actor = manifest.provenance
    if run.origin == "manual":
        if (
            actor.actor_kind != "manual"
            or actor.actor_user_id != run.actor_user_id
            or actor.actor_username != run.actor_username
            or actor.auth_version != run.auth_version
        ):
            raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "发布备份集身份不匹配", 422)
    elif actor.actor_kind != "system" or actor.actor_user_id is not None or actor.actor_username is not None:
        raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "发布备份集身份不匹配", 422)
    if manifest.database_entry != "database/main.sqlite3":
        raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "发布备份集身份不匹配", 422)


def _verify_published_set(target: Path, run: RunView) -> manifest_module.BackupManifest:
    """Full exact member/hash verification of the on-disk sealed set before promotion.

    The recovery image is compared byte/hash-wise against the producer-verified image
    recorded in the sealed manifest (no SQL is executed against the package here), and
    every declared member must be present/unique with no unexpected extras.
    """
    from src.services import system_backup_reader as reader

    try:
        blob = storage.read_file_bounded(target / "manifest.json", max_bytes=MAX_MANIFEST_BYTES)
    except (SystemBackupError, OSError) as exc:
        raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "发布备份集缺失或校验失败", 422) from exc
    try:
        manifest = manifest_module.parse_manifest(blob, max_bytes=MAX_MANIFEST_BYTES)
        # The sealed manifest is canonical: any non-canonical/rewritten byte form is refused.
        if manifest.to_bytes() != blob:
            raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "发布备份集缺失或校验失败", 422)
        _verify_sealed_identity(run, manifest)
        entry = next(item for item in manifest.entries if item.logical_name == manifest.database_entry)
        if entry.sha256 != manifest.database_sha256 or entry.byte_count != manifest.database_bytes:
            raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "发布备份集缺失或校验失败", 422)
        reader.verify_sealed_members(target, manifest)
    except SystemBackupError:
        raise
    except (OSError, ValueError) as exc:
        raise SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, "发布备份集缺失或校验失败", 422) from exc
    return manifest


def reconcile_publication(config: AppConfig, control: ControlStore, run_id: str) -> str:
    """Reconcile one publishing run whose move/catalog/response outcome was lost.

    Uses only the exact run identity and the on-disk sealed set (manifest hash) — never
    guesses success. A publishing run whose exact ``sets/<set_id>`` exists with a fully
    verified manifest, matching identity/actor and every declared member byte-for-byte
    intact is completed/cataloged idempotently; anything else is failed with a fixed safe
    error. Never deletes an older set or mutates the live DB.
    """
    run = control.get_run(run_id)
    if run.status != "publishing":
        return run.status
    if run.set_id is None:
        control.transition(
            run_id, to="failed", error_code=SYSTEM_BACKUP_INTEGRITY_FAILED, error_detail="发布状态缺少备份集标识"
        )
        return "failed"
    root = storage.backup_root(config)
    target = root / "sets" / run.set_id
    with storage.set_read_lease(target.parent, target.name):
        try:
            manifest = _verify_published_set(target, run)
        except SystemBackupError as exc:
            control.transition(run_id, to="failed", error_code=exc.code, error_detail=exc.detail)
            raise
        if not _catalog_contains(control, run.set_id):
            manifest_blob = manifest.to_bytes()
            total = sum(entry.byte_count for entry in manifest.entries) + len(manifest_blob)
            control.register_set(
                SetDescriptor(
                    set_id=run.set_id,
                    run_id=run_id,
                    origin=run.origin,
                    captured_at=manifest.captured_at,
                    completed_at=manifest.completed_at,
                    byte_count=total,
                    project_count=len(manifest.provenance.projects),
                    active_project_count=sum(1 for item in manifest.provenance.projects if not item.deleted),
                    manifest_sha256=hashlib.sha256(manifest_blob).hexdigest(),
                    usable=True,
                )
            )
        control.transition(run_id, to="complete", set_id=run.set_id)
        return "complete"
