"""Missing or invalid frontend/package.json: capability, preview/confirm and backup behavior."""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import src.services.system_recovery_verify as verify_module
import src.services.system_backup_service as service
from src.services.system_backup_control import ControlStore
from src.services.system_backup_reader import open_package
from src.services.system_backup_storage import set_directory
from src.services.system_recovery_errors import (
    SYSTEM_RECOVERY_STORAGE_INVALID,
    SYSTEM_RECOVERY_UNSUPPORTED,
    SystemRecoveryError,
)
from tests.test_system_backup_publication import _build, _config as _backup_config
from tests.test_system_recovery_api import (
    _application,
    _call,
    _confirm_body,
    _preview_body,
    _previewed,
)

pytestmark = pytest.mark.integration


def _fake_app_root(tmp_path: Path, package_content: str | None = None) -> Path:
    root = tmp_path / "fake_app"
    package = root / "frontend" / "package.json"
    if package_content is not None:
        package.parent.mkdir(parents=True, exist_ok=True)
        package.write_text(package_content, encoding="utf-8")
    return root


def _point_verify_at(monkeypatch: pytest.MonkeyPatch, root: Path) -> None:
    monkeypatch.setattr(
        verify_module,
        "__file__",
        str(root / "backend" / "src" / "services" / "system_recovery_verify.py"),
    )


def _source(config: Any, app_version: str, schema_fingerprint: str = "fp") -> verify_module.VerifiedSource:
    return verify_module.VerifiedSource(
        kind="full_set",
        source_id="a" * 32,
        manifest_sha256="b" * 64,
        app_version=app_version,
        schema_fingerprint=schema_fingerprint,
        database_logical_name="database/main.sqlite3",
        database_sha256="c" * 64,
        database_bytes=1,
        files={},
        provenance={},
        configured_installation_id=verify_module.configured_installation_id(config),
        installation_id="d" * 32,
        control_id="e" * 32,
        generation="f" * 64,
        close=lambda: None,
    )


def test_capability_should_report_version_unknown_and_preview_confirm_should_refuse_409(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _application(tmp_path, monkeypatch) as api:
        preview = _previewed(api)
        root = _fake_app_root(tmp_path)
        _point_verify_at(monkeypatch, root)

        capability = _call(api, "GET", "/capability")
        assert capability.status_code == 200
        body = capability.json()
        assert (body["available"], body["reason"]) == (False, "version_unknown")

        refused_preview = _call(api, "POST", "/preview", json=_preview_body(api))
        assert (refused_preview.status_code, refused_preview.json()["code"]) == (409, "SYSTEM_RECOVERY_UNAVAILABLE")
        assert "无法确认当前应用版本" in refused_preview.json()["detail"]
        assert refused_preview.headers["cache-control"] == "no-store"

        refused_confirm = _call(api, "POST", "/confirm", json=_confirm_body(preview))
        assert (refused_confirm.status_code, refused_confirm.json()["code"]) == (409, "SYSTEM_RECOVERY_UNAVAILABLE")
        assert "无法确认当前应用版本" in refused_confirm.json()["detail"]
        assert _call(api, "GET", "/requests").json()["total"] == 0


def test_version_unknown_should_cover_invalid_package_content_and_clear_when_fixed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _application(tmp_path, monkeypatch) as api:
        root = _fake_app_root(tmp_path)
        _point_verify_at(monkeypatch, root)
        assert _call(api, "GET", "/capability").json()["reason"] == "version_unknown"
        package = root / "frontend" / "package.json"
        package.parent.mkdir(parents=True)
        for content in ("{not json", "{}", '{"version": ""}', '{"version": 12}', "[]", '["version"]', '"9.9.9"'):
            package.write_text(content, encoding="utf-8")
            capability = _call(api, "GET", "/capability").json()
            assert (capability["available"], capability["reason"]) == (False, "version_unknown"), content
        package.write_text('{"version": "9.9.9"}', encoding="utf-8")
        assert _call(api, "GET", "/capability").json()["available"] is True


def test_version_unknown_should_yield_to_more_urgent_reasons(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _application(tmp_path, monkeypatch) as api:
        _point_verify_at(monkeypatch, _fake_app_root(tmp_path))
        monkeypatch.setattr(api.app.state, "recovery_session", SimpleNamespace(mode="recovery_audit", reason_code="ok"))
        capability = _call(api, "GET", "/capability").json()
        assert (capability["available"], capability["reason"]) == (False, "restart_required")


def test_unavailable_app_version_should_never_match_current_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _backup_config(tmp_path, tmp_path / "live" / "crf_editor.db")
    current = verify_module.current_app_version()
    with pytest.raises(SystemRecoveryError) as refused:
        verify_module.ensure_source_compatible(config, _source(config, "unavailable"), runtime_fingerprint="fp")
    assert refused.value.code == SYSTEM_RECOVERY_UNSUPPORTED
    monkeypatch.setattr(verify_module, "current_app_version", lambda: "unavailable")
    with pytest.raises(SystemRecoveryError) as refused:
        verify_module.ensure_source_compatible(config, _source(config, "unavailable"), runtime_fingerprint="fp")
    assert refused.value.code == SYSTEM_RECOVERY_UNSUPPORTED
    monkeypatch.setattr(
        verify_module,
        "current_app_version",
        lambda: (_ for _ in ()).throw(
            SystemRecoveryError(SYSTEM_RECOVERY_STORAGE_INVALID, "无法确认当前应用版本", 500)
        ),
    )
    with pytest.raises(SystemRecoveryError) as refused:
        verify_module.ensure_source_compatible(config, _source(config, current), runtime_fingerprint="fp")
    assert refused.value.code == SYSTEM_RECOVERY_UNSUPPORTED
    monkeypatch.setattr(verify_module, "current_app_version", lambda: current)
    assert verify_module.ensure_source_compatible(config, _source(config, current), runtime_fingerprint="fp") == "fp"


def test_full_backup_with_missing_package_should_succeed_and_log_one_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    db, run_id = _build(tmp_path)
    config = _backup_config(tmp_path, db)
    store = ControlStore(config)
    fake_root = _fake_app_root(tmp_path)
    monkeypatch.setattr(
        service,
        "__file__",
        str(fake_root / "backend" / "src" / "services" / "system_backup_service.py"),
    )
    with caplog.at_level(logging.WARNING):
        descriptor = service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    assert store.get_run(run_id).status == "complete"
    with open_package(
        set_directory(config, descriptor.set_id), expected_manifest_sha256=descriptor.manifest_sha256
    ) as package:
        assert package.manifest.app_version == "unavailable"
    warnings = [
        record
        for record in caplog.records
        if record.name == "src.services.system_backup_service" and "cannot be restored" in record.getMessage()
    ]
    assert len(warnings) == 1


@pytest.mark.parametrize("content", ["[]", '"9.9.9"'], ids=["list", "string"])
def test_full_backup_with_list_or_string_package_should_record_unavailable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    content: str,
) -> None:
    db, run_id = _build(tmp_path)
    config = _backup_config(tmp_path, db)
    store = ControlStore(config)
    fake_root = _fake_app_root(tmp_path, content)
    monkeypatch.setattr(
        service,
        "__file__",
        str(fake_root / "backend" / "src" / "services" / "system_backup_service.py"),
    )
    with caplog.at_level(logging.WARNING):
        descriptor = service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    assert store.get_run(run_id).status == "complete"
    with open_package(
        set_directory(config, descriptor.set_id), expected_manifest_sha256=descriptor.manifest_sha256
    ) as package:
        assert package.manifest.app_version == "unavailable"
    warnings = [
        record
        for record in caplog.records
        if record.name == "src.services.system_backup_service" and "cannot be restored" in record.getMessage()
    ]
    assert len(warnings) == 1


def test_protections_and_cancel_review_should_work_when_version_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _application(tmp_path, monkeypatch) as api:
        preview = _previewed(api)
        _point_verify_at(monkeypatch, _fake_app_root(tmp_path))
        assert _call(api, "GET", "/capability").json()["reason"] == "version_unknown"
        protections = _call(api, "GET", "/protections")
        assert (protections.status_code, protections.json()["items"]) == (200, [])
        cancelled = _call(api, "DELETE", f"/reviews/{preview['review_id']}")
        assert (cancelled.status_code, cancelled.json()) == (200, {"cancelled": True})


@pytest.mark.parametrize(
    ("first", "second", "expect_warning"),
    [("unavailable", "0.10.0", True), ("0.10.0", "unavailable", False)],
)
def test_full_backup_warning_should_use_version_written_into_manifest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    first: str,
    second: str,
    expect_warning: bool,
) -> None:
    db, run_id = _build(tmp_path)
    config = _backup_config(tmp_path, db)
    store = ControlStore(config)
    calls: list[int] = []

    def versions() -> str:
        calls.append(1)
        return first if len(calls) == 1 else second

    monkeypatch.setattr(service, "_app_version", versions)
    with caplog.at_level(logging.WARNING):
        descriptor = service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    with open_package(
        set_directory(config, descriptor.set_id), expected_manifest_sha256=descriptor.manifest_sha256
    ) as package:
        assert package.manifest.app_version == first
    warnings = [
        record
        for record in caplog.records
        if record.name == "src.services.system_backup_service" and "cannot be restored" in record.getMessage()
    ]
    assert len(warnings) == (1 if expect_warning else 0)
    assert len(calls) == 1
