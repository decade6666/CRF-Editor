"""Deterministic, write-free schema1 differences; identity is never guessed by OID."""

from __future__ import annotations

import hashlib
import json
from bisect import bisect_left
from dataclasses import dataclass, field
from typing import Any

from src.schemas.design_comparison import (
    ComparisonFilters,
    ComparisonResult,
    DesignDifference,
    DifferenceCounts,
    FormDifferenceGroup,
)
from src.services.design_history_reader import CapturedDesignRecord
from src.services.design_snapshot_service import SnapshotError, snapshot_column_roles

MAX_CHANGE_ITEMS = 20_000
MAX_COMPARISON_BYTES = 8 * 1024 * 1024
CATEGORIES = frozenset({"semantic", "layout", "order", "delivery"})
IDENTITY_WARNING = "按同项目快照行键比较；行键及 OID 不能证明删除、重建、导入或恢复前后的连续身份，不自动推断重命名。"
UNAVAILABLE_WARNING = "至少一侧为数据快照，未采集的原件、Logo 文件和浏览器独立列宽不可比较；这不表示文件被删除或损坏。"
AMBIGUOUS_WARNING = "存在 OID 冲突、相似行或可能重映射的行键；已标记身份不确定，请人工核对，未按 OID 合并。"
_ORDER_KEYS = {
    "unit": "order_index",
    "codelist": "order_index",
    "codelist_option": "order_index",
    "field_definition": "order_index",
    "form": "order_index",
    "form_field": "order_index",
    "visit": "sequence",
    "visit_form": "sequence",
}
_NULL_ORDER = {
    "unit": float("-inf"),
    "field_definition": float("-inf"),
    "codelist": float("inf"),
    "codelist_option": float("inf"),
}
_PARENT_KEYS = {"codelist_option": "codelist_id", "form_field": "form_id", "field": "form_id", "visit_form": "visit_id"}
_OID_KEYS = {
    "field_definition": "variable_name",
    "field": "variable_name",
    "unit": "code",
    "codelist": "code",
    "form": "code",
    "visit": "code",
    "codelist_option": "code",
}
_LAYOUT_KEYS = frozenset(
    {
        "paper_orientation",
        "annotation_positions",
        "inline_mark",
        "bg_color",
        "text_color",
        "label_bold",
        "label_font_size",
    }
)
_LABELS = {
    "name": "名称",
    "version": "项目版本",
    "db_type": "数据库类型",
    "trial_name": "研究名称",
    "crf_version": "CRF 版本",
    "crf_version_date": "CRF 版本日期",
    "protocol_number": "方案编号",
    "screening_number_format": "筛选号格式",
    "sponsor": "申办方",
    "data_management_unit": "数据管理单位",
    "symbol": "单位符号",
    "code": "OID / 编码",
    "description": "描述",
    "decode": "选项文字",
    "variable_name": "字段 OID",
    "label": "字段标签",
    "field_type": "字段类型",
    "checkbox_label": "复选文字",
    "integer_digits": "整数位数",
    "decimal_digits": "小数位数",
    "date_format": "日期格式",
    "precision": "精度",
    "codelist_id": "引用字典",
    "unit_id": "引用单位",
    "is_multi_record": "多记录属性",
    "table_type": "表格类型",
    "domain": "domain",
    "design_notes": "设计说明",
    "annotation_positions": "标注位置",
    "paper_orientation": "纸张方向",
    "field_definition_id": "绑定字段定义",
    "is_log_row": "日志行",
    "required": "必填",
    "label_override": "显示标签",
    "help_text": "填写提示",
    "default_value": "默认值",
    "inline_mark": "横向表格标记",
    "bg_color": "背景色",
    "text_color": "文字颜色",
    "label_bold": "标签加粗",
    "label_font_size": "标签字号",
    "form_id": "关联表单",
    "relative_order": "相对顺序",
    "order_index": "项目列表序号",
    "column_widths": "独立列宽",
    "asset_hash": "Logo 文件校验值",
}
_ENTITY_LABELS = {
    "project": "项目",
    "unit": "单位",
    "codelist": "字典",
    "codelist_option": "字典选项",
    "field_definition": "字段定义",
    "form": "表单",
    "form_field": "字段实例",
    "field": "旧版字段",
    "visit": "访视",
    "visit_form": "访视表单关系",
    "layout": "版式",
    "original": "原件",
    "asset": "Logo",
}


def _limit_error() -> SnapshotError:
    return SnapshotError("完整差异或修订说明超出处理上限，未返回截断结果", "COMPARISON_LIMIT_EXCEEDED", 413)


def bounded_comparison_json(value: Any) -> str:
    """Check UTF-8 bytes while encoding, not after building an unbounded response."""
    chunks: list[str] = []
    size = 0
    encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    for chunk in encoder.iterencode(value):
        size += len(chunk.encode("utf-8"))
        if size > MAX_COMPARISON_BYTES:
            raise _limit_error()
        chunks.append(chunk)
    return "".join(chunks)


@dataclass
class _Changes:
    items: list[DesignDifference] = field(default_factory=list)
    byte_count: int = 0

    def add(self, **values: Any) -> None:
        if len(self.items) >= MAX_CHANGE_ITEMS:
            raise _limit_error()
        change = DesignDifference(**values)
        self.byte_count += len(bounded_comparison_json(change.model_dump()).encode("utf-8"))
        if self.byte_count > MAX_COMPARISON_BYTES:
            raise _limit_error()
        self.items.append(change)


def _rows(payload: dict[str, Any]) -> dict[str, dict[int, dict[str, Any]]]:
    return {
        name: {row["id"]: row for row in rows}
        for name, rows in {"project": [payload["project"]], **payload["tables"]}.items()
    }


def _impact(rows: dict[str, dict[int, dict[str, Any]]]) -> dict[str, dict[int, frozenset[int]]]:
    result: dict[str, dict[int, set[int]]] = {
        name: {key: set() for key in table} for name, table in rows.items() if name != "codelist_option"
    }
    for form_id in rows["form"]:
        result["form"][form_id].add(form_id)
    for name in ("form_field", "field"):
        for key, row in rows[name].items():
            form_id = row["form_id"]
            result[name][key].add(form_id)
            if name == "form_field" and row["field_definition_id"] is not None:
                result["field_definition"][row["field_definition_id"]].add(form_id)
            if name == "field":
                for entity in ("unit", "codelist"):
                    if row[entity + "_id"] is not None:
                        result[entity][row[entity + "_id"]].add(form_id)
    for key, row in rows["field_definition"].items():
        for entity in ("unit", "codelist"):
            if row[entity + "_id"] is not None:
                result[entity][row[entity + "_id"]].update(result["field_definition"][key])
    for key, row in rows["visit_form"].items():
        result["visit_form"][key].add(row["form_id"])
        result["visit"][row["visit_id"]].add(row["form_id"])
    frozen = {name: {key: frozenset(values) for key, values in table.items()} for name, table in result.items()}
    # Options share their parent's immutable set: never materialize options × forms.
    frozen["codelist_option"] = {
        key: frozen["codelist"][row["codelist_id"]] for key, row in rows["codelist_option"].items()
    }
    return frozen


def _label(entity: str, row: dict[str, Any], rows: dict[str, dict[int, dict[str, Any]]]) -> str:
    if entity == "form_field":
        definition = rows["field_definition"].get(row["field_definition_id"], {})
        value = row["label_override"] or definition.get("label") or ("日志行" if row["is_log_row"] else None)
    elif entity == "visit_form":
        value = f"{rows['visit'][row['visit_id']]['name']} / {rows['form'][row['form_id']]['name']}"
    else:
        value = row.get("name") or row.get("label") or row.get("decode") or row.get("symbol")
    return str(value or f"{_ENTITY_LABELS[entity]} #{row['id']}")


def _section(entity: str) -> str:
    if entity in {"project", "visit"}:
        return entity
    if entity == "visit_form":
        return "visit"
    if entity in {"unit", "codelist", "codelist_option", "field_definition"}:
        return "library"
    return "form"


def _signature(entity: str, row: dict[str, Any]) -> tuple[Any, ...]:
    ignored = {"id", _ORDER_KEYS.get(entity)}
    return tuple(value for key, value in sorted(row.items()) if key not in ignored)


def _identity_evidence(entity: str, rows: list[dict[str, Any]]) -> tuple[set[int], set[str], set[tuple[Any, ...]]]:
    oid_key = _OID_KEYS.get(entity)
    return (
        {row["id"] for row in rows},
        {row[oid_key] for row in rows if oid_key and row[oid_key]},
        {_signature(entity, row) for row in rows},
    )


def _unmatched_confidence(
    entity: str, row: dict[str, Any], evidence: tuple[set[int], set[str], set[tuple[Any, ...]]]
) -> str:
    ids, oids, signatures = evidence
    oid_key = _OID_KEYS.get(entity)
    oid = row.get(oid_key) if oid_key else None
    if row["id"] in ids or (oid and oid in oids) or _signature(entity, row) in signatures:
        return "ambiguous"
    return "unverified"


def _base_change(
    entity: str, row: dict[str, Any], rows: dict[str, dict[int, dict[str, Any]]], form_ids: set[int] | frozenset[int]
) -> dict[str, Any]:
    return {
        "entity": entity,
        "key": row["id"],
        "label": _label(entity, row, rows),
        "oid": row.get(_OID_KEYS[entity]) if entity in _OID_KEYS else None,
        "form_ids": sorted(form_ids),
        "section": _section(entity),
    }


def _matched_keys(entity: str, before: dict[int, Any], after: dict[int, Any]) -> set[int]:
    parent = _PARENT_KEYS.get(entity)
    return {key for key in before.keys() & after.keys() if not parent or before[key][parent] == after[key][parent]}


def _add_unmatched(
    changes: _Changes,
    entity: str,
    before: dict[str, Any],
    after: dict[str, Any],
    matched: set[int],
    impact_before: dict[str, Any],
    impact_after: dict[str, Any],
) -> None:
    old_only = [row for key, row in before[entity].items() if key not in matched]
    new_only = [row for key, row in after[entity].items() if key not in matched]
    for rows, impacts, candidates, others, operation in (
        (before, impact_before, old_only, new_only, "removed"),
        (after, impact_after, new_only, old_only, "added"),
    ):
        evidence = _identity_evidence(entity, others)
        for row in sorted(candidates, key=lambda item: item["id"]):
            changes.add(
                **_base_change(entity, row, rows, impacts[entity][row["id"]]),
                id=f"{entity}:{row['id']}:{operation}",
                operation=operation,
                category="semantic",
                attribute=None,
                attribute_label=_ENTITY_LABELS[entity],
                before=row if operation == "removed" else None,
                after=row if operation == "added" else None,
                before_present=operation == "removed",
                after_present=operation == "added",
                matching_basis="unmatched",
                confidence=_unmatched_confidence(entity, row, evidence),
            )


def _matched_confidence(entity: str, before: dict[str, Any], after: dict[str, Any]) -> str:
    oid_key = _OID_KEYS.get(entity)
    return "ambiguous" if oid_key and before[oid_key] != after[oid_key] else "unverified"


def _add_attributes(
    changes: _Changes,
    entity: str,
    before: dict[str, Any],
    after: dict[str, Any],
    matched: set[int],
    impact_before: dict[str, Any],
    impact_after: dict[str, Any],
) -> None:
    ignored = {"id", "project_id", _PARENT_KEYS.get(entity), _ORDER_KEYS.get(entity)}
    columns = snapshot_column_roles()[entity]["design"]
    for key in sorted(matched):
        old, new = before[entity][key], after[entity][key]
        confidence = _matched_confidence(entity, old, new)
        for attribute in columns:
            if attribute in ignored or old[attribute] == new[attribute]:
                continue
            category = "layout" if attribute in _LAYOUT_KEYS else "semantic"
            operation = "changed"
            if entity == "project" and attribute == "order_index":
                category, operation = "order", "moved"
            changes.add(
                **_base_change(entity, new, after, impact_before[entity][key] | impact_after[entity][key]),
                id=f"{entity}:{key}:{attribute}:{operation}",
                operation=operation,
                category=category,
                attribute=attribute,
                attribute_label=_LABELS.get(attribute, attribute),
                before=old[attribute],
                after=new[attribute],
                matching_basis="row_key",
                confidence=confidence,
            )


def _stationary_keys(before: list[int], after: list[int]) -> set[int]:
    """Unique row keys reduce LCS to an O(n log n) longest increasing subsequence."""
    positions = {key: index for index, key in enumerate(before)}
    tails: list[int] = []
    indexes: list[int] = []
    previous = [-1] * len(after)
    for index, key in enumerate(after):
        value = positions[key]
        slot = bisect_left(tails, value)
        if slot:
            previous[index] = indexes[slot - 1]
        if slot == len(tails):
            tails.append(value)
            indexes.append(index)
        else:
            tails[slot], indexes[slot] = value, index
    stable: set[int] = set()
    index = indexes[-1] if indexes else -1
    while index >= 0:
        stable.add(after[index])
        index = previous[index]
    return stable


def _ordered_groups(entity: str, rows: dict[int, dict[str, Any]]) -> dict[int | None, list[int]]:
    groups: dict[int | None, list[dict[str, Any]]] = {}
    parent = _PARENT_KEYS.get(entity, "project_id")
    for row in rows.values():
        groups.setdefault(row.get(parent), []).append(row)
    order = _ORDER_KEYS[entity]
    null_order = _NULL_ORDER.get(entity, 999999)
    return {
        parent_id: [
            row["id"]
            for row in sorted(group, key=lambda row: (row[order] if row[order] is not None else null_order, row["id"]))
        ]
        for parent_id, group in groups.items()
    }


def _add_moves(
    changes: _Changes,
    entity: str,
    before: dict[str, Any],
    after: dict[str, Any],
    matched: set[int],
    impact_before: dict[str, Any],
    impact_after: dict[str, Any],
) -> None:
    if entity not in _ORDER_KEYS:
        return
    old_groups, new_groups = _ordered_groups(entity, before[entity]), _ordered_groups(entity, after[entity])
    for parent in sorted(old_groups.keys() & new_groups.keys(), key=lambda value: -1 if value is None else value):
        old, new = old_groups[parent], new_groups[parent]
        old_common, new_common = [key for key in old if key in matched], [key for key in new if key in matched]
        stable = _stationary_keys(old_common, new_common)
        old_positions, new_positions = (
            {key: i + 1 for i, key in enumerate(old)},
            {key: i + 1 for i, key in enumerate(new)},
        )
        for key in new_common:
            if key in stable:
                continue
            changes.add(
                **_base_change(
                    entity, after[entity][key], after, impact_before[entity][key] | impact_after[entity][key]
                ),
                id=f"{entity}:{key}:relative_order:moved",
                operation="moved",
                category="order",
                attribute="relative_order",
                attribute_label=_LABELS["relative_order"],
                before=old_positions[key],
                after=new_positions[key],
                matching_basis="row_key",
                confidence=_matched_confidence(entity, before[entity][key], after[entity][key]),
            )


def _layout_form_ids(key: str, rows: dict[str, Any]) -> set[int]:
    if key.removeprefix("-").isdecimal() and int(key) in rows["form"]:
        return {int(key)}
    if "fieldIds=" not in key:
        return set()
    field_ids = key.split("fieldIds=", 1)[-1].split(",")
    return {
        rows["form_field"][int(value)]["form_id"] for value in field_ids if value and int(value) in rows["form_field"]
    }


def _add_delivery_and_layout(
    changes: _Changes,
    before: CapturedDesignRecord,
    after: CapturedDesignRecord,
    old_rows: dict[str, Any],
    new_rows: dict[str, Any],
) -> None:
    if not (before.info.capabilities.layout and after.info.capabilities.layout):
        return
    old_layout = json.loads(before.column_widths_json)
    new_layout = json.loads(after.column_widths_json)
    for key in sorted(old_layout.keys() | new_layout.keys()):
        if old_layout.get(key) != new_layout.get(key):
            changes.add(
                id=f"layout:{key}:column_widths",
                entity="layout",
                key=key,
                label=f"独立列宽 {key}",
                oid=None,
                operation="changed",
                category="layout",
                attribute="column_widths",
                attribute_label="独立列宽",
                before=old_layout.get(key),
                after=new_layout.get(key),
                before_present=key in old_layout,
                after_present=key in new_layout,
                form_ids=sorted(_layout_form_ids(key, old_rows) | _layout_form_ids(key, new_rows)),
                matching_basis="record_metadata",
                confidence="not_applicable",
                section="form",
            )
    old_files = {item.kind: item.model_dump() for item in before.info.artifacts}
    new_files = {item.kind: item.model_dump() for item in after.info.artifacts}
    pairs = [("original", kind, old_files[kind], new_files[kind]) for kind in ("ecrf", "acrf")]
    pairs.append(("asset", "asset_hash", before.info.asset_hash, after.info.asset_hash))
    for entity, key, old, new in pairs:
        if old != new:
            changes.add(
                id=f"{entity}:{key}:changed",
                entity=entity,
                key=key,
                label=f"{key.upper()} 文件校验" if entity == "original" else "Logo 文件校验",
                oid=None,
                operation="changed",
                category="delivery",
                attribute=key,
                attribute_label="交付文件（非语义变更证明）",
                before=old,
                after=new,
                form_ids=[],
                matching_basis="record_metadata",
                confidence="not_applicable",
                section="delivery",
            )


def _counts(changes: list[DesignDifference]) -> DifferenceCounts:
    values = DifferenceCounts().model_dump()
    for item in changes:
        values["total"] += 1
        values[item.operation] += 1
        values[item.category] += 1
        values["uncertain"] += item.confidence == "ambiguous"
    return DifferenceCounts(**values)


def _groups(forms: dict[int, dict[str, Any]], changes: list[DesignDifference]) -> list[FormDifferenceGroup]:
    references: dict[int, list[str]] = {key: [] for key in forms}
    for change in changes:
        for key in change.form_ids:
            references[key].append(change.id)
    return [
        FormDifferenceGroup(id=key, name=row["name"], code=row["code"], change_ids=references[key])
        for key, row in sorted(forms.items())
    ]


def compare_design_records(
    before: CapturedDesignRecord,
    after: CapturedDesignRecord,
    *,
    form_id: int | None = None,
    category: str | None = None,
) -> ComparisonResult:
    """C6 may compare its ephemeral coherent current capture without creating history."""
    old_payload, new_payload = before.design.to_dict(), after.design.to_dict()
    if old_payload["project"]["id"] != new_payload["project"]["id"]:
        raise SnapshotError("仅支持同一项目的历史记录比较", "COMPARISON_PROJECT_MISMATCH", 422)
    old_rows, new_rows = _rows(old_payload), _rows(new_payload)
    forms = {**old_rows["form"], **new_rows["form"]}
    if (form_id is not None and (type(form_id) is not int or form_id not in forms)) or (
        category is not None and category not in CATEGORIES
    ):
        raise SnapshotError("比较筛选范围无效", "COMPARISON_FILTER_INVALID", 422)
    impact_before, impact_after = _impact(old_rows), _impact(new_rows)
    changes = _Changes()
    for entity in snapshot_column_roles():
        matched = _matched_keys(entity, old_rows[entity], new_rows[entity])
        _add_unmatched(changes, entity, old_rows, new_rows, matched, impact_before, impact_after)
        _add_attributes(changes, entity, old_rows, new_rows, matched, impact_before, impact_after)
        _add_moves(changes, entity, old_rows, new_rows, matched, impact_before, impact_after)
    _add_delivery_and_layout(changes, before, after, old_rows, new_rows)
    visible = [
        item
        for item in changes.items
        if (category is None or item.category == category)
        and (form_id is None or not item.form_ids or form_id in item.form_ids)
    ]
    warnings = [IDENTITY_WARNING]
    if not (before.info.capabilities.layout and after.info.capabilities.layout):
        warnings.append(UNAVAILABLE_WARNING)
    if any(item.confidence == "ambiguous" for item in changes.items):
        warnings.append(AMBIGUOUS_WARNING)
    result = ComparisonResult(
        project_id=old_payload["project"]["id"],
        before=before.info.model_copy(deep=True),
        after=after.info.model_copy(deep=True),
        filters=ComparisonFilters(form_id=form_id, category=category),
        summary=_counts(visible),
        overall_summary=_counts(changes.items),
        changes=visible,
        forms=_groups(forms, visible),
        warnings=warnings,
        result_hash="0" * 64,
    )
    encoded = bounded_comparison_json(result.model_dump(exclude={"result_hash"}))
    result.result_hash = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    bounded_comparison_json(result.model_dump())
    return result
