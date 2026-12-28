"""共享测试夹具。"""

import atexit
import functools
import os
import secrets
import shutil
import sys
import tempfile
import warnings
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

# 后台任务开关必须在 import main 之前设置：TestClient 会真实执行 lifespan，
# 若不禁用，循环会连真实 crf_editor.db 执行不可逆删除。
# 强制赋值而非 setdefault：开发者 shell 导出的 0／空值不得启动默认开启的快速历史循环；
# 需要启用的测试用 monkeypatch 逐个打开。
os.environ["CRF_DISABLE_BACKGROUND_JOBS"] = "1"

# 测试会话专用根目录：数据库、上传、截图、Word 导入临时文件的运行时路径
# 全部落在这里，绝不触碰仓库内的真实数据库 / 配置 / 上传目录。
# atexit 兜底清理：collect-only / 部分运行 / -k 反选等不会请求 test_root
# 夹具的调用路径也保证删除；夹具内的 rmtree 提前执行，二者幂等共存。
TEST_ROOT = Path(tempfile.mkdtemp(prefix="crf-editor-tests-"))
UPLOAD_DIR = TEST_ROOT / "uploads"
# 会话数据库位置单一来源：环境变量强制项与 _TEST_CONFIG 共用，避免两处字面量漂移。
DB_PATH = TEST_ROOT / "crf_editor.db"
atexit.register(functools.partial(shutil.rmtree, TEST_ROOT, ignore_errors=True))
# 强制覆盖（赋值而非 setdefault）：不受开发者 shell 里同名环境变量的影响；
# get_config 在 import main 时首次求值并缓存，必须在此之前设置完毕。
os.environ["CRF_DATABASE_PATH"] = str(DB_PATH)
os.environ["CRF_STORAGE_UPLOAD_PATH"] = str(UPLOAD_DIR)
# 配置文件已重定向（见下方），secret_key 只能来自环境变量；每次会话随机生成，不沿用开发者 shell 的值。
os.environ["CRF_AUTH_SECRET_KEY"] = secrets.token_hex(32)
# 生产模式只允许个别测试用 monkeypatch 显式开启，防止继承外部环境。
os.environ.pop("CRF_ENV", None)

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import src.config as _config_module

# 切断真实配置的另外两条入口，必须早于 import main（get_config 在那里首次求值并缓存）：
# 1) 开发者 shell 中其余 CRF_* 配置覆盖项一律清除，只保留上方强制设置的三项；
# 2) CONFIG_FILE 指向会话临时根下不存在的文件：读取只得到默认值，未打补丁的写入也只落在临时根。
# 注意：守卫 test_should_not_inherit_config_override_env 自持一份 _FORCED_CONFIG_ENV 副本作绊线
# （见 .trellis/spec/backend/quality-guidelines.md「Test Session Isolation」）；在此新增强制键时须同步守卫副本。
_FORCED_CONFIG_ENV = frozenset({"CRF_DATABASE_PATH", "CRF_STORAGE_UPLOAD_PATH", "CRF_AUTH_SECRET_KEY"})
for _name in _config_module._ENV_OVERRIDE_MAP.keys() - _FORCED_CONFIG_ENV:
    os.environ.pop(_name, None)
_config_module.CONFIG_FILE = TEST_ROOT / "config.yaml"
# 自愈导入顺序：若任何插件 / 收集链在本次重绑定之前就触发了 get_config 求值（缓存了真实
# 配置），此处强制清空缓存，让 import main 首次求值必然走重定向后的来源。
_config_module.get_config.cache_clear()

# C8 测试会话锚点：在 import main / 首次 TestClient 之前用真实生产 provider 初始化
# 会话孤儿安装（全部位于 TEST_ROOT 下）；业务 DB 只是空 SQLite 文件占位，测试仍用隔离引擎/路径。
import sqlite3 as _sqlite3

_bootstrap_db = _sqlite3.connect(str(DB_PATH))
_bootstrap_db.close()
os.chmod(DB_PATH, 0o600)
from src.services.system_recovery_bootstrap import initialize_hermetic_installation as _initialize_recovery

_initialize_recovery(_config_module.get_config())

warnings.filterwarnings(
    "ignore",
    message="Please use `import python_multipart` instead.",
    category=PendingDeprecationWarning,
)

from main import app
from src.config import AppConfig, AdminConfig, AuthConfig, DatabaseConfig, StorageConfig
from src.database import get_plain_session, get_session
from src.models import Base
from src.services.docx_import_service import DocxImportService
from src.services.docx_screenshot_service import DocxScreenshotService

# 测试用配置：固定有效 secret_key，数据库与上传目录指向会话临时根目录（database.path 若缺省
# 会相对解析到仓库根的 crf_editor.db——后台清理循环等未打补丁的 get_config 消费方因此绝不能
# 拿到仓库根路径），其余字段走默认值。
_TEST_CONFIG = AppConfig(
    auth=AuthConfig(secret_key="test-secret-key-for-testing"),
    admin=AdminConfig(username="admin", bootstrap_password="bootstrap-pass-123"),
    database=DatabaseConfig(path=str(DB_PATH)),
    storage=StorageConfig(upload_path=str(UPLOAD_DIR)),
)


@pytest.fixture(scope="session")
def test_root() -> Iterator[Path]:
    """会话级测试根目录：守卫测试据此断言运行时路径全部隔离；会话结束后整体清理。"""
    yield TEST_ROOT
    shutil.rmtree(TEST_ROOT, ignore_errors=True)


@pytest.fixture(scope="session", autouse=True)
def _isolate_docx_dirs() -> Iterator[None]:
    """截图缓存与 Word 导入临时目录指向测试根目录。

    应用退出时的 cleanup_old_caches(days=0) 清扫与导入写文件因此都落在临时目录，
    不再触碰仓库内的 backend/uploads/docx_temp；个别测试用函数级 monkeypatch
    指到自己的 tmp_path 时，结束后会自动恢复到这里的会话值。
    """
    docx_temp = str(TEST_ROOT / "docx_temp")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(DocxScreenshotService, "BASE_DIR", docx_temp)
        mp.setattr(DocxImportService, "TEMP_DIR", docx_temp)
        yield


@pytest.fixture
def engine():
    """内存 SQLite 引擎，开启外键并允许跨线程访问。"""
    _engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(_engine, "connect")
    def _configure(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA foreign_keys = ON")

    Base.metadata.create_all(_engine)
    from src.services.design_revision_service import initialize_design_state

    initialize_design_state(_engine)
    yield _engine
    _engine.dispose()


@pytest.fixture
def raw_client(engine):
    """Unadapted protocol client: missing/stale/concurrent tests use this fixture."""

    def _override():
        with Session(engine) as session:
            with session.begin():
                yield session

    def _override_plain():
        # 与生产 get_plain_session 一致：不预开事务，组合写服务在函数内 commit
        with Session(engine) as session:
            yield session

    def _override_agent_engine():
        yield engine

    from src.agent_dependencies import get_agent_engine

    app.dependency_overrides[get_session] = _override
    app.dependency_overrides[get_plain_session] = _override_plain
    app.dependency_overrides[get_agent_engine] = _override_agent_engine

    with (
        patch("main.get_config", return_value=_TEST_CONFIG),
        patch("src.database.get_config", return_value=_TEST_CONFIG),
        patch("src.services.auth_service.get_config", return_value=_TEST_CONFIG),
        patch("src.services.user_admin_service.get_config", return_value=_TEST_CONFIG),
        patch("src.routers.admin.get_config", return_value=_TEST_CONFIG),
        patch("src.services.project_size_service.get_config", return_value=_TEST_CONFIG),
        patch("src.services.recycle_bin_cleanup_service.get_config", return_value=_TEST_CONFIG),
        patch("main.init_db"),
    ):
        with TestClient(app, raise_server_exceptions=False) as c:
            yield c

    app.dependency_overrides.clear()


@pytest.fixture
def client(raw_client):
    """Existing business tests explicitly model a single controlled editor actor.

    State is seeded once and advances only for acknowledged own writes, never
    refreshed automatically after an external write or a rejected attempt.
    Use raw_client for HTTP/precondition and real multi-actor tests.
    """
    from editor_client import EditorClient

    return EditorClient(raw_client)
