"""Word 导入临时文件归属校验测试。

漏洞背景：临时编号曾是 12 位且按前缀匹配，任何登录用户都能用别人的编号
读取、导入、删除其上传的文件。修复后编号为 32 位十六进制，文件名内嵌
「上传者 + 项目」归属，所有带编号的接口先做归属校验；别人的编号与
不存在的编号返回完全相同的响应。
"""

from __future__ import annotations

import logging
import re
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import src.services.docx_import_service as dis
from helpers import auth_headers, login_as, seed_user
from src.models.form import Form
from src.services import docx_screenshot_service as dss
from src.services.docx_import_service import DocxImportService
from src.services.docx_screenshot_service import DocxScreenshotService, ScreenshotTask


class _InertBackupHost:
    """C7-D owned-host stub: enables the shared flag without starting a real backup host."""

    def __init__(self) -> None:
        import asyncio
        import threading

        self.stop = threading.Event()
        self.wake = asyncio.Event()

    def bind_loop(self) -> None:
        return None

    def start(self, *_args, **_kwargs) -> None:
        return None

    def available(self) -> bool:
        return False

    def busy(self) -> bool:
        return False

    def tick(self) -> None:
        return None

    def stop_host(self) -> None:
        self.stop.set()

    async def shutdown(self) -> None:
        return None


@pytest.fixture(autouse=True)
def _isolated_temp_dirs(tmp_path, monkeypatch):
    """上传目录与截图缓存都指到临时目录；清空进程内任务注册表防跨测试泄漏。"""
    monkeypatch.setattr(DocxImportService, "TEMP_DIR", str(tmp_path / "docx_temp"))
    monkeypatch.setattr(DocxScreenshotService, "BASE_DIR", str(tmp_path / "docx_temp"))
    with dss._tasks_lock:
        dss._tasks.clear()
    yield
    with dss._tasks_lock:
        dss._tasks.clear()


def _create_project(client: TestClient, token: str, name: str) -> int:
    r = client.post("/api/projects", json={"name": name, "version": "1.0"}, headers=auth_headers(token))
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def _upload_for(user_id: int, project_id: int, content: bytes = b"PK\x03\x04 placeholder docx") -> tuple[str, Path]:
    temp_id, name = DocxImportService.build_owned_filename("样本.docx", user_id=user_id, project_id=project_id)
    temp_dir = Path(DocxImportService.TEMP_DIR)
    temp_dir.mkdir(parents=True, exist_ok=True)
    path = temp_dir / name
    path.write_bytes(content)
    return temp_id, path


def _seed_upload(user_id: int, project_id: int, temp_id: str | None = None) -> tuple[str, Path]:
    """直接按「编号_归属_文件名」的目标格式落盘，供 API 测试播种，不走服务端上传接口。"""
    temp_id = temp_id or uuid.uuid4().hex
    temp_dir = Path(DocxImportService.TEMP_DIR)
    temp_dir.mkdir(parents=True, exist_ok=True)
    path = temp_dir / f"{temp_id}_u{user_id}_p{project_id}_样本.docx"
    path.write_bytes(b"PK\x03\x04 placeholder docx")
    return temp_id, path


def _call_path_endpoint(client: TestClient, token: str, project_id: int, temp_id: str, endpoint: str):
    url = f"/api/projects/{project_id}/import-docx/{temp_id}/{endpoint}"
    if endpoint == "screenshots/start":
        return client.post(url, json={"form_names": []}, headers=auth_headers(token))
    return client.get(url, headers=auth_headers(token))


# ── 单元测试：服务层 ──


def test_should_mint_32_hex_temp_id_bound_to_owner_and_project():
    temp_id, file_path = _upload_for(7, 9)
    assert re.fullmatch(dis.TEMP_ID_PATTERN, temp_id)
    stored_name = Path(file_path).name
    assert stored_name.startswith(f"{temp_id}_u7_p9_")
    assert stored_name.endswith("_样本.docx")
    # 大写扩展名上传：扩展名统一转小写存储，归属查找与清扫才能命中
    upper_id, upper_name = DocxImportService.build_owned_filename("SAMPLE.DOCX", user_id=7, project_id=9)
    upper_path = Path(DocxImportService.TEMP_DIR) / upper_name
    upper_path.parent.mkdir(parents=True, exist_ok=True)
    upper_path.write_bytes(b"PK\x03\x04 upper")
    assert Path(upper_path).suffix == ".docx"
    assert DocxImportService.get_owned_temp_path(upper_id, user_id=7, project_id=9) == str(upper_path)


def test_should_find_upload_only_for_same_user_and_project():
    temp_id, file_path = _upload_for(7, 9)
    assert DocxImportService.get_owned_temp_path(temp_id, user_id=7, project_id=9) == str(file_path)
    assert DocxImportService.get_owned_temp_path(temp_id, user_id=8, project_id=9) is None
    assert DocxImportService.get_owned_temp_path(temp_id, user_id=7, project_id=10) is None


def test_should_treat_malformed_temp_id_as_missing():
    first_id, first_path = _upload_for(1, 1)
    second_id, second_path = _upload_for(1, 1)
    assert first_id != second_id
    for bad in ["", "a", "a" * 31, "a" * 33, "A" * 32, "g" * 32, f"../{'a' * 29}"]:
        assert DocxImportService.get_owned_temp_path(bad, user_id=1, project_id=1) is None
        DocxImportService.cleanup_temp(bad)
        assert first_path.exists() and second_path.exists()


# ── API 测试：编号格式校验 ──

# 注意：含 `..` 或 `/` 的编号在路径参数场景下会被 HTTP 客户端在路由前
# 归一化/切断，无法经由客户端断言 422；这些形状由服务层
# test_should_treat_malformed_temp_id_as_missing 覆盖，并在请求体场景
# （execute）中通过 Pydantic pattern 断言 422。

_PATH_ENDPOINTS = [
    "screenshots/start",
    "screenshots/status",
    "screenshots/pages/1",
]
# 裸换行会被 HTTP 客户端拒绝；%0A 是真实可达的等价形状，starlette 路由前解码为换行。
_BAD_PATH_IDS = ["a", "a" * 31, "a" * 33, "A" * 32, "g" * 32, "a" * 32 + "%0A"]


@pytest.mark.parametrize("endpoint", _PATH_ENDPOINTS)
@pytest.mark.parametrize("bad_id", _BAD_PATH_IDS)
def test_should_return_422_for_malformed_temp_id_in_path(client, bad_id, endpoint):
    token = login_as(client, "alice")
    project_id = _create_project(client, token, "A项目")
    response = _call_path_endpoint(client, token, project_id, bad_id, endpoint)
    assert response.status_code == 422, response.text


@pytest.mark.parametrize("bad_id", ["", "a", "a" * 31, "a" * 33, "A" * 32, "g" * 32, "a" * 32 + "\n", f"../{'a' * 29}"])
def test_should_return_422_for_malformed_temp_id_in_execute_body(client, bad_id):
    token = login_as(client, "alice")
    project_id = _create_project(client, token, "A项目")
    response = client.post(
        f"/api/projects/{project_id}/import-docx/execute",
        json={"temp_id": bad_id, "form_indices": [0]},
        headers=auth_headers(token),
    )
    assert response.status_code == 422, response.text


# ── API 测试：归属校验 ──


def test_should_answer_foreign_temp_id_like_missing_one_on_every_endpoint(client):
    token_a = login_as(client, "alice")
    token_b = login_as(client, "bob")
    user_a = seed_user(client, "alice")
    project_a = _create_project(client, token_a, "A项目")
    project_b = _create_project(client, token_b, "B项目")

    temp_id, file_path = _seed_upload(user_a, project_a)
    missing_id = uuid.uuid4().hex
    assert missing_id != temp_id

    # A 的截图任务已完成：B 不允许借 A 的编号看到其中任何内容。
    # 攻击面是 B 在自己的项目下引用 A 的编号（项目归属校验对 B 的项目放行）。
    page_png = file_path.parent / "page.png"
    page_png.write_bytes(b"\x89PNG fake")
    DocxScreenshotService._set_task(temp_id, ScreenshotTask(status="done", pages=[str(page_png)], page_count=1))

    for endpoint in _PATH_ENDPOINTS:
        foreign = _call_path_endpoint(client, token_b, project_b, temp_id, endpoint)
        missing = _call_path_endpoint(client, token_b, project_b, missing_id, endpoint)
        assert foreign.status_code == missing.status_code, (endpoint, foreign.text, missing.text)
        assert foreign.text == missing.text, endpoint

    foreign_exec = client.post(
        f"/api/projects/{project_b}/import-docx/execute",
        json={"temp_id": temp_id, "form_indices": [0]},
        headers=auth_headers(token_b),
    )
    missing_exec = client.post(
        f"/api/projects/{project_b}/import-docx/execute",
        json={"temp_id": missing_id, "form_indices": [0]},
        headers=auth_headers(token_b),
    )
    assert foreign_exec.status_code == missing_exec.status_code, (
        foreign_exec.text,
        missing_exec.text,
    )
    assert foreign_exec.text == missing_exec.text

    assert file_path.exists(), "B 不得删除 A 的上传文件"


def test_should_keep_owner_upload_when_other_user_executes_it(client, engine):
    token_a = login_as(client, "alice")
    token_b = login_as(client, "bob")
    user_a = seed_user(client, "alice")
    project_a = _create_project(client, token_a, "A项目")
    project_b = _create_project(client, token_b, "B项目")

    temp_id, file_path = _seed_upload(user_a, project_a)

    response = client.post(
        f"/api/projects/{project_b}/import-docx/execute",
        json={"temp_id": temp_id, "form_indices": [0]},
        headers=auth_headers(token_b),
    )

    assert response.status_code == 400, response.text
    assert response.json()["detail"] == "临时文件已过期，请重新上传"
    assert file_path.exists(), "B 执行导入后 A 的上传文件必须仍在磁盘上"
    with Session(engine) as session:
        forms_in_b = session.scalar(select(func.count()).select_from(Form).where(Form.project_id == project_b))
    assert forms_in_b == 0, "B 的项目里不得出现 A 的表单"


def test_should_reject_owner_temp_id_in_another_project_of_same_owner(client):
    token_a = login_as(client, "alice")
    user_a = seed_user(client, "alice")
    project_1 = _create_project(client, token_a, "项目一")
    project_2 = _create_project(client, token_a, "项目二")

    temp_id, file_path = _seed_upload(user_a, project_1)

    status_other = _call_path_endpoint(client, token_a, project_2, temp_id, "screenshots/status")
    assert status_other.status_code == 200
    assert status_other.json() == {
        "status": "idle",
        "page_count": 0,
        "error": None,
        "page_ranges": {},
        "field_pages": {},
    }

    exec_other = client.post(
        f"/api/projects/{project_2}/import-docx/execute",
        json={"temp_id": temp_id, "form_indices": [0]},
        headers=auth_headers(token_a),
    )
    assert exec_other.status_code == 400
    assert exec_other.json()["detail"] == "临时文件已过期，请重新上传"
    assert file_path.exists()


def test_should_answer_expired_upload_like_missing_one_when_swept_mid_execute(client, monkeypatch):
    """清扫与执行导入并发（归属校验后文件被删除）时，按缺失上传返回统一 400。"""
    token_a = login_as(client, "alice")
    user_a = seed_user(client, "alice")
    project_a = _create_project(client, token_a, "A项目")
    temp_id, _ = _seed_upload(user_a, project_a)

    def _vanishing_import(*_args, **_kwargs):
        raise FileNotFoundError(temp_id)

    monkeypatch.setattr("src.routers.import_docx.DocxImportService.import_forms", _vanishing_import)
    response = client.post(
        f"/api/projects/{project_a}/import-docx/execute",
        json={"temp_id": temp_id, "form_indices": [0]},
        headers=auth_headers(token_a),
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "临时文件已过期，请重新上传"


# ── 过期清扫 ──


def _age_file(path: Path, hours: float) -> None:
    import os

    stamp = path.stat().st_mtime - hours * 3600
    os.utime(path, (stamp, stamp))


def test_should_purge_expired_uploads_with_their_artifacts(monkeypatch):
    import time

    old_id, old_new_format = _seed_upload(1, 1, temp_id="a" * 32)
    _, fresh_new_format = _seed_upload(1, 1, temp_id="b" * 32)
    legacy_old_format = Path(DocxImportService.TEMP_DIR) / f"{'c' * 12}_legacy.docx"
    legacy_upper_format = Path(DocxImportService.TEMP_DIR) / f"{'d' * 12}_LEGACY.DOCX"
    for path in (legacy_old_format, legacy_upper_format):
        path.write_bytes(b"PK\x03\x04 placeholder")
    for path in (old_new_format, legacy_old_format, legacy_upper_format):
        _age_file(path, hours=25)

    screenshot_calls: list[str] = []
    monkeypatch.setattr(DocxScreenshotService, "cleanup", classmethod(lambda cls, tid: screenshot_calls.append(tid)))

    purged = DocxImportService.purge_expired_uploads(max_age_hours=24, now=time.time())

    assert purged == 3
    assert not old_new_format.exists(), "超过 24 小时的新格式上传必须被删除"
    assert not legacy_old_format.exists(), "超过 24 小时的旧格式遗留文件必须被删除"
    assert not legacy_upper_format.exists(), "大写扩展名的遗留文件同样必须被清扫"
    assert fresh_new_format.exists(), "未过期的上传必须保留"
    assert screenshot_calls == [old_id], "新格式过期上传必须连带清理截图缓存"


def test_should_purge_nothing_when_temp_dir_missing():
    assert DocxImportService.purge_expired_uploads() == 0


# ── 过期清扫：.db 导入临时文件纳入同一入口（design.md D5）──


def _seed_db_upload(user_id: int, project_id: int, temp_id: str | None = None) -> tuple[str, Path]:
    """按 .db 上传的目标命名落盘：{temp_id}_u{uid}_p{pid}_upload.db（固定词干 upload）。"""
    temp_id = temp_id or uuid.uuid4().hex
    temp_dir = Path(DocxImportService.TEMP_DIR)
    temp_dir.mkdir(parents=True, exist_ok=True)
    path = temp_dir / f"{temp_id}_u{user_id}_p{project_id}_upload.db"
    path.write_bytes(b"SQLite format 3\x00stub")
    return temp_id, path


def test_should_purge_expired_db_upload_together_with_same_id_artifacts(monkeypatch):
    old_id, old_db = _seed_db_upload(1, 0, temp_id="a" * 32)
    artifact = Path(DocxImportService.TEMP_DIR) / f"{'a' * 32}_extra.docx"
    artifact.write_bytes(b"PK\x03\x04 placeholder")
    _, fresh_db = _seed_db_upload(1, 0, temp_id="b" * 32)
    _age_file(old_db, hours=25)
    # 同编号衍生文件保持新鲜：清扫按编号整体丢弃，而不是逐个文件比对 mtime
    screenshot_calls: list[str] = []
    monkeypatch.setattr(DocxScreenshotService, "cleanup", classmethod(lambda cls, tid: screenshot_calls.append(tid)))

    purged = DocxImportService.purge_expired_uploads(max_age_hours=24)

    assert purged >= 1
    assert not old_db.exists(), "过期的 .db 导入临时文件必须被清扫（RED：后缀过滤只认 .docx）"
    assert not artifact.exists(), "同编号衍生文件必须随编号一起丢弃"
    assert fresh_db.exists(), "未过期的 .db 必须保留"
    assert screenshot_calls == [old_id], "新格式过期上传必须连带清理截图缓存"


def test_should_purge_expired_legacy_db_file_only():
    temp_dir = Path(DocxImportService.TEMP_DIR)
    temp_dir.mkdir(parents=True, exist_ok=True)
    legacy_db = temp_dir / f"{'c' * 12}_legacy.db"
    legacy_db.write_bytes(b"SQLite format 3\x00stub")
    _age_file(legacy_db, hours=25)

    purged = DocxImportService.purge_expired_uploads(max_age_hours=24)

    assert purged >= 1
    assert not legacy_db.exists(), "过期的旧格式（无归属编号）.db 文件必须按文件清扫（RED：后缀过滤只认 .docx）"


def test_should_purge_expired_owned_db_upload_with_sidecar_files(monkeypatch):
    """复审 #3：进程硬杀后 SQLite 边车（-wal/-shm）必须随编号一起被清扫，不能无限期残留。"""
    old_id, old_db = _seed_db_upload(1, 0, temp_id="a" * 32)
    temp_dir = Path(DocxImportService.TEMP_DIR)
    wal = temp_dir / f"{'a' * 32}_u1_p0_upload.db-wal"
    shm = temp_dir / f"{'a' * 32}_u1_p0_upload.db-shm"
    wal.write_bytes(b"wal-bytes")
    shm.write_bytes(b"shm-bytes")
    # 只有 .db 本体过期：边车保持新鲜，清扫必须按编号整体丢弃而不是逐文件比对 mtime
    _age_file(old_db, hours=25)
    _, fresh_db = _seed_db_upload(2, 0, temp_id="b" * 32)
    fresh_wal = temp_dir / f"{'b' * 32}_u2_p0_upload.db-wal"
    fresh_wal.write_bytes(b"wal-bytes")

    screenshot_calls: list[str] = []
    monkeypatch.setattr(DocxScreenshotService, "cleanup", classmethod(lambda cls, tid: screenshot_calls.append(tid)))

    DocxImportService.purge_expired_uploads(max_age_hours=24)

    assert not old_db.exists()
    assert not wal.exists(), "同编号 .db-wal 边车必须随编号一起被清扫（RED：cleanup_temp glob 与清扫后缀都不含边车）"
    assert not shm.exists(), "同编号 .db-shm 边车必须随编号一起被清扫"
    assert fresh_db.exists(), "未过期的 .db 必须保留"
    assert fresh_wal.exists(), "未过期的边车必须保留"
    assert screenshot_calls == [old_id], "新格式过期上传必须连带清理截图缓存"


def test_should_purge_expired_legacy_db_sidecar_file_only():
    temp_dir = Path(DocxImportService.TEMP_DIR)
    temp_dir.mkdir(parents=True, exist_ok=True)
    legacy_journal = temp_dir / f"{'c' * 12}_legacy.db-journal"
    legacy_journal.write_bytes(b"journal-bytes")
    _age_file(legacy_journal, hours=25)

    purged = DocxImportService.purge_expired_uploads(max_age_hours=24)

    assert purged >= 1
    assert not legacy_journal.exists(), "旧格式（无归属编号）.db-journal 边车必须按文件清扫（RED：后缀过滤不含边车）"


def test_should_not_log_untrusted_upload_filename_when_temp_cleanup_fails(monkeypatch, caplog):
    temp_id, stored_name = DocxImportService.build_owned_filename(
        "subject-123\\nFORGED LOG ENTRY.docx", user_id=1, project_id=1
    )
    temp_dir = Path(DocxImportService.TEMP_DIR)
    temp_dir.mkdir(parents=True, exist_ok=True)
    path = temp_dir / stored_name
    path.write_bytes(b"placeholder")

    def _fail_remove(failed_path):
        raise OSError(13, "permission denied", str(failed_path))

    monkeypatch.setattr(dis, "os", SimpleNamespace(remove=_fail_remove))

    with caplog.at_level(logging.WARNING):
        DocxImportService.cleanup_temp(temp_id)

    cleanup_logs = [record.getMessage() for record in caplog.records if "清理临时文件失败" in record.getMessage()]
    assert cleanup_logs, "清理失败应有日志记录"
    assert all(stored_name not in message for message in cleanup_logs), cleanup_logs
    assert all("FORGED LOG ENTRY" not in message and "\\n" not in message for message in cleanup_logs), cleanup_logs
    assert cleanup_logs[0] == f"清理临时文件失败: temp_id={temp_id}, error_type=PermissionError"


def test_should_not_log_untrusted_upload_filename_when_expired_cleanup_fails(monkeypatch, caplog):
    temp_id, stored_name = DocxImportService.build_owned_filename(
        "subject-123\nFORGED LOG ENTRY.docx", user_id=1, project_id=1
    )
    temp_dir = Path(DocxImportService.TEMP_DIR)
    temp_dir.mkdir(parents=True, exist_ok=True)
    path = temp_dir / stored_name
    path.write_bytes(b"PK\\x03\\x04 placeholder")
    _age_file(path, hours=25)

    def _fail_screenshot_cleanup(cls, _temp_id):
        raise OSError(5, "simulated cleanup failure")

    monkeypatch.setattr(DocxScreenshotService, "cleanup", classmethod(_fail_screenshot_cleanup))

    with caplog.at_level(logging.WARNING):
        DocxImportService.purge_expired_uploads(max_age_hours=24)

    cleanup_logs = [
        record.getMessage() for record in caplog.records if "清扫 Word 导入临时文件失败" in record.getMessage()
    ]
    assert cleanup_logs, "故障应由过期清扫记录"
    assert all(stored_name not in message for message in cleanup_logs), cleanup_logs
    assert all("FORGED LOG ENTRY" not in message and "\n" not in message for message in cleanup_logs), cleanup_logs
    assert temp_id not in cleanup_logs[0], "日志无需记录任务 id 或文件名"


def test_should_cleanup_temp_cover_db_files():
    temp_id = "d" * 32
    temp_dir = Path(DocxImportService.TEMP_DIR)
    temp_dir.mkdir(parents=True, exist_ok=True)
    db_file = temp_dir / f"{temp_id}_u1_p0_upload.db"
    db_file.write_bytes(b"SQLite format 3\\x00stub")

    DocxImportService.cleanup_temp(temp_id)

    assert not db_file.exists(), "cleanup_temp 的编号 glob 必须覆盖 {temp_id}_*.db（RED：只清 *.docx）"


def test_should_start_docx_temp_sweep_only_when_background_jobs_enabled(monkeypatch):
    import asyncio

    import src.background_jobs as bj
    import src.config as cfg

    monkeypatch.delenv("CRF_DISABLE_BACKGROUND_JOBS", raising=False)
    monkeypatch.setattr(bj, "_run_docx_temp_sweep_once_sync", lambda: 0)
    monkeypatch.setattr(bj, "_run_cleanup_once_sync", lambda: {"purged_count": 0})
    # 同一开关也会启动快速历史循环；打桩真实轮次，避免它在会话测试库上运行。
    monkeypatch.setattr(bj, "_run_quick_round_sync", lambda _stop: None)
    # C7-D 还会启动自有完整备份主机；注入不启动的桩，避免对会话测试库真实备份。
    monkeypatch.setattr(bj, "backup_host_factory", _InertBackupHost)

    class _P:
        interval_minutes = 60

        class recycle_bin:
            interval_minutes = 60

    # 回收站循环在函数内延迟导入 get_config，只有 cfg 级 patch 生效。
    monkeypatch.setattr(cfg, "get_config", lambda: _P())

    async def _run():
        class _FakeApp:
            def __init__(self):
                self.state = type("S", (), {})()

        monkeypatch.setenv("CRF_DISABLE_BACKGROUND_JOBS", "1")
        disabled_app = _FakeApp()
        bj.start_background_jobs(disabled_app)
        assert getattr(disabled_app.state, "docx_temp_sweep_task", None) is None
        assert getattr(disabled_app.state, "recycle_bin_cleanup_task", None) is None

        monkeypatch.setenv("CRF_DISABLE_BACKGROUND_JOBS", "0")
        app = _FakeApp()
        bj.start_background_jobs(app)
        sweep_task = getattr(app.state, "docx_temp_sweep_task", None)
        recycle_task = getattr(app.state, "recycle_bin_cleanup_task", None)
        assert sweep_task is not None, "后台任务开启时必须创建 docx 临时文件清扫任务"
        assert recycle_task is not None

        await bj.stop_background_jobs(app)
        assert getattr(app.state, "docx_temp_sweep_task", None) is None
        assert getattr(app.state, "recycle_bin_cleanup_task", None) is None

    asyncio.run(_run())
