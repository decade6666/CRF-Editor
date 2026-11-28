"""Comparison boundary failures and large ambiguous sets remain finite and honest."""

from __future__ import annotations

import cProfile
import copy
import hashlib
import json
from typing import Any

import pytest
from sqlalchemy.engine import Engine

from src.services import design_comparison_service as comparison
from src.services.design_history_reader import compare_history_records, make_captured_record
from src.services.design_snapshot_service import SnapshotError, decode_project_design
from test_design_comparison import _compare, _formal, _record, _replace_value, _with_forms
from test_design_snapshot import _capture, graph

pytestmark = pytest.mark.unit


def test_should_index_identity_evidence_once_instead_of_quadratic_pair_scan(
    engine: Engine, graph: dict[str, int]
) -> None:
    payload = _capture(engine, graph).to_dict()
    seed = payload["tables"]["unit"][0]
    count = 200
    for index in range(count):
        payload["tables"]["unit"].append(dict(seed, id=10000 + index, symbol=f"旧单位{index}", code=f"OLD{index}"))
    before = decode_project_design(json.dumps(payload))
    for row in payload["tables"]["unit"]:
        if row["id"] >= 10000:
            row.update(id=row["id"] + 10000, symbol=f"新单位{row['id']}", code=f"NEW{row['id']}")
    after = decode_project_design(json.dumps(payload))
    with cProfile.Profile() as profile:
        result = _compare(before, after)
    signature_calls = sum(
        entry.callcount for entry in profile.getstats() if getattr(entry.code, "co_name", "") == "_signature"
    )
    assert result["summary"]["added"] == result["summary"]["removed"] == count
    assert signature_calls <= 6 * count


@pytest.mark.parametrize("entity,attribute", [("form", "order_index"), ("visit", "sequence")])
def test_should_ignore_pure_ordinal_renumbering_with_identical_relative_order(
    engine: Engine, graph: dict[str, int], entity: str, attribute: str
) -> None:
    design = _capture(engine, graph)
    after = _replace_value(design, entity, graph[entity], attribute, 150)
    assert _compare(design, after)["summary"]["total"] == 0


def test_should_compare_project_list_ordinal_explicitly_without_sibling_edit_flood(
    engine: Engine, graph: dict[str, int]
) -> None:
    design = _capture(engine, graph)
    after = _replace_value(design, "project", graph["project"], "order_index", 20)
    result = _compare(design, after)
    assert result["summary"]["moved"] == 1
    assert result["changes"][0]["category"] == "order"


def test_should_remove_form_references_and_retain_deleted_form_in_filter_options(
    engine: Engine, graph: dict[str, int]
) -> None:
    before = _capture(engine, graph)
    payload = before.to_dict()
    payload["tables"]["form"] = []
    payload["tables"]["form_field"] = []
    payload["tables"]["visit_form"] = []
    result = _compare(before, decode_project_design(json.dumps(payload)), form_id=graph["form"])
    assert result["summary"]["removed"] == 4
    assert result["forms"][0]["id"] == graph["form"]


def test_should_include_both_sides_of_changed_shared_binding_in_impact(engine: Engine, graph: dict[str, int]) -> None:
    before = _capture(engine, graph)
    after = _replace_value(before, "form_field", graph["instance"], "field_definition_id", graph["unplaced_definition"])
    result = _compare(before, after)
    assert result["summary"]["total"] == 1
    assert result["changes"][0]["attribute"] == "field_definition_id"
    assert result["changes"][0]["form_ids"] == [graph["form"]]


def test_should_show_parent_rebinding_as_removal_and_addition_not_continuous_identity(
    engine: Engine, graph: dict[str, int]
) -> None:
    before = _with_forms(_capture(engine, graph), 2)
    after = _replace_value(before, "form_field", graph["instance"], "form_id", 901)
    changes = _compare(before, after)["changes"]
    assert {change["operation"] for change in changes} == {"removed", "added"}
    assert all(change["confidence"] == "ambiguous" for change in changes)


def test_should_reject_reader_returning_wrong_project_without_reading_second_record(
    engine: Engine, graph: dict[str, int]
) -> None:
    record = _record(_capture(engine, graph))
    calls = []

    class Reader:
        def read(self, record_id: str) -> Any:
            calls.append(record_id)
            return record

    with pytest.raises(SnapshotError) as raised:
        compare_history_records(Reader(), "a", "b", project_id=999)
    assert raised.value.status_code == 404
    assert calls == ["a"]


@pytest.mark.parametrize(
    "change",
    [
        {"byte_count": True},
        {"byte_count": -1},
        {"byte_count": 64 * 1024 * 1024 + 1},
        {"kind": "unknown"},
        {"sha256": "not-a-digest"},
        {"path": "/private/never-exposed"},
    ],
)
def test_should_reject_invalid_original_index_shapes_and_bounds(
    engine: Engine, graph: dict[str, int], change: dict[str, Any]
) -> None:
    artifacts = [
        {"kind": kind, "byte_count": 5, "sha256": hashlib.sha256(kind.encode()).hexdigest()}
        for kind in ("ecrf", "acrf")
    ]
    artifacts[0].update(change)
    with pytest.raises(SnapshotError):
        _formal(_capture(engine, graph), "bad", artifacts=artifacts)


def test_should_refuse_data_only_asset_hash_claim(engine: Engine, graph: dict[str, int]) -> None:
    with pytest.raises(SnapshotError):
        _record(_capture(engine, graph), asset_hash="a" * 64)


def test_should_refuse_formal_without_layout_capture(engine: Engine, graph: dict[str, int]) -> None:
    with pytest.raises(SnapshotError):
        _formal(_capture(engine, graph), "bad", column_widths=None)


def test_should_refuse_formal_logo_hash_inconsistent_with_design_reference(
    engine: Engine, graph: dict[str, int]
) -> None:
    with pytest.raises(SnapshotError):
        _formal(_capture(engine, graph), "bad", asset_hash=None)


def test_should_refuse_invalid_record_metadata_without_echoing_it(engine: Engine, graph: dict[str, int]) -> None:
    with pytest.raises(SnapshotError) as raised:
        _record(_capture(engine, graph), record_id="x" * 161)
    assert "x" * 161 not in str(raised.value)


def test_should_reject_unsupported_snapshot_version_at_record_boundary(engine: Engine, graph: dict[str, int]) -> None:
    from dataclasses import replace

    design = _capture(engine, graph)
    payload = design.to_dict()
    payload["schema_version"] = 999
    with pytest.raises(SnapshotError) as raised:
        _record(replace(design, payload_json=json.dumps(payload)))
    assert raised.value.code == "SNAPSHOT_SCHEMA_UNSUPPORTED"


def test_should_compare_actual_logo_hash_as_delivery_only(engine: Engine, graph: dict[str, int]) -> None:
    design = _capture(engine, graph)
    result = comparison.compare_design_records(_formal(design, "a"), _formal(design, "b", asset_hash="f" * 64))
    assert result.summary.delivery == result.summary.total == 1
    assert result.changes[0].entity == "asset"


def test_should_filter_away_other_form_changes_without_losing_overall_count(
    engine: Engine, graph: dict[str, int]
) -> None:
    before = _with_forms(_capture(engine, graph), 2)
    after = _replace_value(before, "form", 901, "name", "另一表单")
    result = _compare(before, after, form_id=graph["form"])
    assert result["summary"]["total"] == 0
    assert result["overall_summary"]["total"] == 1


def test_should_not_alias_record_metadata_in_returned_comparison(engine: Engine, graph: dict[str, int]) -> None:
    record = _record(_capture(engine, graph))
    result = comparison.compare_design_records(record, record)
    result.before.label = "调用方修改"
    assert record.info.label == "before"
    assert result.after.label == "before"


def test_should_expose_explicit_automatic_and_uncaptured_layout_provenance(
    engine: Engine, graph: dict[str, int]
) -> None:
    design = _capture(engine, graph)
    assert _record(design).info.layout_mode == "uncaptured"
    assert _formal(design, "automatic").info.layout_mode == "server_automatic"
    assert (
        _formal(design, "explicit", column_widths={str(graph["form"]): {"normal": [0.3, 0.7]}}).info.layout_mode
        == "explicit"
    )


def test_should_not_attribute_removed_form_layout_to_reused_field_id(engine: Engine, graph: dict[str, int]) -> None:
    before = _with_forms(_capture(engine, graph), 2)
    payload = before.to_dict()
    payload["tables"]["form"] = [row for row in payload["tables"]["form"] if row["id"] == 901]
    instance = next(row for row in payload["tables"]["form_field"] if row["id"] == graph["instance"])
    payload["tables"]["form_field"] = [dict(instance, form_id=901)]
    payload["tables"]["visit_form"] = []
    after = decode_project_design(json.dumps(payload))
    old = _formal(before, "old", column_widths={str(graph["form"]): {"normal": [0.3, 0.7]}})
    new = _formal(after, "new")
    result = comparison.compare_design_records(old, new)
    layout = next(change for change in result.changes if change.entity == "layout")
    assert layout.form_ids == [graph["form"]]


def test_should_translate_non_scalar_artifact_kind_to_safe_record_error(engine: Engine, graph: dict[str, int]) -> None:
    with pytest.raises(SnapshotError):
        _formal(_capture(engine, graph), "bad", artifacts=[{"kind": {}, "byte_count": 5, "sha256": "a" * 64}])


def test_should_enforce_cumulative_json_budget_not_just_each_change(
    engine: Engine, graph: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    before = _capture(engine, graph)
    after = _replace_value(before, "form", graph["form"], "name", "中" * 150)
    after = _replace_value(after, "form", graph["form"], "domain", "文" * 150)
    monkeypatch.setattr(comparison, "MAX_COMPARISON_BYTES", 1600)
    with pytest.raises(SnapshotError) as raised:
        _compare(before, after)
    assert raised.value.status_code == 413
