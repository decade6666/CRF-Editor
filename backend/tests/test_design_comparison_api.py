"""Administrator comparison/report is bounded, coherent, read-only and private."""

from __future__ import annotations

import hashlib
from io import BytesIO
from typing import Any

import pytest
from docx import Document
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from src.models.field_definition import FieldDefinition
from src.models.user import User
from src.services import design_baseline_storage_service as storage
from src.services.design_snapshot_service import SnapshotError
from test_design_baselines import BASE, ArchiveApi, _create, api

pytestmark = pytest.mark.integration
URL = BASE + "/comparison"


@pytest.fixture
def pair(api: ArchiveApi) -> dict[str, str]:
    first = _create(api, label="较早留档 <script>恶意文字</script>")
    assert first.status_code == 201, first.text
    with Session(api.engine) as session:
        row = session.get(FieldDefinition, 41)
        row.label = "新标签 & <img src=x>"
        session.commit()
    second = _create(api, label="较新留档")
    assert second.status_code == 201, second.text
    return {"before_id": first.json()["id"], "after_id": second.json()["id"]}


def _compare(api: ArchiveApi, pair: dict[str, str], **filters: Any) -> Any:
    return api.client.get(URL, params={**pair, **filters}, headers=api.admin)


def _document_text(content: bytes) -> str:
    document = Document(BytesIO(content))
    return "\n".join(
        [paragraph.text for paragraph in document.paragraphs]
        + [cell.text for table in document.tables for row in table.rows for cell in row.cells]
    )


def test_should_compare_other_owned_project_with_current_admin_only(api: ArchiveApi, pair: dict[str, str]) -> None:
    response = _compare(api, pair)
    assert response.status_code == 200, response.text
    result = response.json()
    assert response.headers["Cache-Control"] == "no-store"
    assert result["before"]["id"] == pair["before_id"]
    assert result["after"]["id"] == pair["after_id"]
    semantic = [item for item in result["changes"] if item["category"] == "semantic"]
    assert len(semantic) == 1
    assert semantic[0]["before"] == "原始标签"
    assert semantic[0]["after"] == "新标签 & <img src=x>"
    assert result["summary"]["semantic"] == 1
    assert "snapshot_json" not in response.text
    assert "storage_key" not in response.text
    assert "company_logo_path" not in response.text


@pytest.mark.parametrize("suffix", ["", "/report"])
@pytest.mark.parametrize("identity", ["owner", "agent", "anonymous"])
def test_should_reject_non_admin_without_disclosing_pair(api: ArchiveApi, suffix: str, identity: str) -> None:
    headers = (
        api.owner
        if identity == "owner"
        else ({"Authorization": "Bearer synthetic-agent-only"} if identity == "agent" else {})
    )
    response = api.client.get(URL + suffix, params={"before_id": "a" * 32, "after_id": "b" * 32}, headers=headers)
    assert response.status_code == (403 if identity == "owner" else 401)
    assert response.headers["Cache-Control"] == "no-store"
    assert "label" not in response.text


@pytest.mark.parametrize("suffix", ["", "/report"])
def test_should_recheck_role_on_every_comparison_and_download(
    api: ArchiveApi, pair: dict[str, str], suffix: str
) -> None:
    with Session(api.engine) as session:
        session.get(User, 1).is_admin = False
        session.commit()
    response = api.client.get(URL + suffix, params=pair, headers=api.admin)
    assert response.status_code == 403
    assert response.headers["Cache-Control"] == "no-store"
    assert "较早" not in response.text


def test_should_reject_expired_auth_version_on_report(api: ArchiveApi, pair: dict[str, str]) -> None:
    with Session(api.engine) as session:
        session.get(User, 1).auth_version = 1
        session.commit()
    response = api.client.get(URL + "/report", params=pair, headers=api.admin)
    assert response.status_code == 401


def test_should_return_same_missing_response_for_foreign_or_absent_record(
    api: ArchiveApi, pair: dict[str, str]
) -> None:
    from src.models.project import Project

    with Session(api.engine) as session:
        session.add(Project(id=12, name="外部合成项目", version="1", owner_id=2))
        session.commit()
    foreign = api.client.get(URL.replace("/11/", "/12/"), params=pair, headers=api.admin)
    missing = api.client.get(
        URL.replace("/11/", "/12/"), params={"before_id": "a" * 32, "after_id": "b" * 32}, headers=api.admin
    )
    assert foreign.status_code == missing.status_code == 404
    assert foreign.content == missing.content


def test_should_generate_separate_word_summary_bound_to_displayed_result(api: ArchiveApi, pair: dict[str, str]) -> None:
    displayed = _compare(api, pair, category="semantic")
    assert displayed.status_code == 200, displayed.text
    result = displayed.json()
    response = api.client.get(
        URL + "/report",
        params={**pair, "category": "semantic", "result_hash": result["result_hash"]},
        headers=api.admin,
    )
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-CRF-Original-SHA256"] == hashlib.sha256(response.content).hexdigest()
    assert response.headers["Content-Type"].startswith(
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    text = _document_text(response.content)
    assert "修订说明" in text
    assert "不是正式留档原件" in text
    assert result["result_hash"] in text
    assert pair["before_id"] in text and pair["after_id"] in text
    assert "原始标签" in text and "新标签 & <img src=x>" in text
    assert "较早留档 <script>恶意文字</script>" in text
    assert "身份" in text
    assert "1" in text
    assert "semantic" in text or "语义" in text


@pytest.mark.parametrize("params", [{}, {"result_hash": "0" * 64}])
def test_should_refuse_report_without_matching_displayed_result(
    api: ArchiveApi, pair: dict[str, str], params: dict[str, Any]
) -> None:
    response = api.client.get(URL + "/report", params={**pair, **params}, headers=api.admin)
    assert response.status_code == (422 if not params else 409)
    assert response.headers["Cache-Control"] == "no-store"


def test_should_keep_original_bytes_and_database_unchanged_on_compare_and_report(
    api: ArchiveApi, pair: dict[str, str]
) -> None:
    original_url = BASE + "/" + pair["before_id"] + "/originals/ecrf"
    original = api.client.get(original_url, headers=api.admin)
    assert original.status_code == 200
    writes = []

    def observe(_conn: Any, _cursor: Any, statement: str, _parameters: Any, _context: Any, _many: bool) -> None:
        if statement.lstrip().split(" ", 1)[0].upper() in {
            "INSERT",
            "UPDATE",
            "DELETE",
            "REPLACE",
            "CREATE",
            "DROP",
            "ALTER",
        }:
            writes.append(statement)

    event.listen(api.engine, "before_cursor_execute", observe)
    try:
        displayed = _compare(api, pair)
        assert displayed.status_code == 200, displayed.text
        report = api.client.get(
            URL + "/report", params={**pair, "result_hash": displayed.json()["result_hash"]}, headers=api.admin
        )
        assert report.status_code == 200, report.text
    finally:
        event.remove(api.engine, "before_cursor_execute", observe)
    assert writes == []
    retained = api.client.get(original_url, headers=api.admin)
    assert retained.content == original.content
    assert retained.headers["X-CRF-Original-SHA256"] == original.headers["X-CRF-Original-SHA256"]


@pytest.mark.parametrize(
    "query",
    [
        {"category": "unknown"},
        {"form_id": "true"},
        {"form_id": 999},
        {"template_path": "/private/synthetic-path.db"},
        {"before_id": "../not-a-record"},
    ],
)
def test_should_fail_closed_on_invalid_pair_filter_or_unknown_query(
    api: ArchiveApi, pair: dict[str, str], query: dict[str, Any]
) -> None:
    response = _compare(api, pair, **query)
    assert response.status_code == 422
    assert response.headers["Cache-Control"] == "no-store"
    assert "/private/" not in response.text
    assert "../" not in response.text


def test_should_reject_duplicate_pair_parameters(api: ArchiveApi, pair: dict[str, str]) -> None:
    response = api.client.get(URL, params=[*pair.items(), ("before_id", "a" * 32)], headers=api.admin)
    assert response.status_code == 422


def test_should_verify_retained_pair_integrity_before_comparison(
    api: ArchiveApi, pair: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def damaged(*_args: Any, **_kwargs: Any) -> bytes:
        raise SnapshotError("留档原件校验失败，不能读取", "BASELINE_INTEGRITY_FAILED", 500)

    monkeypatch.setattr(storage, "read_original", damaged)
    response = _compare(api, pair)
    assert response.status_code == 500
    assert response.json()["code"] == "BASELINE_INTEGRITY_FAILED"
    assert "原始标签" not in response.text


def test_should_apply_complete_output_budget_to_api(
    api: ArchiveApi, pair: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services import design_comparison_service

    monkeypatch.setattr(design_comparison_service, "MAX_CHANGE_ITEMS", 0)
    response = _compare(api, pair)
    assert response.status_code == 413
    assert response.json()["code"] == "COMPARISON_LIMIT_EXCEEDED"
