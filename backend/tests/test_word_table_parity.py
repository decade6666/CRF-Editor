from __future__ import annotations

import json
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from lxml import etree

from src.services.word_table_parity import (
    _native_numbered_heading_name,
    compare_table_field_forms,
    extract_docx_form_table_fields,
    load_preview_table_fields,
)


def _write_docx_with_forms(path: Path) -> None:
    doc = Document()
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "cover"
    doc.add_heading("表单访视分布图", level=1)
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "visit flow"

    doc.add_heading("1. 生命体征", level=1)
    first_table = doc.add_table(rows=2, cols=2)
    first_table.cell(0, 0).text = "收缩压"
    first_table.cell(0, 1).text = "|__||__|"
    first_table.cell(1, 0).text = "是否吸烟"
    first_table.cell(1, 1).text = "○是  ○否"

    doc.add_heading("2. 实验室", level=1)
    second_table = doc.add_table(rows=1, cols=2)
    second_table.cell(0, 0).text = "其他"
    second_table.cell(0, 1).text = "其他，请描述______"

    doc.save(path)


def test_extract_docx_form_table_fields_ignores_scaffolding_tables(tmp_path: Path) -> None:
    docx_path = tmp_path / "forms.docx"
    _write_docx_with_forms(docx_path)

    forms = extract_docx_form_table_fields(docx_path)

    assert [form.name for form in forms] == ["生命体征", "实验室"]
    assert forms[0].tables == [
        [
            ["收缩压", "|__||__|"],
            ["是否吸烟", "○是  ○否"],
        ]
    ]
    assert forms[1].tables == [[["其他", "其他，请描述______"]]]


def test_extract_docx_form_table_fields_collapses_merged_cells(tmp_path: Path) -> None:
    docx_path = tmp_path / "merged.docx"
    doc = Document()
    doc.add_heading("1. 合并行", level=1)
    table = doc.add_table(rows=1, cols=2)
    merged = table.cell(0, 0).merge(table.cell(0, 1))
    merged.text = "以下为log行"
    doc.save(docx_path)

    forms = extract_docx_form_table_fields(docx_path)

    assert forms[0].tables == [[["以下为log行"]]]


def test_compare_table_field_forms_reports_exact_counts_and_mismatches(tmp_path: Path) -> None:
    docx_path = tmp_path / "forms.docx"
    preview_path = tmp_path / "preview.json"
    _write_docx_with_forms(docx_path)
    preview_path.write_text(
        json.dumps(
            {
                "forms": [
                    {
                        "name": "生命体征",
                        "tables": [
                            [
                                ["收缩压", "|__||__|"],
                                ["是否吸烟", "○是 ○否"],
                            ]
                        ],
                    },
                    {
                        "name": "实验室",
                        "tables": [[["其他", "其他，请描述______"]]],
                    },
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    preview_forms = load_preview_table_fields(preview_path)
    export_forms = extract_docx_form_table_fields(docx_path)
    report = compare_table_field_forms(preview_forms, export_forms)

    assert report.preview_form_count == 2
    assert report.export_form_count == 2
    assert report.form_order_matches is True
    assert report.preview_row_count == 3
    assert report.export_row_count == 3
    assert report.preview_cell_count == 6
    assert report.export_cell_count == 6
    assert report.exact_cell_count == 5
    assert report.exact_cell_ratio == 5 / 6
    assert report.exact_row_count == 2
    assert report.exact_row_ratio == 2 / 3
    assert report.mismatches[0].to_dict() == {
        "form_index": 0,
        "form_name": "生命体征",
        "table_index": 0,
        "row_index": 1,
        "cell_index": 1,
        "kind": "text",
        "preview": "○是 ○否",
        "export": "○是  ○否",
    }


def _add_native_numbered_heading(doc: Document, text: str, num_id: int) -> None:
    """构造与导出端一致的标题段：Heading 1 + 显式激活 numPr（ilvl=0）。"""
    paragraph = doc.add_heading(text, level=1)
    num_pr = paragraph._p.get_or_add_pPr().get_or_add_numPr()
    num_pr.get_or_add_ilvl().val = 0
    num_pr.get_or_add_numId().val = num_id


def _write_docx_with_native_numbered_forms(path: Path) -> None:
    doc = Document()

    # 单层 decimal 编号定义 + 实例（与导出端结构一致）
    numbering = doc.part.numbering_part.element
    abstract = OxmlElement("w:abstractNum")
    abstract.set(qn("w:abstractNumId"), "900")
    multi_level_type = OxmlElement("w:multiLevelType")
    multi_level_type.set(qn("w:val"), "singleLevel")
    abstract.append(multi_level_type)
    lvl = OxmlElement("w:lvl")
    lvl.set(qn("w:ilvl"), "0")
    for tag, value in (("start", "1"), ("numFmt", "decimal"), ("suff", "space"), ("lvlText", "%1."), ("lvlJc", "left")):
        element = OxmlElement(f"w:{tag}")
        element.set(qn("w:val"), value)
        lvl.append(element)
    abstract.append(lvl)
    numbering.insert(0, abstract)
    native_num_id = numbering.add_num(900).numId

    doc.add_heading("表单访视分布图", level=1)  # 脚手架：无 numPr，不成表单
    scaffold_table = doc.add_table(rows=1, cols=1)
    scaffold_table.cell(0, 0).text = "访视流程"

    _add_native_numbered_heading(doc, "生命体征", native_num_id)
    first_table = doc.add_table(rows=1, cols=2)
    first_table.cell(0, 0).text = "收缩压"
    first_table.cell(0, 1).text = "|__||__|"

    # 名称自带数字前缀：原生标题文本即原始名，前缀不得被剥离
    _add_native_numbered_heading(doc, "1. 特殊量表", native_num_id)
    second_table = doc.add_table(rows=1, cols=2)
    second_table.cell(0, 0).text = "其他"
    second_table.cell(0, 1).text = "其他，请描述______"

    # 普通正文段落带显式 numPr：不是 Heading 1，不成表单
    plain = doc.add_paragraph("普通编号段落")
    plain_num_pr = plain._p.get_or_add_pPr().get_or_add_numPr()
    plain_num_pr.get_or_add_ilvl().val = 0
    plain_num_pr.get_or_add_numId().val = native_num_id

    doc.save(path)


def test_extract_docx_form_table_fields_recognizes_native_numbered_headings(tmp_path: Path) -> None:
    docx_path = tmp_path / "native-forms.docx"
    _write_docx_with_native_numbered_forms(docx_path)

    forms = extract_docx_form_table_fields(docx_path)

    assert [form.name for form in forms] == ["生命体征", "1. 特殊量表"]
    assert forms[0].tables == [[["收缩压", "|__||__|"]]]
    assert forms[1].tables == [[["其他", "其他，请描述______"]]]


def test_extract_docx_treats_numid_zero_as_removed_numbering(tmp_path: Path) -> None:
    """Heading 1 带 numPr 但 numId="0"（OOXML 移除编号）时回退旧版前缀正则。"""
    docx_path = tmp_path / "removed-numbering.docx"
    doc = Document()
    paragraph = doc.add_heading("3. 旧表单", level=1)
    num_pr = paragraph._p.get_or_add_pPr().get_or_add_numPr()
    num_pr.get_or_add_ilvl().val = 0
    num_pr.get_or_add_numId().val = 0
    table = doc.add_table(rows=1, cols=1)
    table.cell(0, 0).text = "旧字段"
    doc.save(docx_path)

    forms = extract_docx_form_table_fields(docx_path)

    assert [form.name for form in forms] == ["旧表单"]
    assert forms[0].tables == [[["旧字段"]]]


def test_native_heading_recognition_ignores_none_style() -> None:
    """无默认段落样式（style 为 None）的段落不触发 AttributeError，视为非原生编号。"""
    p_pr = etree.fromstring(
        "<w:p xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'>"
        "<w:pPr><w:numPr><w:ilvl w:val='0'/><w:numId w:val='5'/></w:numPr></w:pPr>"
        "<w:r><w:t>1. 标题</w:t></w:r></w:p>"
    )

    class _ParagraphWithNoneStyle:
        style = None
        _p = p_pr

    assert _native_numbered_heading_name(_ParagraphWithNoneStyle()) is None


def test_compare_table_field_forms_counts_extra_cells_in_denominator() -> None:
    preview_forms = load_preview_table_fields(
        [
            {"name": "A", "tables": [[["x"]]]},
        ]
    )
    export_forms = load_preview_table_fields(
        [
            {"name": "A", "tables": [[["x", "extra"]]]},
        ]
    )

    report = compare_table_field_forms(preview_forms, export_forms)

    assert report.preview_cell_count == 1
    assert report.export_cell_count == 2
    assert report.exact_cell_count == 1
    assert report.exact_cell_denominator == 2
    assert report.exact_cell_ratio == 0.5
    assert report.mismatches[0].kind == "missing_preview_cell"
