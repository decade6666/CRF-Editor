"""Dedicated profile transaction admission and compensating bitmap side effects."""

from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from src.models.project import Project
from src.models.user import User
from src.schemas.project import ProjectResponse
from src.services import design_revision_service as revisions
from src.services import logo_storage_service as storage
from test_design_revision import HEADER, design_context, load_state, write_headers
from test_restore_write_guard import management_context, persisted_design

pytestmark = pytest.mark.integration
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


@pytest.fixture
def profile_context(management_context: Any, tmp_path: Any, monkeypatch: Any) -> Any:
    client, engine, context = management_context
    monkeypatch.setattr(storage, "get_config", lambda: type("Config", (), {"upload_path": str(tmp_path)})())
    old = storage.prepare_new_file(storage.PROJECT_NAMESPACE, PNG, "png")
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE project SET company_logo_path=:logo WHERE id=:id"), {"logo": old, "id": context["project_id"]}
        )
    return client, engine, {**context, "old_logo": old, "directory": tmp_path / "logos"}


def put_profile(client: Any, context: dict[str, Any], headers: dict[str, str], action: str = "upload") -> Any:
    return client.put(
        f"/api/projects/{context['project_id']}/profile",
        data={"metadata": json.dumps({"name": "本次已保存", "version": "1"}), "logo_action": action},
        files={"file": ("new.png", PNG, "image/png")} if action == "upload" else None,
        headers=headers,
    )


@pytest.mark.parametrize("failure", ["anonymous", "foreign-owner", "missing-target", "missing-tag", "rotated-tag"])
def test_should_refuse_profile_before_any_bitmap_preparation(
    profile_context: Any, monkeypatch: Any, failure: str
) -> None:
    client, engine, context = profile_context
    tag = load_state(client, context).headers[HEADER]
    headers = write_headers(context, tag)
    status = 409
    if failure == "anonymous":
        headers, status = {}, 401
    elif failure == "foreign-owner":
        with Session(engine) as session:
            other = User(username="profile-foreign", auth_version=0)
            session.add(other)
            session.flush()
            session.get(Project, context["project_id"]).owner_id = other.id
            session.commit()
        status = 403
    elif failure == "missing-target":
        context = {**context, "project_id": 999999}
        status = 404
    elif failure == "missing-tag":
        headers, status = context["headers"], 428
    else:
        headers = write_headers(context, tag.replace(tag.split(":")[2], "f" * 32))
    prepared = []
    original = storage.prepare_new_file

    def prepare(*args: Any, **kwargs: Any) -> str:
        prepared.append(True)
        return original(*args, **kwargs)

    monkeypatch.setattr(storage, "prepare_new_file", prepare)
    response = put_profile(client, context, headers)
    assert response.status_code == status, response.text
    assert not prepared
    assert HEADER not in response.headers
    assert list(context["directory"].iterdir()) == [context["directory"] / context["old_logo"]]


def test_should_use_one_profile_session_and_commit_once_without_self_lock(profile_context: Any) -> None:
    client, engine, context = profile_context
    tag = load_state(client, context).headers[HEADER]
    statements, commits, active = [], [], set()
    max_active = 0

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        statements.append(statement)

    def checkout(connection: Any, *args: Any) -> None:
        nonlocal max_active
        active.add(id(connection))
        max_active = max(max_active, len(active))

    def checkin(connection: Any, *args: Any) -> None:
        active.discard(id(connection))

    def commit(conn: Any) -> None:
        commits.append(True)

    listeners = [("before_cursor_execute", record), ("checkout", checkout), ("checkin", checkin), ("commit", commit)]
    for name, handler in listeners:
        event.listen(engine, name, handler)
    try:
        response = put_profile(client, context, write_headers(context, tag))
    finally:
        for name, handler in listeners:
            event.remove(engine, name, handler)
    assert response.status_code == 200, response.text
    assert [sql for sql in statements if sql.startswith("BEGIN")] == ["BEGIN", "BEGIN IMMEDIATE"]
    assert len(commits) == 1 and max_active == 1
    assert response.headers[HEADER] == load_state(client, context).headers[HEADER]
    assert len(list(context["directory"].iterdir())) == 1
    assert not (context["directory"] / context["old_logo"]).exists()


@pytest.mark.parametrize(
    "change,expected_status",
    [("identity", 409), ("auth", 401), ("username", 401), ("owner", 403), ("role", 200), ("recycled", 200)],
)
def test_should_reauthorize_profile_after_preparation_without_using_preflight_snapshot(
    profile_context: Any, monkeypatch: Any, change: str, expected_status: int
) -> None:
    client, engine, context = profile_context
    tag = load_state(client, context).headers[HEADER]
    original = storage.prepare_new_file

    def prepare(*args: Any, **kwargs: Any) -> str:
        result = original(*args, **kwargs)
        with Session(engine) as other:
            other.connection().exec_driver_sql("BEGIN IMMEDIATE")
            if change == "identity":
                revisions.rotate_project_design_identity(other, context["project_id"])
            elif change == "auth":
                other.execute(text("UPDATE user SET auth_version=auth_version+1"))
            elif change == "username":
                other.execute(text("UPDATE user SET username='renamed-owner'"))
            elif change == "owner":
                other.add(User(username="new-profile-owner", auth_version=0))
                other.flush()
                other.execute(text("UPDATE project SET owner_id=(SELECT max(id) FROM user)"))
            elif change == "role":
                other.execute(text("UPDATE user SET is_admin=1"))
            else:
                other.execute(text("UPDATE project SET deleted_at=datetime('now')"))
            other.commit()
        return result

    monkeypatch.setattr(storage, "prepare_new_file", prepare)
    response = put_profile(client, context, write_headers(context, tag))
    assert response.status_code == expected_status, response.text
    with Session(engine) as observer:
        project = observer.get(Project, context["project_id"])
        if expected_status != 200:
            assert project.name == "隔离并发项目"
            assert project.company_logo_path == context["old_logo"]
            assert HEADER not in response.headers
            assert list(context["directory"].iterdir()) == [context["directory"] / context["old_logo"]]
        else:
            assert project.name == response.json()["name"] == "本次已保存"
            assert project.company_logo_path == response.json()["company_logo_path"]


@pytest.mark.parametrize("fault", ["flush", "output", "tag", "commit"])
def test_should_rollback_profile_before_removing_old_logo_on_every_precommit_fault(
    profile_context: Any, monkeypatch: Any, fault: str
) -> None:
    client, engine, context = profile_context
    before = load_state(client, context).headers[HEADER]
    delete_calls = []
    real_delete = storage.delete_file

    def remove(namespace: str, name: str) -> bool:
        delete_calls.append(name)
        return real_delete(namespace, name)

    def fail(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("synthetic profile fault")

    monkeypatch.setattr(storage, "delete_file", remove)
    if fault == "flush":
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TRIGGER profile_fault BEFORE UPDATE ON project BEGIN SELECT RAISE(ABORT,'synthetic'); END"
            )
    elif fault == "output":
        monkeypatch.setattr(ProjectResponse, "model_validate", fail)
    elif fault == "tag":
        original_read = revisions.read_design_revision

        def read(session: Session, identifier: int) -> str:
            if session.dirty:
                raise RuntimeError("synthetic tag staging fault")
            # The final read follows flush, so inspect this transaction's changed body.
            if session.scalar(text("SELECT name FROM project WHERE id=:id"), {"id": identifier}) == "本次已保存":
                raise RuntimeError("synthetic tag staging fault")
            return original_read(session, identifier)

        monkeypatch.setattr("src.services.project_profile_service.read_design_revision", read)
    else:
        monkeypatch.setattr(Session, "commit", fail)
    response = put_profile(client, context, write_headers(context, before))
    assert response.status_code == 500, response.text
    assert HEADER not in response.headers
    assert context["old_logo"] not in delete_calls
    assert len(delete_calls) == 1
    assert list(context["directory"].iterdir()) == [context["directory"] / context["old_logo"]]
    with Session(engine) as observer:
        assert observer.get(Project, context["project_id"]).name == "隔离并发项目"
        assert observer.get(Project, context["project_id"]).company_logo_path == context["old_logo"]
        assert revisions.read_design_revision(observer, context["project_id"]) == before


def test_should_publish_frozen_profile_body_and_tag_without_postcommit_read(profile_context: Any) -> None:
    client, engine, context = profile_context
    loaded = load_state(client, context).headers[HEADER]
    committed = []
    changed = False

    def after_commit(session: Session) -> None:
        nonlocal changed
        if changed or session.get_bind() is not engine:
            return
        changed = True
        with engine.begin() as writer:
            writer.execute(
                text("UPDATE project SET name='提交后的其他写入' WHERE id=:id"), {"id": context["project_id"]}
            )
        with Session(engine) as observer:
            committed.append(revisions.read_design_revision(observer, context["project_id"]))

    event.listen(Session, "after_commit", after_commit)
    try:
        response = put_profile(client, context, write_headers(context, loaded))
    finally:
        event.remove(Session, "after_commit", after_commit)
    assert response.status_code == 200, response.text
    assert changed and response.json()["name"] == "本次已保存"
    assert response.headers[HEADER] != committed[0]
    assert load_state(client, context).headers[HEADER] == committed[0]


@pytest.mark.parametrize(
    "rejection,status,code",
    [("rotation", 409, "STALE_STATE"), ("owner", 403, None), ("required", 428, "PRECONDITION_REQUIRED")],
)
def test_should_preserve_definite_profile_rejection_when_precommit_cleanup_fails(
    profile_context: Any,
    monkeypatch: Any,
    caplog: Any,
    rejection: str,
    status: int,
    code: str | None,
) -> None:
    from src.services import project_profile_service as service

    client, engine, context = profile_context
    loaded = load_state(client, context).headers[HEADER]
    original_prepare = storage.prepare_new_file
    prepared, expected_design, commits = [], [], []
    preparation_done = {"value": False}
    if rejection == "required":
        # A frozen supplied header cannot disappear between the two checks.
        # Inject only the collaborating state service's deterministic 428 to
        # cover exception preservation, not to claim a real missing-header race.
        original_assert = service.assert_design_identity
        assertions = {"count": 0}

        def reject_second_check(session: Session, project_id: int, expected: str | None) -> None:
            assertions["count"] += 1
            if assertions["count"] == 2:
                raise revisions.DesignStateError(428, "PRECONDITION_REQUIRED", "缺少已加载状态，请保留输入")
            original_assert(session, project_id, expected)

        monkeypatch.setattr(service, "assert_design_identity", reject_second_check)

    def prepare(*args: Any, **kwargs: Any) -> str:
        result = original_prepare(*args, **kwargs)
        prepared.append(result)
        if rejection != "required":
            with Session(engine) as synthetic:
                synthetic.connection().exec_driver_sql("BEGIN IMMEDIATE")
                if rejection == "rotation":
                    revisions.rotate_project_design_identity(synthetic, context["project_id"])
                else:
                    owner = User(username="replacement-profile-owner", auth_version=0)
                    synthetic.add(owner)
                    synthetic.flush()
                    synthetic.get(Project, context["project_id"]).owner_id = owner.id
                synthetic.commit()
        expected_design.append(persisted_design(engine, context["project_id"]))
        preparation_done["value"] = True
        return result

    def record_commit(connection: Any) -> None:
        if preparation_done["value"]:
            commits.append(True)

    monkeypatch.setattr(storage, "prepare_new_file", prepare)
    monkeypatch.setattr(storage, "delete_file", lambda *args: False)
    event.listen(engine, "commit", record_commit)
    try:
        response = put_profile(client, context, write_headers(context, loaded))
    finally:
        event.remove(engine, "commit", record_commit)
    assert response.status_code == status, response.text
    assert response.json().get("code") == code
    assert "未确认" not in response.json()["detail"]
    assert HEADER not in response.headers and "X-CRF-Design-Before-Revision" not in response.headers
    assert not commits
    assert persisted_design(engine, context["project_id"]) == expected_design[0]
    assert len(prepared) == 1 and len(list(context["directory"].iterdir())) == 2
    assert (context["directory"] / context["old_logo"]).exists()
    assert (context["directory"] / prepared[0]).exists()
    messages = [record.getMessage() for record in caplog.records if record.name == "src.project_profile"]
    assert messages == ["新增 Logo 清理失败，未关联文件已保留待核对"]
    assert all(prepared[0] not in message and context["old_logo"] not in message for message in messages)


def test_should_report_failed_new_file_compensation_without_losing_old_binding(
    profile_context: Any, monkeypatch: Any, caplog: Any
) -> None:
    client, engine, context = profile_context
    tag = load_state(client, context).headers[HEADER]

    def fail(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("synthetic commit fault")

    monkeypatch.setattr(Session, "commit", fail)
    monkeypatch.setattr(storage, "delete_file", lambda *args: False)
    response = put_profile(client, context, write_headers(context, tag))
    assert response.status_code == 500
    assert "清理" in response.json()["detail"]
    assert any("清理" in record.message for record in caplog.records)
    assert len(list(context["directory"].iterdir())) == 2
    with Session(engine) as observer:
        assert observer.get(Project, context["project_id"]).company_logo_path == context["old_logo"]


def test_should_retain_new_bound_file_when_commit_outcome_is_uncertain(profile_context: Any, monkeypatch: Any) -> None:
    client, engine, context = profile_context
    tag = load_state(client, context).headers[HEADER]
    original_commit = Session.commit
    deleted = []

    def uncertain_commit(session: Session) -> None:
        original_commit(session)
        raise RuntimeError("synthetic failure after actual commit")

    monkeypatch.setattr(Session, "commit", uncertain_commit)
    monkeypatch.setattr(storage, "delete_file", lambda namespace, name: deleted.append(name))
    response = put_profile(client, context, write_headers(context, tag))
    assert response.status_code == 500 and "未确认" in response.json()["detail"]
    assert HEADER not in response.headers
    assert not deleted
    with Session(engine) as observer:
        project = observer.get(Project, context["project_id"])
        assert project.name == "本次已保存"
        assert project.company_logo_path != context["old_logo"]
        assert (context["directory"] / project.company_logo_path).exists()
    assert (context["directory"] / context["old_logo"]).exists()


@pytest.mark.parametrize("action", ["keep", "clear", "preset"])
def test_should_refuse_rotation_at_profile_admission_for_each_nonupload_action(
    profile_context: Any, monkeypatch: Any, action: str
) -> None:
    from src.models.organization_preset import OrganizationPreset
    from src.services import project_profile_service as service

    client, engine, context = profile_context
    preset_logo = storage.prepare_new_file(storage.ORGANIZATION_NAMESPACE, PNG, "png")
    with Session(engine) as session:
        preset = OrganizationPreset(name="合成机构", data_management_unit="合成单位", logo_path=preset_logo)
        session.add(preset)
        session.flush()
        preset_id = preset.id
        session.commit()
    loaded = load_state(client, context).headers[HEADER]
    original_begin = service._begin

    def rotation_before_admission(session: Session, *, write: bool) -> None:
        if write:
            with Session(engine) as synthetic:
                synthetic.connection().exec_driver_sql("BEGIN IMMEDIATE")
                revisions.rotate_project_design_identity(synthetic, context["project_id"])
                synthetic.commit()
        original_begin(session, write=write)

    monkeypatch.setattr(service, "_begin", rotation_before_admission)
    response = client.put(
        f"/api/projects/{context['project_id']}/profile",
        data={
            "metadata": json.dumps({"name": "不得保存", "version": "1"}),
            "logo_action": action,
            "preset_id": str(preset_id),
        },
        headers=write_headers(context, loaded),
    )
    assert response.status_code == 409 and response.json()["code"] == "STALE_STATE", response.text
    assert HEADER not in response.headers
    assert list(context["directory"].iterdir()) == [context["directory"] / context["old_logo"]]
    with Session(engine) as observer:
        assert observer.get(Project, context["project_id"]).company_logo_path == context["old_logo"]
        assert observer.get(Project, context["project_id"]).name == "隔离并发项目"


def test_should_keep_success_when_postcommit_old_logo_cleanup_fails_observably(
    profile_context: Any, monkeypatch: Any, caplog: Any
) -> None:
    from pathlib import Path

    client, engine, context = profile_context
    tag = load_state(client, context).headers[HEADER]
    original_unlink = Path.unlink

    def fail_old_unlink(path: Path, *args: Any, **kwargs: Any) -> None:
        if path == context["directory"] / context["old_logo"]:
            raise OSError("synthetic old-logo cleanup fault")
        original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_old_unlink)
    response = put_profile(client, context, write_headers(context, tag))
    assert response.status_code == 200, response.text
    assert response.json()["company_logo_path"] != context["old_logo"]
    assert (context["directory"] / context["old_logo"]).exists()
    assert any("删除 Logo 文件失败" in record.message for record in caplog.records)


@pytest.mark.parametrize("metadata", ["not-json", json.dumps({"name": "缺版本"})])
def test_should_keep_metadata_validation_before_missing_preset_lookup(profile_context: Any, metadata: str) -> None:
    client, _, context = profile_context
    tag = load_state(client, context).headers[HEADER]
    response = client.put(
        f"/api/projects/{context['project_id']}/profile",
        data={"metadata": metadata, "logo_action": "preset", "preset_id": "999999"},
        headers=write_headers(context, tag),
    )
    assert response.status_code == (400 if metadata == "not-json" else 422), response.text
    assert HEADER not in response.headers


def test_should_remove_only_current_old_logo_after_successful_commit(profile_context: Any, monkeypatch: Any) -> None:
    client, engine, context = profile_context
    tag = load_state(client, context).headers[HEADER]
    current_old = storage.prepare_new_file(storage.PROJECT_NAMESPACE, PNG, "png")
    original_prepare, original_delete = storage.prepare_new_file, storage.delete_file
    removed = []

    def prepare(*args: Any, **kwargs: Any) -> str:
        result = original_prepare(*args, **kwargs)
        with engine.begin() as writer:
            writer.execute(text("UPDATE project SET company_logo_path=:logo"), {"logo": current_old})
        return result

    def delete(namespace: str, name: str) -> bool:
        with Session(engine) as observer:
            assert observer.get(Project, context["project_id"]).company_logo_path != name
        removed.append(name)
        return original_delete(namespace, name)

    monkeypatch.setattr(storage, "prepare_new_file", prepare)
    monkeypatch.setattr(storage, "delete_file", delete)
    response = put_profile(client, context, write_headers(context, tag))
    assert response.status_code == 200, response.text
    assert removed == [current_old]
    assert (context["directory"] / context["old_logo"]).exists()
