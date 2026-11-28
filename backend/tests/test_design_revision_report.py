"""Word revision summaries describe exactly one normalized result, never originals."""

from __future__ import annotations

from dataclasses import replace
from io import BytesIO
import json
from typing import Any
from zipfile import ZipFile

import pytest
from docx import Document
from docx.shared import Cm
from docx.table import _Cell
from sqlalchemy.engine import Engine

from src.schemas.design_comparison import ComparisonResult
from src.services import design_revision_report_service as reports
from src.services.design_comparison_service import compare_design_records
from src.services.design_snapshot_service import SnapshotError, decode_project_design
from test_design_comparison import _formal, _record, _replace_value
from test_design_snapshot import _capture, graph

pytestmark = pytest.mark.unit


def _all_text(document: Any) -> str:
    return "\n".join(
        [paragraph.text for paragraph in document.paragraphs]
        + [cell.text for table in document.tables for row in table.rows for cell in row.cells]
    )


def test_should_include_exact_pair_direction_counts_hashes_and_before_after(
    engine: Engine, graph: dict[str, int]
) -> None:
    before = _capture(engine, graph)
    after = _replace_value(before, "form", graph["form"], "domain", "新 domain")
    result = compare_design_records(_record(before), _record(after, "after"), category="semantic")
    unchanged = result.model_dump()
    content = reports.render_revision_report(result)
    document = Document(BytesIO(content))
    text = _all_text(document)
    assert "CRF 设计修订说明" in text
    assert "不是正式留档原件" in text
    assert "before" in text and "after" in text
    assert before.content_hash in text and after.content_hash in text
    assert result.result_hash in text
    assert "Lb Mixed" in text and "新 domain" in text
    assert "未采集" in text and "身份" in text
    assert result.model_dump() == unchanged
    # OOXML page dimensions are stored in twentieths of a point (twips).
    assert document.sections[0].page_width.twips == Cm(21).twips
    assert document.sections[0].page_height.twips == Cm(29.7).twips


def test_should_keep_null_empty_and_absent_values_readable_and_distinct(engine: Engine, graph: dict[str, int]) -> None:
    before = _capture(engine, graph)
    after = _replace_value(before, "form_field", graph["instance"], "help_text", "")
    result = compare_design_records(_record(before), _record(after, "after"))
    text = _all_text(Document(BytesIO(reports.render_revision_report(result))))
    assert "null" in text and "空字符串" in text


def test_should_render_html_links_and_invalid_xml_controls_as_literal_text(
    engine: Engine, graph: dict[str, int]
) -> None:
    before = _capture(engine, graph)
    value = '<script>alert("x")</script> & https://example.invalid/\x01'
    after = _replace_value(before, "form", graph["form"], "name", value)
    result = compare_design_records(_record(before), _record(after, "after"))
    content = reports.render_revision_report(result)
    text = _all_text(Document(BytesIO(content)))
    assert '<script>alert("x")</script>' in text
    assert "https://example.invalid/" in text
    assert "\\u0001" in text
    with ZipFile(BytesIO(content)) as package:
        assert all(
            b'TargetMode="External"' not in package.read(name) for name in package.namelist() if name.endswith(".rels")
        )


def test_should_describe_original_checksums_as_delivery_not_regulatory_equivalence(
    engine: Engine, graph: dict[str, int]
) -> None:
    design = _capture(engine, graph)
    before = _formal(design, "formal-old")
    after = _formal(design, "formal-new", origin="scheduled", storage_source="full_set")
    result = compare_design_records(before, after)
    text = _all_text(Document(BytesIO(reports.render_revision_report(result))))
    assert "eCRF" in text and "aCRF" in text
    assert before.info.artifacts[0].sha256 in text
    assert "监管" in text
    assert "0" in text


def test_should_set_fixed_dual_table_widths_within_page(engine: Engine, graph: dict[str, int]) -> None:
    design = _capture(engine, graph)
    after = _replace_value(design, "form", graph["form"], "name", "新表单")
    result = compare_design_records(_record(design), _record(after, "after"))
    document = Document(BytesIO(reports.render_revision_report(result)))
    for table in document.tables:
        assert table.autofit is False
        grid_widths = [column.width for column in table.columns]
        assert (
            sum(grid_widths)
            <= document.sections[0].page_width - document.sections[0].left_margin - document.sections[0].right_margin
        )
        for row in table.rows:
            assert [cell.width for cell in row.cells] == grid_widths


def test_should_fail_before_exceeding_report_byte_limit(
    engine: Engine, graph: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    design = _capture(engine, graph)
    result = compare_design_records(_record(design), _record(design, "after"))
    monkeypatch.setattr(reports, "MAX_REPORT_BYTES", 10)
    with pytest.raises(SnapshotError) as raised:
        reports.render_revision_report(result)
    assert raised.value.status_code == 413


def _library_additions(engine: Engine, graph: dict[str, int], count: int) -> ComparisonResult:
    before = _capture(engine, graph)
    payload = before.to_dict()
    template = payload["tables"]["field_definition"][0]
    payload["tables"]["field_definition"].extend(
        dict(template, id=10000 + index, variable_name=f"BULK{index}", label=f"批量字段{index}")
        for index in range(count)
    )
    after = decode_project_design(json.dumps(payload))
    return compare_design_records(_record(before), _record(after, "after"))


@pytest.mark.parametrize("count", [32, 128])
def test_should_construct_report_cells_linearly_without_omitting_rows(
    engine: Engine, graph: dict[str, int], monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    result = _library_additions(engine, graph, count)
    calls = 0
    original = _Cell.__init__

    def counted_cell(cell: Any, *args: Any, **kwargs: Any) -> None:
        nonlocal calls
        calls += 1
        original(cell, *args, **kwargs)

    monkeypatch.setattr(_Cell, "__init__", counted_cell)
    content = reports.render_revision_report(result)
    # Count real external-library construction, not wall time or mocked report logic.
    assert calls <= 12 * count + 512
    with ZipFile(BytesIO(content)) as package:
        xml = package.read("word/document.xml").decode()
    assert all(f"批量字段{index}" in xml for index in range(count))


def test_should_label_reversed_report_by_selected_endpoints_not_chronology(
    engine: Engine, graph: dict[str, int]
) -> None:
    earlier_design = _capture(engine, graph)
    later_design = _replace_value(earlier_design, "form", graph["form"], "name", "后采集表单")
    earlier, later = _record(earlier_design, "earlier"), _record(later_design, "later")
    earlier = replace(earlier, info=earlier.info.model_copy(update={"created_at": "2026-11-01T00:00:00Z"}))
    later = replace(later, info=later.info.model_copy(update={"created_at": "2026-11-20T00:00:00Z"}))
    result = compare_design_records(later, earlier)
    document = Document(BytesIO(reports.render_revision_report(result)))
    paragraphs = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert "方向：比较起点 → 比较终点" in paragraphs
    assert "不按时间重排" in paragraphs
    assert "较早记录" not in paragraphs and "较新记录" not in paragraphs
    assert "later" in document.tables[0].cell(1, 1).text
    assert "earlier" in document.tables[1].cell(1, 1).text
    assert [cell.text for cell in document.tables[-1].rows[0].cells][-2:] == ["起点值", "终点值"]
