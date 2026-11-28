"""Pure same-project differences retain identity, capability and ordering caveats."""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import replace
from typing import Any

import pytest
from sqlalchemy.engine import Engine

from src.services import design_comparison_service as comparison
from src.services.design_history_reader import make_captured_record, compare_history_records
from src.services.design_snapshot_service import SnapshotError, decode_project_design
from test_design_snapshot import _capture, graph  # Reuse the complete synthetic graph fixture.

pytestmark = pytest.mark.unit


def _record(design: Any, record_id: str = "before", **kwargs: Any) -> Any:
    return make_captured_record(
        design,
        record_id=record_id,
        label=record_id,
        created_at="2026-11-28T00:00:00Z",
        kind="data_only",
        origin="scheduled",
        storage_source="live_history",
        **kwargs,
    )


def _replace_value(design: Any, table: str, row_id: int, attribute: str, value: Any) -> Any:
    payload = design.to_dict()
    rows = [payload["project"]] if table == "project" else payload["tables"][table]
    next(row for row in rows if row["id"] == row_id)[attribute] = value
    return decode_project_design(json.dumps(payload, ensure_ascii=False))


def _compare(before: Any, after: Any, **filters: Any) -> dict[str, Any]:
    return comparison.compare_design_records(_record(before), _record(after, "after"), **filters).model_dump()


def _formal(design: Any, record_id: str, **kwargs: Any) -> Any:
    return make_captured_record(
        design,
        record_id=record_id,
        label=record_id,
        created_at="2026-11-28T00:00:00Z",
        kind="formal_pair",
        origin=kwargs.pop("origin", "manual"),
        storage_source=kwargs.pop("storage_source", "live_history"),
        column_widths=kwargs.pop("column_widths", {}),
        asset_hash=kwargs.pop("asset_hash", hashlib.sha256(b"synthetic-logo").hexdigest()),
        artifacts=kwargs.pop(
            "artifacts",
            [
                {"kind": kind, "byte_count": 12, "sha256": hashlib.sha256(kind.encode()).hexdigest()}
                for kind in ("ecrf", "acrf")
            ],
        ),
        **kwargs,
    )


def test_should_report_no_changes_and_preserve_input_snapshots(engine: Engine, graph: dict[str, int]) -> None:
    design = _capture(engine, graph)
    original = design.payload_json
    result = _compare(design, design)
    assert result["summary"]["total"] == 0
    assert result["changes"] == []
    assert result["before"]["content_hash"] == design.content_hash
    assert design.payload_json == original
    assert any("身份" in warning for warning in result["warnings"])
    assert any("未采集" in warning for warning in result["warnings"])


@pytest.mark.parametrize(
    "table,id_key,attribute,value,category",
    [
        ("project", "project", "trial_name", "新研究", "semantic"),
        ("project", "project", "crf_version_date", None, "semantic"),
        ("form", "form", "name", "新表单", "semantic"),
        ("form", "form", "domain", "mixed.Domain", "semantic"),
        ("form", "form", "code", "NEW_OID", "semantic"),
        ("form", "form", "design_notes", None, "semantic"),
        ("form", "form", "paper_orientation", "portrait", "layout"),
        ("form", "form", "annotation_positions", '{"_form":{"y":50}}', "layout"),
        ("field_definition", "definition", "label", "新标签", "semantic"),
        ("field_definition", "definition", "field_type", "文本", "semantic"),
        ("field_definition", "definition", "variable_name", "NEW_VAR", "semantic"),
        ("field_definition", "definition", "decimal_digits", 2, "semantic"),
        ("field_definition", "definition", "unit_id", None, "semantic"),
        ("field_definition", "definition", "codelist_id", None, "semantic"),
        ("field_definition", "unplaced_definition", "label", "新库字段", "semantic"),
        ("form_field", "instance", "required", 1, "semantic"),
        ("form_field", "instance", "help_text", "填写提示", "semantic"),
        ("form_field", "instance", "default_value", "新默认值", "semantic"),
        ("form_field", "instance", "bg_color", "112233", "layout"),
        ("form_field", "instance", "label_font_size", "small", "layout"),
        ("form_field", "instance", "label_bold", 0, "layout"),
        ("form_field", "instance", "inline_mark", 0, "layout"),
        ("codelist", "codelist", "name", "新字典", "semantic"),
        ("codelist_option", "option", "decode", "否", "semantic"),
        ("unit", "unit", "symbol", "月", "semantic"),
        ("visit", "visit", "name", "筛选", "semantic"),
    ],
)
def test_should_classify_attributes_and_reverse_direction(
    engine: Engine, graph: dict[str, int], table: str, id_key: str, attribute: str, value: Any, category: str
) -> None:
    before = _capture(engine, graph)
    after = _replace_value(before, table, graph[id_key], attribute, value)
    forward = _compare(before, after)
    backward = _compare(after, before)
    change = next(item for item in forward["changes"] if item["attribute"] == attribute)
    inverse = next(item for item in backward["changes"] if item["attribute"] == attribute)
    assert change["category"] == category
    assert change["after"] == inverse["before"] == value
    assert change["before"] == inverse["after"]
    assert change["matching_basis"] == "row_key"
    assert change["confidence"] in {"unverified", "ambiguous"}
    assert forward["summary"]["total"] == backward["summary"]["total"] == 1


def test_should_attribute_shared_library_change_once_to_every_affected_form(
    engine: Engine, graph: dict[str, int]
) -> None:
    payload = _capture(engine, graph).to_dict()
    form = copy.deepcopy(payload["tables"]["form"][0])
    form.update(id=901, name="第二表单")
    payload["tables"]["form"].append(form)
    instance = copy.deepcopy(payload["tables"]["form_field"][0])
    instance.update(id=902, form_id=901)
    payload["tables"]["form_field"].append(instance)
    before = decode_project_design(json.dumps(payload))
    after = _replace_value(before, "codelist_option", graph["option"], "decode", "否")
    result = _compare(before, after)
    assert result["summary"]["total"] == 1
    assert result["changes"][0]["form_ids"] == sorted([graph["form"], 901])
    assert all(group["change_ids"] == [result["changes"][0]["id"]] for group in result["forms"])


def test_should_keep_unplaced_and_project_changes_visible_with_form_filter(
    engine: Engine, graph: dict[str, int]
) -> None:
    before = _capture(engine, graph)
    after = _replace_value(before, "field_definition", graph["unplaced_definition"], "label", "新库标签")
    after = _replace_value(after, "project", graph["project"], "sponsor", "新申办方")
    result = _compare(before, after, form_id=graph["form"])
    assert result["summary"]["total"] == 2
    assert {item["section"] for item in result["changes"]} == {"project", "library"}
    assert result["filters"]["form_id"] == graph["form"]


def test_should_keep_null_distinct_from_empty_string(engine: Engine, graph: dict[str, int]) -> None:
    before = _capture(engine, graph)
    after = _replace_value(before, "form_field", graph["instance"], "help_text", "")
    change = _compare(before, after)["changes"][0]
    assert change["before"] is None
    assert change["after"] == ""
    assert change["before_present"] and change["after_present"]


def _with_forms(design: Any, count: int = 5) -> Any:
    payload = design.to_dict()
    first = payload["tables"]["form"][0]
    payload["tables"]["form"] = [dict(first, id=first["id"], order_index=1)] + [
        dict(first, id=900 + index, name=f"表单{index}", code=f"F{index}", order_index=index + 1)
        for index in range(1, count)
    ]
    return decode_project_design(json.dumps(payload))


def test_should_not_report_following_items_as_moved_when_one_item_is_inserted(
    engine: Engine, graph: dict[str, int]
) -> None:
    before = _with_forms(_capture(engine, graph))
    payload = before.to_dict()
    for row in payload["tables"]["form"]:
        row["order_index"] += 1
    payload["tables"]["form"].append(dict(payload["tables"]["form"][0], id=999, code="INSERTED", order_index=1))
    result = _compare(before, decode_project_design(json.dumps(payload)))
    assert result["summary"]["added"] == 1
    assert result["summary"]["moved"] == 0
    assert result["summary"]["changed"] == 0


def test_should_report_one_relative_move_not_every_changed_ordinal(engine: Engine, graph: dict[str, int]) -> None:
    before = _with_forms(_capture(engine, graph))
    payload = before.to_dict()
    forms = payload["tables"]["form"]
    ordered = forms[1:] + forms[:1]
    for index, row in enumerate(ordered, start=1):
        row["order_index"] = index
    result = _compare(before, decode_project_design(json.dumps(payload)))
    assert result["summary"]["moved"] == result["summary"]["total"] == 1
    assert result["changes"][0]["category"] == "order"


def test_should_not_infer_renames_from_equal_oid_after_id_remapping(engine: Engine, graph: dict[str, int]) -> None:
    before = _capture(engine, graph)
    payload = before.to_dict()
    definition = next(row for row in payload["tables"]["field_definition"] if row["id"] == graph["definition"])
    definition["id"] = 999
    for row in payload["tables"]["form_field"]:
        if row["field_definition_id"] == graph["definition"]:
            row["field_definition_id"] = 999
    result = _compare(before, decode_project_design(json.dumps(payload)))
    definitions = [item for item in result["changes"] if item["entity"] == "field_definition"]
    assert {item["operation"] for item in definitions} == {"added", "removed"}
    assert all(item["confidence"] == "ambiguous" for item in definitions)
    assert any("OID" in warning for warning in result["warnings"])


def test_should_disclose_conflicting_same_key_oid_as_ambiguous_not_certain_rename(
    engine: Engine, graph: dict[str, int]
) -> None:
    before = _capture(engine, graph)
    after = _replace_value(before, "field_definition", graph["definition"], "variable_name", "REUSED_ID")
    result = _compare(before, after)
    assert result["changes"][0]["confidence"] == "ambiguous"
    assert result["summary"]["uncertain"] == 1


def test_should_support_blank_oid_without_silently_merging_duplicate_looking_rows(
    engine: Engine, graph: dict[str, int]
) -> None:
    before = _capture(engine, graph)
    before = _replace_value(before, "unit", graph["unplaced_unit"], "code", "")
    payload = before.to_dict()
    source = next(row for row in payload["tables"]["unit"] if row["id"] == graph["unplaced_unit"])
    payload["tables"]["unit"].append(dict(source, id=999))
    result = _compare(before, decode_project_design(json.dumps(payload)))
    assert result["summary"]["added"] == 1
    assert result["changes"][0]["matching_basis"] == "unmatched"


def test_should_compare_legacy_field_rows_without_rendering_or_dropping_them(
    engine: Engine, graph: dict[str, int]
) -> None:
    from src.models.field import Field
    from sqlalchemy.orm import Session

    with Session(engine) as session:
        row = Field(form_id=graph["form"], variable_name="legacy", label="旧字段", field_type="文本")
        session.add(row)
        session.commit()
        row_id = row.id
    before = _capture(engine, graph)
    after = _replace_value(before, "field", row_id, "label", "旧字段更新")
    result = _compare(before, after)
    assert result["changes"][0]["entity"] == "field"
    assert result["changes"][0]["form_ids"] == [graph["form"]]


def test_should_report_visit_links_and_affected_forms(engine: Engine, graph: dict[str, int]) -> None:
    before = _capture(engine, graph)
    payload = before.to_dict()
    payload["tables"]["visit_form"] = []
    result = _compare(before, decode_project_design(json.dumps(payload)))
    assert result["changes"][0]["entity"] == "visit_form"
    assert result["changes"][0]["operation"] == "removed"
    assert result["changes"][0]["form_ids"] == [graph["form"]]


def test_should_compare_only_common_capabilities_for_mixed_pair(engine: Engine, graph: dict[str, int]) -> None:
    design = _capture(engine, graph)
    result = comparison.compare_design_records(_record(design), _formal(design, "formal")).model_dump()
    assert result["summary"]["total"] == 0
    assert result["before"]["capabilities"]["originals"] == []
    assert result["after"]["capabilities"]["originals"] == ["ecrf", "acrf"]
    assert any("未采集" in warning for warning in result["warnings"])


def test_should_distinguish_original_hash_difference_from_semantic_design_change(
    engine: Engine, graph: dict[str, int]
) -> None:
    design = _capture(engine, graph)
    before = _formal(design, "manual")
    artifacts = before.info.model_dump()["artifacts"]
    artifacts[0]["sha256"] = "f" * 64
    after = _formal(design, "scheduled", origin="scheduled", storage_source="full_set", artifacts=artifacts)
    result = comparison.compare_design_records(before, after).model_dump()
    assert result["summary"]["semantic"] == 0
    assert result["summary"]["delivery"] == 1
    assert result["after"]["capabilities"]["originals"] == ["ecrf", "acrf"]


def test_should_compare_explicit_column_widths_as_layout_not_design_metadata(
    engine: Engine, graph: dict[str, int]
) -> None:
    design = _capture(engine, graph)
    before = _formal(design, "a")
    after = _formal(design, "b", column_widths={str(graph["form"]): {"normal": [0.3, 0.7]}})
    result = comparison.compare_design_records(before, after).model_dump()
    assert result["summary"]["layout"] == result["summary"]["total"] == 1
    assert result["changes"][0]["form_ids"] == [graph["form"]]


def test_should_provide_deterministic_result_and_scope_counts(engine: Engine, graph: dict[str, int]) -> None:
    before = _capture(engine, graph)
    after = _replace_value(before, "form", graph["form"], "paper_orientation", "portrait")
    after = _replace_value(after, "form", graph["form"], "name", "新名称")
    first = _compare(before, after, category="semantic")
    second = _compare(before, after, category="semantic")
    assert first == second
    assert first["summary"]["total"] == 1
    assert first["overall_summary"]["total"] == 2
    unsigned = {key: value for key, value in first.items() if key != "result_hash"}
    expected = hashlib.sha256(
        json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    assert first["result_hash"] == expected


def test_should_support_future_sealed_reader_without_live_project_lookup(engine: Engine, graph: dict[str, int]) -> None:
    design = _capture(engine, graph)
    records = {"a": _formal(design, "a", storage_source="full_set"), "b": _record(design, "b")}

    class SyntheticReader:
        def read(self, record_id: str) -> Any:
            return records[record_id]

    result = compare_history_records(SyntheticReader(), "a", "b", project_id=graph["project"])
    assert result.summary.total == 0
    assert result.before.storage_source == "full_set"


@pytest.mark.parametrize("which", ["before", "after"])
def test_should_reject_cross_project_pairs_before_comparing(engine: Engine, graph: dict[str, int], which: str) -> None:
    design = _capture(engine, graph)
    payload = design.to_dict()
    old_id = graph["project"]
    payload["project"]["id"] = 999
    for rows in payload["tables"].values():
        for row in rows:
            if row.get("project_id") == old_id:
                row["project_id"] = 999
    foreign = decode_project_design(json.dumps(payload))
    args = [foreign, design] if which == "before" else [design, foreign]
    with pytest.raises(SnapshotError) as raised:
        _compare(*args)
    assert raised.value.status_code == 422


@pytest.mark.parametrize("filter_values", [{"form_id": 9999}, {"category": "unsupported"}, {"form_id": True}])
def test_should_reject_unknown_filter_scope(
    engine: Engine, graph: dict[str, int], filter_values: dict[str, Any]
) -> None:
    design = _capture(engine, graph)
    with pytest.raises(SnapshotError):
        _compare(design, design, **filter_values)


@pytest.mark.parametrize("limit", ["MAX_CHANGE_ITEMS", "MAX_COMPARISON_BYTES"])
def test_should_fail_bounded_complete_comparison_without_returning_truncated_result(
    engine: Engine, graph: dict[str, int], monkeypatch: pytest.MonkeyPatch, limit: str
) -> None:
    before = _capture(engine, graph)
    after = _replace_value(before, "form", graph["form"], "name", "新名称")
    monkeypatch.setattr(comparison, limit, 0)
    with pytest.raises(SnapshotError) as raised:
        _compare(before, after)
    assert raised.value.status_code == 413


def test_should_refuse_forged_snapshot_hash_at_record_boundary(engine: Engine, graph: dict[str, int]) -> None:
    design = _capture(engine, graph)
    with pytest.raises(SnapshotError):
        _record(replace(design, content_hash="0" * 64))


@pytest.mark.parametrize("artifacts", [[], [{"kind": "ecrf", "byte_count": 1, "sha256": "a" * 64}]])
def test_should_refuse_incomplete_formal_record(
    engine: Engine, graph: dict[str, int], artifacts: list[dict[str, Any]]
) -> None:
    with pytest.raises(SnapshotError):
        _formal(_capture(engine, graph), "invalid", artifacts=artifacts)


def test_should_refuse_file_or_layout_claims_on_data_only_record(engine: Engine, graph: dict[str, int]) -> None:
    with pytest.raises(SnapshotError):
        _record(_capture(engine, graph), column_widths={})
