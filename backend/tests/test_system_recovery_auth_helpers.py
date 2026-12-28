"""Synthetic helpers for C8 D1 auth tests (no real paths, data or credentials)."""

from __future__ import annotations

import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterator

from src.services import system_recovery_bootstrap as bootstrap
from tests.recovery_lifecycle_helpers import (
    enable_synthetic_production,
    make_lifecycle_config,
    run_application,
    write_business_db_placeholder,
)


def make_real_session(tmp_path: Path, monkeypatch: Any, name: str = "install") -> tuple[Any, Any, Any]:
    """Start a real B/A session on a synthetic initialized installation."""
    config = make_lifecycle_config(tmp_path / name)
    write_business_db_placeholder(config)
    enable_synthetic_production(monkeypatch)
    snapshot = bootstrap.initialize_hermetic_installation(config)
    session = run_application(config)
    assert session.mode == "normal"
    assert session.provider is not None
    assert session.lock is not None
    assert session.snapshot == snapshot
    return config, session, snapshot


def make_development_session(tmp_path: Path, monkeypatch: Any, name: str = "dev_install") -> tuple[Any, Any, Any]:
    """Start a real B/A initialized session in ordinary development mode."""
    config = make_lifecycle_config(tmp_path / name)
    write_business_db_placeholder(config)
    monkeypatch.setenv("CRF_ENV", "development")
    monkeypatch.setattr(sys, "argv", ["main.py"])
    snapshot = bootstrap.initialize_hermetic_installation(config)
    session = run_application(config)
    assert session.mode == "normal"
    assert session.starts_business
    assert session.provider is not None
    assert session.lock is not None
    assert session.snapshot == snapshot
    assert session.capability.available is False
    assert session.capability.production_mode is False
    return config, session, snapshot


def make_production_reload_session(tmp_path: Path, monkeypatch: Any, name: str = "prod_reload") -> tuple[Any, Any, Any]:
    """Start a real B/A initialized session in production with reload enabled."""
    config = make_lifecycle_config(tmp_path / name)
    write_business_db_placeholder(config)
    monkeypatch.setenv("CRF_ENV", "production")
    monkeypatch.setattr(sys, "argv", ["main.py", "--reload"])
    snapshot = bootstrap.initialize_hermetic_installation(config)
    session = run_application(config)
    assert session.mode == "normal"
    assert session.starts_business
    assert session.provider is not None
    assert session.lock is not None
    assert session.snapshot == snapshot
    assert session.capability.available is False
    assert session.capability.production_mode is True
    assert session.capability.reload_disabled is False
    return config, session, snapshot


def make_legacy_unavailable_session(tmp_path: Path, monkeypatch: Any, name: str = "fresh") -> tuple[Any, Any]:
    """Start a real B normal_unavailable session on a fresh unsupported-platform root."""
    config = make_lifecycle_config(tmp_path / name)
    monkeypatch.setattr(bootstrap.sys, "platform", "win32")
    session = run_application(config)
    assert session.mode == "normal_unavailable"
    return config, session


def make_blocked_unsupported_session(tmp_path: Path, monkeypatch: Any, name: str = "anchored") -> tuple[Any, Any]:
    """Start a real B blocked session for an initialized installation on unsupported platform."""
    config = make_lifecycle_config(tmp_path / name)
    write_business_db_placeholder(config)
    bootstrap.initialize_hermetic_installation(config)
    monkeypatch.setattr(bootstrap.sys, "platform", "win32")
    session = run_application(config)
    assert session.mode == "blocked"
    return config, session


def default_callbacks(session: Any) -> tuple[Callable[[], None], Callable[[], None]]:
    if session.lock is not None:
        validate = session.lock.verify
    else:
        validate = lambda: None  # noqa: E731 - explicit legacy callback for tests
    if session.controller is not None:
        close = session.controller.mark_blocked
    else:
        close = lambda: None  # noqa: E731 - explicit legacy callback for tests
    return validate, close


@contextmanager
def registered_binding(
    session: Any,
    *,
    validate_lifecycle: Callable[[], None] | None = None,
    close_admission: Callable[[], None] | None = None,
) -> Iterator[Any]:
    from src.services.system_recovery_auth import register_recovery_auth_binding

    default_validate, default_close = default_callbacks(session)
    binding = register_recovery_auth_binding(
        session,
        validate_lifecycle=validate_lifecycle or default_validate,
        close_admission=close_admission or default_close,
    )
    try:
        yield binding
    finally:
        binding.close()


@contextmanager
def active_session_binding(tmp_path: Path, monkeypatch: Any, *, name: str = "install") -> Iterator[SimpleNamespace]:
    config, session, snapshot = make_real_session(tmp_path, monkeypatch, name=name)
    close_calls: list[str] = []

    def close_admission() -> None:
        close_calls.append("closed")
        session.controller.mark_blocked()

    binding = None
    try:
        from src.services.system_recovery_auth import register_recovery_auth_binding

        binding = register_recovery_auth_binding(
            session,
            validate_lifecycle=session.lock.verify,
            close_admission=close_admission,
        )
        yield SimpleNamespace(
            config=config,
            session=session,
            snapshot=snapshot,
            binding=binding,
            close_calls=close_calls,
        )
    finally:
        if binding is not None:
            binding.close()
        session.shutdown()


def create_user_db(path: Path, users: list[dict[str, Any]]) -> Path:
    """Create a minimal isolated candidate SQLite DB with a real user table shape."""
    connection = sqlite3.connect(str(path))
    try:
        connection.execute(
            'CREATE TABLE "user" (id INTEGER PRIMARY KEY, username VARCHAR(100) NOT NULL UNIQUE, '
            "hashed_password VARCHAR(255), is_admin BOOLEAN NOT NULL DEFAULT 0, "
            "auth_version INTEGER NOT NULL DEFAULT 0, created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP)"
        )
        for row in users:
            connection.execute(
                'INSERT INTO "user"(id, username, hashed_password, is_admin, auth_version, created_at) '
                "VALUES (?,?,?,?,?,?)",
                (
                    row["id"],
                    row["username"],
                    row.get("hashed_password"),
                    1 if row.get("is_admin") else 0,
                    int(row.get("auth_version", 0)),
                    row.get("created_at", "2026-01-01 00:00:00"),
                ),
            )
        connection.commit()
    finally:
        connection.close()
    return path


def open_candidate(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(str(path))
    return connection


def close_session(session: Any) -> None:
    outcome = session.shutdown()
    assert outcome.closed is True
