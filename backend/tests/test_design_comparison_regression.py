"""Independent-review regressions: fan-out memory and renderer-faithful NULL order."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from src.models.codelist import CodeList
from src.models.field_definition import FieldDefinition
from src.models.unit import Unit
from src.repositories.field_definition_repository import FieldDefinitionRepository
from src.services import design_comparison_service as comparison
from src.services.design_snapshot_service import decode_project_design
from src.services.field_rendering import get_option_labels
from test_design_comparison import _compare, _record, _replace_value, _with_forms
from test_design_snapshot import _capture, graph

pytestmark = pytest.mark.unit


def test_should_share_immutable_option_impact_for_high_fanout_unchanged_design(
    engine: Engine, graph: dict[str, int]
) -> None:
    count = 512
    payload = _with_forms(_capture(engine, graph), count).to_dict()
    instance = payload["tables"]["form_field"][0]
    option = payload["tables"]["codelist_option"][0]
    for index, form in enumerate(payload["tables"]["form"][1:], start=1):
        payload["tables"]["form_field"].append(dict(instance, id=5000 + index, form_id=form["id"]))
        payload["tables"]["codelist_option"].append(
            dict(option, id=20000 + index, code=f"OPT{index}", decode=f"选项{index}")
        )
    design = decode_project_design(json.dumps(payload))
    impacts = comparison._impact(comparison._rows(design.to_dict()))
    parent = impacts["codelist"][graph["codelist"]]
    children = list(impacts["codelist_option"].values())
    assert len(parent) == len(children) == count
    assert isinstance(parent, frozenset)
    assert all(child is parent for child in children)
    result = comparison.compare_design_records(_record(design), _record(design, "after"))
    assert result.summary.total == 0
    assert len(result.forms) == count


def _rendered_options(design: object) -> list[str]:
    payload = design.to_dict()
    return get_option_labels(
        SimpleNamespace(
            codelist=SimpleNamespace(options=[SimpleNamespace(**row) for row in payload["tables"]["codelist_option"]])
        )
    )


def test_should_report_option_move_matching_real_renderer_null_last_above_999999(
    engine: Engine, graph: dict[str, int]
) -> None:
    payload = _capture(engine, graph).to_dict()
    first = payload["tables"]["codelist_option"][0]
    first.update(decode="A", order_index=None)
    payload["tables"]["codelist_option"].append(dict(first, id=999, code="B", decode="B", order_index=1_000_000))
    before = decode_project_design(json.dumps(payload))
    after = _replace_value(before, "codelist_option", graph["option"], "order_index", 999_998)
    assert _rendered_options(before) == ["B", "A"]
    assert _rendered_options(after) == ["A", "B"]
    result = _compare(before, after)
    assert result["summary"]["order"] == result["summary"]["moved"] == 1
    assert result["changes"][0]["entity"] == "codelist_option"
    assert result["changes"][0]["key"] == graph["option"]
    assert (result["changes"][0]["before"], result["changes"][0]["after"]) == (2, 1)
    assert _compare(after, before)["summary"]["order"] == 1


def test_should_keep_existing_form_null_999999_ordering_instead_of_global_null_last(
    engine: Engine, graph: dict[str, int]
) -> None:
    before = _with_forms(_capture(engine, graph), 2)
    before = _replace_value(before, "form", graph["form"], "order_index", None)
    before = _replace_value(before, "form", 901, "order_index", 1_000_000)
    after = _replace_value(before, "form", graph["form"], "order_index", 999_998)
    assert _compare(before, after)["summary"]["total"] == 0


@pytest.mark.parametrize("category", [None, "order"])
@pytest.mark.parametrize("reverse", [False, True])
def test_should_preserve_oid_ambiguity_on_moves_and_filtered_counts(
    engine: Engine, graph: dict[str, int], category: str | None, reverse: bool
) -> None:
    before = _with_forms(_capture(engine, graph), 3)
    after = _replace_value(before, "form", graph["form"], "order_index", 4)
    after = _replace_value(after, "form", graph["form"], "code", "REBOUND")
    start, end = (after, before) if reverse else (before, after)
    result = _compare(start, end, category=category)
    assert result["summary"]["moved"] == 1
    assert all(item["confidence"] == "ambiguous" for item in result["changes"])
    assert result["summary"]["uncertain"] == len(result["changes"])


def _library_order(session: Session, entity: str, project_id: int) -> list[int]:
    if entity == "field_definition":
        return [row.id for row in FieldDefinitionRepository(session).get_by_project_id(project_id)]
    model = Unit if entity == "unit" else CodeList
    order = model.order_index.asc().nullslast() if entity == "codelist" else model.order_index
    # Same query shape as the existing unit/codelist list routes; no mocked ordering.
    return list(session.scalars(select(model.id).where(model.project_id == project_id).order_by(order, model.id)))


@pytest.mark.parametrize(
    "entity,id_key,model,null_first",
    [
        ("unit", "unit", Unit, True),
        ("field_definition", "definition", FieldDefinition, True),
        ("codelist", "codelist", CodeList, False),
    ],
)
def test_should_follow_actual_library_null_order_when_reindexed(
    engine: Engine, graph: dict[str, int], entity: str, id_key: str, model: type[Any], null_first: bool
) -> None:
    payload = _capture(engine, graph).to_dict()
    rows = payload["tables"][entity]
    key = graph[id_key]
    sibling = next(row["id"] for row in rows if row["id"] != key)
    template = dict(next(row for row in rows if row["id"] == key), id=990)
    oid_key = "variable_name" if entity == "field_definition" else "code"
    template[oid_key] = "FABLE_NULL_ORDER"
    template["order_index"] = 2 if null_first else 1_000_001
    with Session(engine) as session:
        session.get(model, key).order_index = None
        session.get(model, sibling).order_index = 1 if null_first else 1_000_000
        session.add(model(**template))
        session.commit()
        order_before = _library_order(session, entity, graph["project"])
    before = _capture(engine, graph)
    with Session(engine) as session:
        session.get(model, key).order_index = 3 if null_first else 999_998
        session.commit()
        order_after = _library_order(session, entity, graph["project"])
    after = _capture(engine, graph)
    assert order_before == ([key, sibling, 990] if null_first else [sibling, 990, key])
    assert order_after == ([sibling, 990, key] if null_first else [key, sibling, 990])
    result = _compare(before, after, category="order")
    assert result["summary"]["moved"] == 1
    change = result["changes"][0]
    assert (change["entity"], change["key"]) == (entity, key)
    assert (change["before"], change["after"]) == ((1, 3) if null_first else (3, 1))
    reverse = _compare(after, before, category="order")["changes"][0]
    assert (reverse["before"], reverse["after"]) == (change["after"], change["before"])
