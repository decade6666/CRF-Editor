"""数据库 Session 管理"""

import errno
import logging
import os
import re
import stat
import threading
import time
from dataclasses import dataclass

from sqlalchemy import create_engine, event, text, inspect

from sqlalchemy.engine import URL, Connection, Engine

from sqlalchemy.orm import Session


_FORM_FIELD_CANONICAL_COLUMNS = (
    ("id", None),
    ("form_id", None),
    ("field_definition_id", None),
    ("is_log_row", "0"),
    ("order_index", None),
    ("required", "0"),
    ("label_override", "NULL"),
    ("help_text", "NULL"),
    ("default_value", "NULL"),
    ("inline_mark", "0"),
    ("bg_color", "NULL"),
    ("text_color", "NULL"),
    ("label_bold", "1"),
    ("label_font_size", "NULL"),
    ("created_at", "CURRENT_TIMESTAMP"),
    ("updated_at", "CURRENT_TIMESTAMP"),
)

_FORM_FIELD_REQUIRED_SOURCE_COLUMNS = frozenset(
    {
        "id",
        "form_id",
        "field_definition_id",
        "order_index",
    }
)


from src.config import AppConfig, get_config

from src.models import Base
from src.services.admin_bootstrap_service import heal_reserved_admin_account
from src.utils import generate_code


logger = logging.getLogger("src.database")


_engine = None
_engine_lock = threading.RLock()
_engine_stats_lock = threading.Lock()
_engine_stats: dict[str, int] | None = None
_CHECKOUT_OWNED_INFO_KEY = "_crf_c8_checked_out"


class EngineQuiescenceError(RuntimeError):
    """The business database cannot be proven quiescent for maintenance."""

    def __init__(self, reason: str, *, checked_out: int = 0, open_handles: int = 0) -> None:
        super().__init__(reason)
        self.reason = reason
        self.checked_out = checked_out
        self.open_handles = open_handles


@dataclass(frozen=True)
class EngineQuiescenceProof:
    checked_out_connections: int
    open_db_handles: int
    disposed_engine: bool


_RECOVERY_MARKER_INFIX = ".crf-recovery-"
_BRANCH_R_MESSAGE = (
    "检测到系统恢复文件。整组文件指主文件、-wal、-shm、-journal，存在的都算。"
    "只把截断路径的整组文件移到其他目录保存；不要移动、替换或新建配置路径的文件，"
    "也不要改动任何 .crf-recovery- 文件。然后启动，让自动恢复先完成。如果需要的是移走的那组数据，"
    "请等应用正常启动后再停止服务，先移走配置路径的整组文件，再把那组数据整组放到配置路径并对应改名。"
    "如果启动后应用里没有数据，移走的那组很可能才是当前数据：不要录入，立即停止服务并按上一句处理。"
    "如果仍处于受限模式，不要再改动文件，请联系支持。"
)
_BRANCH_N_MESSAGE = (
    "A. 截断文件是当前数据（配置路径不存在或为 0 字节时通常如此）：先把配置路径的整组文件"
    "（主文件、-wal、-shm、-journal，存在的都算）移到其他目录，再把截断文件整组移到配置路径并对应改名。\n"
    "B. 配置路径的文件是当前数据：把截断文件整组移到其他目录。若截断文件属于其他程序、不能移动，"
    "则把配置路径的整组文件在同一目录内改为不含 ? 的名称，并修改 database.path / CRF_DATABASE_PATH。"
    "如果 ? 在上级目录的名称里，不要自行移动，请联系支持。"
)


def _stat_result(path: str) -> tuple[os.stat_result | None, str | None]:
    """Return (stat, error text); an absent path (ENOENT/ENOTDIR) is (None, None)."""
    try:
        return os.stat(path), None
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ENOTDIR):
            return None, None
        return None, exc.strerror or type(exc).__name__


def _is_dangling_symlink(path: str) -> bool:
    try:
        info = os.lstat(path)
    except OSError:
        return False
    if not stat.S_ISLNK(info.st_mode):
        return False
    try:
        os.stat(path)
    except OSError as exc:
        return exc.errno in (errno.ENOENT, errno.ENOTDIR)
    return False


def _refusal_reason(truncated: str, real: str) -> str | None:
    """Decide whether old truncated-path data could be hidden; never opens any file."""
    if _is_dangling_symlink(truncated):
        return f"截断路径 {truncated} 是指向不存在目标的符号链接"
    for suffix in ("", "-wal", "-journal"):
        candidate = real + suffix
        info, error = _stat_result(candidate)
        if error is not None:
            return f"无法检查 {candidate}：{error}"
        if info is not None and stat.S_ISREG(info.st_mode) and info.st_size > 0:
            return f"{candidate} 是 {info.st_size} 字节的普通文件"
    return None


def _describe_file(path: str) -> str | None:
    try:
        link_info = os.lstat(path)
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ENOTDIR):
            return None
        return f"无法检查（{exc.strerror or type(exc).__name__}）"
    if stat.S_ISLNK(link_info.st_mode):
        try:
            info = os.stat(path)
        except OSError as exc:
            return f"无法检查（符号链接目标不可访问：{exc.strerror or type(exc).__name__}）"
    else:
        info = link_info
    if not stat.S_ISREG(info.st_mode):
        return None
    moment = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(info.st_mtime))
    return f"{info.st_size} 字节，修改时间 {moment}"


def _collect_file_lines(exact: str, real: str) -> list[str]:
    lines: list[str] = []
    seen: set[str] = set()
    for label, base in (("配置路径", exact), ("截断路径", real)):
        for suffix in ("", "-wal", "-shm", "-journal"):
            path = base + suffix
            if path in seen:
                continue
            description = _describe_file(path)
            if description is None:
                continue
            seen.add(path)
            lines.append(f"{label}：{path}（{description}）")
    return lines


def _has_recovery_files(exact: str) -> bool:
    directory = os.path.dirname(exact) or "."
    prefix = os.path.basename(exact) + _RECOVERY_MARKER_INFIX
    try:
        names = os.listdir(directory)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True
    return any(name.startswith(prefix) for name in names)


def _branch_message(exact: str) -> str:
    if _has_recovery_files(exact):
        return _BRANCH_R_MESSAGE
    return _BRANCH_N_MESSAGE


def _build_refusal_message(path: str, truncated: str, real: str, reason: str) -> str:
    lines = [
        "本次启动已停止，未创建或移动任何文件。",
        "原因：数据库路径包含 '?'，旧版本会把路径拼进连接地址并在 '?' 处截断，"
        f"实际打开的是截断路径，可能隐藏或误用现有数据（{reason}）。",
        f"截断路径={truncated}，配置路径={path}。",
    ]
    if os.path.islink(truncated):
        link_line = f"截断路径 {truncated} 是符号链接，实际路径={real}。"
        if _is_dangling_symlink(truncated):
            link_line += "请先确认目标所在的磁盘是否已挂载；确认不再需要后，把这个符号链接移到其他目录。"
        else:
            link_line += "移动时请移动实际路径的文件，然后把这个符号链接移到其他目录；不要把链接本身放到配置路径。"
        lines.append(link_line)
    file_lines = _collect_file_lines(path, real)
    lines.append("现有文件：" if file_lines else "现有文件：无。")
    lines.extend(file_lines)
    lines.append("注意：仅凭修改时间不能判断哪一组是当前数据，因为最近的提交可能只保存在 -wal 文件里。")
    lines.append("请先停止服务（systemd 会每隔几秒自动重启它），然后备份上面列出的所有文件。")
    lines.append(_branch_message(path))
    return "\n".join(lines)


def ensure_safe_database_path(config: AppConfig | None = None) -> None:
    """Refuse a ``?`` database path when old truncated-path data could be hidden.

    Older versions built ``sqlite:///{path}``, so a configured path containing ``?`` opened
    the part before the first ``?``. The exact path now opens exactly; if the truncated
    path (or its ``-wal``/``-journal``) holds a non-empty regular file, a stat check fails
    for any reason other than "not found", or the truncated path is a dangling symlink,
    starting is refused. Nothing is opened, read, created, or moved here.
    """
    active = config if config is not None else get_config()
    path = active.db_path
    if "?" not in path:
        return
    truncated = path.split("?", 1)[0]
    real = os.path.realpath(truncated)
    reason = _refusal_reason(truncated, real)
    if reason is None:
        return
    message = _build_refusal_message(path, truncated, real, reason)
    logger.error("%s", message)
    raise RuntimeError(message)


def get_engine():

    global _engine, _engine_stats

    from src.services.system_maintenance import EngineFencedError, ensure_engine_allowed

    ensure_engine_allowed()
    if _engine is None:
        with _engine_lock:
            ensure_engine_allowed()
            if _engine is None:
                config = get_config()
                engine = create_engine(
                    URL.create("sqlite", database=config.db_path), connect_args={"check_same_thread": False}
                )
                stats = {"checked_out": 0}

                def _assert_engine_allowed() -> None:
                    if _engine is not engine:
                        raise EngineFencedError("engine generation is no longer current")
                    ensure_engine_allowed()

                @event.listens_for(engine, "do_connect")
                def _gate_do_connect(dialect, conn_rec, cargs, cparams):
                    _assert_engine_allowed()

                @event.listens_for(engine, "connect")
                def _configure_sqlite(dbapi_conn, connection_record):
                    _assert_engine_allowed()

                    dbapi_conn.execute("PRAGMA foreign_keys = ON")

                    dbapi_conn.execute("PRAGMA journal_mode=WAL")

                    dbapi_conn.execute("PRAGMA busy_timeout=5000")

                    dbapi_conn.execute("PRAGMA synchronous=NORMAL")

                @event.listens_for(engine, "checkout")
                def _on_checkout(dbapi_conn, connection_record, connection_proxy):
                    _assert_engine_allowed()
                    with _engine_stats_lock:
                        record_info = connection_record.record_info
                        if record_info is not None and not record_info.get(_CHECKOUT_OWNED_INFO_KEY):
                            record_info[_CHECKOUT_OWNED_INFO_KEY] = True
                            stats["checked_out"] += 1

                @event.listens_for(engine, "checkin")
                def _on_checkin(dbapi_conn, connection_record):
                    with _engine_stats_lock:
                        record_info = connection_record.record_info
                        if record_info is not None and record_info.pop(_CHECKOUT_OWNED_INFO_KEY, False):
                            if stats["checked_out"] > 0:
                                stats["checked_out"] -= 1

                _engine_stats = stats
                _engine = engine

    return _engine


def engine_checked_out_count() -> int:
    global _engine_stats
    with _engine_stats_lock:
        stats = _engine_stats
        return int(stats["checked_out"]) if stats is not None else 0


def _count_open_database_family_handles(db_path: str) -> int:
    target = os.path.realpath(os.path.abspath(db_path))
    family = {target, target + "-wal", target + "-shm", target + "-journal"}
    try:
        entries = os.listdir("/proc/self/fd")
    except OSError as exc:
        raise EngineQuiescenceError("fd_scan_unavailable") from exc
    count = 0
    for entry in entries:
        try:
            link = os.readlink(f"/proc/self/fd/{entry}")
        except OSError as exc:
            if exc.errno == errno.ENOENT:
                continue
            raise EngineQuiescenceError("fd_scan_unavailable") from exc
        if not link.startswith("/"):
            continue
        cleaned = link[:-10] if link.endswith(" (deleted)") else link
        if cleaned in family:
            count += 1
            continue
        try:
            resolved = os.path.realpath(cleaned)
        except OSError:
            resolved = cleaned
        if resolved in family:
            count += 1
    return count


def quiesce_engine_for_maintenance(*, db_path: str | None = None) -> EngineQuiescenceProof:
    """Require a fenced, zero-checkout engine with no open raw main-file handles."""
    global _engine, _engine_stats
    from src.services.system_maintenance import active_controller

    controller = active_controller()
    if controller is None or controller.engine_gate_allowed():
        raise EngineQuiescenceError("fence_not_closed")
    with _engine_lock:
        stats = _engine_stats
        checked_out = int(stats["checked_out"]) if stats is not None else 0
        if checked_out != 0:
            raise EngineQuiescenceError("checked_out_connections", checked_out=checked_out)
        engine = _engine
        target = db_path or controller.database_path()
        if engine is not None:
            engine_db = getattr(getattr(engine, "url", None), "database", None)
            if target is None and engine_db:
                target = str(engine_db)
        target = str(target) if target else None
        if target is None:
            raise EngineQuiescenceError("db_path_unknown")
        if engine is not None:
            try:
                engine.dispose()
            except Exception as exc:  # noqa: BLE001
                raise EngineQuiescenceError("dispose_failed") from exc
            _engine = None
            _engine_stats = None
            disposed = True
        else:
            disposed = False
        if target != ":memory:" and not target.startswith("file::memory:"):
            open_handles = _count_open_database_family_handles(target)
            if open_handles > 0:
                raise EngineQuiescenceError("unexplained_db_handles", open_handles=open_handles)
        else:
            open_handles = 0
        return EngineQuiescenceProof(
            checked_out_connections=0,
            open_db_handles=open_handles,
            disposed_engine=disposed,
        )


def reopen_engine_after_abort() -> None:
    """Allow lazy engine creation again after a proven pre-fence drain."""
    global _engine, _engine_stats
    with _engine_lock:
        if _engine is not None:
            raise EngineQuiescenceError("engine_not_quiesced")
        with _engine_stats_lock:
            stats = _engine_stats
            checked_out = int(stats["checked_out"]) if stats is not None else 0
        if checked_out != 0:
            raise EngineQuiescenceError("checked_out_connections", checked_out=checked_out)
        _engine = None
        _engine_stats = None


def _migrate_add_code_columns(engine):
    """给已有表补上 code 列（SQLite 不支持 IF NOT EXISTS，用 inspect 判断）"""

    insp = inspect(engine)

    tables = ["codelist", "unit", "form", "visit"]

    with engine.begin() as conn:
        for table in tables:
            if not insp.has_table(table):
                continue

            cols = [c["name"] for c in insp.get_columns(table)]

            if "code" not in cols:
                conn.execute(text(f'ALTER TABLE "{table}" ADD COLUMN code VARCHAR(100)'))


def _migrate_drop_codelist_option_trailing_underscore(engine):
    """删除 codelist_option.trailing_underscore 列。"""

    insp = inspect(engine)

    if not insp.has_table("codelist_option"):
        return

    cols = {c["name"] for c in insp.get_columns("codelist_option")}

    if "trailing_underscore" not in cols:
        return

    try:
        with engine.begin() as conn:
            conn.execute(text('ALTER TABLE "codelist_option" DROP COLUMN trailing_underscore'))

    except Exception:
        try:
            _rebuild_codelist_option_without_trailing_underscore(engine)

        except Exception:
            raise RuntimeError(
                "无法删除 codelist_option.trailing_underscore 列：DROP COLUMN 与重建表兜底均失败。"
                "该列若为无 server default 的 NOT NULL，后续新增选项会直接报错，请升级 SQLite（>=3.35）"
                "或手动迁移数据库后再启动。"
            ) from None

        logger.warning("DROP COLUMN 不可用，已通过重建表方式删除 codelist_option.trailing_underscore 列。")


def _rebuild_codelist_option_without_trailing_underscore(engine) -> None:
    """SQLite 老版本不支持 DROP COLUMN 时，重建 codelist_option 表并跳过该列。

    按 SQLite 12 步重建流程执行：新表不含 trailing_underscore，逐行拷贝数据，
    保留唯一约束与索引。任一语句失败即抛异常（由调用方决定是否阻止启动）。
    """
    conn = engine.raw_connection()

    try:
        conn.execute("PRAGMA foreign_keys = OFF")

        conn.execute("BEGIN")

        conn.execute(
            'CREATE TABLE "codelist_option_new" ('
            "id INTEGER NOT NULL, "
            "codelist_id INTEGER NOT NULL, "
            "code VARCHAR(100), "
            "decode VARCHAR(255) NOT NULL, "
            "order_index INTEGER, "
            "PRIMARY KEY (id), "
            "UNIQUE (codelist_id, code, decode), "
            'CONSTRAINT "fk_codelist_option_codelist" FOREIGN KEY(codelist_id) REFERENCES codelist (id) ON DELETE CASCADE)'
        )

        conn.execute(
            'INSERT INTO "codelist_option_new" (id, codelist_id, code, decode, order_index) '
            'SELECT id, codelist_id, code, decode, order_index FROM "codelist_option"'
        )

        conn.execute('DROP TABLE "codelist_option"')

        conn.execute('ALTER TABLE "codelist_option_new" RENAME TO "codelist_option"')

        conn.execute(
            'CREATE UNIQUE INDEX IF NOT EXISTS "idx_codelist_option_order" '
            'ON "codelist_option" (codelist_id, order_index)'
        )

        conn.commit()

    except Exception:
        conn.rollback()

        raise

    finally:
        conn.close()


def _migrate_add_field_definition_checkbox_label(engine):
    """给 field_definition 表补上复选文本列。"""
    insp = inspect(engine)
    if not insp.has_table("field_definition"):
        return

    with engine.begin() as conn:
        columns = {column["name"] for column in insp.get_columns("field_definition")}
        if "checkbox_label" not in columns:
            conn.execute(text('ALTER TABLE "field_definition" ADD COLUMN checkbox_label VARCHAR(255)'))


# order_index / sequence 回填迁移的表清单：(表名, 分组列, 序号列)。
# 标识符只允许取自此元组（_backfill_null_order 内做成员断言）。
_ORDER_BACKFILL_TARGETS = (
    ("unit", "project_id", "order_index"),
    ("field_definition", "project_id", "order_index"),
    ("form", "project_id", "order_index"),
    ("codelist", "project_id", "order_index"),
    ("codelist_option", "codelist_id", "order_index"),
    ("visit", "project_id", "sequence"),
)


def _backfill_null_order(conn: Connection, table: str, group_column: str, order_column: str) -> None:
    """单表回填：按分组列为 NULL 序号行编号，起点为该分组现状最大序号 + 1。

    仅回填 NULL 值（不重置用户已有排序）；分组列为 NULL 的行不回填。
    """

    if (table, group_column, order_column) not in _ORDER_BACKFILL_TARGETS:
        raise ValueError(f"未登记的回填目标: {table}.{group_column} / {order_column}")

    groups = conn.execute(
        text(f"SELECT DISTINCT {group_column} FROM {table} WHERE {group_column} IS NOT NULL AND {order_column} IS NULL")
    )

    for (group_value,) in groups:
        rows = conn.execute(
            text(f"SELECT id FROM {table} WHERE {group_column} = :group_value AND {order_column} IS NULL ORDER BY id"),
            {"group_value": group_value},
        ).fetchall()

        if not rows:
            continue

        max_order = conn.execute(
            text(f"SELECT COALESCE(MAX({order_column}), 0) FROM {table} WHERE {group_column} = :group_value"),
            {"group_value": group_value},
        ).scalar()

        for idx, (row_id,) in enumerate(rows, start=max_order + 1):
            conn.execute(text(f"UPDATE {table} SET {order_column} = :idx WHERE id = :id"), {"idx": idx, "id": row_id})


def _migrate_add_order_index(engine: Engine) -> None:
    """给相关表补上 order_index 列并回填数据"""

    insp = inspect(engine)

    with engine.begin() as conn:
        # 1. 添加 order_index 列

        for table in ("unit", "field_definition", "form", "codelist", "codelist_option"):
            if not insp.has_table(table):
                continue

            cols = [c["name"] for c in insp.get_columns(table)]

            if "order_index" not in cols:
                conn.execute(text(f'ALTER TABLE "{table}" ADD COLUMN order_index INTEGER'))

        # 2. 回填数据（仅回填 NULL 值，避免重置用户排序）

        for table, group_column, order_column in _ORDER_BACKFILL_TARGETS:
            if insp.has_table(table):
                _backfill_null_order(conn, table, group_column, order_column)

        # 3. 创建唯一索引（IF NOT EXISTS 已处理重复创建）

        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS idx_unit_project_order ON unit(project_id, order_index)"))

        conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_field_def_project_order ON field_definition(project_id, order_index)"
            )
        )

        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS idx_form_project_order ON form(project_id, order_index)"))

        conn.execute(
            text("CREATE UNIQUE INDEX IF NOT EXISTS idx_codelist_project_order ON codelist(project_id, order_index)")
        )

        conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_codelist_option_order ON codelist_option(codelist_id, order_index)"
            )
        )


def _migrate_add_design_notes(engine):
    """给 form 表补上 design_notes 列"""

    insp = inspect(engine)

    if not insp.has_table("form"):
        return

    with engine.begin() as conn:
        cols = [c["name"] for c in insp.get_columns("form")]

        if "design_notes" not in cols:
            conn.execute(text('ALTER TABLE "form" ADD COLUMN design_notes TEXT'))


def _migrate_add_form_annotation_positions(engine):
    """给 form 表补上 annotation_positions 列。"""

    insp = inspect(engine)

    if not insp.has_table("form"):
        return

    with engine.begin() as conn:
        cols = [c["name"] for c in insp.get_columns("form")]

        if "annotation_positions" not in cols:
            conn.execute(text('ALTER TABLE "form" ADD COLUMN annotation_positions TEXT'))


def _migrate_add_form_paper_orientation(engine):
    """给 form 表补上 paper_orientation 列，默认 'auto'。"""

    insp = inspect(engine)

    if not insp.has_table("form"):
        return

    with engine.begin() as conn:
        cols = [c["name"] for c in insp.get_columns("form")]

        if "paper_orientation" not in cols:
            conn.execute(text("ALTER TABLE \"form\" ADD COLUMN paper_orientation VARCHAR(16) NOT NULL DEFAULT 'auto'"))


def _migrate_add_color_mark(engine):
    """给 form_field 表补上 bg_color 和 text_color 列"""

    insp = inspect(engine)

    if not insp.has_table("form_field"):
        return

    with engine.begin() as conn:
        cols = [c["name"] for c in insp.get_columns("form_field")]

        # 旧的 color_mark 列（如果存在）迁移到 bg_color

        if "color_mark" in cols and "bg_color" not in cols:
            conn.execute(text("ALTER TABLE form_field ADD COLUMN bg_color VARCHAR(10) DEFAULT NULL"))

            conn.execute(text("UPDATE form_field SET bg_color = color_mark WHERE color_mark IS NOT NULL"))

        elif "bg_color" not in cols:
            conn.execute(text("ALTER TABLE form_field ADD COLUMN bg_color VARCHAR(10) DEFAULT NULL"))

        if "text_color" not in cols:
            conn.execute(text("ALTER TABLE form_field ADD COLUMN text_color VARCHAR(10) DEFAULT NULL"))

        # 清理旧列

        if "color_mark" in cols:
            conn.execute(text("ALTER TABLE form_field DROP COLUMN color_mark"))


def _migrate_add_label_style(engine):
    """给 form_field 表补上 label_bold 和 label_font_size 列"""
    insp = inspect(engine)
    if not insp.has_table("form_field"):
        return
    with engine.begin() as conn:
        cols = [c["name"] for c in insp.get_columns("form_field")]
        if "label_bold" not in cols:
            conn.execute(text("ALTER TABLE form_field ADD COLUMN label_bold INTEGER NOT NULL DEFAULT 1"))
        if "label_font_size" not in cols:
            conn.execute(text("ALTER TABLE form_field ADD COLUMN label_font_size VARCHAR(10) DEFAULT NULL"))


def _migrate_add_project_owner_id(engine):
    """给 project 表添加 owner_id 列（若不存在）"""

    insp = inspect(engine)

    if not insp.has_table("project"):
        return

    cols = [c["name"] for c in insp.get_columns("project")]

    if "owner_id" not in cols:
        with engine.begin() as conn:
            conn.execute(text('ALTER TABLE project ADD COLUMN owner_id INTEGER REFERENCES "user"(id)'))


def _migrate_add_project_screening_number_format(engine):
    """给 project 表补上 screening_number_format 列。"""

    insp = inspect(engine)

    if not insp.has_table("project"):
        return

    with engine.begin() as conn:
        cols = [c["name"] for c in insp.get_columns("project")]

        if "screening_number_format" not in cols:
            conn.execute(text("ALTER TABLE project ADD COLUMN screening_number_format VARCHAR(100)"))


def _migrate_add_project_db_type(engine):
    """给 project 表补上 db_type 列，默认「其他」。"""

    insp = inspect(engine)

    if not insp.has_table("project"):
        return

    with engine.begin() as conn:
        cols = [c["name"] for c in insp.get_columns("project")]

        if "db_type" not in cols:
            conn.execute(text("ALTER TABLE project ADD COLUMN db_type VARCHAR(20) NOT NULL DEFAULT '其他'"))


def _migrate_add_user_is_admin(engine):
    """给 user 表补上 is_admin 列。"""

    insp = inspect(engine)

    if not insp.has_table("user"):
        return

    with engine.begin() as conn:
        cols = [c["name"] for c in insp.get_columns("user")]

        if "is_admin" not in cols:
            conn.execute(text('ALTER TABLE "user" ADD COLUMN is_admin INTEGER DEFAULT 0 NOT NULL'))


def _migrate_user_hashed_password_nullable(engine):
    """将 user.hashed_password 列改为 nullable。SQLite 不支持 ALTER COLUMN，需重建表。"""

    insp = inspect(engine)

    if not insp.has_table("user"):
        return

    cols = {c["name"]: c for c in insp.get_columns("user")}

    hashed_pw_col = cols.get("hashed_password")

    if hashed_pw_col and hashed_pw_col.get("nullable", False):
        logger.debug("user.hashed_password 已是 nullable，跳过迁移")

        return

    logger.info("迁移 user.hashed_password 为 nullable...")

    has_is_admin = "is_admin" in cols

    with engine.begin() as conn:
        has_auth_version = "auth_version" in cols

        conn.execute(
            text(
                'CREATE TABLE "user_new" ('
                "id INTEGER PRIMARY KEY, "
                "username VARCHAR(100) NOT NULL, "
                "hashed_password VARCHAR(255), "
                "is_admin INTEGER DEFAULT 0 NOT NULL, "
                "auth_version INTEGER DEFAULT 0 NOT NULL, "
                "created_at DATETIME DEFAULT CURRENT_TIMESTAMP)"
            )
        )

        if has_is_admin and has_auth_version:
            conn.execute(
                text(
                    'INSERT INTO "user_new" (id, username, hashed_password, is_admin, auth_version, created_at) '
                    'SELECT id, username, hashed_password, COALESCE(is_admin, 0), COALESCE(auth_version, 0), created_at FROM "user"'
                )
            )

        elif has_is_admin:
            conn.execute(
                text(
                    'INSERT INTO "user_new" (id, username, hashed_password, is_admin, auth_version, created_at) '
                    'SELECT id, username, hashed_password, COALESCE(is_admin, 0), 0, created_at FROM "user"'
                )
            )

        else:
            conn.execute(
                text(
                    'INSERT INTO "user_new" (id, username, hashed_password, is_admin, auth_version, created_at) '
                    'SELECT id, username, hashed_password, 0, 0, created_at FROM "user"'
                )
            )

        conn.execute(text('DROP TABLE "user"'))

        conn.execute(text('ALTER TABLE "user_new" RENAME TO "user"'))

        conn.execute(text('CREATE UNIQUE INDEX IF NOT EXISTS idx_user_username ON "user"(username)'))

    logger.info("user.hashed_password 迁移完成")


def _migrate_add_user_auth_version(engine):
    """给 user 表补上 auth_version 列。"""

    insp = inspect(engine)

    if not insp.has_table("user"):
        return

    with engine.begin() as conn:
        cols = [c["name"] for c in insp.get_columns("user")]

        if "auth_version" not in cols:
            conn.execute(text('ALTER TABLE "user" ADD COLUMN auth_version INTEGER DEFAULT 0 NOT NULL'))


def _move_orphan_projects_to_recycle_bin(engine) -> None:
    """将孤立项目（owner_id 为 NULL）自动移入回收站。"""

    import logging
    from datetime import datetime

    logger = logging.getLogger("src.database")

    insp = inspect(engine)

    if not insp.has_table("project"):
        return

    with engine.begin() as conn:
        result = conn.execute(
            text("UPDATE project SET deleted_at = :now WHERE owner_id IS NULL AND deleted_at IS NULL"),
            {"now": datetime.now()},
        )

        if result.rowcount > 0:
            logger.info("已将 %d 个孤立项目移入回收站", result.rowcount)


def _normalize_log_row_presentation(engine) -> None:
    """将历史 log 行的展示属性统一重置为默认值。"""

    insp = inspect(engine)

    if not insp.has_table("form_field"):
        return

    cols = {c["name"] for c in insp.get_columns("form_field")}

    required = {
        "is_log_row",
        "label_override",
        "bg_color",
        "text_color",
        "label_bold",
        "label_font_size",
    }

    if not required.issubset(cols):
        return

    with engine.begin() as conn:
        result = conn.execute(
            text(
                """
                UPDATE form_field
                   SET label_override = '以下为log行',
                       bg_color = NULL,
                       text_color = NULL,
                       label_bold = 1,
                       label_font_size = NULL
                 WHERE is_log_row = 1
                   AND (
                        label_override IS NOT '以下为log行'
                        OR bg_color IS NOT NULL
                        OR text_color IS NOT NULL
                        OR label_bold IS NOT 1
                        OR label_font_size IS NOT NULL
                   )
                """
            )
        )

        if result.rowcount > 0:
            logger.info("已重置 %d 条 log 行为默认展示属性", result.rowcount)


# 系统占位 OID 前缀规则（跨栈契约：与前端 formDesignerPropertyEditor.js 的
# SYSTEM_FIELD_VARIABLE_NAME_RE 保持一致）：generate_code("FIELD") 生成值
# 及其系统派生后缀（_copy、_IMP 等）均匹配该前缀。
_LABEL_PLACEHOLDER_RE = re.compile(r"^FIELD_\d{14}_[A-Z0-9]{6}")


def _generate_unique_label_variable_name(used: set) -> str:
    """生成项目内未占用的标签系统占位 OID。"""
    code = generate_code("FIELD")
    while code in used:
        code = generate_code("FIELD")
    return code


def _normalize_label_variable_names(engine) -> None:
    """将标签字段定义上遗留的用户 OID 重铸为系统占位 OID（幂等，仅改写标签行）。"""
    insp = inspect(engine)
    if not insp.has_table("field_definition"):
        return
    cols = {c["name"] for c in insp.get_columns("field_definition")}
    if not {"id", "project_id", "variable_name", "field_type"}.issubset(cols):
        return

    with engine.begin() as conn:
        rows = conn.execute(
            text("SELECT id, project_id, variable_name FROM field_definition WHERE field_type = '标签'")
        ).all()
        targets = [
            (row_id, project_id)
            for row_id, project_id, variable_name in rows
            if variable_name is None or not _LABEL_PLACEHOLDER_RE.match(variable_name)
        ]
        if not targets:
            return

        used_by_project: dict = {}
        for project_id in {project_id for _, project_id in targets}:
            used_by_project[project_id] = {
                name
                for (name,) in conn.execute(
                    text("SELECT variable_name FROM field_definition WHERE project_id = :pid"),
                    {"pid": project_id},
                )
                if name is not None
            }

        count = 0
        for row_id, project_id in targets:
            used = used_by_project[project_id]
            new_name = _generate_unique_label_variable_name(used)
            conn.execute(
                text("UPDATE field_definition SET variable_name = :name WHERE id = :id"),
                {"name": new_name, "id": row_id},
            )
            used.add(new_name)
            count += 1

        if count:
            logger.info("已为 %d 条标签字段定义重新生成系统 OID", count)


def _is_form_field_rowid_pk_compatible(engine) -> bool:
    """检查 form_field.id 是否仍是 SQLite 可自动生成的 rowid 主键语义。

    SQLite rowid alias 条件（全部必须满足）：
    1. 列声明类型精确为 INTEGER（不是 INT、BIGINT 等缩写）
    2. 是单列 PRIMARY KEY
    3. 非 DESC 排序
    4. 表不是 WITHOUT ROWID
    """
    import re

    insp = inspect(engine)
    if not insp.has_table("form_field"):
        return True

    with engine.connect() as conn:
        create_sql = conn.execute(
            text("SELECT sql FROM sqlite_master WHERE type='table' AND name='form_field'")
        ).scalar()

    if not create_sql:
        return False

    normalized = create_sql.upper()

    if "WITHOUT ROWID" in normalized:
        return False

    # 检查内联主键：id INTEGER PRIMARY KEY（非 DESC）
    # SQLite rowid alias 要求声明类型精确为 "INTEGER"，不能是 INT/BIGINT 等
    inline_pk = re.search(
        r"\bID\s+INTEGER\s+(?:NOT\s+NULL\s+)?PRIMARY\s+KEY\b(?!\s+DESC)",
        normalized,
    )
    if inline_pk:
        return True

    # 检查表级主键：PRIMARY KEY (id)（非 DESC）
    table_pk = re.search(
        r"PRIMARY\s+KEY\s*\(\s*ID\s*\)",
        normalized,
    )
    if table_pk:
        # 表级 PRIMARY KEY(id) 也要求 id 列声明类型精确为 INTEGER
        id_col_match = re.search(r"\bID\s+(INTEGER)\b", normalized)
        if id_col_match:
            return True

    return False


def _rebuild_form_field_table(conn, *, log_message: str) -> None:
    """按规范 DDL 重建 form_field 表，保留现有数据与约束。"""
    import logging

    logger = logging.getLogger("src.database")

    logger.info(log_message)

    from src.services.design_revision_service import drop_design_triggers, reinstall_design_triggers

    drop_design_triggers(conn)
    conn.execute(
        text("""
        CREATE TABLE form_field_new (
            id INTEGER PRIMARY KEY,
            form_id INTEGER NOT NULL REFERENCES form(id) ON DELETE CASCADE,
            field_definition_id INTEGER REFERENCES field_definition(id) ON DELETE CASCADE,
            is_log_row INTEGER NOT NULL DEFAULT 0,
            order_index INTEGER NOT NULL DEFAULT 1,
            required INTEGER NOT NULL DEFAULT 0,
            label_override VARCHAR(255),
            help_text VARCHAR(255),
            default_value TEXT,
            inline_mark INTEGER NOT NULL DEFAULT 0,
            bg_color VARCHAR(10),
            text_color VARCHAR(10),
            label_bold INTEGER NOT NULL DEFAULT 1,
            label_font_size VARCHAR(10),
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    )

    insert_columns = []
    select_columns = []
    existing_columns = {row[1] for row in conn.execute(text("PRAGMA table_info(form_field)")).fetchall()}
    missing_required_columns = sorted(_FORM_FIELD_REQUIRED_SOURCE_COLUMNS - existing_columns)
    if missing_required_columns:
        raise RuntimeError("form_field 表缺少重建所需列: " + ", ".join(missing_required_columns))

    for column_name, default_expr in _FORM_FIELD_CANONICAL_COLUMNS:
        insert_columns.append(column_name)
        if column_name in existing_columns:
            select_columns.append(column_name)
        else:
            select_columns.append(default_expr)

    conn.execute(
        text(
            f"INSERT INTO form_field_new ({', '.join(insert_columns)}) "
            f"SELECT {', '.join(select_columns)} FROM form_field"
        )
    )

    conn.execute(text("DROP TABLE form_field"))
    conn.execute(text("ALTER TABLE form_field_new RENAME TO form_field"))
    conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_form_field ON form_field(form_id, field_definition_id)"))
    reinstall_design_triggers(conn)

    logger.info("form_field 表重建完成，约束已保留")


def _rebuild_form_field_without_sort_order(conn, insp):
    """重建 form_field 表以移除 legacy sort_order 列。"""
    cols_info = insp.get_columns("form_field")
    has_sort_order = any(c["name"] == "sort_order" for c in cols_info)
    if not has_sort_order:
        return  # 无需迁移

    _rebuild_form_field_table(conn, log_message="重建 form_field 表以移除 sort_order 列...")


def _migrate_project_soft_delete_and_ordering(engine):
    """给 project 表添加 order_index 和 deleted_at 列，并给 form_field 添加 order_index 列（迁移 sort_order）"""

    insp = inspect(engine)

    with engine.begin() as conn:
        # 1. Project 迁移

        project_order_index_added = False
        if insp.has_table("project"):
            cols = [c["name"] for c in insp.get_columns("project")]

            if "order_index" not in cols:
                conn.execute(text("ALTER TABLE project ADD COLUMN order_index INTEGER DEFAULT 1 NOT NULL"))
                project_order_index_added = True

            if "deleted_at" not in cols:
                conn.execute(text("ALTER TABLE project ADD COLUMN deleted_at DATETIME"))

        # 2. FormField 迁移 (sort_order -> order_index)
        if insp.has_table("form_field"):
            cols = [c["name"] for c in insp.get_columns("form_field")]
            if "order_index" not in cols:
                conn.execute(text("ALTER TABLE form_field ADD COLUMN order_index INTEGER DEFAULT 1 NOT NULL"))
                # 用 legacy sort_order 回填（若存在）
                if "sort_order" in cols:
                    conn.execute(
                        text(
                            "UPDATE form_field SET order_index = sort_order "
                            "WHERE sort_order IS NOT NULL AND sort_order > 0"
                        )
                    )
            # 移除 legacy sort_order 的 NOT NULL 约束（通过重建表）
            if "sort_order" in cols:
                _rebuild_form_field_without_sort_order(conn, insp)

        # 3. Project order_index 数据回填（仅首次添加列时执行）

        if project_order_index_added and insp.has_table("project"):
            result = conn.execute(text("SELECT DISTINCT owner_id FROM project WHERE owner_id IS NOT NULL"))

            for (owner_id,) in result:
                rows = conn.execute(
                    text("SELECT id FROM project WHERE owner_id = :oid ORDER BY id"), {"oid": owner_id}
                ).fetchall()

                for idx, (pid,) in enumerate(rows, start=1):
                    conn.execute(
                        text("UPDATE project SET order_index = :idx WHERE id = :pid"), {"idx": idx, "pid": pid}
                    )


def _ensure_form_field_rowid_compatibility(engine):
    """确保 form_field.id 保持 SQLite rowid 主键语义。"""
    insp = inspect(engine)
    if not insp.has_table("form_field"):
        return

    if _is_form_field_rowid_pk_compatible(engine):
        return

    with engine.begin() as conn:
        _rebuild_form_field_table(
            conn,
            log_message="检测到 form_field 主键语义异常，正在重建表以恢复 SQLite rowid 兼容性...",
        )


def _migrate_add_performance_fk_indexes(engine):
    """为高频外键列补建非唯一索引，加速 selectinload 的 IN 子查询。

    纯性能结构，不改变任何查询结果或排序；幂等（IF NOT EXISTS）。
    """
    with engine.begin() as conn:
        conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_field_definition_codelist_id ON field_definition(codelist_id)")
        )
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_field_definition_unit_id ON field_definition(unit_id)"))
        conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_form_field_field_definition_id ON form_field(field_definition_id)")
        )


# C6 恢复 D8 实测（人类 2026-12-03 决定）：删除父行时外键检查会整表扫描的子列。
_RESTORE_CHILD_FK_INDEXES = (
    ("ix_agent_operation_definition_id", "agent_operation", "definition_id"),
    ("ix_visit_form_form_id", "visit_form", "form_id"),
    ("ix_field_form_id", "field", "form_id"),
    ("ix_field_codelist_id", "field", "codelist_id"),
    ("ix_field_unit_id", "field", "unit_id"),
)


def _migrate_add_restore_child_fk_indexes(engine):
    """为外键子列补建普通非唯一索引，避免恢复与删除时逐行整表扫描。

    必须保持普通单列索引：设计表上的单列唯一索引或任何部分唯一索引都会让恢复计划拒绝整个结构
    （复合唯一索引须含作用域列，见 design_restore_plan._unique_scope）。幂等（IF NOT EXISTS）。
    """
    with engine.begin() as conn:
        for name, table, column in _RESTORE_CHILD_FK_INDEXES:
            conn.execute(text(f"CREATE INDEX IF NOT EXISTS {name} ON {table}({column})"))


# 与前端 dateFormatOptions.js 的 DATE_FORMAT_OPTIONS 逐项对齐（小写键 → 规范写法）。
# 旧数据曾由 docx_import_service 写入大写 YYYY-MM-DD，前端下拉只认小写选项。
_DATE_FORMAT_CANONICALS = {
    "日期": {
        "yyyy-mm-dd": "yyyy-MM-dd",
        "mm/dd/yyyy": "MM/dd/yyyy",
        "dd/mmm/yyyy": "dd/MMM/yyyy",
        "dd-mmm-yyyy": "dd-MMM-yyyy",
        "yyyy/mm/dd": "yyyy/MM/dd",
    },
    "日期时间": {
        "yyyy-mm-dd hh:mm:ss": "yyyy-MM-dd HH:mm:ss",
        "yyyy-mm-dd hh:mm": "yyyy-MM-dd HH:mm",
        "yyyy-mm-dd hh": "yyyy-MM-dd HH",
        "yyyy/mm/dd hh:mm:ss": "yyyy/MM/dd HH:mm:ss",
        "dd/mm/yyyy hh:mm:ss": "dd/MM/yyyy HH:mm:ss",
    },
    "时间": {
        "hh:mm:ss": "HH:mm:ss",
        "hh:mm": "HH:mm",
        "hh": "HH",
        "hh:mm:ss ap": "hh:mm:ss AP",
        "hh:mm ap": "hh:mm AP",
        "hh ap": "hh AP",
    },
}


def _migrate_normalize_date_formats(engine) -> None:
    """把 field_definition.date_format 统一为前端下拉的规范写法。

    大小写不敏感匹配（如旧数据 YYYY-MM-DD → yyyy-MM-dd）；匹配不上的值
    原样保留，不猜测、不置空。幂等，可重复执行。
    """
    insp = inspect(engine)
    if not insp.has_table("field_definition"):
        return
    with engine.begin() as conn:
        rows = conn.execute(
            text(
                "SELECT id, field_type, date_format FROM field_definition "
                "WHERE field_type IN ('日期', '日期时间', '时间') AND date_format IS NOT NULL"
            )
        ).fetchall()
        changed = 0
        for row_id, field_type, date_format in rows:
            canonical = _DATE_FORMAT_CANONICALS.get(field_type, {}).get(date_format.lower())
            if canonical is not None and canonical != date_format:
                conn.execute(
                    text("UPDATE field_definition SET date_format = :canonical WHERE id = :row_id"),
                    {"canonical": canonical, "row_id": row_id},
                )
                changed += 1
        if changed:
            logger.info("迁移：已将 %d 个日期类字段的 date_format 统一为规范写法", changed)


def init_db():

    engine = get_engine()

    Base.metadata.create_all(engine)

    # Earlier online installs can reference a table being rebuilt by this upgrade.
    # Startup is not serving requests yet; final installation restores all triggers.
    from src.services.design_revision_service import drop_design_triggers

    with engine.begin() as conn:
        online_state_exists = conn.exec_driver_sql(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='project_design_state'"
        ).scalar_one_or_none()
        if online_state_exists:
            # Upgrade normalization can change design while triggers are suspended.
            # Retire pre-upgrade editor states conservatively; never reset counters.
            conn.exec_driver_sql("UPDATE project_design_state SET revision=revision+1")
        drop_design_triggers(conn)

    _migrate_add_code_columns(engine)

    _migrate_drop_codelist_option_trailing_underscore(engine)

    _migrate_add_field_definition_checkbox_label(engine)

    _migrate_add_order_index(engine)

    _migrate_add_design_notes(engine)

    _migrate_add_form_annotation_positions(engine)

    _migrate_add_form_paper_orientation(engine)

    _migrate_add_color_mark(engine)

    _migrate_add_label_style(engine)

    _migrate_add_project_owner_id(engine)

    _migrate_add_project_screening_number_format(engine)

    _migrate_add_project_db_type(engine)

    _migrate_add_user_is_admin(engine)

    _migrate_project_soft_delete_and_ordering(engine)

    _migrate_user_hashed_password_nullable(engine)

    _migrate_add_user_auth_version(engine)

    _ensure_form_field_rowid_compatibility(engine)

    heal_reserved_admin_account(engine)

    _move_orphan_projects_to_recycle_bin(engine)

    _normalize_log_row_presentation(engine)

    _normalize_label_variable_names(engine)

    _migrate_add_performance_fk_indexes(engine)

    _migrate_add_restore_child_fk_indexes(engine)

    _migrate_normalize_date_formats(engine)

    # Install after canonical table rebuilds so online invalidation triggers survive upgrades.
    from src.services.design_revision_service import initialize_design_state

    initialize_design_state(engine)

    from src.services.design_baseline_state_service import initialize_design_baselines

    initialize_design_baselines(engine)

    from src.services.design_quick_state_service import initialize_design_quick_history

    initialize_design_quick_history(engine)


def get_session():
    """写操作 Session：开启事务，确保原子性（POST/PUT/DELETE 使用）"""

    with Session(get_engine()) as session:
        with session.begin():
            yield session


def get_plain_session():
    """裸 Session：不预开事务，供组合写服务使用。

    机构预设 / 项目 profile 服务在函数内显式 commit，以便提交失败时补偿文件；
    预开事务会让服务无法在请求内提交（提交后外层 begin 上下文内的任何
    后续会话操作都会抛 InvalidRequestError）。
    """

    with Session(get_engine()) as session:
        yield session


def get_read_session():
    """只读 Session：不开启事务，减少长时间只读操作（如导出）对写操作的阻塞"""

    with Session(get_engine()) as session:
        yield session
