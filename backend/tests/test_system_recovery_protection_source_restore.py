"""C8 A2b P3b: restoring a retained protection end to end.

A real sealed full set is restored first; that restore's protection (the automatic
copy taken before it) is then restored as the second source through the real
``create_review`` method. Synthetic temporary roots, sealed sets and credentials
only. The two end-to-end tests patch no ``TARGET_KINDS``; the two refusal tests
patch both names explicitly so they run before the kind is enabled.
"""

from __future__ import annotations

import dataclasses
import hashlib
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import src.services.system_recovery_storage as recovery_storage_module
from src.services import system_recovery_control as recovery_control
from src.services import system_recovery_generation as recovery_generation
from src.services import system_recovery_service as recovery_service
from src.services import system_recovery_types as recovery_types
from src.services.auth_service import hash_password
from src.services.system_recovery_auth import (
    RECOVERY_AUTH_PROOF_DENIED,
    RecoveryAuthError,
    soft_revoke_agent_credentials,
)
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_errors import (
    SYSTEM_RECOVERY_GENERATION_MISMATCH,
    SYSTEM_RECOVERY_NOT_FOUND,
    SystemRecoveryError,
)
from src.services.system_recovery_service import (
    RecoveryReadinessProof,
    RecoverySecurityCallbacks,
    SystemRecoveryService,
)
from src.services.system_recovery_storage import build_layout
from src.services.system_recovery_types import InstallationMarker, RecoveryActor
from tests.recovery_control_helpers import direct_control_connect
from tests.recovery_lifecycle_helpers import (
    admit_registered_full_set,
    enable_synthetic_production,
    initialize_installation,
    run_application,
)
from tests.recovery_storage_helpers import (
    PNG_BYTES,
    BusinessFixture,
    configured_installation_id,
    make_config,
    manifest_sha256,
    seed_business_database,
    write_sealed_full_set,
)
from tests.test_system_recovery_auth_helpers import registered_binding

ADMIN_PASSWORD = "synthetic-backup-" + "password-0001"
SET_PASSWORD = ADMIN_PASSWORD + "-sealed-set"
TARGET_ADMIN_ID = 2
TARGET_ADMIN_NAME = "backup-admin"
CURRENT_ADMIN_ID = 1
CURRENT_ADMIN_NAME = "admin"
CURRENT_AUTH_VERSION = 7
SET_ID = "a" * 32
REQUEST1 = "1" * 32
REQUEST2 = "2" * 32
COMPAT = "e" * 64
CONTRACT = "f" * 64
ORPHAN_BYTES = PNG_BYTES + b"-orphan-unreferenced"
CURRENT_LOGO_BYTES = PNG_BYTES + b"-current-project"
CURRENT_ORG_BYTES = PNG_BYTES + b"-current-org"
CURRENT_ECRF_BYTES = b"synthetic-ecrf-current-docx-bytes"
CURRENT_ACRF_BYTES = b"synthetic-acrf-current-docx-bytes"
CURRENT_HISTORY_LOGO_BYTES = PNG_BYTES + b"-current-history"
SOURCE_LOGO_BYTES = PNG_BYTES + b"-source-project"
SOURCE_ORG_BYTES = PNG_BYTES + b"-source-org"
SOURCE_ECRF_BYTES = b"synthetic-ecrf-source-docx-bytes"
SOURCE_ACRF_BYTES = b"synthetic-acrf-source-docx-bytes"
SOURCE_HISTORY_LOGO_BYTES = PNG_BYTES + b"-source-history"
DIFFERING_TABLES = (
    "project",
    "user",
    "organization_preset",
    "design_baseline",
    "design_baseline_artifact",
    "form",
    "field_definition",
    "form_field",
    "visit",
    "codelist",
)
_HISTORY_TRIGGERS = ("crf_baseline_v1_baseline_immutable", "crf_baseline_v1_artifact_immutable")


# --- local helpers ---------------------------------------------------------


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _expect(call, code: str, status: int) -> SystemRecoveryError:
    with pytest.raises(SystemRecoveryError) as caught:
        call()
    assert (caught.value.code, caught.value.status) == (code, status), (
        caught.value.code,
        caught.value.status,
        caught.value.detail,
    )
    return caught.value


def _create_review(service: SystemRecoveryService, actor: RecoveryActor, selector: dict[str, Any]) -> Any:
    try:
        return service.create_review(actor, **selector)
    except SystemRecoveryError as exc:
        pytest.fail(f"create_review failed: {exc.code} {exc.status} {exc.detail}")


def _review_rows(config: Any) -> list[str]:
    connection = direct_control_connect(config)
    try:
        rows = connection.execute("SELECT review_id FROM recovery_review ORDER BY created_at, review_id").fetchall()
        return [row["review_id"] for row in rows]
    finally:
        connection.close()


def _pin_rows(config: Any) -> list[tuple[str, str]]:
    connection = direct_control_connect(config)
    try:
        rows = connection.execute("SELECT set_id, purpose FROM pin").fetchall()
        return sorted((row["set_id"], row["purpose"]) for row in rows)
    finally:
        connection.close()


def _exec(config: Any, sql: str, params: tuple[Any, ...] = ()) -> None:
    connection = direct_control_connect(config)
    try:
        connection.execute(sql, params)
    finally:
        connection.close()


def _row(config: Any, table: str, key_column: str, key: Any) -> dict[str, Any]:
    connection = direct_control_connect(config)
    try:
        row = connection.execute(f'SELECT * FROM "{table}" WHERE "{key_column}" = ?', (key,)).fetchone()
        assert row is not None
        return dict(row)
    finally:
        connection.close()


def _insert_row(config: Any, table: str, row: dict[str, Any]) -> None:
    columns = ",".join(row)
    placeholders = ",".join("?" for _ in row)
    _exec(config, f'INSERT INTO "{table}"({columns}) VALUES({placeholders})', tuple(row.values()))


def _delete_pins(config: Any) -> None:
    _exec(config, "DELETE FROM pin")


def _set_user_password(db_path: Path, user_id: int, password: str) -> None:
    connection = sqlite3.connect(str(db_path), isolation_level=None)
    try:
        connection.execute(
            "UPDATE user SET hashed_password = ? WHERE id = ?",
            (hash_password(password), user_id),
        )
    finally:
        connection.close()


def _business_exec(db_path: Path, sql: str, params: tuple[Any, ...] = ()) -> None:
    connection = sqlite3.connect(str(db_path), isolation_level=None)
    try:
        assert connection.execute(sql, params).rowcount > 0
    finally:
        connection.close()


def _add_form_design(db_path: Path, label: str) -> None:
    """One form, field, visit and dictionary whose content names the state it belongs to."""
    connection = sqlite3.connect(str(db_path), isolation_level=None)
    try:
        project_id = connection.execute("SELECT MIN(id) FROM project").fetchone()[0]
        connection.execute("INSERT INTO form(id,project_id,name) VALUES(1,?,?)", (project_id, label))
        connection.execute(
            "INSERT INTO field_definition(id,project_id,variable_name,label,field_type,is_multi_record,table_type)"
            " VALUES(1,?,'FIELD1',?,'\u6587\u672c',0,'\u56fa\u5b9a\u884c')",
            (project_id, label),
        )
        connection.execute(
            "INSERT INTO form_field(id,form_id,field_definition_id,is_log_row,required,label_override,inline_mark)"
            " VALUES(1,1,1,0,0,?,0)",
            (label,),
        )
        connection.execute("INSERT INTO visit(id,project_id,name,sequence) VALUES(1,?,?,1)", (project_id, label))
        connection.execute("INSERT INTO codelist(id,project_id,name) VALUES(1,?,?)", (project_id, label))
    finally:
        connection.close()


def _rewrite_fixture_files(
    fixture: BusinessFixture, *, logo: bytes, org: bytes, ecrf: bytes, acrf: bytes, history_logo: bytes
) -> BusinessFixture:
    """Give a fixture distinct referenced bytes and matching history rows (triggers suspended)."""
    upload = Path(fixture.config.upload_path)
    history = Path(fixture.config.design_history_path) / "objects" / fixture.history_key
    (upload / "logos" / fixture.logo_name).write_bytes(logo)
    (upload / "organization-logos" / fixture.org_logo_name).write_bytes(org)
    (history / "ecrf.docx").write_bytes(ecrf)
    (history / "acrf.docx").write_bytes(acrf)
    (history / "logo.bitmap").write_bytes(history_logo)
    connection = sqlite3.connect(str(fixture.db_path), isolation_level=None)
    try:
        trigger_sql = [
            connection.execute("SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name = ?", (name,)).fetchone()[
                0
            ]
            for name in _HISTORY_TRIGGERS
        ]
        for name in _HISTORY_TRIGGERS:
            connection.execute(f'DROP TRIGGER "{name}"')
        for kind, data in (("ecrf", ecrf), ("acrf", acrf)):
            connection.execute(
                "UPDATE design_baseline_artifact SET byte_count = ?, sha256 = ? WHERE baseline_id = ? AND kind = ?",
                (len(data), _sha(data), fixture.baseline_id, kind),
            )
        connection.execute(
            "UPDATE design_baseline SET asset_hash = ? WHERE id = ?",
            (_sha(history_logo), fixture.baseline_id),
        )
        for sql in trigger_sql:
            connection.execute(sql)
    finally:
        connection.close()
    return dataclasses.replace(
        fixture,
        logo_bytes=logo,
        org_logo_bytes=org,
        ecrf_bytes=ecrf,
        acrf_bytes=acrf,
        history_logo_bytes=history_logo,
    )


def _rewrite_current_files(fixture: BusinessFixture) -> BusinessFixture:
    return _rewrite_fixture_files(
        fixture,
        logo=CURRENT_LOGO_BYTES,
        org=CURRENT_ORG_BYTES,
        ecrf=CURRENT_ECRF_BYTES,
        acrf=CURRENT_ACRF_BYTES,
        history_logo=CURRENT_HISTORY_LOGO_BYTES,
    )


def _rewrite_source_files(fixture: BusinessFixture) -> BusinessFixture:
    return _rewrite_fixture_files(
        fixture,
        logo=SOURCE_LOGO_BYTES,
        org=SOURCE_ORG_BYTES,
        ecrf=SOURCE_ECRF_BYTES,
        acrf=SOURCE_ACRF_BYTES,
        history_logo=SOURCE_HISTORY_LOGO_BYTES,
    )


def _active_files(config: Any) -> dict[str, bytes]:
    upload = Path(config.upload_path)
    history = Path(config.design_history_path)
    files: dict[str, bytes] = {}
    for namespace in ("logos", "organization-logos"):
        directory = upload / namespace
        if directory.exists():
            for entry in sorted(directory.rglob("*")):
                if entry.is_file():
                    files[f"{namespace}/{entry.relative_to(directory).as_posix()}"] = entry.read_bytes()
    objects = history / "objects"
    if objects.exists():
        for entry in sorted(objects.rglob("*")):
            if entry.is_file():
                files[f"history/objects/{entry.relative_to(objects).as_posix()}"] = entry.read_bytes()
    return files


def _expected_files(fixture: BusinessFixture) -> dict[str, bytes]:
    expected = {
        f"logos/{fixture.logo_name}": fixture.logo_bytes,
        f"organization-logos/{fixture.org_logo_name}": fixture.org_logo_bytes,
        f"history/objects/{fixture.history_key}/ecrf.docx": fixture.ecrf_bytes,
        f"history/objects/{fixture.history_key}/acrf.docx": fixture.acrf_bytes,
    }
    if fixture.history_logo_bytes is not None:
        expected[f"history/objects/{fixture.history_key}/logo.bitmap"] = fixture.history_logo_bytes
    return expected


def _all_tables(db_path: Path) -> dict[str, tuple[list[str], list[tuple[Any, ...]]]]:
    connection = sqlite3.connect(str(db_path))
    try:
        names = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        result: dict[str, tuple[list[str], list[tuple[Any, ...]]]] = {}
        for table in names:
            cursor = connection.execute(f'SELECT * FROM "{table}"')
            columns = [item[0] for item in cursor.description]
            result[table] = (columns, [tuple(row) for row in cursor.fetchall()])
        return result
    finally:
        connection.close()


def _rows_key(rows: list[tuple[Any, ...]]) -> list[str]:
    return sorted(repr(row) for row in rows)


def _mask_revoked(columns: list[str], rows: list[tuple[Any, ...]]) -> list[tuple[Any, ...]]:
    index = columns.index("revoked")
    masked = []
    for row in rows:
        values = list(row)
        values[index] = 1
        masked.append(tuple(values))
    return masked


def _plan_rows(columns: list[str], states: Any) -> list[tuple[Any, ...]]:
    index = {name: position for position, name in enumerate(columns)}
    rows = []
    for state in states:
        row: list[Any] = [None] * len(columns)
        row[index["project_id"]] = state.project_id
        row[index["incarnation"]] = state.incarnation
        row[index["revision"]] = state.revision
        rows.append(tuple(row))
    return rows


def _readiness_hook(context: Any) -> RecoveryReadinessProof:
    connection = sqlite3.connect(Path(context.database_path).as_uri() + "?mode=ro", uri=True)
    try:
        if context.direction == "target":
            assert context.proof_metadata is not None
            assert context.previous_admin is None
            row = connection.execute(
                "SELECT id,is_admin,hashed_password FROM user WHERE id=? AND username=?",
                (context.proof_metadata.target_user_id, context.proof_metadata.target_username),
            ).fetchone()
        else:
            assert context.proof_metadata is None
            assert context.previous_admin is not None
            row = connection.execute(
                "SELECT id,is_admin,hashed_password FROM user WHERE id=? AND username=?",
                (context.previous_admin.user_id, context.previous_admin.username),
            ).fetchone()
    finally:
        connection.close()
    assert row is not None and row[1] == 1 and row[2]
    return RecoveryReadinessProof(
        direction=context.direction,
        verified=True,
        binding_digest=context.binding_digest,
        state_digest=context.state_digest,
        principal_user_id=row[0],
    )


def _binding(session: Any):
    return registered_binding(session, validate_lifecycle=session.lock.verify, close_admission=lambda: None)


def _selector(protection_id: str, manifest_sha: str) -> dict[str, Any]:
    return {
        "target_kind": "protection",
        "target_id": protection_id,
        "expected_manifest_sha256": manifest_sha,
        "compatibility_digest": COMPAT,
        "contract_digest": CONTRACT,
        "admin_username": TARGET_ADMIN_NAME,
        "admin_password": ADMIN_PASSWORD,
    }


# --- case builder: restore one full set, leaving its protection eligible ----


@contextmanager
def _first_restore_case(root: Path, monkeypatch: Any) -> Iterator[SimpleNamespace]:
    config = make_config(root / "app")
    current = seed_business_database(
        config,
        project_revisions={1: 5},
        target_admin=True,
        extra_logo_file=ORPHAN_BYTES,
    )
    current = _rewrite_current_files(current)
    _set_user_password(current.db_path, TARGET_ADMIN_ID, ADMIN_PASSWORD)
    _business_exec(current.db_path, "UPDATE project SET name = 'before-first-restore'")
    _add_form_design(current.db_path, "before-first-restore")
    _business_exec(current.db_path, "UPDATE organization_preset SET name = 'before-first-restore'")
    source_config = make_config(root / "source")
    source = seed_business_database(source_config, project_revisions={1: 9}, target_admin=True)
    source = _rewrite_source_files(source)
    _set_user_password(source.db_path, TARGET_ADMIN_ID, SET_PASSWORD)
    _add_form_design(source.db_path, "sealed-set")
    enable_synthetic_production(monkeypatch)
    snapshot0 = initialize_installation(config)
    directory = write_sealed_full_set(
        config,
        source,
        set_id=SET_ID,
        installation_id_override=configured_installation_id(config),
    )
    admit_registered_full_set(config, SET_ID)
    set_digest = manifest_sha256(directory)
    _delete_pins(config)
    session = run_application(config)
    control = SystemRecoveryControl(config)
    try:
        assert session.mode == "normal", session.reason_code
        assert session.snapshot == snapshot0
        callbacks = RecoverySecurityCallbacks(
            soft_revoke_agent_credentials=soft_revoke_agent_credentials,
            verify_admin_readiness=_readiness_hook,
        )
        service = SystemRecoveryService(config, session=session, control=control, callbacks=callbacks)
        actor1 = RecoveryActor(CURRENT_ADMIN_ID, CURRENT_ADMIN_NAME, CURRENT_AUTH_VERSION, snapshot0.generation)
        pre_tables = _all_tables(Path(config.db_path))
        pre_files = _active_files(config)
        with _binding(session):
            creation1 = _create_review(
                service,
                actor1,
                {
                    "target_kind": "full_set",
                    "target_id": SET_ID,
                    "expected_manifest_sha256": set_digest,
                    "compatibility_digest": COMPAT,
                    "contract_digest": CONTRACT,
                    "admin_username": TARGET_ADMIN_NAME,
                    "admin_password": SET_PASSWORD,
                },
            )
        publication1 = creation1.publication
        control.accept_request(
            actor1,
            request_id=REQUEST1,
            review_id=publication1.review.review_id,
            token=publication1.token,
            target_kind="full_set",
            target_id=SET_ID,
            expected_manifest_sha256=set_digest,
            compatibility_digest=COMPAT,
            contract_digest=CONTRACT,
        )
        control.transition_request(REQUEST1, to_phase="admission_closed")
        control.transition_request(REQUEST1, to_phase="quiescent")
        protection1 = service.create_pre_protection(REQUEST1)
        service.stage_target(REQUEST1)
        pair1 = service.prepare_activation_plans(REQUEST1)
        outcome1 = service.apply_recovery(
            REQUEST1,
            previous_admin=actor1,
            target_admin_proof=publication1.review.proof,
        )
        assert outcome1.phase == "completed", outcome1
        assert outcome1.direction == "target"
        # First restore switched the active files to the sealed full set's bytes.
        assert _active_files(config) == _expected_files(source)
        # The two states differ, so the later comparisons cannot pass by accident.
        switched = _all_tables(Path(config.db_path))
        for table in DIFFERING_TABLES:
            assert _rows_key(switched[table][1]) != _rows_key(pre_tables[table][1]), table
        # Post-fence: rebind the session to the new generation (test-only stand-in for B-final).
        session.snapshot = session.provider.snapshot()
        actor2 = RecoveryActor(CURRENT_ADMIN_ID, CURRENT_ADMIN_NAME, CURRENT_AUTH_VERSION, session.snapshot.generation)
        yield SimpleNamespace(
            config=config,
            current=current,
            source=source,
            session=session,
            control=control,
            service=service,
            callbacks=callbacks,
            set_id=SET_ID,
            set_digest=set_digest,
            snapshot0=snapshot0,
            actor1=actor1,
            creation1=creation1,
            protection1=protection1,
            pair1=pair1,
            outcome1=outcome1,
            actor2=actor2,
            pre_tables=pre_tables,
            pre_files=pre_files,
        )
    finally:
        control.close()
        session.shutdown()


def _create_protection_review(case: SimpleNamespace) -> Any:
    """Only the password stored in the protection itself may open it."""
    selector = _selector(case.protection1.protection_id, case.protection1.manifest_sha256)
    before = _review_rows(case.config)
    with pytest.raises(RecoveryAuthError) as caught:
        case.service.create_review(case.actor2, **{**selector, "admin_password": SET_PASSWORD})
    assert caught.value.code == RECOVERY_AUTH_PROOF_DENIED
    assert _review_rows(case.config) == before
    return _create_review(case.service, case.actor2, selector)


def _assert_source_protection_intact_and_released(case: SimpleNamespace, second: Any) -> None:
    first = case.protection1
    assert second.protection_id != first.protection_id
    assert _pin_rows(case.config) == []
    assert case.service.verify_protection_manifest(first.protection_id, first.manifest_sha256)
    assert case.service.verify_protection_manifest(second.protection_id, second.manifest_sha256)


def _accept_protection_review(case: SimpleNamespace, creation: Any) -> None:
    publication = creation.publication
    case.control.accept_request(
        case.actor2,
        request_id=REQUEST2,
        review_id=publication.review.review_id,
        token=publication.token,
        target_kind="protection",
        target_id=case.protection1.protection_id,
        expected_manifest_sha256=case.protection1.manifest_sha256,
        compatibility_digest=COMPAT,
        contract_digest=CONTRACT,
    )
    case.control.transition_request(REQUEST2, to_phase="admission_closed")
    case.control.transition_request(REQUEST2, to_phase="quiescent")


# --- the exact new default --------------------------------------------------


def test_should_enable_exactly_full_set_and_protection_as_target_kinds() -> None:
    assert recovery_types.TARGET_KINDS == frozenset({"full_set", "protection"})
    assert recovery_control.TARGET_KINDS == frozenset({"full_set", "protection"})


# --- success: restore the protection made by the first restore -------------


@pytest.mark.integration
def test_should_restore_protection_made_by_first_restore_matching_every_table_and_file(
    tmp_path: Path, monkeypatch: Any
) -> None:
    with _first_restore_case(tmp_path, monkeypatch) as case:
        assert "logos/orphan-extra.png" in case.pre_files
        protection = case.protection1
        with _binding(case.session):
            creation2 = _create_protection_review(case)
        publication2 = creation2.publication
        assert publication2.review.target_kind == "protection"
        assert publication2.review.target_id == protection.protection_id
        assert publication2.review.proof.target_username == TARGET_ADMIN_NAME
        assert creation2.preview.source_id == protection.protection_id
        assert creation2.preview.manifest_sha256 == protection.manifest_sha256
        _accept_protection_review(case, creation2)
        assert _pin_rows(case.config) == [(f"protection:{case.protection1.protection_id}", "recovery_request")]
        protection2 = case.service.create_pre_protection(REQUEST2)
        case.service.stage_target(REQUEST2)
        pair2 = case.service.prepare_activation_plans(REQUEST2)
        outcome2 = case.service.apply_recovery(
            REQUEST2,
            previous_admin=case.actor2,
            target_admin_proof=publication2.review.proof,
        )
        assert outcome2.phase == "completed"
        assert outcome2.direction == "target"

        restored = _all_tables(Path(case.config.db_path))
        assert set(restored) == set(case.pre_tables)
        for table in sorted(case.pre_tables):
            pre_columns, pre_rows = case.pre_tables[table]
            columns, rows = restored[table]
            assert columns == pre_columns, table
            if table == "project_design_state":
                assert _rows_key(rows) == _rows_key(_plan_rows(columns, pair2.target.states)), table
            elif table == "agent_credential":
                index = columns.index("revoked")
                assert all(row[index] == 1 for row in rows), table
                assert _rows_key(rows) == _rows_key(_mask_revoked(columns, pre_rows)), table
            else:
                assert _rows_key(rows) == _rows_key(pre_rows), table

        assert _active_files(case.config) == _expected_files(case.current)
        assert not (Path(case.config.upload_path) / "logos" / "orphan-extra.png").exists()
        _assert_source_protection_intact_and_released(case, protection2)


# --- rollback of the second restore ----------------------------------------


@pytest.mark.integration
def test_should_roll_back_second_restore_to_protection_without_patching_process_id(
    tmp_path: Path, monkeypatch: Any
) -> None:
    with _first_restore_case(tmp_path, monkeypatch) as case:
        # Work done after the first restore: neither the sealed set nor the protection holds it.
        _business_exec(Path(case.config.db_path), "UPDATE project SET name = 'after-first-restore'")
        _business_exec(Path(case.config.db_path), "UPDATE agent_credential SET revoked = 0")
        (Path(case.config.upload_path) / "logos" / "added-later.png").write_bytes(ORPHAN_BYTES)
        with _binding(case.session):
            creation2 = _create_protection_review(case)
        publication2 = creation2.publication
        _accept_protection_review(case, creation2)
        assert _pin_rows(case.config) == [(f"protection:{case.protection1.protection_id}", "recovery_request")]
        protection2 = case.service.create_pre_protection(REQUEST2)
        case.service.stage_target(REQUEST2)
        pair2 = case.service.prepare_activation_plans(REQUEST2)
        before_files = _active_files(case.config)
        before_tables = _all_tables(Path(case.config.db_path))
        assert "logos/added-later.png" in before_files
        credential_columns, credential_rows = before_tables["agent_credential"]
        assert [row[credential_columns.index("revoked")] for row in credential_rows] == [0]
        layout = build_layout(case.config)
        real_rename = recovery_storage_module.rename_durable
        failed = {"done": False}

        def failing_rename(source_path: Path, target_path: Path) -> None:
            if (
                not failed["done"]
                and target_path == layout.spec("logos").active
                and "crf-recovery-stage" in source_path.name
            ):
                failed["done"] = True
                raise OSError(5, "injected rename EIO")
            real_rename(source_path, target_path)

        monkeypatch.setattr(recovery_storage_module, "rename_durable", failing_rename)
        outcome2 = case.service.apply_recovery(
            REQUEST2,
            previous_admin=case.actor2,
            target_admin_proof=publication2.review.proof,
        )
        assert outcome2.phase == "rolled_back"
        assert outcome2.direction == "rollback"
        assert failed["done"] is True
        assert case.control.get_request(REQUEST2).phase == "rolled_back"
        assert _active_files(case.config) == before_files
        _assert_source_protection_intact_and_released(case, protection2)

        restored = _all_tables(Path(case.config.db_path))
        assert set(restored) == set(before_tables)
        for table in sorted(before_tables):
            before_columns, before_rows = before_tables[table]
            columns, rows = restored[table]
            assert columns == before_columns, table
            if table == "project_design_state":
                assert _rows_key(rows) == _rows_key(_plan_rows(columns, pair2.rollback.states)), table
            elif table == "agent_credential":
                index = columns.index("revoked")
                assert all(row[index] == 1 for row in rows), table
                assert _rows_key(rows) == _rows_key(_mask_revoked(columns, before_rows)), table
            else:
                assert _rows_key(rows) == _rows_key(before_rows), table


# --- refusals between proof and publication (both names patched) -----------


def _patch_both_kinds(monkeypatch: Any) -> None:
    monkeypatch.setattr(recovery_control, "TARGET_KINDS", frozenset({"full_set", "protection"}))
    monkeypatch.setattr(recovery_types, "TARGET_KINDS", frozenset({"full_set", "protection"}))


@pytest.mark.integration
def test_should_refuse_protection_review_when_generation_changes_between_proof_and_publication(
    tmp_path: Path, monkeypatch: Any
) -> None:
    with _first_restore_case(tmp_path, monkeypatch) as case:
        _patch_both_kinds(monkeypatch)
        protection = case.protection1
        before_reviews = _review_rows(case.config)
        before_pins = _pin_rows(case.config)
        real_preview = recovery_service.preview_recovery_source

        fenced: list[int] = []

        def fencing_preview(*args: Any, **kwargs: Any) -> Any:
            preview = real_preview(*args, **kwargs)
            current = case.session.provider.snapshot()
            prepared = case.control.prepare_generation_fence()
            recovery_generation._write_marker(
                case.config,
                InstallationMarker(
                    installation_id=current.installation_id,
                    control_id=current.control_id,
                    fence_counter=prepared.counter,
                ),
                replace=True,
            )
            case.control.complete_generation_fence(
                expected_counter=prepared.counter, expected_generation=prepared.generation
            )
            fenced.append(prepared.counter)
            return preview

        with _binding(case.session), monkeypatch.context() as patched:
            patched.setattr(recovery_service, "preview_recovery_source", fencing_preview)
            _expect(
                lambda: case.service.create_review(
                    case.actor2, **_selector(protection.protection_id, protection.manifest_sha256)
                ),
                SYSTEM_RECOVERY_GENERATION_MISMATCH,
                409,
            )
        assert fenced == [case.session.snapshot.counter + 1]
        assert _review_rows(case.config) == before_reviews
        assert _pin_rows(case.config) == before_pins
        assert not recovery_service._REVIEW_LOCK.locked()


@pytest.mark.integration
def test_should_refuse_protection_review_when_source_is_lost_between_proof_and_publication(
    tmp_path: Path, monkeypatch: Any
) -> None:
    with _first_restore_case(tmp_path, monkeypatch) as case:
        _patch_both_kinds(monkeypatch)
        protection = case.protection1
        before_reviews = _review_rows(case.config)
        before_pins = _pin_rows(case.config)
        artifact_row = _row(case.config, "recovery_protection_artifact", "protection_id", protection.protection_id)
        real_preview = recovery_service.preview_recovery_source

        def dropping_preview(*args: Any, **kwargs: Any) -> Any:
            preview = real_preview(*args, **kwargs)
            _exec(
                case.config,
                "DELETE FROM recovery_protection_artifact WHERE protection_id = ?",
                (protection.protection_id,),
            )
            return preview

        with _binding(case.session):
            with monkeypatch.context() as patched:
                patched.setattr(recovery_service, "preview_recovery_source", dropping_preview)
                _expect(
                    lambda: case.service.create_review(
                        case.actor2, **_selector(protection.protection_id, protection.manifest_sha256)
                    ),
                    SYSTEM_RECOVERY_NOT_FOUND,
                    404,
                )
            assert _review_rows(case.config) == before_reviews
            assert _pin_rows(case.config) == before_pins
            assert not recovery_service._REVIEW_LOCK.locked()

            # Positive control: restoring the lost row publishes again.
            _insert_row(case.config, "recovery_protection_artifact", artifact_row)
            result = _create_review(
                case.service, case.actor2, _selector(protection.protection_id, protection.manifest_sha256)
            )
            assert result.publication.review.target_kind == "protection"
            assert result.publication.review.target_id == protection.protection_id
            assert _pin_rows(case.config) == before_pins + [
                ("protection:" + protection.protection_id, "recovery_review")
            ]
