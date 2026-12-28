"""C8 D1 Agent credential soft-revocation activation transform tests."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session

from src.agent_dependencies import AgentToolError
from src.models import Base
from src.models.agent_access import AgentAuditEvent, AgentCredential, AgentOperation
from src.models.project import Project
from src.models.user import User
from src.services import system_recovery_auth as auth
from src.services.agent_access_service import (
    authenticate_credential,
    issue_credential,
)
from src.services.auth_service import hash_password

OWNER_PASSWORD = "".join(("synthetic-ow", "ner-pass-123"))
CREDENTIAL_COLUMNS = (
    "id, project_id, owner_id, name, token_hash, permission, auth_version, expires_at, revoked, created_at"
)


def _make_agent_sqlite(path: Path) -> SimpleNamespace:
    engine = create_engine(f"sqlite:///{path}")

    @event.listens_for(engine, "connect")
    def _foreign_keys(dbapi_connection, _record):
        dbapi_connection.execute("PRAGMA foreign_keys = ON")

    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE recovery_test_design_state ("
                "project_id INTEGER PRIMARY KEY, revision INTEGER NOT NULL, incarnation TEXT NOT NULL)"
            )
        )
    tokens: dict[str, str] = {}
    with Session(engine) as session:
        owner = User(username="owner", hashed_password=hash_password(OWNER_PASSWORD), is_admin=False)
        session.add(owner)
        session.flush()
        project = Project(name="synthetic", version="v1", owner_id=owner.id)
        session.add(project)
        session.flush()
        from src.services import agent_access_service

        agent_access_service.agent_limiter._events.pop(f"agent-owner-issue:{owner.id}", None)
        first, token_first = issue_credential(session, project, owner, "old-name", "read", 24)
        second, token_second = issue_credential(session, project, owner, "second-name", "read_write", 48)
        revoked, token_revoked = issue_credential(session, project, owner, "already-revoked", "read", 24)
        revoked.revoked = True
        operation = AgentOperation(
            credential_id=first.id,
            project_id=project.id,
            request_id="synthetic-request-1",
            tool_name="get_project",
            input_digest="a" * 64,
            status="done",
            result_json='{"ok":true,"historical":true}',
            change_kind="field_patch",
            normalized_command_json='{"patch":{"label":"x"}}',
            impact_json="[]",
            base_fingerprint="b" * 64,
            proposal_digest="c" * 64,
            contract_version="1",
            approval_state="approved",
            approved_by=owner.id,
            approved_at=datetime(2026, 12, 17, 12, 0, 0),
            after_fingerprint="d" * 64,
        )
        session.add(operation)
        session.flush()
        session.add(
            AgentAuditEvent(
                credential_id=first.id,
                project_id=project.id,
                actor_user_id=owner.id,
                tool_name="credential.issue",
                result_code="issued",
                summary_json='{"name":"old-name"}',
            )
        )
        session.execute(
            text(
                "INSERT INTO recovery_test_design_state(project_id, revision, incarnation) "
                "VALUES (:project_id, 4, 'before-incarnation')"
            ),
            {"project_id": project.id},
        )
        session.commit()
        tokens = {
            "first": token_first,
            "second": token_second,
            "revoked": token_revoked,
        }
        ids = SimpleNamespace(
            owner_id=owner.id,
            project_id=project.id,
            first_id=first.id,
            second_id=second.id,
            revoked_id=revoked.id,
            operation_id=operation.id,
        )
    engine.dispose()
    return SimpleNamespace(path=path, engine=engine, ids=ids, tokens=tokens)


def _dump_table(path: Path, table: str, columns: str = "*") -> list[tuple]:
    connection = sqlite3.connect(str(path))
    try:
        return connection.execute(f'SELECT {columns} FROM "{table}" ORDER BY id').fetchall()
    finally:
        connection.close()


def _design_state(path: Path) -> tuple[int, int, str]:
    connection = sqlite3.connect(str(path))
    try:
        row = connection.execute(
            "SELECT project_id, revision, incarnation FROM recovery_test_design_state WHERE project_id = ?",
            (1,),
        ).fetchone()
        assert row is not None
        return (int(row[0]), int(row[1]), str(row[2]))
    finally:
        connection.close()


@pytest.mark.integration
def test_should_soft_revoke_agent_credentials_in_single_caller_transaction_preserving_history(
    tmp_path: Path,
) -> None:
    database = _make_agent_sqlite(tmp_path / "business.sqlite")
    before_credentials = _dump_table(database.path, "agent_credential", CREDENTIAL_COLUMNS)
    before_operations = _dump_table(database.path, "agent_operation")
    before_audit = _dump_table(database.path, "agent_audit_event")
    before_users = _dump_table(database.path, "user")
    assert [row[8] for row in before_credentials] == [0, 0, 1]

    writer = sqlite3.connect(str(database.path), isolation_level=None)
    reader = sqlite3.connect(str(database.path))
    try:
        assert auth.count_unrevoked_agent_credentials(reader) == 2
        with pytest.raises(auth.RecoveryAuthError) as verify_exc:
            auth.verify_agent_credentials_revoked(reader)
        assert verify_exc.value.code == auth.RECOVERY_AUTH_SECURITY_TRANSFORM_FAILED

        writer.execute("BEGIN IMMEDIATE")
        auth.soft_revoke_agent_credentials(writer)
        assert writer.in_transaction is True
        assert auth.count_unrevoked_agent_credentials(writer) == 0
        auth.verify_agent_credentials_revoked(writer)

        # Second call inside the same transaction is idempotent.
        auth.soft_revoke_agent_credentials(writer)
        assert writer.in_transaction is True
        # A separate reader still sees the old committed state until commit.
        assert auth.count_unrevoked_agent_credentials(reader) == 2
        writer.execute("COMMIT")
        assert auth.count_unrevoked_agent_credentials(reader) == 0
    finally:
        reader.close()
        writer.close()

    after_credentials = _dump_table(database.path, "agent_credential", CREDENTIAL_COLUMNS)
    assert [row[:8] + row[9:] for row in after_credentials] == [row[:8] + row[9:] for row in before_credentials]
    assert [row[8] for row in after_credentials] == [1, 1, 1]
    assert _dump_table(database.path, "agent_operation") == before_operations
    assert _dump_table(database.path, "agent_audit_event") == before_audit
    assert _dump_table(database.path, "user") == before_users
    assert _design_state(database.path) == (database.ids.project_id, 4, "before-incarnation")

    engine = create_engine(f"sqlite:///{database.path}")
    try:
        with Session(engine) as session:
            with pytest.raises(HTTPException) as auth_exc:
                authenticate_credential(session, database.tokens["first"])
            assert auth_exc.value.status_code == 401
        with Session(engine) as session:
            owner = session.get(User, database.ids.owner_id)
            project = session.get(Project, database.ids.project_id)
            assert owner is not None and project is not None
            with pytest.raises(AgentToolError) as duplicate_exc:
                issue_credential(session, project, owner, "old-name", "read", 24)
            assert duplicate_exc.value.status_code == 409
            session.rollback()

            new_credential, new_token = issue_credential(session, project, owner, "fresh-name", "read", 24)
            session.commit()
            assert new_credential.revoked is False
            assert new_token != database.tokens["first"]
            assert authenticate_credential(session, new_token).id == new_credential.id
            operations = session.query(AgentOperation).order_by(AgentOperation.id).all()
            assert operations[0].result_json == '{"ok":true,"historical":true}'
            credentials = session.query(AgentCredential).order_by(AgentCredential.id).all()
            assert [credential.name for credential in credentials] == [
                "old-name",
                "second-name",
                "already-revoked",
                "fresh-name",
            ]
            assert [credential.revoked for credential in credentials] == [True, True, True, False]
    finally:
        engine.dispose()
        database.engine.dispose()


@pytest.mark.integration
def test_should_rollback_revocation_with_caller_design_state_on_fault_and_retry_idempotently(
    tmp_path: Path,
) -> None:
    database = _make_agent_sqlite(tmp_path / "fault.sqlite")
    before_credentials = _dump_table(database.path, "agent_credential", CREDENTIAL_COLUMNS)
    before_design = _design_state(database.path)

    connection = sqlite3.connect(str(database.path), isolation_level=None)
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "UPDATE recovery_test_design_state SET revision = ?, incarnation = ? WHERE project_id = ?",
            (5, "target-incarnation", database.ids.project_id),
        )
        auth.soft_revoke_agent_credentials(connection)
        with pytest.raises(RuntimeError):
            raise RuntimeError("synthetic fault before caller commit")
        connection.execute("ROLLBACK")
        assert connection.in_transaction is False
    finally:
        connection.close()

    assert _dump_table(database.path, "agent_credential", CREDENTIAL_COLUMNS) == before_credentials
    assert _design_state(database.path) == before_design

    retry = sqlite3.connect(str(database.path), isolation_level=None)
    try:
        retry.execute("BEGIN IMMEDIATE")
        retry.execute(
            "UPDATE recovery_test_design_state SET revision = ?, incarnation = ? WHERE project_id = ?",
            (5, "target-incarnation", database.ids.project_id),
        )
        auth.soft_revoke_agent_credentials(retry)
        auth.soft_revoke_agent_credentials(retry)
        auth.verify_agent_credentials_revoked(retry)
        retry.execute("COMMIT")
    finally:
        retry.close()

    assert _design_state(database.path) == (database.ids.project_id, 5, "target-incarnation")
    after = _dump_table(database.path, "agent_credential", CREDENTIAL_COLUMNS)
    assert [row[8] for row in after] == [1, 1, 1]
    assert [row[:8] + row[9:] for row in after] == [row[:8] + row[9:] for row in before_credentials]
    database.engine.dispose()


@pytest.mark.unit
def test_should_require_existing_caller_transaction_and_fail_on_invalid_sqlite_state(
    tmp_path: Path,
) -> None:
    database = _make_agent_sqlite(tmp_path / "txn.sqlite")
    before = _dump_table(database.path, "agent_credential", CREDENTIAL_COLUMNS)

    implicit = sqlite3.connect(str(database.path))
    try:
        with pytest.raises(auth.RecoveryAuthError) as txn_exc:
            auth.soft_revoke_agent_credentials(implicit)
        assert txn_exc.value.code == auth.RECOVERY_AUTH_TRANSACTION_REQUIRED
        assert implicit.in_transaction is False
    finally:
        implicit.close()
    assert _dump_table(database.path, "agent_credential", CREDENTIAL_COLUMNS) == before

    autocommit = sqlite3.connect(str(database.path), isolation_level=None)
    try:
        with pytest.raises(auth.RecoveryAuthError) as autocommit_exc:
            auth.soft_revoke_agent_credentials(autocommit)
        assert autocommit_exc.value.code == auth.RECOVERY_AUTH_TRANSACTION_REQUIRED
    finally:
        autocommit.close()
    assert _dump_table(database.path, "agent_credential", CREDENTIAL_COLUMNS) == before

    closed = sqlite3.connect(str(database.path))
    closed.close()
    with pytest.raises(auth.RecoveryAuthError) as closed_exc:
        auth.soft_revoke_agent_credentials(closed)
    assert closed_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT

    with pytest.raises(auth.RecoveryAuthError) as type_exc:
        auth.soft_revoke_agent_credentials(object())  # type: ignore[arg-type]
    assert type_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT

    missing = tmp_path / "missing_table.sqlite"
    connection = sqlite3.connect(str(missing), isolation_level=None)
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("CREATE TABLE unrelated(id INTEGER)")
        with pytest.raises(auth.RecoveryAuthError) as missing_exc:
            auth.soft_revoke_agent_credentials(connection)
        assert missing_exc.value.code == auth.RECOVERY_AUTH_SECURITY_TRANSFORM_FAILED
        assert connection.in_transaction is True
        connection.execute("ROLLBACK")
    finally:
        connection.close()

    with pytest.raises(auth.RecoveryAuthError) as count_exc:
        auth.count_unrevoked_agent_credentials(closed)
    assert count_exc.value.code == auth.RECOVERY_AUTH_INVALID_CONTEXT
    database.engine.dispose()
