"""数据库导出服务（产品数据快照 / 裁剪），与 Word 导出无关。

从 `export_service.py` 拆出：Word 导出路径不使用本模块；
`ExportError` 与 `_EXPORT_ERROR_CODES` 仍定义在 `export_service`
（main.py 的全局异常处理器与 Word 路径依赖），此处反向导入，无循环依赖。

产品导出只复制产品数据：新建私有临时文件，以只读方式附加源库，在同一个读快照内
按源顺序重建其余结构对象并复制行；私有历史 / Agent / 在线修订状态由单一排除清单与
拒绝型授权回调共同挡住，从不进入临时文件（不再整库备份后剥离）。
"""

from __future__ import annotations

import logging
import os
import sqlite3
import string
import tempfile
from dataclasses import dataclass
from functools import cache
from typing import Any, Iterable

from src.services.export_service import ExportError, _EXPORT_ERROR_CODES
from src.services.design_baseline_state_service import HISTORY_PRIVATE_TABLES
from src.utils import readonly_uri

logger = logging.getLogger(__name__)

# Agent 访问私有状态（服务器授权数据，非 CRF 设计资产）：所有导出变体
# 都不得复制这三张表，使其不可经导出携带流转。
AGENT_PRIVATE_TABLES = ("agent_audit_event", "agent_operation", "agent_credential")

_ASCII_FOLD = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)
_DDL_PREFIXES = {
    "table": ("CREATE TABLE ",),
    "index": ("CREATE INDEX ", "CREATE UNIQUE INDEX "),
    "trigger": ("CREATE TRIGGER ",),
    "view": ("CREATE VIEW ",),
}
_TABLE_ARG1_ACTIONS = frozenset(
    {
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_INSERT,
        sqlite3.SQLITE_UPDATE,
        sqlite3.SQLITE_DELETE,
        sqlite3.SQLITE_CREATE_TABLE,
    }
)
_TABLE_ARG2_ACTIONS = frozenset({sqlite3.SQLITE_CREATE_INDEX, sqlite3.SQLITE_CREATE_TRIGGER})
_EXPORT_FILE_SUFFIXES = ("", "-journal", "-wal", "-shm")
_PLANNER_STATS_TABLES = frozenset({"sqlite_stat1", "sqlite_stat3", "sqlite_stat4"})
_UNSUPPORTED_SCHEMA_MESSAGE = "数据库包含当前版本无法安全导出的结构对象，已拒绝导出。"
_SOURCE_UNAVAILABLE_MESSAGE = "导出源数据库无法以只读方式打开。"


@dataclass(frozen=True)
class ProductCopyPlan:
    """按 VACUUM 的分组顺序重建：表 → 显式索引 → 行 → sqlite_sequence → 触发器/视图。"""

    tables: tuple[tuple[str, str], ...]
    indexes: tuple[str, ...]
    others: tuple[str, ...]
    has_sequence: bool


def _fold(name: str) -> str:
    """SQLite 标识符按 ASCII 大小写不敏感比较。"""
    return name.translate(_ASCII_FOLD)


@cache
def _excluded_tables() -> frozenset[str]:
    """产品导出排除的私有表：唯一清单，全部派生自既有常量。"""
    from src.services.design_revision_service import STATE_TABLE

    return frozenset(_fold(name) for name in (*AGENT_PRIVATE_TABLES, *HISTORY_PRIVATE_TABLES, STATE_TABLE))


@cache
def _excluded_triggers() -> frozenset[str]:
    """§17 固定在线修订触发器名（设计表 × insert/update/delete）。"""
    from src.services.design_revision_service import DESIGN_TABLES, TRIGGER_PREFIX

    return frozenset(
        _fold(f"{TRIGGER_PREFIX}{table}_{action}")
        for table in DESIGN_TABLES
        for action in ("insert", "update", "delete")
    )


def _deny_private_access(
    action: int, arg1: str | None, arg2: str | None, _db_name: str | None, _source: str | None
) -> int:
    """授权回调：涉及私有表或固定修订触发器的操作一律 DENY（绝不 IGNORE，避免静默读出 NULL）。"""
    table = arg1 if action in _TABLE_ARG1_ACTIONS else arg2 if action in _TABLE_ARG2_ACTIONS else None
    if table is not None and _fold(table) in _excluded_tables():
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_CREATE_TRIGGER and arg1 is not None and _fold(arg1) in _excluded_triggers():
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def _unsupported_schema() -> ExportError:
    return ExportError(_UNSUPPORTED_SCHEMA_MESSAGE, _EXPORT_ERROR_CODES["SCHEMA_INCOMPATIBLE"])


def _plan_group(kind: Any, name: Any, tbl_name: Any, sql: Any, rootpage: Any) -> str | None:
    """返回 table/index/other/sequence 分组；跳过返回 None；无法安全复制的对象 fail closed。"""
    if not isinstance(name, str) or not isinstance(tbl_name, str):
        raise _unsupported_schema()
    if _fold(tbl_name) in _excluded_tables():
        return None
    if kind == "index" and sql is None:
        return None  # 自动索引随 CREATE TABLE 重建
    if kind == "trigger" and _fold(name) in _excluded_triggers():
        return None
    if kind == "table" and _fold(name) == "sqlite_sequence":
        return "sequence"
    if kind == "table" and _fold(name) in _PLANNER_STATS_TABLES:
        return None  # 手工 ANALYZE 留下的查询规划器统计，不进入产品导出
    if kind == "table" and (not rootpage or _fold(name).startswith("sqlite_")):
        raise _unsupported_schema()  # 虚拟表或未知内部表
    if not isinstance(sql, str) or not sql.startswith(_DDL_PREFIXES.get(kind, ())):
        raise _unsupported_schema()
    return kind if kind in ("table", "index") else "other"


def plan_product_copy(rows: Iterable[tuple[Any, ...]]) -> ProductCopyPlan:
    """纯函数：由源 sqlite_master（rowid 顺序）的 type/name/tbl_name/sql/rootpage 得出复制计划。"""
    tables: list[tuple[str, str]] = []
    groups: dict[str, list[str]] = {"index": [], "other": []}
    has_sequence = False
    for kind, name, tbl_name, sql, rootpage in rows:
        group = _plan_group(kind, name, tbl_name, sql, rootpage)
        if group == "sequence":
            has_sequence = True
        elif group == "table":
            tables.append((name, sql))
        elif group is not None:
            groups[group].append(sql)
    return ProductCopyPlan(tuple(tables), tuple(groups["index"]), tuple(groups["other"]), has_sequence)


def _quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _attach_source(conn: sqlite3.Connection, db_path: str) -> None:
    """以只读 URI 附加源库；失败信息可能含路径，统一替换为固定文本且不保留异常链。"""
    uri = readonly_uri(db_path)
    try:
        conn.execute("ATTACH DATABASE ? AS src", (uri,))
    except sqlite3.Error:
        raise RuntimeError(_SOURCE_UNAVAILABLE_MESSAGE) from None


def _mirror_storage_settings(conn: sqlite3.Connection) -> None:
    """目标库仍为空时复刻源页大小与 auto_vacuum（数值经 int() 校验后内联）。"""
    page_size = int(conn.execute("PRAGMA src.page_size").fetchone()[0])
    auto_vacuum = int(conn.execute("PRAGMA src.auto_vacuum").fetchone()[0])
    conn.execute(f"PRAGMA main.page_size={page_size}")
    conn.execute(f"PRAGMA main.auto_vacuum={auto_vacuum}")


def _align_sequence(conn: sqlite3.Connection) -> None:
    """与 VACUUM 一致：目标含 AUTOINCREMENT 表时，用源 sqlite_sequence（去除私有表行）整体替换。"""
    exists = "SELECT 1 FROM main.sqlite_master WHERE type='table' AND name='sqlite_sequence'"
    if conn.execute(exists).fetchone() is None:
        return
    excluded = _excluded_tables()
    rows = [
        (name, seq)
        for name, seq in conn.execute("SELECT name, seq FROM src.sqlite_sequence").fetchall()
        if not (isinstance(name, str) and _fold(name) in excluded)
    ]
    conn.execute("DELETE FROM main.sqlite_sequence")
    conn.executemany("INSERT INTO main.sqlite_sequence(name, seq) VALUES (?, ?)", rows)


def _apply_plan(conn: sqlite3.Connection, plan: ProductCopyPlan) -> None:
    """数据复制期间目标库尚无触发器；触发器与视图最后按源文本原样创建。"""
    for _name, sql in plan.tables:
        conn.execute(sql)
    for sql in plan.indexes:
        conn.execute(sql)
    for name, _sql in plan.tables:
        # 目标表无需空表检查时（如整数主键且无唯一索引），SQLite 整表 transfer 复制
        # 可能跳过源表 READ 授权、只校验目标表 INSERT；因此源与目标必须同名，
        # 私有表会先在 CREATE TABLE / INSERT 授权处被拒绝。
        quoted = _quote_identifier(name)
        conn.execute(f"INSERT INTO main.{quoted} SELECT * FROM src.{quoted}")
    if plan.has_sequence:
        _align_sequence(conn)
    for sql in plan.others:
        conn.execute(sql)


def _copy_product_snapshot(db_path: str, tmp_path: str) -> int:
    """在源库同一读快照内把产品对象复制进空临时库，返回剩余空闲页数。"""
    conn = sqlite3.connect(tmp_path, isolation_level=None, uri=True)
    try:
        conn.execute("PRAGMA foreign_keys=OFF")
        _attach_source(conn, db_path)
        conn.set_authorizer(_deny_private_access)
        _mirror_storage_settings(conn)
        conn.execute("BEGIN")
        # 事务内首条语句读取源 schema，固定唯一的 WAL 读快照；此后所有读取都来自该快照。
        rows = conn.execute("SELECT type,name,tbl_name,sql,rootpage FROM src.sqlite_master ORDER BY rowid").fetchall()
        user_version = int(conn.execute("PRAGMA src.user_version").fetchone()[0])
        application_id = int(conn.execute("PRAGMA src.application_id").fetchone()[0])
        source_wal = str(conn.execute("PRAGMA src.journal_mode").fetchone()[0]).lower() == "wal"
        _apply_plan(conn, plan_product_copy(rows))
        conn.execute(f"PRAGMA main.user_version={user_version}")
        conn.execute(f"PRAGMA main.application_id={application_id}")
        conn.execute("COMMIT")
        conn.execute("DETACH DATABASE src")
        if source_wal:
            conn.execute("PRAGMA main.journal_mode=WAL")
        return int(conn.execute("PRAGMA main.freelist_count").fetchone()[0])
    finally:
        conn.close()


def _remove_export_files(tmp_path: str) -> None:
    """删除导出临时文件及其日志文件；清理失败只记录异常类名，不含路径。"""
    for suffix in _EXPORT_FILE_SUFFIXES:
        try:
            os.unlink(tmp_path + suffix)
        except FileNotFoundError:
            continue
        except OSError as exc:
            logger.warning("数据库导出临时文件清理失败：%s", type(exc).__name__)


def _validate_form_field_schema(db_path: str) -> None:
    """验证 form_field 表结构兼容性。

    检查：
    1. form_field 表是否存在
    2. 是否有 legacy sort_order 列（说明迁移未完成）
    3. order_index 列是否存在
    4. field_definition_id 是否有 NULL 值（历史坏数据）

    若不兼容则抛出 ExportError。
    """
    conn = sqlite3.connect(db_path)
    try:
        # 检查 form_field 表是否存在
        cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='form_field'")
        if not cursor.fetchone():
            # 表不存在，无需验证（可能是空项目）
            return

        # 获取列信息
        cursor = conn.execute("PRAGMA table_info(form_field)")
        columns = {row[1]: row for row in cursor.fetchall()}

        # 检查 legacy sort_order 列存在（说明迁移未完成）
        if "sort_order" in columns:
            raise ExportError(
                "数据库 form_field 表存在 legacy 'sort_order' 列，未完成迁移。请运行最新版本完成迁移后再导出。",
                _EXPORT_ERROR_CODES["SCHEMA_INCOMPATIBLE"],
            )

        # 检查 order_index 列不存在（不兼容）
        if "order_index" not in columns:
            raise ExportError(
                "数据库 form_field 表缺少 'order_index' 列，结构不兼容。",
                _EXPORT_ERROR_CODES["SCHEMA_INCOMPATIBLE"],
            )

        # 检查 field_definition_id 有 NULL 值（历史坏数据）
        # 排除 is_log_row=1 的记录（日志行允许 field_definition_id 为 NULL）
        cursor = conn.execute(
            "SELECT COUNT(*) FROM form_field WHERE field_definition_id IS NULL AND (is_log_row IS NULL OR is_log_row = 0)"
        )
        null_count = cursor.fetchone()[0]
        if null_count > 0:
            raise ExportError(
                f"数据库 form_field 表有 {null_count} 条记录的 field_definition_id 为 NULL，数据不兼容。",
                _EXPORT_ERROR_CODES["DATA_INCOMPATIBLE"],
            )

    finally:
        conn.close()


def export_full_database(db_path: str) -> str:
    """以只读快照只复制产品数据到新的私有临时文件，返回临时文件路径；失败时删除临时文件与日志。"""

    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)

    tmp_path = tmp.name

    tmp.close()

    try:
        # 新文件按页顺序写入通常没有空闲页；仅在仍有空闲页时 VACUUM。
        if _copy_product_snapshot(db_path, tmp_path) > 0:
            _vacuum_sqlite_file(tmp_path)
    except BaseException:
        _remove_export_files(tmp_path)
        raise

    return tmp_path


def _vacuum_sqlite_file(db_path: str) -> None:
    """对导出后的 SQLite 文件执行 VACUUM。"""
    conn = sqlite3.connect(db_path, isolation_level=None)
    try:
        conn.execute("VACUUM")
    finally:
        conn.close()


def export_project_database(db_path: str, project_id: int, project_name: str) -> str:
    """导出单项目数据库：先验证兼容性，再复制产品快照，最后裁剪非目标数据。

    Task 4.5: 在导出前验证 form_field 结构，不兼容则抛出 ExportError。
    """
    # 验证 form_field 结构兼容性
    _validate_form_field_schema(db_path)

    tmp_path = export_full_database(db_path)

    try:
        conn = sqlite3.connect(tmp_path)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            # 解除所有项目与 user 的外键关联
            conn.execute("UPDATE project SET owner_id = NULL")
            # 清除用户敏感数据
            conn.execute("DELETE FROM user")
            # 删除其他项目（级联删除关联数据）
            conn.execute("DELETE FROM project WHERE id != ?", (project_id,))
            conn.commit()
        finally:
            conn.close()

        _vacuum_sqlite_file(tmp_path)
    except BaseException:
        _remove_export_files(tmp_path)
        raise
    return tmp_path


def export_user_projects_database(db_path: str, owner_id: int, export_name: str = "user_projects") -> str:
    """导出当前用户全部项目数据库：先验证兼容性，再复制产品快照，最后保留该用户拥有的项目集合。

    Task 4.5: 在导出前验证 form_field 结构，不兼容则抛出 ExportError。
    """
    # 验证 form_field 结构兼容性
    _validate_form_field_schema(db_path)

    tmp_path = export_full_database(db_path)

    try:
        conn = sqlite3.connect(tmp_path)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            project_ids = [
                row[0]
                for row in conn.execute(
                    "SELECT id FROM project WHERE owner_id = ? ORDER BY id",
                    (owner_id,),
                ).fetchall()
            ]
            if not project_ids:
                raise ValueError("当前用户没有可导出的项目")

            placeholders = ",".join("?" for _ in project_ids)
            conn.execute("UPDATE project SET owner_id = NULL")
            conn.execute("DELETE FROM user")
            conn.execute(
                f"DELETE FROM project WHERE id NOT IN ({placeholders})",
                tuple(project_ids),
            )
            conn.commit()
        finally:
            conn.close()

        _vacuum_sqlite_file(tmp_path)
    except BaseException:
        _remove_export_files(tmp_path)
        raise
    return tmp_path
