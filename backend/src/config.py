"""配置加载模块"""

from __future__ import annotations

import logging
import os
import tempfile
import threading
from enum import Enum
from pathlib import Path
from functools import lru_cache
from typing import Annotated, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    ValidationError,
    field_validator,
    model_validator,
)

logger = logging.getLogger(__name__)

_ENV_DEFAULT = "development"
_ENV_OVERRIDE_MAP = {
    "CRF_DATABASE_PATH": ("database", "path"),
    "CRF_STORAGE_UPLOAD_PATH": ("storage", "upload_path"),
    "CRF_STORAGE_DESIGN_HISTORY_PATH": ("storage", "design_history_path"),
    "CRF_STORAGE_SYSTEM_BACKUP_PATH": ("storage", "system_backup_path"),
    "CRF_SERVER_HOST": ("server", "host"),
    "CRF_SERVER_PORT": ("server", "port"),
    "CRF_TEMPLATE_PATH": ("template", "template_path"),
    "CRF_AUTH_SECRET_KEY": ("auth", "secret_key"),
    "CRF_AUTH_ACCESS_TOKEN_EXPIRE_MINUTES": ("auth", "access_token_expire_minutes"),
    "CRF_ADMIN_BOOTSTRAP_PASSWORD": ("admin", "bootstrap_password"),
    "CRF_DOCX_SCREENSHOT_BACKEND": ("docx_screenshot", "backend"),
}

# 配置文件迁移至项目根目录，统一配置入口
CONFIG_FILE = Path(__file__).resolve().parents[2] / "config.yaml"
# update_config 的读-改-写锁，防止并发请求导致配置互相覆盖
_config_lock = threading.Lock()
# 所有相对路径均以 config.yaml 所在目录（项目根目录）为基准解析
_CONFIG_DIR = CONFIG_FILE.resolve().parent
_CONFIG_PATH_LOGGED = False


def _resolve_path(raw: str, base_dir: Path) -> str:
    """将相对路径基于 base_dir 解析为绝对路径字符串，绝对路径原样返回。"""
    p = Path(raw)
    if not p.is_absolute():
        p = base_dir / p
    return str(p.resolve())


def _deep_merge(base: dict, override: dict) -> dict:
    """递归合并两个字典，override 中的值覆盖 base，返回新字典（不修改原始对象）。"""
    result = dict(base)
    for key, val in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(val, dict):
            result[key] = _deep_merge(result[key], val)
        else:
            result[key] = val
    return result


def _set_nested_value(target: dict, path: tuple, value) -> None:
    current = target
    for key in path[:-1]:
        current = current.setdefault(key, {})
    current[path[-1]] = value


def _coerce_env_value(name: str, raw: str):
    if name in {"CRF_SERVER_PORT", "CRF_AUTH_ACCESS_TOKEN_EXPIRE_MINUTES"}:
        try:
            return int(raw)
        except ValueError as exc:
            raise ValueError(f"环境变量 {name} 必须是整数") from exc
    return raw


def _build_env_overrides() -> dict:
    overrides = {}
    for name, path in _ENV_OVERRIDE_MAP.items():
        raw = os.environ.get(name)
        if raw is None or raw == "":
            continue
        _set_nested_value(overrides, path, _coerce_env_value(name, raw))
    return overrides


def get_runtime_env() -> str:
    raw = os.environ.get("CRF_ENV", "").strip().lower()
    return raw or _ENV_DEFAULT


def is_production_env() -> bool:
    return get_runtime_env() == "production"


class DatabaseConfig(BaseModel):
    path: str = "./crf_editor.db"


class StorageConfig(BaseModel):
    upload_path: str = "./uploads"
    design_history_path: str = ""
    # C7 full-system backup root; empty means "database-parent/system_backups".
    system_backup_path: str = ""


class ServerConfig(BaseModel):
    host: str = "0.0.0.0"
    port: int = 8888


class TemplateConfig(BaseModel):
    template_path: str = ""


class AuthConfig(BaseModel):
    secret_key: str = ""
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 30

    @field_validator("access_token_expire_minutes")
    @classmethod
    def validate_access_token_expire_minutes(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("auth.access_token_expire_minutes 必须大于 0")
        if value > 60:
            raise ValueError("auth.access_token_expire_minutes 不能超过 60 分钟")
        return value


class AdminConfig(BaseModel):
    username: str = "admin"
    bootstrap_password: str = ""


class DocxScreenshotBackend(str, Enum):
    AUTO = "auto"
    WORD = "word"
    LIBREOFFICE = "libreoffice"


class DocxScreenshotConfig(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    backend: DocxScreenshotBackend = Field(
        default=DocxScreenshotBackend.AUTO,
        validate_default=True,
    )


# 回收站自动清理：月按 30 天、年按 365 天计算，不做日历月 / 闰年。
DAYS_PER_MONTH = 30
DAYS_PER_YEAR = 365


class RecycleBinAgeUnit(str, Enum):
    DAY = "day"
    MONTH = "month"
    YEAR = "year"


class RecycleBinSizeUnit(str, Enum):
    MB = "MB"
    GB = "GB"


class RecycleBinAgeRule(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    enabled: bool = False
    value: int = 30
    unit: RecycleBinAgeUnit = Field(default=RecycleBinAgeUnit.DAY, validate_default=True)

    @field_validator("value")
    @classmethod
    def validate_value(cls, value: int) -> int:
        if value < 1:
            raise ValueError("recycle_bin.age.value 必须大于等于 1")
        return value


class RecycleBinSizeRule(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    enabled: bool = False
    value: int = 500
    unit: RecycleBinSizeUnit = Field(default=RecycleBinSizeUnit.MB, validate_default=True)

    @field_validator("value")
    @classmethod
    def validate_value(cls, value: int) -> int:
        if value < 1:
            raise ValueError("recycle_bin.size.value 必须大于等于 1")
        return value


class RecycleBinConfig(BaseModel):
    interval_minutes: int = 60
    min_retain_hours: int = 24
    age: RecycleBinAgeRule = RecycleBinAgeRule()
    size: RecycleBinSizeRule = RecycleBinSizeRule()

    @field_validator("interval_minutes")
    @classmethod
    def validate_interval_minutes(cls, value: int) -> int:
        if value < 1:
            raise ValueError("recycle_bin.interval_minutes 必须大于等于 1")
        if value > 1440:
            raise ValueError("recycle_bin.interval_minutes 不能超过 1440")
        return value

    @field_validator("min_retain_hours")
    @classmethod
    def validate_min_retain_hours(cls, value: int) -> int:
        if value < 0:
            raise ValueError("recycle_bin.min_retain_hours 不能小于 0")
        return value


MAX_HISTORY_POLICY_INTEGER = 2**53 - 1
HistoryPolicyInteger = Annotated[StrictInt, Field(ge=1, le=MAX_HISTORY_POLICY_INTEGER)]


class QuickHistoryAgeRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool = True
    days: HistoryPolicyInteger = 7


class QuickHistorySizeRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool = False
    bytes: HistoryPolicyInteger | None = None

    @model_validator(mode="after")
    def require_enabled_capacity(self) -> "QuickHistorySizeRule":
        if self.enabled and self.bytes is None:
            raise ValueError("启用快速历史容量规则时必须指定字节数")
        return self


class QuickHistoryPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    age: QuickHistoryAgeRule = Field(default_factory=QuickHistoryAgeRule)
    size: QuickHistorySizeRule = Field(default_factory=QuickHistorySizeRule)


class DesignHistoryConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quick: QuickHistoryPolicy = Field(default_factory=QuickHistoryPolicy)


class AppConfig(BaseModel):
    database: DatabaseConfig = DatabaseConfig()
    storage: StorageConfig = StorageConfig()
    server: ServerConfig = ServerConfig()
    template: TemplateConfig = TemplateConfig()
    auth: AuthConfig = AuthConfig()
    admin: AdminConfig = AdminConfig()
    docx_screenshot: DocxScreenshotConfig = DocxScreenshotConfig()
    recycle_bin: RecycleBinConfig = RecycleBinConfig()
    design_history: DesignHistoryConfig = Field(default_factory=DesignHistoryConfig)

    @property
    def db_path(self) -> str:
        """数据库路径，相对路径基于 config.yaml 所在目录（backend/src/）解析"""
        return _resolve_path(self.database.path, _CONFIG_DIR)

    @property
    def upload_path(self) -> str:
        """上传目录，相对路径基于 config.yaml 所在目录（backend/src/）解析"""
        return _resolve_path(self.storage.upload_path, _CONFIG_DIR)

    @property
    def design_history_path(self) -> str:
        """Private archive root; preserve link components for storage validation."""
        raw = self.storage.design_history_path
        path = Path(raw) if raw else Path(self.db_path).parent / "design_history"
        return os.path.abspath(_CONFIG_DIR / path)

    @property
    def system_backup_root(self) -> str:
        """C7 private full-backup root; defaults beside the (already-isolated) database.

        ``abspath`` (not ``resolve``) preserves link components so storage validation
        can reject a symlinked root rather than silently following it.
        """
        raw = self.storage.system_backup_path
        path = Path(raw) if raw else Path(self.db_path).parent / "system_backups"
        if path.is_absolute():
            return os.path.abspath(path)
        return os.path.abspath(_CONFIG_DIR / path)

    @property
    def template_path(self) -> str:
        return self.template.template_path


def load_config(path: Path | None = None) -> AppConfig:
    """从指定路径（默认 CONFIG_FILE）加载配置，返回 AppConfig 实例。

    不走缓存，每次调用都重新读取磁盘。
    YAML 解析失败时抛出 ValueError，由调用方决定如何处理。
    """
    config_file = path or CONFIG_FILE
    if config_file.exists():
        try:
            with open(config_file, encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
        except yaml.YAMLError as exc:
            raise ValueError(f"配置文件格式错误（{config_file}）: {exc}") from exc
        merged = _deep_merge(data, _build_env_overrides())
        try:
            return AppConfig(**merged)
        except ValidationError as exc:
            raise ValueError(f"配置文件内容不符合预期格式（{config_file}）: {exc}") from exc
    return AppConfig(**_build_env_overrides())


def save_config(config: AppConfig, path: Path | None = None) -> None:
    """将 AppConfig 序列化后写入 YAML 文件。

    警告：yaml.safe_dump 不保留原文件注释。
    写入后自动清除 get_config 缓存，确保下次读取拿到最新值。
    """
    config_file = path or CONFIG_FILE
    data = config.model_dump(mode="json")
    with open(config_file, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)
    get_config.cache_clear()


class ConfigUpdateError(Exception):
    """Sanitized opt-in publication failure; raw configuration is never attached."""

    def __init__(self, kind: Literal["config_invalid", "write_failed"]) -> None:
        self.kind = kind
        super().__init__("配置内容无法安全保存" if kind == "config_invalid" else "配置保存失败")


def _config_update_error(
    kind: Literal["config_invalid", "write_failed"], stage: str, error: Exception
) -> ConfigUpdateError:
    position = None
    if isinstance(error, yaml.MarkedYAMLError) and error.problem_mark is not None:
        position = (error.problem_mark.line + 1, error.problem_mark.column + 1)
    types = (
        sorted({item["type"] for item in error.errors(include_url=False, include_input=False, include_context=False)})
        if isinstance(error, ValidationError)
        else []
    )
    logger.error(
        "Config update rejected stage=%s type=%s errno=%s yaml_position=%s validation_types=%s",
        stage,
        type(error).__name__,
        error.errno if isinstance(error, OSError) else None,
        position,
        types,
    )
    return ConfigUpdateError(kind)


def _validated_update_content(config_file: Path, updates: dict) -> tuple[str, AppConfig]:
    try:
        raw = None
        if config_file.exists():
            with open(config_file, encoding="utf-8") as source:
                raw = yaml.safe_load(source)
        if raw is None:
            raw = {}
        if not isinstance(raw, dict):
            raise ValueError("Configuration root must be a mapping")
        merged = _deep_merge(raw, updates)
    except (OSError, UnicodeError, yaml.YAMLError, ValueError, TypeError) as exc:
        raise _config_update_error("config_invalid", "read_merge", exc) from None
    try:
        content = yaml.safe_dump(merged, allow_unicode=True, sort_keys=False)
    except (OSError, UnicodeError, yaml.YAMLError, ValueError, TypeError) as exc:
        raise _config_update_error("write_failed", "serialize", exc) from None
    try:
        # Validate exactly the bytes being published, with runtime-only overlays.
        serialized = yaml.safe_load(content)
        candidate = AppConfig(**_deep_merge(serialized, _build_env_overrides()))
    except (yaml.YAMLError, ValueError, TypeError) as exc:
        raise _config_update_error("config_invalid", "validate", exc) from None
    return content, candidate


def update_config(updates: dict, path: Path | None = None, *, validate_before_publish: bool = False) -> AppConfig:
    """Merge raw YAML under the process mutex and atomically replace the file.

    Existing callers keep post-write validation/reload. The opt-in validates the
    serialized effective candidate before temp creation, fsyncs its file and
    returns that candidate under the lock. Runtime env fields are never dumped.
    Replacement does not preserve YAML comments, links or prior file metadata;
    file fsync alone does not promise directory/power-loss durability.
    """
    config_file = path or CONFIG_FILE
    with _config_lock:
        if validate_before_publish:
            content, candidate = _validated_update_content(config_file, updates)
        else:
            raw: dict = {}
            if config_file.exists():
                try:
                    with open(config_file, encoding="utf-8") as f:
                        raw = yaml.safe_load(f) or {}
                except yaml.YAMLError as exc:
                    raise ValueError(f"配置文件格式错误（{config_file}）: {exc}") from exc
            content = yaml.safe_dump(_deep_merge(raw, updates), allow_unicode=True, sort_keys=False)
        tmp_fd, tmp_path = None, None
        try:
            tmp_fd, tmp_path = tempfile.mkstemp(dir=config_file.parent, suffix=".tmp", prefix=".config_")
            owned_file = os.fdopen(tmp_fd, "w", encoding="utf-8")
            tmp_fd = None  # fdopen adopted it; the context owns closure from here.
            with owned_file as f:
                f.write(content)
                if validate_before_publish:
                    f.flush()
                    os.fsync(f.fileno())
            os.replace(tmp_path, config_file)
        except Exception as exc:
            if tmp_fd is not None:
                os.close(tmp_fd)
            if tmp_path is not None:
                try:
                    os.unlink(tmp_path)
                except OSError as cleanup_error:
                    if validate_before_publish:
                        _config_update_error("write_failed", "temp_cleanup", cleanup_error)
            if validate_before_publish:
                raise _config_update_error("write_failed", "publish", exc) from None
            raise
        get_config.cache_clear()
        if validate_before_publish:
            return candidate
    return load_config(config_file)


@lru_cache(maxsize=1)
def get_config() -> AppConfig:
    """加载并缓存配置（单例模式）。调用 update_config() 后缓存自动失效。"""
    global _CONFIG_PATH_LOGGED
    if not _CONFIG_PATH_LOGGED:
        logger.info("配置文件路径: %s", CONFIG_FILE)
        _CONFIG_PATH_LOGGED = True
    return load_config()
