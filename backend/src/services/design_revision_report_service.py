"""Independent bounded Word revision summary; archived originals are never touched."""

from __future__ import annotations

import json
import re
from io import BytesIO
from typing import Any, Sequence

from docx import Document
from docx.document import Document as DocumentType
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor, Twips
from docx.table import Table, _Cell

from src.schemas.design_comparison import ComparisonResult, HistoryRecordInfo
from src.services.design_snapshot_service import SnapshotError
from src.services.export_service import ExportError
from src.services.frozen_render_service import _BoundedOriginalWriter, _write_frozen_package

MAX_REPORT_BYTES = 16 * 1024 * 1024
_INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]|" + chr(0xFFFE) + "|" + chr(0xFFFF))
_CATEGORY_LABELS = {"semantic": "语义 / 元数据", "layout": "版式", "order": "顺序", "delivery": "交付文件"}
_OPERATION_LABELS = {"added": "新增", "removed": "删除", "changed": "属性变更", "moved": "移动"}
_SECTION_LABELS = {"project": "项目", "visit": "访视", "library": "共享库", "form": "表单", "delivery": "交付文件"}


def _safe_text(value: str) -> str:
    return _INVALID_XML.sub(lambda match: f"\\u{ord(match.group()):04x}", value)


def _value(value: Any, present: bool) -> str:
    if not present:
        return "（不存在）"
    if value is None:
        return "（空值 null）"
    if value == "":
        return "（空字符串）"
    if isinstance(value, str):
        return _safe_text(value)
    return _safe_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))


def _configure_document(document: DocumentType) -> None:
    section = document.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.top_margin = section.bottom_margin = section.left_margin = section.right_margin = Cm(2)
    for name, size in (("Normal", 10), ("Title", 20), ("Heading 1", 14), ("Heading 2", 12)):
        style = document.styles[name]
        style.font.name = "Calibri"
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor(0, 0, 0)
        style.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "SimSun")
    document.styles["Normal"].paragraph_format.space_after = Pt(5)
    document.styles["Normal"].paragraph_format.line_spacing = 1.15
    document.core_properties.title = "CRF 设计修订说明"
    document.core_properties.subject = "历史记录设计差异；非正式留档原件"
    document.core_properties.author = "CRF Editor"


def _table(document: DocumentType, headings: Sequence[str], weights: Sequence[int]) -> Table:
    table = document.add_table(rows=1, cols=len(headings))
    table.style = "Table Grid"
    table.autofit = False
    section = document.sections[0]
    total = (section.page_width - section.left_margin - section.right_margin) // 635
    widths = [total * weight // sum(weights) for weight in weights]
    widths[-1] += total - sum(widths)
    for column, width in zip(table.columns, widths):
        column.width = Twips(width)
    table._tbl.tblPr.find(qn("w:tblW")).set(qn("w:w"), str(total))
    table._tbl.tblPr.find(qn("w:tblW")).set(qn("w:type"), "dxa")
    _fill_row(table, table.rows[0], headings)
    repeated_header = OxmlElement("w:tblHeader")
    table.rows[0]._tr.get_or_add_trPr().append(repeated_header)
    for cell in table.rows[0].cells:
        for run in cell.paragraphs[0].runs:
            run.bold = True
    return table


def _fill_row(table: Table, row: Any, values: Sequence[str]) -> None:
    # These are fresh, unmerged rows; row.cells expands the entire table in docx1.0.1.
    for element, column, value in zip(row._tr.tc_lst, table.columns, values):
        cell = _Cell(element, table)
        cell.width = column.width
        cell.text = _safe_text(value)


def _record_section(document: DocumentType, title: str, info: HistoryRecordInfo) -> None:
    document.add_heading(title, level=1)
    table = _table(document, ("项目", "留档信息"), (1, 4))
    values = [
        ("标签 / 记录编号", f"{info.label}\n{info.id}"),
        ("采集时间", info.created_at),
        ("记录类型 / 来源", f"{info.kind} / {info.origin} / {info.storage_source}"),
        (
            "版式来源",
            {"server_automatic": "服务器自动版式", "explicit": "独立列宽", "uncaptured": "未采集独立版式"}[
                info.layout_mode
            ],
        ),
        ("设计校验值 SHA-256", info.content_hash),
        ("版式校验值 SHA-256", info.layout_hash or "未采集"),
        ("Logo 文件校验值 SHA-256", info.asset_hash or ("无 Logo 文件" if info.capabilities.assets else "未采集")),
    ]
    for artifact in info.artifacts:
        kind = "eCRF" if artifact.kind == "ecrf" else "aCRF"
        values.append((f"{kind} 原件 SHA-256 / 字节数", f"{artifact.sha256}\n{artifact.byte_count}"))
    if not info.artifacts:
        values.append(("原件", "未采集，不提供原件下载"))
    for values_row in values:
        _fill_row(table, table.add_row(), values_row)


def _summary_section(document: DocumentType, result: ComparisonResult) -> None:
    document.add_heading("比较范围与统计", level=1)
    form_scope = "全部表单"
    if result.filters.form_id is not None:
        form = next(form for form in result.forms if form.id == result.filters.form_id)
        form_scope = f"{form.name}（快照行键 {form.id}）；同时保留项目及未放置共享库等全局差异"
    category = _CATEGORY_LABELS.get(result.filters.category, "全部类别")
    document.add_paragraph(_safe_text(f"表单范围：{form_scope}\n类别：{category}"))
    document.add_paragraph(
        f"差异条目：当前筛选 {result.summary.total}；完整比较 {result.overall_summary.total}。共享变更只计一次，不按受影响表单重复累计。"
    )
    table = _table(document, ("统计项", "当前筛选", "完整比较"), (2, 1, 1))
    labels = {**_OPERATION_LABELS, **_CATEGORY_LABELS, "uncertain": "身份不确定"}
    for key, label in labels.items():
        _fill_row(
            table,
            table.add_row(),
            (label, str(getattr(result.summary, key)), str(getattr(result.overall_summary, key))),
        )
    document.add_paragraph("文件校验值不同只表示交付字节不同；设计校验值相同不构成监管合规、连续身份或文件等价证明。")


def _change_sections(document: DocumentType, result: ComparisonResult) -> None:
    names = {form.id: form.name for form in result.forms}
    for section, title in _SECTION_LABELS.items():
        changes = [change for change in result.changes if change.section == section]
        if not changes:
            continue
        document.add_heading(f"{title}差异", level=1)
        table = _table(document, ("对象 / 匹配依据", "属性 / 类别", "起点值", "终点值"), (3, 2, 4, 4))
        for change in changes:
            context = f"{change.label}\n{change.entity} / 行键 {change.key}"
            if change.oid is not None:
                context += f"\nOID：{change.oid}"
            if change.form_ids:
                context += "\n受影响表单：" + "、".join(f"{names[key]}（{key}）" for key in change.form_ids)
            context += f"\n依据：{change.matching_basis}；身份置信：{change.confidence}"
            kind = (
                f"{_OPERATION_LABELS[change.operation]} / {_CATEGORY_LABELS[change.category]}\n{change.attribute_label}"
            )
            _fill_row(
                table,
                table.add_row(),
                (
                    context,
                    kind,
                    _value(change.before, change.before_present),
                    _value(change.after, change.after_present),
                ),
            )


def render_revision_report(result: ComparisonResult) -> bytes:
    """Generate only this explicit report; no files, render subprocess or DB access."""
    document = Document()
    _configure_document(document)
    document.add_heading("CRF 设计修订说明", level=0)
    document.add_paragraph("本文件是依据保留设计快照新生成的差异报告，不是正式留档原件；不会修改 eCRF / aCRF 原件。")
    document.add_paragraph(
        f"方向：比较起点 → 比较终点（按选择顺序，不按时间重排）\n比较契约版本：{result.contract_version}\n比较结果 SHA-256：{result.result_hash}"
    )
    for warning in result.warnings:
        document.add_paragraph(_safe_text(warning))
    _record_section(document, "比较起点（变更前）", result.before)
    _record_section(document, "比较终点（变更后）", result.after)
    _summary_section(document, result)
    _change_sections(document, result)
    if not result.changes:
        document.add_paragraph("当前比较范围内没有差异条目。身份连续性限制仍然适用。")
    try:
        with BytesIO() as buffer:
            _write_frozen_package(document, _BoundedOriginalWriter(buffer, MAX_REPORT_BYTES))
            return buffer.getvalue()
    except ExportError as exc:
        raise SnapshotError("修订说明超过处理上限，未生成文件", "COMPARISON_LIMIT_EXCEEDED", 413) from exc
