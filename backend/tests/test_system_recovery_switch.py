"""C8 fixed activation plans, single-transaction transform and switch/rollback tests."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from tests.recovery_storage_helpers import (
    PNG_BYTES,
    configured_installation_id,
    make_config,
    manifest_sha256,
    read_sqlite,
    seed_business_database,
    write_sealed_full_set,
)
from tests.recovery_lifecycle_helpers import enable_synthetic_production, initialize_installation, run_application
from src.services.design_revision_service import (
    ActivationPlanError,
    apply_fixed_activation_plan,
    build_activation_plans,
    parse_activation_plan,
)
import src.services.system_recovery_control as recovery_control_module
import src.services.system_recovery_service as recovery_service_module
from src.services.system_recovery_bootstrap import RecoveryResumeOutcome, StartupRecoveryContext
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_errors import (
    SYSTEM_RECOVERY_BLOCKED,
    SYSTEM_RECOVERY_RESTART_REQUIRED,
    SystemRecoveryError,
)
from src.services.system_recovery_generation import inspect_installation
from src.services.system_recovery_storage import build_layout
from src.services.system_recovery_service import (
    RecoveryOutcome,
    RecoveryReadinessProof,
    RecoverySecurityCallbacks,
    SystemRecoveryService,
    SystemRecoveryStartupStorage,
    resume_incomplete_recovery,
)
from src.services.system_recovery_types import (
    RecoveryActor,
    TargetAdminProof,
    canonical_bytes,
)


def _revoke_hook(connection: sqlite3.Connection) -> None:
    connection.execute("UPDATE agent_credential SET revoked=1 WHERE revoked=0")


def _readiness_hook(context):
    connection = sqlite3.connect(f"file:{context.database_path}?mode=ro", uri=True)
    try:
        if context.direction == "target":
            assert context.proof_metadata is not None
            assert context.previous_admin is None
            row = connection.execute(
                "SELECT id,is_admin,hashed_password FROM user WHERE id=? AND username=?",
                (context.proof_metadata.target_user_id, context.proof_metadata.target_username),
            ).fetchone()
        else:
            assert context.proof_metadata is None, "target proof must never authorize rollback"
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


def _accept_request(
    control: SystemRecoveryControl,
    snapshot,
    *,
    target_id: str,
    manifest_sha: str,
    request_id: str,
    target_kind: str = "full_set",
):
    actor = RecoveryActor(
        user_id=1,
        username="admin",
        auth_version=7,
        generation=snapshot.generation,
    )
    proof = TargetAdminProof(
        target_user_id=2,
        target_username="backup-admin",
        verified_at="2026-12-17T12:00:00Z",
    )
    from tests.recovery_lifecycle_helpers import admit_registered_full_set

    admit_registered_full_set(control._config, target_id)
    publication = control.publish_review(
        actor,
        target_kind=target_kind,
        target_id=target_id,
        expected_manifest_sha256=manifest_sha,
        compatibility_digest="e" * 64,
        contract_digest="d" * 64,
        proof=proof,
    )
    accepted = control.accept_request(
        actor,
        request_id=request_id,
        review_id=publication.review.review_id,
        token=publication.token,
        target_kind=target_kind,
        target_id=target_id,
        expected_manifest_sha256=manifest_sha,
        compatibility_digest="e" * 64,
        contract_digest="d" * 64,
    )
    return accepted.request, actor, proof


def _prepare_service_case(tmp_path: Path, monkeypatch, *, extra_orphan: bool = True):
    config = make_config(tmp_path / "app")
    current = seed_business_database(
        config,
        project_revisions={1: 5},
        target_admin=False,
        extra_logo_file=(PNG_BYTES + b"-orphan") if extra_orphan else None,
    )
    source_config = make_config(tmp_path / "source")
    source = seed_business_database(
        source_config,
        project_revisions={1: 9, 2: 3},
        target_admin=True,
    )
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    directory = write_sealed_full_set(
        config,
        source,
        set_id="a" * 32,
        installation_id_override=configured_installation_id(config),
    )
    sha = manifest_sha256(directory)
    session = run_application(config)
    assert session.mode == "normal", session.reason_code
    control = SystemRecoveryControl(config)
    request_id = "1" * 32
    view, actor, proof = _accept_request(
        control,
        snapshot,
        target_id="a" * 32,
        manifest_sha=sha,
        request_id=request_id,
    )
    control.transition_request(request_id, to_phase="admission_closed")
    control.transition_request(request_id, to_phase="quiescent")
    callbacks = RecoverySecurityCallbacks(
        soft_revoke_agent_credentials=_revoke_hook,
        verify_admin_readiness=_readiness_hook,
    )
    service = SystemRecoveryService(config, session=session, control=control, callbacks=callbacks)
    return config, current, source, snapshot, session, control, service, request_id, actor, proof


def _startup_context(config):
    return StartupRecoveryContext(
        config=config,
        inspection=inspect_installation(config),
        maintenance_status="recovery_in_progress",
    )


def _close_case(session, control) -> None:
    try:
        control.close()
    finally:
        session.shutdown()


def test_plan_formulas_bounds_parse_and_canonical_bytes() -> None:
    pre = {1: ("1" * 32, 5), 2: ("2" * 32, 10)}
    selected = {1: ("a" * 32, 9), 3: ("b" * 32, 0)}
    target, rollback = build_activation_plans(
        "1" * 32,
        pre,
        selected,
        binding_digest="c" * 64,
    )
    target_map = {entry.project_id: entry for entry in target.states}
    rollback_map = {entry.project_id: entry for entry in rollback.states}
    assert set(target_map) == {1, 2, 3}
    assert target_map[1].revision == 10
    assert target_map[2].revision == 11
    assert target_map[3].revision == 1
    assert rollback_map[1].revision == 11
    assert rollback_map[2].revision == 12
    assert rollback_map[3].revision == 2
    assert target_map[1].incarnation != rollback_map[1].incarnation
    assert len(target_map[1].incarnation) == 32
    assert target.to_bytes() == canonical_bytes(json.loads(target.to_bytes().decode("utf-8")))
    assert parse_activation_plan(target.to_bytes()).to_bytes() == target.to_bytes()
    tampered = target.to_bytes().replace(b'"seed":"', b'"seed":"0', 1)
    with pytest.raises(ActivationPlanError):
        parse_activation_plan(tampered)
    # Missing baselines count as zero.
    t2, r2 = build_activation_plans("2" * 32, {}, {3: ("c" * 32, 4)}, binding_digest="d" * 64)
    assert {e.project_id: e.revision for e in t2.states} == {3: 5}
    assert {e.project_id: e.revision for e in r2.states} == {3: 6}
    # int64 ceiling for either plan refuses before fencing.
    max_rev = (1 << 63) - 1
    with pytest.raises(ActivationPlanError):
        build_activation_plans(
            "3" * 32,
            {1: ("1" * 32, max_rev)},
            {1: ("2" * 32, 0)},
            binding_digest="e" * 64,
        )
    with pytest.raises(ActivationPlanError):
        build_activation_plans(
            "4" * 32,
            {1: ("1" * 32, max_rev - 1)},
            {1: ("2" * 32, 0)},
            binding_digest="f" * 64,
        )
    too_many = {i: ("a" * 32, 0) for i in range(1, 100002)}
    with pytest.raises(ActivationPlanError):
        build_activation_plans("5" * 32, too_many, too_many, binding_digest="1" * 64)
    for args, kwargs in (
        (("bad", {}, {}), {"binding_digest": "c" * 64}),
        (("1" * 32, {}, {}), {"binding_digest": "bad"}),
        (("1" * 32, "not-map", {}), {"binding_digest": "c" * 64}),
        (("1" * 32, {0: ("1" * 32, 0)}, {}), {"binding_digest": "c" * 64}),
        (("1" * 32, {1: ("bad", 0)}, {}), {"binding_digest": "c" * 64}),
        (("1" * 32, {1: ("1" * 32, -1)}, {}), {"binding_digest": "c" * 64}),
        (("1" * 32, {1: "invalid"}, {}), {"binding_digest": "c" * 64}),
    ):
        with pytest.raises(ActivationPlanError):
            build_activation_plans(*args, **kwargs)
    for bad in (
        b"[]",
        b"{}",
        b"not-json",
        b" " + target.to_bytes(),
        target.to_bytes().replace(b'"plan_kind":"target"', b'"plan_kind":"other"'),
        target.to_bytes().replace(b'"request_id":"' + b"1" * 32 + b'"', b'"request_id":"bad"'),
        target.to_bytes().replace(b'"binding_digest":"' + b"c" * 64 + b'"', b'"binding_digest":"bad"'),
        target.to_bytes().replace(b'"seed":"', b'"seed":"0', 1),
        target.to_bytes().replace(b'"state_digest":"', b'"state_digest":"0', 1),
        target.to_bytes().replace(b'"states":[', b'"states":"x","extra":[', 1),
    ):
        with pytest.raises(ActivationPlanError):
            parse_activation_plan(bad)


def test_activation_transaction_applies_design_and_revocation_idempotently(tmp_path: Path) -> None:
    config = make_config(tmp_path / "act")
    fixture = seed_business_database(config, project_revisions={1: 5, 2: 8})
    pre = {1: ("1" * 32, 5), 2: ("2" * 32, 8)}
    selected = {1: ("9" * 32, 4)}
    target, _rollback = build_activation_plans("1" * 32, pre, selected, binding_digest="b" * 64)
    before_operation = read_sqlite(fixture.db_path, "SELECT result_json FROM agent_operation WHERE id=1")[0][0]
    result = apply_fixed_activation_plan(
        fixture.db_path,
        target,
        _revoke_hook,
        expected_plan_sha256=target.sha256,
    )
    rows = read_sqlite(
        fixture.db_path,
        "SELECT project_id,incarnation,revision FROM project_design_state ORDER BY project_id",
    )
    expected = {e.project_id: (e.incarnation, e.revision) for e in target.states}
    assert [(r[0], r[1], r[2]) for r in rows] == [
        (1, expected[1][0], expected[1][1]),
        (2, expected[2][0], expected[2][1]),
    ]
    assert read_sqlite(fixture.db_path, "SELECT COUNT(*) FROM agent_credential WHERE revoked=0")[0][0] == 0
    assert read_sqlite(fixture.db_path, "SELECT result_json FROM agent_operation WHERE id=1")[0][0] == before_operation
    assert result.all_credentials_revoked is True
    assert result.idempotent_replay is False
    assert result.state_digest == target.state_digest
    e2e = read_sqlite(fixture.db_path, "SELECT COUNT(*) FROM sqlite_master WHERE type='trigger'")[0][0]
    assert e2e == 57
    # Reapply is SET-to-recorded-values: same incarnations/revisions and digest.
    again = apply_fixed_activation_plan(
        fixture.db_path,
        target,
        _revoke_hook,
        expected_plan_sha256=target.sha256,
    )
    rows2 = read_sqlite(
        fixture.db_path,
        "SELECT project_id,incarnation,revision FROM project_design_state ORDER BY project_id",
    )
    assert [(r[0], r[1], r[2]) for r in rows2] == [(r[0], r[1], r[2]) for r in rows]
    assert again.state_digest == target.state_digest
    assert again.idempotent_replay is True


def test_activation_transaction_rolls_back_design_when_hook_missing_or_fails(tmp_path: Path) -> None:
    config = make_config(tmp_path / "act_fail")
    fixture = seed_business_database(config, project_revisions={1: 5})
    target, _ = build_activation_plans(
        "1" * 32,
        {1: ("1" * 32, 5)},
        {1: ("9" * 32, 4)},
        binding_digest="b" * 64,
    )
    original = read_sqlite(
        fixture.db_path,
        "SELECT project_id,incarnation,revision FROM project_design_state ORDER BY project_id",
    )
    with pytest.raises(ActivationPlanError):
        apply_fixed_activation_plan(
            fixture.db_path,
            "not-plan",
            _revoke_hook,
            expected_plan_sha256=target.sha256,
        )
    with pytest.raises(SystemRecoveryError):
        apply_fixed_activation_plan(
            fixture.db_path,
            target,
            _revoke_hook,
            expected_plan_sha256="0" * 64,
        )
    with pytest.raises(SystemRecoveryError):
        apply_fixed_activation_plan(
            fixture.db_path,
            target,
            None,
            expected_plan_sha256=target.sha256,
        )
    with pytest.raises(SystemRecoveryError):
        apply_fixed_activation_plan(
            fixture.db_path,
            target,
            lambda connection: None,
            expected_plan_sha256=target.sha256,
        )
    after = read_sqlite(
        fixture.db_path,
        "SELECT project_id,incarnation,revision FROM project_design_state ORDER BY project_id",
    )
    assert [(r[0], r[1], r[2]) for r in after] == [(r[0], r[1], r[2]) for r in original]
    assert read_sqlite(fixture.db_path, "SELECT COUNT(*) FROM agent_credential WHERE revoked=0")[0][0] == 1

    def failing_hook(connection: sqlite3.Connection) -> None:
        connection.execute("UPDATE agent_credential SET revoked=1 WHERE revoked=0")
        raise RuntimeError("injected security failure")

    with pytest.raises(RuntimeError):
        apply_fixed_activation_plan(
            fixture.db_path,
            target,
            failing_hook,
            expected_plan_sha256=target.sha256,
        )
    after = read_sqlite(
        fixture.db_path,
        "SELECT project_id,incarnation,revision FROM project_design_state ORDER BY project_id",
    )
    assert [(r[0], r[1], r[2]) for r in after] == [(r[0], r[1], r[2]) for r in original]
    assert read_sqlite(fixture.db_path, "SELECT COUNT(*) FROM agent_credential WHERE revoked=0")[0][0] == 1


def test_service_success_switches_all_resources_and_preserves_old(tmp_path: Path, monkeypatch) -> None:
    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    layout = build_layout(config)
    try:
        protection = service.create_pre_protection(request_id)
        assert protection.protection_id
        staged = service.stage_target(request_id)
        assert staged.request_id == request_id
        plans = service.prepare_activation_plans(request_id)
        assert plans.target.plan_kind == "target" and plans.rollback.plan_kind == "rollback"
        # Add synthetic active DB sidecars after plans; switch must park them as a bundle.
        wal_path = Path(config.db_path).with_name(Path(config.db_path).name + "-wal")
        shm_path = Path(config.db_path).with_name(Path(config.db_path).name + "-shm")
        wal_path.write_bytes(b"synthetic-wal")
        shm_path.write_bytes(b"synthetic-shm")
        old_main_bytes = Path(config.db_path).read_bytes()
        original_logo = (Path(config.upload_path) / "logos" / current.logo_name).read_bytes()
        orphan = (Path(config.upload_path) / "logos" / "orphan-extra.png").read_bytes()
        protection_manifest = (
            Path(config.system_backup_root) / "recovery" / "protection" / f"{protection.protection_id}.json"
        ).read_bytes()

        outcome = service.apply_recovery(
            request_id,
            previous_admin=actor,
            target_admin_proof=proof,
        )
        assert isinstance(outcome, RecoveryOutcome)
        assert outcome.phase == "completed"
        assert outcome.direction == "target"
        # Active DB and files are the target set with declared activation transform.
        states = {
            row[0]: (row[1], row[2])
            for row in read_sqlite(
                Path(config.db_path),
                "SELECT project_id,incarnation,revision FROM project_design_state ORDER BY project_id",
            )
        }
        expected = {e.project_id: (e.incarnation, e.revision) for e in plans.target.states}
        assert set(states) == {1, 2}
        assert states == expected
        assert read_sqlite(Path(config.db_path), "SELECT COUNT(*) FROM agent_credential WHERE revoked=0")[0][0] == 0
        assert (
            read_sqlite(
                Path(config.db_path),
                "SELECT result_json FROM agent_operation WHERE id=1",
            )[0][0]
            == '{"ok":true}'
        )
        assert (Path(config.upload_path) / "logos" / source.logo_name).read_bytes() == source.logo_bytes
        assert not (Path(config.upload_path) / "logos" / "orphan-extra.png").exists()
        assert (Path(config.upload_path) / "organization-logos" / source.org_logo_name).read_bytes() == (
            source.org_logo_bytes
        )
        object_dir = Path(config.design_history_path) / "objects" / source.history_key
        assert (object_dir / "ecrf.docx").read_bytes() == source.ecrf_bytes
        assert (object_dir / "acrf.docx").read_bytes() == source.acrf_bytes
        # Old complete namespace retained (with orphan extras) and DB bundle sidecars.
        old_logos = layout.spec("logos").artifact_path("old", request_id)
        assert (old_logos / current.logo_name).read_bytes() == original_logo
        assert (old_logos / "orphan-extra.png").read_bytes() == orphan
        old_db = layout.db.artifact_path("old", request_id)
        assert old_db.read_bytes() == old_main_bytes
        assert layout.db.artifact_path("old", request_id, companion="-wal").read_bytes() == b"synthetic-wal"
        assert layout.db.artifact_path("old", request_id, companion="-shm").read_bytes() == b"synthetic-shm"
        assert not wal_path.exists() and not shm_path.exists()
        assert not layout.db.artifact_path("stage", request_id).exists()
        # Protection remains byte-identical/immutable.
        assert (
            Path(config.system_backup_root) / "recovery" / "protection" / f"{protection.protection_id}.json"
        ).read_bytes() == protection_manifest
        assert service.verify_protection_manifest(protection.protection_id, protection.manifest_sha256)
        # Intents recorded before each rename with fixed distinct step ids; max 64.
        intents = control.list_switch_intents(request_id)
        assert len(intents) >= 8
        assert len({intent.step_id for intent in intents}) == len(intents)
        assert all(intent.step_id and len(intent.step_id) == 32 for intent in intents)
        assert all(intent.matched for intent in intents)
        assert {intent.action for intent in intents} == {"park_old", "activate_staged"}
        assert [i.resource_kind for i in intents].count("database") >= 4
        # Pair, receipt, phase, owner release, generation fence.
        pair = control.list_retained_pairs().items[0]
        assert pair.state == "active" and pair.protection_id == protection.protection_id
        assert control.get_request(request_id).phase == "completed"
        assert session.provider.snapshot().counter == snapshot.counter + 1
        receipt_path = Path(config.system_backup_root) / "recovery" / "receipts" / f"{request_id}-completed.json"
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        assert receipt["format"] == "system-recovery-receipt-v1" and receipt["outcome"] == "completed"
        assert receipt_path.stat().st_size <= 16 * 1024
        events = [item.event_code for item in control.list_journal(request_id, limit=100).items]
        for event in ("protection_verified", "staged_verified", "auth_fenced", "switching", "verifying", "completed"):
            assert event in events
    finally:
        _close_case(session, control)


def test_service_rollback_on_post_fence_switch_failure(tmp_path: Path, monkeypatch) -> None:
    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    layout = build_layout(config)
    original_logo = (Path(config.upload_path) / "logos" / current.logo_name).read_bytes()
    real_rename = __import__("src.services.system_recovery_storage", fromlist=["rename_durable"]).rename_durable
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

    import src.services.system_recovery_storage as storage_module

    monkeypatch.setattr(storage_module, "rename_durable", failing_rename)
    try:
        protection = service.create_pre_protection(request_id)
        service.stage_target(request_id)
        service.prepare_activation_plans(request_id)
        outcome = service.apply_recovery(
            request_id,
            previous_admin=actor,
            target_admin_proof=proof,
        )
        assert outcome.phase == "rolled_back"
        assert outcome.direction == "rollback"
        assert failed["done"] is True
        # Marker/fence stayed advanced; generation not decremented.
        assert session.provider.snapshot().counter == snapshot.counter + 1
        assert control.get_request(request_id).phase == "rolled_back"
        # Previous DB is active, transformed by the FIXED rollback plan.
        rollback_records = control.list_activation_plans(request_id)
        by_kind = {record.plan_kind: record for record in rollback_records}
        rollback_plan = parse_activation_plan(
            (
                Path(config.system_backup_root) / "recovery" / "plans" / f"{by_kind['rollback'].plan_id}.json"
            ).read_bytes()
        )
        expected = {e.project_id: (e.incarnation, e.revision) for e in rollback_plan.states}
        states = {
            row[0]: (row[1], row[2])
            for row in read_sqlite(
                Path(config.db_path),
                "SELECT project_id,incarnation,revision FROM project_design_state ORDER BY project_id",
            )
        }
        assert states == {1: expected[1]}
        assert read_sqlite(Path(config.db_path), "SELECT COUNT(*) FROM agent_credential WHERE revoked=0")[0][0] == 0
        assert read_sqlite(Path(config.db_path), "SELECT COUNT(*) FROM project")[0][0] == 1
        assert (Path(config.upload_path) / "logos" / current.logo_name).read_bytes() == original_logo
        assert (Path(config.upload_path) / "logos" / "orphan-extra.png").exists()
        # Whole previous set active; old DB was moved back, stage artifacts remain.
        assert not layout.db.artifact_path("old", request_id).exists()
        assert layout.db.artifact_path("stage", request_id).exists()
        assert layout.spec("logos").artifact_path("stage", request_id).exists()
        attempts = control.list_attempts(request_id)
        assert len(attempts) == 1 and attempts[0].status == "verified"
        receipt_path = Path(config.system_backup_root) / "recovery" / "receipts" / f"{request_id}-rolled_back.json"
        assert json.loads(receipt_path.read_text(encoding="utf-8"))["outcome"] == "rolled_back"
        # Protection remains original pre-operation evidence (unrevoked original credential).
        assert service.verify_protection_manifest(protection.protection_id, protection.manifest_sha256)
    finally:
        _close_case(session, control)


def test_pre_fence_abort_has_no_transform_and_refuses_after_fence(tmp_path: Path, monkeypatch) -> None:
    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        service.create_pre_protection(request_id)
        service.stage_target(request_id)
        service.prepare_activation_plans(request_id)
        original_db = Path(config.db_path).read_bytes()
        original_logo = (Path(config.upload_path) / "logos" / current.logo_name).read_bytes()
        outcome = service.abort_before_switch(request_id)
        assert outcome.phase == "aborted_before_switch"
        assert outcome.direction == "pre_fence_abort"
        assert Path(config.db_path).read_bytes() == original_db
        assert (Path(config.upload_path) / "logos" / current.logo_name).read_bytes() == original_logo
        assert read_sqlite(Path(config.db_path), "SELECT COUNT(*) FROM agent_credential WHERE revoked=0")[0][0] == 1
        assert session.provider.snapshot().counter == snapshot.counter
        assert control.get_request(request_id).phase == "aborted_before_switch"
        abort_path = Path(config.system_backup_root) / "recovery" / "receipts" / f"{request_id}-aborted.json"
        assert json.loads(abort_path.read_text(encoding="utf-8"))["direction"] == "pre_fence_abort"

        # After a committed fence, abort is never allowed; rollback class applies.
        config2 = make_config(tmp_path / "app2")
        seed_business_database(config2, project_revisions={1: 5}, target_admin=False)
        source_cfg2 = make_config(tmp_path / "source2")
        source2 = seed_business_database(source_cfg2, project_revisions={1: 9, 2: 3}, target_admin=True)
        snapshot2 = initialize_installation(config2)
        directory2 = write_sealed_full_set(
            config2,
            source2,
            set_id="b" * 32,
            installation_id_override=configured_installation_id(config2),
        )
        sha2 = manifest_sha256(directory2)
        session2 = run_application(config2)
        control2 = SystemRecoveryControl(config2)
        request2 = "2" * 32
        view2, actor2, proof2 = _accept_request(
            control2, snapshot2, target_id="b" * 32, manifest_sha=sha2, request_id=request2
        )
        control2.transition_request(request2, to_phase="admission_closed")
        control2.transition_request(request2, to_phase="quiescent")
        service2 = SystemRecoveryService(
            config2,
            session=session2,
            control=control2,
            callbacks=RecoverySecurityCallbacks(
                soft_revoke_agent_credentials=_revoke_hook,
                verify_admin_readiness=_readiness_hook,
            ),
        )
        try:
            service2.create_pre_protection(request2)
            service2.stage_target(request2)
            service2.prepare_activation_plans(request2)
            session2.provider.fence(request_id=request2)
            assert control2.get_request(request2).phase == "auth_fenced"
            with pytest.raises(SystemRecoveryError):
                service2.abort_before_switch(request2)
            # Rollback class applies the fixed rollback plan and revokes credentials.
            outcome2 = service2.apply_recovery(
                request2,
                previous_admin=actor2,
                target_admin_proof=proof2,
                already_fenced=True,
            )
            assert outcome2.phase == "rolled_back"
            assert control2.get_request(request2).phase == "rolled_back"
            assert (
                read_sqlite(Path(config2.db_path), "SELECT COUNT(*) FROM agent_credential WHERE revoked=0")[0][0] == 0
            )
        finally:
            _close_case(session2, control2)
    finally:
        _close_case(session, control)


def test_resume_pre_fence_abort_closes_early_and_staged_requests_without_transform(tmp_path: Path, monkeypatch) -> None:
    # Early pre-fence request without a protection manifest still closes safely.
    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path / "early", monkeypatch
    )
    original_db = Path(config.db_path).read_bytes()
    try:
        outcome = resume_incomplete_recovery(_startup_context(config), callbacks=service._callbacks)
        assert isinstance(outcome, RecoveryResumeOutcome)
        assert outcome.completed is True and outcome.quiescent is True
        assert outcome.direction == "pre_fence_abort"
        assert control.get_request(request_id).phase == "aborted_before_switch"
        assert Path(config.db_path).read_bytes() == original_db
        assert read_sqlite(Path(config.db_path), "SELECT COUNT(*) FROM agent_credential WHERE revoked=0")[0][0] == 1
        receipt = json.loads(
            (Path(config.system_backup_root) / "recovery" / "receipts" / f"{request_id}-aborted.json").read_text(
                encoding="utf-8"
            )
        )
        assert receipt["protection_id"] is None and receipt["manifest_sha256"] is None
        events = [item.event_code for item in control.list_journal(request_id, limit=100).items]
        assert events[-1] == "aborted_before_switch"
    finally:
        _close_case(session, control)

    # A staged pre-fence request with protection still aborts without activation.
    config2, current2, source2, snapshot2, session2, control2, service2, request2, actor2, proof2 = (
        _prepare_service_case(tmp_path / "staged", monkeypatch)
    )
    try:
        protection = service2.create_pre_protection(request2)
        service2.stage_target(request2)
        service2.prepare_activation_plans(request2)
        original_logo = (Path(config2.upload_path) / "logos" / current2.logo_name).read_bytes()
        outcome2 = SystemRecoveryStartupStorage(callbacks=service2._callbacks).resume_startup(_startup_context(config2))
        assert outcome2.direction == "pre_fence_abort"
        assert control2.get_request(request2).phase == "aborted_before_switch"
        assert (Path(config2.upload_path) / "logos" / current2.logo_name).read_bytes() == original_logo
        assert (Path(config2.upload_path) / "logos" / "orphan-extra.png").exists()
        assert read_sqlite(Path(config2.db_path), "SELECT COUNT(*) FROM agent_credential WHERE revoked=0")[0][0] == 1
        assert service2.verify_protection_manifest(protection.protection_id, protection.manifest_sha256)
        receipt2 = json.loads(
            (Path(config2.system_backup_root) / "recovery" / "receipts" / f"{request2}-aborted.json").read_text(
                encoding="utf-8"
            )
        )
        assert receipt2["protection_id"] == protection.protection_id
        assert receipt2["direction"] == "pre_fence_abort"
    finally:
        _close_case(session2, control2)


def test_resume_committed_fence_before_switch_runs_fixed_rollback(tmp_path: Path, monkeypatch) -> None:
    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        protection = service.create_pre_protection(request_id)
        service.stage_target(request_id)
        plans = service.prepare_activation_plans(request_id)
        real_fence = session.provider.fence

        def crash_after_fence(*, request_id=None):
            real_fence(request_id=request_id)
            raise RuntimeError("simulated process death after fence")

        monkeypatch.setattr(session.provider, "fence", crash_after_fence)
        with pytest.raises(RuntimeError, match="simulated process death"):
            service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        assert control.get_request(request_id).phase == "auth_fenced"
        assert session.provider.snapshot().counter == snapshot.counter + 1
        # No old artifacts yet: this is the committed-fence-before-first-rename gap.
        layout = build_layout(config)
        assert not layout.db.artifact_path("old", request_id).exists()
        assert (Path(config.system_backup_root) / "recovery" / "plans" / f"switch-{request_id}.json").exists()

        outcome = resume_incomplete_recovery(_startup_context(config), callbacks=service._callbacks)
        assert outcome.direction == "rollback"
        assert outcome.detail_code == "rolled_back"
        assert control.get_request(request_id).phase == "rolled_back"
        # Fixed rollback plan was applied (never recomputed against modified DB).
        rollback_record = next(
            record for record in control.list_activation_plans(request_id) if record.plan_kind == "rollback"
        )
        rollback_plan = parse_activation_plan(
            (Path(config.system_backup_root) / "recovery" / "plans" / f"{rollback_record.plan_id}.json").read_bytes()
        )
        rollback_map = {e.project_id: (e.incarnation, e.revision) for e in rollback_plan.states}
        states = {
            row[0]: (row[1], row[2])
            for row in read_sqlite(
                Path(config.db_path),
                "SELECT project_id,incarnation,revision FROM project_design_state ORDER BY project_id",
            )
        }
        assert states[1] == rollback_map[1]
        assert 1 not in {e.project_id for e in plans.target.states if e.incarnation == rollback_map[1][0]}
        assert read_sqlite(Path(config.db_path), "SELECT COUNT(*) FROM agent_credential WHERE revoked=0")[0][0] == 0
        attempts = control.list_attempts(request_id)
        assert len(attempts) == 1 and attempts[0].status == "verified"
        pair = control.list_retained_pairs().items[0]
        assert pair.state == "active" and pair.protection_id == protection.protection_id
        receipt = json.loads(
            (Path(config.system_backup_root) / "recovery" / "receipts" / f"{request_id}-rolled_back.json").read_text(
                encoding="utf-8"
            )
        )
        assert receipt["outcome"] == "rolled_back" and receipt["direction"] == "rollback"
        assert service.verify_protection_manifest(protection.protection_id, protection.manifest_sha256)
    finally:
        _close_case(session, control)


def test_resume_after_partial_switch_restores_whole_previous_set(tmp_path: Path, monkeypatch) -> None:
    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    layout = build_layout(config)
    original_db = Path(config.db_path).read_bytes()
    original_logo = (Path(config.upload_path) / "logos" / current.logo_name).read_bytes()
    original_org = (Path(config.upload_path) / "organization-logos" / current.org_logo_name).read_bytes()
    original_history = {
        name: (Path(config.design_history_path) / "objects" / current.history_key / name).read_bytes()
        for name in ("ecrf.docx", "acrf.docx")
    }
    real_rename = __import__("src.services.system_recovery_storage", fromlist=["rename_durable"]).rename_durable
    failed = {"done": False}

    def failing_rename(source_path: Path, target_path: Path) -> None:
        if (
            not failed["done"]
            and target_path == layout.spec("history_objects").active
            and "crf-recovery-stage" in source_path.name
        ):
            failed["done"] = True
            raise OSError(5, "injected history switch EIO")
        real_rename(source_path, target_path)

    def crash_rollback(*_args, **_kwargs):
        raise RuntimeError("simulated process death instead of in-process rollback")

    import src.services.system_recovery_storage as storage_module

    monkeypatch.setattr(storage_module, "rename_durable", failing_rename)
    monkeypatch.setattr(service, "_rollback_after_fence", crash_rollback)
    try:
        protection = service.create_pre_protection(request_id)
        service.stage_target(request_id)
        service.prepare_activation_plans(request_id)
        with pytest.raises(RuntimeError, match="simulated process death"):
            service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        assert failed["done"] is True
        assert control.get_request(request_id).phase == "switching"
        # Partial switch: DB and some namespaces already moved to target/old artifacts.
        assert layout.db.artifact_path("old", request_id).exists()
        assert layout.spec("logos").artifact_path("old", request_id).exists()
        assert layout.spec("history_objects").active.exists() is False

        outcome = resume_incomplete_recovery(_startup_context(config), callbacks=service._callbacks)
        assert outcome.direction == "rollback"
        assert outcome.detail_code == "rolled_back"
        assert control.get_request(request_id).phase == "rolled_back"
        # Whole previous set restored; old artifacts moved back, target never served.
        assert not layout.db.artifact_path("old", request_id).exists()
        assert not layout.spec("logos").artifact_path("old", request_id).exists()
        assert not layout.spec("organization_logos").artifact_path("old", request_id).exists()
        assert not layout.spec("history_objects").artifact_path("old", request_id).exists()
        assert (Path(config.upload_path) / "logos" / current.logo_name).read_bytes() == original_logo
        assert (Path(config.upload_path) / "logos" / "orphan-extra.png").exists()
        assert (Path(config.upload_path) / "organization-logos" / current.org_logo_name).read_bytes() == original_org
        for name, expected in original_history.items():
            assert (Path(config.design_history_path) / "objects" / current.history_key / name).read_bytes() == expected
        # Previous DB restored, then intentionally transformed only by rollback plan.
        rollback_record = next(
            record for record in control.list_activation_plans(request_id) if record.plan_kind == "rollback"
        )
        rollback_plan = parse_activation_plan(
            (Path(config.system_backup_root) / "recovery" / "plans" / f"{rollback_record.plan_id}.json").read_bytes()
        )
        rollback_map = {e.project_id: (e.incarnation, e.revision) for e in rollback_plan.states}
        states = {
            row[0]: (row[1], row[2])
            for row in read_sqlite(
                Path(config.db_path),
                "SELECT project_id,incarnation,revision FROM project_design_state ORDER BY project_id",
            )
        }
        assert states == {1: rollback_map[1]}
        assert Path(config.db_path).read_bytes() != original_db
        assert read_sqlite(Path(config.db_path), "SELECT COUNT(*) FROM agent_credential WHERE revoked=0")[0][0] == 0
        assert read_sqlite(Path(config.db_path), "SELECT COUNT(*) FROM project")[0][0] == 1
        attempts = control.list_attempts(request_id)
        assert len(attempts) == 1 and attempts[0].status == "verified"
        receipt = json.loads(
            (Path(config.system_backup_root) / "recovery" / "receipts" / f"{request_id}-rolled_back.json").read_text(
                encoding="utf-8"
            )
        )
        assert receipt["outcome"] == "rolled_back"
        assert service.verify_protection_manifest(protection.protection_id, protection.manifest_sha256)
    finally:
        _close_case(session, control)


def test_resume_attempts_cap_at_two_across_boots_then_stay_blocked(tmp_path: Path, monkeypatch) -> None:
    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        service.create_pre_protection(request_id)
        service.stage_target(request_id)
        service.prepare_activation_plans(request_id)
        real_fence = session.provider.fence

        def crash_after_fence(*, request_id=None):
            real_fence(request_id=request_id)
            raise RuntimeError("simulated process death after fence")

        monkeypatch.setattr(session.provider, "fence", crash_after_fence)
        with pytest.raises(RuntimeError):
            service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        assert control.get_request(request_id).phase == "auth_fenced"

        calls = {"count": 0}

        def failing_transform(*_args, **_kwargs):
            calls["count"] += 1
            raise RuntimeError("injected rollback transform failure")

        monkeypatch.setattr(recovery_service_module, "apply_fixed_activation_plan", failing_transform)
        with pytest.raises(SystemRecoveryError):
            resume_incomplete_recovery(_startup_context(config), callbacks=service._callbacks)
        request = control.get_request(request_id)
        assert request.phase == "rolling_back" and request.outcome == "rollback_pending_restart"
        attempts = control.list_attempts(request_id)
        assert len(attempts) == 1 and attempts[0].status == "failed"
        # Same process may not immediately consume a second attempt.
        with pytest.raises(SystemRecoveryError) as exc_info:
            resume_incomplete_recovery(_startup_context(config), callbacks=service._callbacks)
        assert exc_info.value.code == SYSTEM_RECOVERY_RESTART_REQUIRED
        assert len(control.list_attempts(request_id)) == 1

        # Second boot consumes the final automatic attempt, fails, and blocks.
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "b" * 32)
        with pytest.raises(SystemRecoveryError):
            resume_incomplete_recovery(
                _startup_context(config),
                callbacks=service._callbacks,
                process_instance_id="b" * 32,
            )
        request = control.get_request(request_id)
        assert request.phase == "blocked" and request.outcome == "blocked"
        attempts = control.list_attempts(request_id)
        assert len(attempts) == 2 and all(a.status == "failed" for a in attempts)
        assert calls["count"] == 2

        # A third boot performs no physical work and never resets attempts.
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "c" * 32)
        with pytest.raises(SystemRecoveryError) as exc_info2:
            resume_incomplete_recovery(
                _startup_context(config),
                callbacks=service._callbacks,
                process_instance_id="c" * 32,
            )
        assert exc_info2.value.code == SYSTEM_RECOVERY_BLOCKED
        assert calls["count"] == 2
        assert len(control.list_attempts(request_id)) == 2
        assert control.get_request(request_id).phase == "blocked"
    finally:
        _close_case(session, control)


def test_service_rejects_invalid_callbacks_actors_proofs_and_phase_order(tmp_path: Path, monkeypatch) -> None:
    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        callbacks = service._callbacks
        with pytest.raises(SystemRecoveryError):
            SystemRecoveryService(config, session=session, control=control, callbacks="bad")
        bad_callbacks = RecoverySecurityCallbacks(
            soft_revoke_agent_credentials=None,  # type: ignore[arg-type]
            verify_admin_readiness=_readiness_hook,
        )
        with pytest.raises(SystemRecoveryError):
            SystemRecoveryService(config, session=session, control=control, callbacks=bad_callbacks)

        class BlockedSession:
            mode = "blocked"
            provider = session.provider

        with pytest.raises(SystemRecoveryError):
            SystemRecoveryService(config, session=BlockedSession(), control=control, callbacks=callbacks)
        with pytest.raises(SystemRecoveryError):
            service.create_pre_protection("bad")
        with pytest.raises(SystemRecoveryError):
            service.abort_before_switch("bad")
        with pytest.raises(SystemRecoveryError):
            service.stage_target(request_id)
        with pytest.raises(SystemRecoveryError):
            service.prepare_activation_plans(request_id)
        wrong_actor = RecoveryActor(
            user_id=99,
            username=actor.username,
            auth_version=actor.auth_version,
            generation=actor.generation,
        )
        with pytest.raises(SystemRecoveryError):
            service.apply_recovery(request_id, previous_admin=wrong_actor, target_admin_proof=proof)
        with pytest.raises(SystemRecoveryError):
            service.apply_recovery(
                request_id,
                previous_admin="bad",  # type: ignore[arg-type]
                target_admin_proof=proof,
            )
        with pytest.raises(SystemRecoveryError):
            service.apply_recovery(
                request_id,
                previous_admin=actor,
                target_admin_proof="bad",  # type: ignore[arg-type]
            )
        wrong_proof = TargetAdminProof(
            target_user_id=9,
            target_username=proof.target_username,
            verified_at=proof.verified_at,
        )
        with pytest.raises(SystemRecoveryError):
            service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=wrong_proof)
        with pytest.raises(SystemRecoveryError):
            service.verify_protection_manifest("bad", "0" * 64)

        protection = service.create_pre_protection(request_id)
        with pytest.raises(SystemRecoveryError):
            service.create_pre_protection(request_id)
        fresh = SystemRecoveryService(config, session=session, control=control, callbacks=callbacks)
        # New instance has no cache: manifest is read and reverified from disk.
        assert fresh.verify_protection_manifest(protection.protection_id, protection.manifest_sha256)
        with pytest.raises(SystemRecoveryError):
            fresh.verify_protection_manifest(protection.protection_id, "0" * 64)
    finally:
        _close_case(session, control)


def test_create_protection_preflights_device_floor_before_any_allocation(tmp_path: Path, monkeypatch) -> None:
    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        original_events = [item.event_code for item in control.list_journal(request_id, limit=100).items]
        monkeypatch.setattr(recovery_service_module, "directory_free_bytes", lambda _path: 0)
        with pytest.raises(SystemRecoveryError):
            service.create_pre_protection(request_id)
        assert control.get_request(request_id).phase == "quiescent"
        events = [item.event_code for item in control.list_journal(request_id, limit=100).items]
        assert events == original_events and "protection_started" not in events
        protection_dir = Path(config.system_backup_root) / "recovery" / "protection"
        assert not protection_dir.exists() or not list(protection_dir.iterdir())
        assert session.provider.snapshot().generation == snapshot.generation
    finally:
        _close_case(session, control)


def test_should_complete_fixed_rename_step_after_failed_attempt_without_rewriting_history(
    tmp_path: Path, monkeypatch
) -> None:
    import src.services.system_recovery_storage as storage_module

    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        service.create_pre_protection(request_id)
        service.stage_target(request_id)
        service.prepare_activation_plans(request_id)
        session.provider.fence(request_id=request_id)
        control.transition_request(request_id, to_phase="switching")
        first = control.begin_rollback_attempt(request_id)
        original = tmp_path / "synthetic-old.bin"
        destination = tmp_path / "synthetic-active.bin"
        original.write_bytes(b"owned-old-namespace-identity")
        original.chmod(0o600)
        real_rename = storage_module.rename_durable

        def fail_once(src, dst):
            raise OSError(5, "synthetic rename I/O fault")

        monkeypatch.setattr(storage_module, "rename_durable", fail_once)
        with pytest.raises(SystemRecoveryError):
            service._journal_rename(
                request_id,
                "database",
                "restore_old",
                original,
                destination,
                label="synthetic-main-restore-old",
            )
        failed = control.list_switch_intents(request_id)
        assert len(failed) == 1 and failed[0].result_code == "failed"
        failed_seq = failed[0].intent_seq
        control.fail_rollback_attempt(request_id, first.attempt_no, detail_code="rollback_failed")
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "b" * 32)
        control.begin_rollback_attempt(request_id)
        monkeypatch.setattr(storage_module, "rename_durable", real_rename)
        service._journal_rename(
            request_id,
            "database",
            "restore_old",
            original,
            destination,
            label="synthetic-main-restore-old",
        )
        assert destination.read_bytes() == b"owned-old-namespace-identity"
        intents = control.list_switch_intents(request_id)
        assert len(intents) == 2
        assert intents[0].intent_seq == failed_seq and intents[0].result_code == "failed"
        assert intents[1].result_code == "verified" and intents[1].matched
        assert intents[1].step_id != intents[0].step_id
        # Re-running the same completed step in the same attempt is a no-op.
        service._journal_rename(
            request_id,
            "database",
            "restore_old",
            original,
            destination,
            label="synthetic-main-restore-old",
        )
        assert len(control.list_switch_intents(request_id)) == 2
    finally:
        _close_case(session, control)


def test_should_rollback_in_process_when_finalization_registration_or_receipt_fails(
    tmp_path: Path, monkeypatch
) -> None:
    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    real_transition = control.transition_request

    def fail_target_complete(rid, *, to_phase):
        if to_phase == "completed":
            raise SystemRecoveryError("SYSTEM_RECOVERY_BUSY", "synthetic completion write fault", 409)
        return real_transition(rid, to_phase=to_phase)

    try:
        service.create_pre_protection(request_id)
        service.stage_target(request_id)
        service.prepare_activation_plans(request_id)
        monkeypatch.setattr(control, "transition_request", fail_target_complete)
        result = service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        assert result.phase == "rolled_back"
        assert control.get_request(request_id).phase == "rolled_back"
        receipt = json.loads(
            (Path(config.system_backup_root) / "recovery" / "receipts" / f"{request_id}-rolled_back.json").read_text(
                encoding="utf-8"
            )
        )
        assert receipt["authority"] == "authoritative" and receipt["control_phase"] == "rolled_back"
        completed_receipt = Path(config.system_backup_root) / "recovery" / "receipts" / f"{request_id}-completed.json"
        if completed_receipt.exists():
            tentative = json.loads(completed_receipt.read_text(encoding="utf-8"))
            assert tentative["authority"] == "tentative"
            assert tentative["control_phase"] == "verifying"
    finally:
        _close_case(session, control)

    # Receipt write failure after readiness triggers the same verified rollback.
    config2, current2, source2, snapshot2, session2, control2, service2, request2, actor2, proof2 = (
        _prepare_service_case(tmp_path / "receipt", monkeypatch)
    )
    real_write_receipt = service2._write_receipt

    def failing_completed_receipt(*args, **kwargs):
        if kwargs.get("outcome") == "completed":
            raise SystemRecoveryError("SYSTEM_RECOVERY_STORAGE_INVALID", "synthetic receipt fault", 500)
        return real_write_receipt(*args, **kwargs)

    try:
        service2.create_pre_protection(request2)
        service2.stage_target(request2)
        service2.prepare_activation_plans(request2)
        monkeypatch.setattr(service2, "_write_receipt", failing_completed_receipt)
        outcome = service2.apply_recovery(request2, previous_admin=actor2, target_admin_proof=proof2)
        assert outcome.phase == "rolled_back"
        assert control2.get_request(request2).phase == "rolled_back"
    finally:
        _close_case(session2, control2)

    # Pair activation failure after target readiness also rolls back in process.
    config3, current3, source3, snapshot3, session3, control3, service3, request3, actor3, proof3 = (
        _prepare_service_case(tmp_path / "pair", monkeypatch)
    )
    real_activate = control3.activate_retained_pair
    pair_faults = {"active": False}

    def failing_activate(pair_id, *, protection_id, old_generation_id):
        if not pair_faults["active"]:
            pair_faults["active"] = True
            raise SystemRecoveryError("SYSTEM_RECOVERY_BUSY", "synthetic pair activation fault", 409)
        return real_activate(pair_id, protection_id=protection_id, old_generation_id=old_generation_id)

    try:
        service3.create_pre_protection(request3)
        service3.stage_target(request3)
        service3.prepare_activation_plans(request3)
        monkeypatch.setattr(control3, "activate_retained_pair", failing_activate)
        outcome3 = service3.apply_recovery(request3, previous_admin=actor3, target_admin_proof=proof3)
        assert outcome3.phase == "rolled_back"
        assert control3.get_request(request3).phase == "rolled_back"
    finally:
        _close_case(session3, control3)


def test_should_lookup_completed_action_when_completion_response_is_unknown(tmp_path: Path, monkeypatch) -> None:
    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    real_transition = control.transition_request

    def commit_then_unknown(rid, *, to_phase):
        result = real_transition(rid, to_phase=to_phase)
        if to_phase == "completed":
            raise SystemRecoveryError("SYSTEM_RECOVERY_OUTCOME_UNKNOWN", "synthetic response loss", 500)
        return result

    try:
        service.create_pre_protection(request_id)
        service.stage_target(request_id)
        service.prepare_activation_plans(request_id)
        monkeypatch.setattr(control, "transition_request", commit_then_unknown)
        outcome = service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        assert outcome.phase == "completed"
        assert control.get_request(request_id).phase == "completed"
        # The durable completed action is never undone by a second attempt.
        attempts = control.list_attempts(request_id)
        assert attempts == ()
        receipt = json.loads(
            (Path(config.system_backup_root) / "recovery" / "receipts" / f"{request_id}-completed.json").read_text(
                encoding="utf-8"
            )
        )
        assert receipt["authority"] == "authoritative" and receipt["control_phase"] == "completed"
        assert receipt["outcome"] == "completed"
    finally:
        _close_case(session, control)


def test_resume_after_rollback_commit_with_consumed_wal_companions_converges(tmp_path: Path, monkeypatch) -> None:
    import sqlite3

    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        protection = service.create_pre_protection(request_id)
        service.stage_target(request_id)
        plans = service.prepare_activation_plans(request_id)
        # Build a real WAL/SHM bundle for the active old DB before fencing.
        active_db = Path(config.db_path)
        import shutil

        writer = sqlite3.connect(str(active_db), isolation_level=None)
        try:
            writer.execute("PRAGMA journal_mode=WAL")
            writer.execute("PRAGMA wal_autocheckpoint=0")
            writer.execute("UPDATE project SET version='1.0' WHERE id=1")
            wal = Path(str(active_db) + "-wal")
            shm = Path(str(active_db) + "-shm")
            assert wal.exists() and shm.exists()
            shutil.copy2(wal, tmp_path / "old-wal.copy")
            shutil.copy2(shm, tmp_path / "old-shm.copy")
        finally:
            writer.close()
        # Recreate pristine sidecar bytes (same content as the old bundle).
        shutil.copy2(tmp_path / "old-wal.copy", wal)
        shutil.copy2(tmp_path / "old-shm.copy", shm)

        real_apply = recovery_service_module.apply_fixed_activation_plan
        calls = {"n": 0}

        def commit_then_fail_after_rollback_activation(database_path, plan, hook, *, expected_plan_sha256):
            result = real_apply(database_path, plan, hook, expected_plan_sha256=expected_plan_sha256)
            if plan.plan_kind == "rollback" and calls["n"] == 0:
                calls["n"] += 1
                # Reopen transformed DB read-write like the next readiness/SQLite
                # lifecycle would, checkpointing/consuming old sidecars.
                probe = sqlite3.connect(str(database_path))
                try:
                    probe.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                finally:
                    probe.close()
                raise RuntimeError("simulated crash after rollback activation COMMIT")
            return result

        monkeypatch.setattr(
            recovery_service_module,
            "apply_fixed_activation_plan",
            commit_then_fail_after_rollback_activation,
        )
        real_fence = session.provider.fence

        def crash_after_fence(*, request_id=None):
            real_fence(request_id=request_id)
            raise RuntimeError("simulated process death after fence")

        monkeypatch.setattr(session.provider, "fence", crash_after_fence)
        with pytest.raises(RuntimeError, match="simulated process death"):
            service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        assert control.get_request(request_id).phase == "auth_fenced"
        with pytest.raises(SystemRecoveryError):
            resume_incomplete_recovery(_startup_context(config), callbacks=service._callbacks)
        assert control.get_request(request_id).phase == "rolling_back"
        attempts = control.list_attempts(request_id)
        assert len(attempts) == 1 and attempts[0].status == "failed"
        # Second boot resumes the fixed rollback plan and converges.
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "b" * 32)
        monkeypatch.setattr(
            recovery_service_module,
            "apply_fixed_activation_plan",
            real_apply,
        )
        outcome = resume_incomplete_recovery(
            _startup_context(config),
            callbacks=service._callbacks,
            process_instance_id="b" * 32,
        )
        assert outcome.direction == "rollback"
        assert control.get_request(request_id).phase == "rolled_back"
        states = {
            row[0]: (row[1], row[2])
            for row in read_sqlite(
                Path(config.db_path),
                "SELECT project_id,incarnation,revision FROM project_design_state ORDER BY project_id",
            )
        }
        expected = {e.project_id: (e.incarnation, e.revision) for e in plans.rollback.states}
        assert states == {1: expected[1]}
        assert read_sqlite(Path(config.db_path), "SELECT COUNT(*) FROM agent_credential WHERE revoked=0")[0][0] == 0
        attempts = control.list_attempts(request_id)
        assert len(attempts) == 2 and attempts[-1].status == "verified"
        assert service.verify_protection_manifest(protection.protection_id, protection.manifest_sha256)
    finally:
        _close_case(session, control)


def test_should_propagate_stop_and_deadline_through_public_phase_paths(tmp_path: Path, monkeypatch) -> None:
    import time

    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        # A stopped worker refuses at public phase entry instead of continuing.
        service._stop = lambda: True
        with pytest.raises(SystemRecoveryError):
            service.create_pre_protection(request_id)
        service._stop = None
        descriptor = service.create_pre_protection(request_id)
        assert descriptor.protection_id
        service._stop = lambda: True
        with pytest.raises(SystemRecoveryError):
            service.stage_target(request_id)
        with pytest.raises(SystemRecoveryError):
            service.verify_protection_manifest(descriptor.protection_id, descriptor.manifest_sha256)
        service._stop = None
        service.stage_target(request_id)
        service.prepare_activation_plans(request_id)
        # A clock that advances past the phase deadline refuses without switching.
        ticks = {"n": 0}

        def advancing_clock() -> float:
            ticks["n"] += 1
            return time.monotonic() + ticks["n"] * 10**6

        service._clock = advancing_clock
        with pytest.raises(SystemRecoveryError):
            service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        assert control.get_request(request_id).phase == "staged_verified"
        assert session.provider.snapshot().counter == snapshot.counter
    finally:
        _close_case(session, control)


def test_fresh_service_instance_reloads_protection_stage_and_plans_from_disk(tmp_path: Path, monkeypatch) -> None:
    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        service.create_pre_protection(request_id)
        service.stage_target(request_id)
        service.prepare_activation_plans(request_id)
        # A brand-new service instance has no in-memory caches; every step must
        # revalidate protection/stage/plans from durable evidence.
        fresh = SystemRecoveryService(
            config,
            session=session,
            control=control,
            callbacks=service._callbacks,
        )
        assert fresh.verify_protection_manifest(
            service._protections[request_id][0].protection_id,
            service._protections[request_id][0].manifest_sha256,
        )
        pair = fresh.prepare_activation_plans(request_id)
        assert pair.target.plan_kind == "target" and pair.rollback.plan_kind == "rollback"
        fresh._pre_trees.pop(request_id, None)
        outcome = fresh.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        assert outcome.phase == "completed"
        assert control.get_request(request_id).phase == "completed"
    finally:
        _close_case(session, control)


def test_reconcile_prior_step_refuses_ambiguous_or_unproven_states(tmp_path: Path, monkeypatch) -> None:
    import src.services.system_recovery_storage as storage_module

    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        service.create_pre_protection(request_id)
        service.stage_target(request_id)
        service.prepare_activation_plans(request_id)
        session.provider.fence(request_id=request_id)
        control.transition_request(request_id, to_phase="switching")
        first = control.begin_rollback_attempt(request_id)
        source_path = tmp_path / "reconcile-source.bin"
        target_path = tmp_path / "reconcile-target.bin"
        with pytest.raises(SystemRecoveryError):
            service._journal_rename(
                request_id, "database", "restore_old", source_path, target_path, label="reconcile-missing"
            )
        source_path.write_bytes(b"source")
        target_path.write_bytes(b"target")
        with pytest.raises(SystemRecoveryError):
            service._journal_rename(
                request_id, "database", "restore_old", source_path, target_path, label="reconcile-both"
            )
        target_path.unlink()
        target_path.write_bytes(b"moved-by-unknown")
        with pytest.raises(SystemRecoveryError):
            service._journal_rename(
                request_id, "database", "restore_old", source_path, target_path, label="reconcile-unproven"
            )
        target_path.unlink()
        real_rename = storage_module.rename_durable

        def fail_once(src, dst):
            raise OSError(5, "synthetic rename I/O fault")

        monkeypatch.setattr(storage_module, "rename_durable", fail_once)
        with pytest.raises(SystemRecoveryError):
            service._journal_rename(
                request_id, "database", "restore_old", source_path, target_path, label="reconcile-retry"
            )
        monkeypatch.setattr(storage_module, "rename_durable", real_rename)
        # Same attempt cannot implicitly retry a step recorded as failed.
        with pytest.raises(SystemRecoveryError):
            service._journal_rename(
                request_id, "database", "restore_old", source_path, target_path, label="reconcile-retry"
            )
        # Resource moved outside the journal: unproven target identity refuses.
        real_rename(source_path, target_path)
        with pytest.raises(SystemRecoveryError):
            service._journal_rename(
                request_id, "database", "restore_old", source_path, target_path, label="reconcile-retry"
            )
        control.fail_rollback_attempt(request_id, first.attempt_no, detail_code="rollback_failed")
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "b" * 32)
        control.begin_rollback_attempt(request_id)
        # A pending intent matching the actual target identity is completed by
        # verifying the recorded expected identity rather than renaming again.
        source_identity_path = tmp_path / "pending-source.bin"
        pending_target = tmp_path / "pending-target.bin"
        source_identity_path.write_bytes(b"pending-identity")
        expected_identity = storage_module.path_identity(source_identity_path)
        pending = control.record_switch_intent(
            request_id,
            resource_kind="database",
            action="restore_old",
            expected_identity_sha256=expected_identity,
            step_id=recovery_service_module._step_id(request_id, "reconcile-pending", 2),
        )
        real_rename(source_identity_path, pending_target)
        service._journal_rename(
            request_id,
            "database",
            "restore_old",
            source_identity_path,
            pending_target,
            label="reconcile-pending",
        )
        completed = next(
            item for item in control.list_switch_intents(request_id) if item.intent_seq == pending.intent_seq
        )
        assert completed.result_code == "verified" and completed.matched
    finally:
        _close_case(session, control)


def test_abort_before_switch_clears_prepared_fence_and_refuses_stale_states(tmp_path: Path, monkeypatch) -> None:
    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        service.create_pre_protection(request_id)
        service.stage_target(request_id)
        service.prepare_activation_plans(request_id)
        prepared = control.prepare_generation_fence(request_id=request_id)
        assert prepared.counter == snapshot.counter + 1
        outcome = service.abort_before_switch(request_id)
        assert outcome.phase == "aborted_before_switch"
        assert control.get_request(request_id).phase == "aborted_before_switch"
        receipt = json.loads(
            (Path(config.system_backup_root) / "recovery" / "receipts" / f"{request_id}-aborted.json").read_text(
                encoding="utf-8"
            )
        )
        assert receipt["authority"] == "authoritative"
        assert receipt["control_phase"] == "aborted_before_switch"
        # Terminal abort refuses a second abort.
        with pytest.raises(SystemRecoveryError):
            service.abort_before_switch(request_id)
    finally:
        _close_case(session, control)

    # Marker advanced to prepared counter: abort must refuse and stay fenced.
    config2, current2, source2, snapshot2, session2, control2, service2, request2, actor2, proof2 = (
        _prepare_service_case(tmp_path / "advanced", monkeypatch)
    )
    try:
        service2.create_pre_protection(request2)
        service2.stage_target(request2)
        service2.prepare_activation_plans(request2)
        session2.provider.fence(request_id=request2)
        with pytest.raises(SystemRecoveryError):
            service2.abort_before_switch(request2)
        assert control2.get_request(request2).phase == "auth_fenced"
    finally:
        _close_case(session2, control2)


def test_resume_refuses_missing_or_invalid_switch_sidecar_and_pre_fence_artifacts(tmp_path: Path, monkeypatch) -> None:
    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    layout = build_layout(config)
    try:
        service.create_pre_protection(request_id)
        service.stage_target(request_id)
        service.prepare_activation_plans(request_id)
        # Pre-fence resume refuses when old switch artifacts already exist.
        old_db = layout.db.artifact_path("old", request_id)
        old_db.write_bytes(b"synthetic-old")
        with pytest.raises(SystemRecoveryError):
            resume_incomplete_recovery(_startup_context(config), callbacks=service._callbacks)
        old_db.unlink()
        real_fence = session.provider.fence

        def crash_after_fence(*, request_id=None):
            real_fence(request_id=request_id)
            raise RuntimeError("simulated process death after fence")

        monkeypatch.setattr(session.provider, "fence", crash_after_fence)
        with pytest.raises(RuntimeError):
            service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        assert control.get_request(request_id).phase == "auth_fenced"
        sidecar = Path(config.system_backup_root) / "recovery" / "plans" / f"switch-{request_id}.json"
        original = sidecar.read_bytes()
        sidecar.write_bytes(b"not-json")
        with pytest.raises(SystemRecoveryError) as invalid:
            resume_incomplete_recovery(_startup_context(config), callbacks=service._callbacks)
        assert invalid.value.code == SYSTEM_RECOVERY_BLOCKED
        sidecar.write_bytes(original)
        sidecar.unlink()
        with pytest.raises(SystemRecoveryError) as missing:
            resume_incomplete_recovery(_startup_context(config), callbacks=service._callbacks)
        assert missing.value.code == SYSTEM_RECOVERY_BLOCKED
        sidecar.write_bytes(original)
    finally:
        _close_case(session, control)


def test_second_rollback_attempt_failure_blocks_and_keeps_evidence(tmp_path: Path, monkeypatch) -> None:
    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        protection = service.create_pre_protection(request_id)
        service.stage_target(request_id)
        service.prepare_activation_plans(request_id)
        real_fence = session.provider.fence

        def crash_after_fence(*, request_id=None):
            real_fence(request_id=request_id)
            raise RuntimeError("simulated process death after fence")

        monkeypatch.setattr(session.provider, "fence", crash_after_fence)
        with pytest.raises(RuntimeError):
            service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        monkeypatch.setattr(
            recovery_service_module,
            "apply_fixed_activation_plan",
            lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("injected rollback transform failure")),
        )
        with pytest.raises(SystemRecoveryError):
            resume_incomplete_recovery(_startup_context(config), callbacks=service._callbacks)
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "b" * 32)
        with pytest.raises(SystemRecoveryError):
            resume_incomplete_recovery(
                _startup_context(config),
                callbacks=service._callbacks,
                process_instance_id="b" * 32,
            )
        request = control.get_request(request_id)
        assert request.phase == "blocked" and request.outcome == "blocked"
        attempts = control.list_attempts(request_id)
        assert len(attempts) == 2 and all(item.status == "failed" for item in attempts)
        # Evidence and protection are retained on terminal blocked.
        assert service.verify_protection_manifest(protection.protection_id, protection.manifest_sha256)
        assert layout_has_evidence(config, request_id)
        # Third boot refuses without another attempt or reset.
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "c" * 32)
        with pytest.raises(SystemRecoveryError) as third:
            resume_incomplete_recovery(
                _startup_context(config),
                callbacks=service._callbacks,
                process_instance_id="c" * 32,
            )
        assert third.value.code == SYSTEM_RECOVERY_BLOCKED
        assert len(control.list_attempts(request_id)) == 2
    finally:
        _close_case(session, control)


def layout_has_evidence(config, request_id: str) -> bool:
    layout = build_layout(config)
    protection_root = Path(config.system_backup_root) / "recovery" / "protection"
    return layout.db.artifact_path("old", request_id).exists() or any(protection_root.iterdir())


def test_resume_converges_after_complete_rollback_attempt_fault(tmp_path: Path, monkeypatch) -> None:
    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        protection = service.create_pre_protection(request_id)
        service.stage_target(request_id)
        plans = service.prepare_activation_plans(request_id)
        real_fence = session.provider.fence

        def crash_after_fence(*, request_id=None):
            real_fence(request_id=request_id)
            raise RuntimeError("simulated process death after fence")

        monkeypatch.setattr(session.provider, "fence", crash_after_fence)
        with pytest.raises(RuntimeError):
            service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        real_complete = SystemRecoveryControl.complete_rollback_attempt

        def fail_complete(self, *args, **kwargs):
            raise SystemRecoveryError("SYSTEM_RECOVERY_BUSY", "synthetic complete attempt fault", 409)

        monkeypatch.setattr(SystemRecoveryControl, "complete_rollback_attempt", fail_complete)
        with pytest.raises(SystemRecoveryError):
            resume_incomplete_recovery(_startup_context(config), callbacks=service._callbacks)
        assert control.get_request(request_id).phase == "rolling_back"
        attempts = control.list_attempts(request_id)
        assert len(attempts) == 1 and attempts[0].status == "failed"
        # The transformed DB must not be re-transformed; replay converges.
        monkeypatch.setattr(SystemRecoveryControl, "complete_rollback_attempt", real_complete)
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "b" * 32)
        outcome = resume_incomplete_recovery(
            _startup_context(config),
            callbacks=service._callbacks,
            process_instance_id="b" * 32,
        )
        assert outcome.direction == "rollback"
        assert control.get_request(request_id).phase == "rolled_back"
        states = {
            row[0]: (row[1], row[2])
            for row in read_sqlite(
                Path(config.db_path),
                "SELECT project_id,incarnation,revision FROM project_design_state ORDER BY project_id",
            )
        }
        expected = {e.project_id: (e.incarnation, e.revision) for e in plans.rollback.states}
        assert states == {1: expected[1]}
        assert read_sqlite(Path(config.db_path), "SELECT COUNT(*) FROM agent_credential WHERE revoked=0")[0][0] == 0
        assert control.get_request(request_id).phase == "rolled_back"
        assert service.verify_protection_manifest(protection.protection_id, protection.manifest_sha256)
    finally:
        _close_case(session, control)


def test_repeated_cycle_and_tampered_sidecars_fail_closed(tmp_path: Path, monkeypatch) -> None:
    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        protection = service.create_pre_protection(request_id)
        service.stage_target(request_id)
        pair = service.prepare_activation_plans(request_id)
        # A fresh instance with a tampered plan sidecar refuses before switch.
        plans_dir = Path(config.system_backup_root) / "recovery" / "plans"
        plan_path = plans_dir / f"{pair.target.plan_id}.json"
        original = plan_path.read_bytes()
        plan_path.write_bytes(original + b" ")
        fresh = SystemRecoveryService(config, session=session, control=control, callbacks=service._callbacks)
        with pytest.raises(SystemRecoveryError):
            fresh.prepare_activation_plans(request_id)
        plan_path.write_bytes(original)
        # Tampered switch sidecar is refused on resume.
        service._pre_trees.pop(request_id, None)
        previous = service._pre_trees_for(request_id, build_layout(config))
        service._write_switch_plan(request_id, build_layout(config), previous, snapshot.generation)
        switch_path = plans_dir / f"switch-{request_id}.json"
        switch_original = switch_path.read_bytes()
        document = json.loads(switch_original.decode("utf-8"))
        document["namespaces"]["logos"]["digest"] = "0" * 64
        switch_path.write_bytes(canonical_bytes(document))
        with pytest.raises(SystemRecoveryError):
            service._write_switch_plan(request_id, build_layout(config), previous, snapshot.generation)
        switch_path.write_bytes(switch_original)
        # Activation intent sidecar mismatch is refused.
        service._write_activation_intent(request_id, pair.target, pair.target_record, snapshot.generation)
        intent_path = plans_dir / f"intent-{request_id}-target.json"
        intent_original = intent_path.read_bytes()
        intent_path.write_bytes(intent_original.replace(b'"target"', b'"rollback"'))
        with pytest.raises(SystemRecoveryError):
            service._write_activation_intent(request_id, pair.target, pair.target_record, snapshot.generation)
        intent_path.write_bytes(intent_original)
        assert service.verify_protection_manifest(protection.protection_id, protection.manifest_sha256)
    finally:
        _close_case(session, control)


def test_authoritative_receipt_reader_distinguishes_state_and_refuses_mismatch(tmp_path: Path, monkeypatch) -> None:
    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        service.create_pre_protection(request_id)
        service.stage_target(request_id)
        service.prepare_activation_plans(request_id)
        # Staged pre-fence is not a terminal outcome.
        assert service.read_authoritative_receipt(request_id) is None
        outcome = service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        assert outcome.phase == "completed"
        receipt = service.read_authoritative_receipt(
            request_id,
            expected_outcome="completed",
            expected_direction="target",
            expected_generation=outcome.generation,
        )
        assert receipt is not None
        assert receipt["authority"] == "authoritative"
        assert receipt["control_phase"] == "completed"
        with pytest.raises(SystemRecoveryError):
            service.read_authoritative_receipt(request_id, expected_outcome="rolled_back")
        with pytest.raises(SystemRecoveryError):
            service.read_authoritative_receipt(request_id, expected_direction="rollback")
        with pytest.raises(SystemRecoveryError):
            service.read_authoritative_receipt(request_id, expected_generation="0" * 64)
        # Tampered receipt is refused by format/canonical/hash checks.
        path = Path(config.system_backup_root) / "recovery" / "receipts" / f"{request_id}-completed.json"
        original = path.read_bytes()
        path.write_bytes(original + b" ")
        with pytest.raises(SystemRecoveryError):
            service.read_authoritative_receipt(request_id)
        path.write_bytes(original)
        # Missing receipt is refused by terminal hash consistency.
        path.unlink()
        with pytest.raises(SystemRecoveryError):
            service.read_authoritative_receipt(request_id)
    finally:
        _close_case(session, control)


def test_actual_d1_soft_revoke_hook_applies_in_target_and_rollback_transactions(tmp_path: Path, monkeypatch) -> None:
    from src.services.system_recovery_auth import soft_revoke_agent_credentials

    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    callbacks = RecoverySecurityCallbacks(
        soft_revoke_agent_credentials=soft_revoke_agent_credentials,
        verify_admin_readiness=_readiness_hook,
    )
    d_service = SystemRecoveryService(config, session=session, control=control, callbacks=callbacks)
    try:
        d_service.create_pre_protection(request_id)
        d_service.stage_target(request_id)
        d_service.prepare_activation_plans(request_id)
        real_fence = session.provider.fence

        def crash_after_fence(*, request_id=None):
            real_fence(request_id=request_id)
            raise RuntimeError("simulated process death after fence")

        monkeypatch.setattr(session.provider, "fence", crash_after_fence)
        with pytest.raises(RuntimeError):
            d_service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        assert control.get_request(request_id).phase == "auth_fenced"

        def crash_after_commit(database_path, plan, hook, *, expected_plan_sha256):
            # Run the real transaction path with the actual D hook, then lose
            # the process before readiness/receipt.
            apply_fixed_activation_plan(database_path, plan, hook, expected_plan_sha256=expected_plan_sha256)
            raise RuntimeError("simulated crash after activation commit")

        monkeypatch.setattr(recovery_service_module, "apply_fixed_activation_plan", crash_after_commit)
        with pytest.raises(SystemRecoveryError):
            resume_incomplete_recovery(_startup_context(config), callbacks=callbacks)
        # Rollback transform with the real D hook committed inside one SQLite
        # transaction: states match the fixed rollback plan and credentials are revoked.
        states = {
            row[0]: (row[1], row[2])
            for row in read_sqlite(
                Path(config.db_path), "SELECT project_id,incarnation,revision FROM project_design_state"
            )
        }
        assert set(states) == {1}
        assert read_sqlite(Path(config.db_path), "SELECT COUNT(*) FROM agent_credential WHERE revoked=1")[0][0] == 1
        assert read_sqlite(Path(config.db_path), "SELECT COUNT(*) FROM agent_operation")[0][0] == 1
        assert (
            read_sqlite(Path(config.db_path), "SELECT result_json FROM agent_operation WHERE id=1")[0][0]
            == '{"ok":true}'
        )
        assert control.get_request(request_id).phase == "rolling_back"
        del service
    finally:
        _close_case(session, control)


def _ready_service_case(tmp_path: Path, monkeypatch):
    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    service.create_pre_protection(request_id)
    service.stage_target(request_id)
    service.prepare_activation_plans(request_id)
    return config, snapshot, session, control, service, request_id, actor, proof


def test_should_reject_future_manifest_and_fabricated_caller_for_cached_or_fresh_service(
    tmp_path: Path, monkeypatch
) -> None:
    import hashlib
    from dataclasses import replace

    from src.services.system_recovery_protection import load_protection

    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        descriptor = service._protection_for_request(request_id)[0]
        manifest = Path(config.system_backup_root) / "recovery" / "protection" / f"{descriptor.protection_id}.json"
        original = manifest.read_bytes()
        document = json.loads(original.decode("utf-8"))
        document["provenance"]["counter"] = snapshot.counter + 5
        document["provenance"]["generation"] = "e" * 64 if snapshot.generation != "e" * 64 else "f" * 64
        raw = canonical_bytes(document)
        manifest.write_bytes(raw)
        with pytest.raises(SystemRecoveryError):
            service._protection_for_request(request_id)
        fresh = SystemRecoveryService(config, session=session, control=control, callbacks=service._callbacks)
        with pytest.raises(SystemRecoveryError):
            fresh.verify_protection_manifest(descriptor.protection_id, hashlib.sha256(raw).hexdigest())
        manifest.write_bytes(original)
        future = replace(
            snapshot,
            counter=snapshot.counter + 1,
            generation=("e" * 64 if snapshot.generation != "e" * 64 else "f" * 64),
        )
        with pytest.raises(SystemRecoveryError):
            load_protection(config, descriptor.protection_id, descriptor.manifest_sha256, snapshot=future)
        assert manifest.read_bytes() == original
    finally:
        _close_case(session, control)


def test_resume_prepared_marker_advance_completes_fence_without_resetting_anchor(tmp_path: Path, monkeypatch) -> None:
    from src.services.system_recovery_generation import _write_marker
    from src.services.system_recovery_types import InstallationMarker

    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        layout = build_layout(config)
        previous = service._pre_trees_for(request_id, layout)
        service._write_switch_plan(request_id, layout, previous, snapshot.generation)
        prepared = control.prepare_generation_fence(request_id=request_id)
        _write_marker(
            config,
            InstallationMarker(
                installation_id=prepared.installation_id,
                control_id=prepared.control_id,
                fence_counter=prepared.counter,
            ),
            replace=True,
        )
        outcome = resume_incomplete_recovery(_startup_context(config), callbacks=service._callbacks)
        assert outcome.direction == "rollback"
        assert control.get_request(request_id).phase == "rolled_back"
        from src.services.system_recovery_protection import current_trusted_snapshot

        active = current_trusted_snapshot(config)
        assert active.counter == snapshot.counter + 1
        assert active.generation == prepared.generation
        assert active.generation != snapshot.generation
    finally:
        _close_case(session, control)


def test_resume_refuses_manifest_pre_generation_mismatch_and_tampered_plan_sidecar(tmp_path: Path, monkeypatch) -> None:
    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        descriptor = service._protection_for_request(request_id)[0]
        manifest = Path(config.system_backup_root) / "recovery" / "protection" / f"{descriptor.protection_id}.json"
        original = manifest.read_bytes()
        document = json.loads(original.decode("utf-8"))
        document["provenance"]["generation"] = "f" * 64 if snapshot.generation != "f" * 64 else "e" * 64
        manifest.write_bytes(canonical_bytes(document))
        with pytest.raises(SystemRecoveryError) as mismatch:
            resume_incomplete_recovery(_startup_context(config), callbacks=service._callbacks)
        assert mismatch.value.code == SYSTEM_RECOVERY_BLOCKED
        assert control.get_request(request_id).phase == "staged_verified"
        manifest.write_bytes(original)
    finally:
        _close_case(session, control)

    config2, snapshot2, session2, control2, service2, request2, actor2, proof2 = _ready_service_case(
        tmp_path / "plans", monkeypatch
    )
    try:
        real_fence = session2.provider.fence

        def crash_after_fence(*, request_id=None):
            real_fence(request_id=request_id)
            raise RuntimeError("simulated process death after fence")

        monkeypatch.setattr(session2.provider, "fence", crash_after_fence)
        with pytest.raises(RuntimeError):
            service2.apply_recovery(request2, previous_admin=actor2, target_admin_proof=proof2)
        monkeypatch.setattr(session2.provider, "fence", real_fence)
        records = control2.list_activation_plans(request2)
        target_record = next(record for record in records if record.plan_kind == "target")
        sidecar = Path(config2.system_backup_root) / "recovery" / "plans" / f"{target_record.plan_id}.json"
        sidecar_original = sidecar.read_bytes()
        sidecar.write_bytes(sidecar_original + b" ")
        with pytest.raises(SystemRecoveryError):
            resume_incomplete_recovery(_startup_context(config2), callbacks=service2._callbacks)
        assert control2.get_request(request2).phase == "auth_fenced"
        sidecar.write_bytes(sidecar_original)
    finally:
        _close_case(session2, control2)


def test_receipt_fields_bind_independently_and_reader_projects_tentative_read_only(tmp_path: Path, monkeypatch) -> None:
    import copy
    import hashlib

    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        outcome = service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        assert outcome.phase == "completed"
        path = Path(config.system_backup_root) / "recovery" / "receipts" / f"{request_id}-completed.json"
        original = path.read_bytes()
        base = json.loads(original.decode("utf-8"))
        fresh = SystemRecoveryService(config, session=session, control=control, callbacks=service._callbacks)

        def alternate(value: str, width: int) -> str:
            return ("f" if value != "f" * width else "e") * width

        mutations = [
            lambda d: d.__setitem__("plan_sha256", alternate(d["plan_sha256"], 64)),
            lambda d: d.__setitem__("state_digest", alternate(d["state_digest"], 64)),
            lambda d: d.__setitem__("binding_digest", alternate(d["binding_digest"], 64)),
            lambda d: d.__setitem__("generation", alternate(d["generation"], 64)),
            lambda d: d.__setitem__("manifest_sha256", alternate(d["manifest_sha256"], 64)),
            lambda d: d.__setitem__("protection_id", alternate(d["protection_id"], 32)),
            lambda d: d.__setitem__("direction", "rollback"),
            lambda d: d.__setitem__("outcome", "rolled_back"),
            lambda d: d.__setitem__("rollback_attempt", 1),
            lambda d: d.__setitem__("authority", "other"),
            lambda d: d.__setitem__("control_phase", "verifying"),
            lambda d: d.__setitem__("created_at", ""),
            lambda d: d.__setitem__("format", "unknown"),
            lambda d: d.__setitem__("extra", "x"),
            lambda d: d.pop("state_digest"),
        ]
        for mutate in mutations:
            document = copy.deepcopy(base)
            mutate(document)
            path.write_bytes(canonical_bytes(document))
            with pytest.raises(SystemRecoveryError):
                fresh.read_authoritative_receipt(request_id)
        path.write_bytes(original)
        tentative = copy.deepcopy(base)
        tentative["authority"] = "tentative"
        tentative["control_phase"] = "verifying"
        tentative_raw = canonical_bytes(tentative)
        path.write_bytes(tentative_raw)
        projection = fresh.read_authoritative_receipt(request_id)
        assert projection is not None
        assert projection["authority"] == "authoritative"
        assert projection["control_phase"] == "completed"
        assert projection["created_at"] == base["created_at"]
        assert hashlib.sha256(canonical_bytes(projection)).hexdigest() == hashlib.sha256(original).hexdigest()
        assert path.read_bytes() == tentative_raw
        wrong_phase = copy.deepcopy(tentative)
        wrong_phase["control_phase"] = "quiescent"
        path.write_bytes(canonical_bytes(wrong_phase))
        with pytest.raises(SystemRecoveryError):
            fresh.read_authoritative_receipt(request_id)
        path.write_bytes(original)
        records = control.list_activation_plans(request_id)
        target_record = next(record for record in records if record.plan_kind == "target")
        sidecar = Path(config.system_backup_root) / "recovery" / "plans" / f"{target_record.plan_id}.json"
        sidecar_original = sidecar.read_bytes()
        sidecar.write_bytes(sidecar_original + b" ")
        with pytest.raises(SystemRecoveryError):
            service.read_authoritative_receipt(request_id)
        sidecar.write_bytes(sidecar_original)
        with monkeypatch.context() as context_patch:
            context_patch.setattr(control, "list_activation_plans", lambda *args, **kwargs: [])
            with pytest.raises(SystemRecoveryError):
                fresh.read_authoritative_receipt(request_id)
    finally:
        _close_case(session, control)


def test_rolled_back_receipt_publication_fault_projection_and_attempt_binding(tmp_path: Path, monkeypatch) -> None:
    import hashlib

    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    real_write = recovery_service_module.write_atomic_file

    def fault_authority(path, payload, *args, **kwargs):
        if Path(path).name == request_id + "-rolled_back.json":
            document = json.loads(payload)
            if document.get("authority") == "authoritative":
                raise OSError(5, "synthetic rollback receipt publication fault")
        return real_write(path, payload, *args, **kwargs)

    try:
        session.provider.fence(request_id=request_id)
        monkeypatch.setattr(recovery_service_module, "write_atomic_file", fault_authority)
        outcome = service.apply_recovery(
            request_id, previous_admin=actor, target_admin_proof=proof, already_fenced=True
        )
        assert outcome.phase == "rolled_back" and outcome.receipt_sha256 is None
        assert control.get_request(request_id).phase == "rolled_back"
        path = Path(config.system_backup_root) / "recovery" / "receipts" / f"{request_id}-rolled_back.json"
        tentative_bytes = path.read_bytes()
        tentative = json.loads(tentative_bytes.decode("utf-8"))
        assert tentative["authority"] == "tentative" and tentative["control_phase"] == "rolling_back"
        monkeypatch.setattr(recovery_service_module, "write_atomic_file", real_write)
        fresh = SystemRecoveryService(config, session=session, control=control, callbacks=service._callbacks)
        projection = fresh.read_authoritative_receipt(request_id)
        assert projection is not None
        assert projection["authority"] == "authoritative" and projection["control_phase"] == "rolled_back"
        assert projection["rollback_attempt"] == 1
        projected_sha = hashlib.sha256(canonical_bytes(projection)).hexdigest()
        assert path.read_bytes() == tentative_bytes
        published = fresh._publish_terminal_best_effort(request_id)
        assert published == projected_sha
        assert hashlib.sha256(path.read_bytes()).hexdigest() == projected_sha
        stale = dict(projection)
        stale["authority"] = "tentative"
        stale["control_phase"] = "rolling_back"
        stale["rollback_attempt"] = 2
        path.write_bytes(canonical_bytes(stale))
        with pytest.raises(SystemRecoveryError):
            fresh.read_authoritative_receipt(request_id)
        with monkeypatch.context() as context_patch:
            context_patch.setattr(control, "list_attempts", lambda *args, **kwargs: ())
            with pytest.raises(SystemRecoveryError):
                fresh.read_authoritative_receipt(request_id)
    finally:
        _close_case(session, control)


def test_historical_terminal_receipt_remains_readable_after_later_unbound_fence(tmp_path: Path, monkeypatch) -> None:
    from src.services.system_recovery_generation import _write_marker
    from src.services.system_recovery_types import InstallationMarker

    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        outcome = service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        assert outcome.phase == "completed"
        path = Path(config.system_backup_root) / "recovery" / "receipts" / f"{request_id}-completed.json"
        original = path.read_bytes()
        evidence = control.get_request_fence(request_id)
        assert evidence is not None
        assert evidence.request_id == request_id
        assert evidence.pre_counter == snapshot.counter
        assert evidence.pre_generation == snapshot.generation
        assert evidence.post_counter == snapshot.counter + 1
        assert evidence.post_generation == outcome.generation
        assert evidence.post_generation != evidence.pre_generation
        assert json.loads(original.decode("utf-8"))["generation"] == evidence.post_generation
        prepared = control.prepare_generation_fence()
        _write_marker(
            config,
            InstallationMarker(
                installation_id=prepared.installation_id,
                control_id=prepared.control_id,
                fence_counter=prepared.counter,
            ),
            replace=True,
        )
        later = control.complete_generation_fence(
            expected_counter=prepared.counter, expected_generation=prepared.generation
        )
        assert later.counter == snapshot.counter + 2
        assert later.generation != evidence.post_generation
        assert control.get_request_fence(request_id) == evidence
        fresh = SystemRecoveryService(config, session=session, control=control, callbacks=service._callbacks)
        projection = fresh.read_authoritative_receipt(request_id)
        assert projection is not None
        assert projection["authority"] == "authoritative"
        assert projection["control_phase"] == "completed"
        assert projection["generation"] == evidence.post_generation
        assert canonical_bytes(projection) == original
        assert path.read_bytes() == original
    finally:
        _close_case(session, control)


def test_bundle_rollback_parks_every_target_companion_suffix(tmp_path: Path, monkeypatch) -> None:
    # An active companion with no recorded move intent is unexplained evidence:
    # rollback must refuse and preserve it rather than park it beside the target.
    for suffix in ("-wal", "-shm", "-journal"):
        config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(
            tmp_path / suffix[1:], monkeypatch
        )
        try:
            layout = build_layout(config)
            original_db = layout.db.active.read_bytes()
            previous = service._pre_trees_for(request_id, layout)
            session.provider.fence(request_id=request_id)
            control.transition_request(request_id, to_phase="switching")
            service._switch_resources(request_id, layout)
            target_db = layout.db.active.read_bytes()
            companion = Path(str(layout.db.active) + suffix)
            payload = f"synthetic-target{suffix}".encode("utf-8")
            companion.write_bytes(payload)
            companion.chmod(0o600)
            attempt = control.begin_rollback_attempt(request_id)
            with pytest.raises(SystemRecoveryError):
                service._restore_previous_resources(request_id, layout, previous, attempt_no=attempt.attempt_no)
            assert companion.read_bytes() == payload
            assert layout.db.active.read_bytes() == target_db
            assert layout.db.artifact_path("old", request_id).read_bytes() == original_db
            assert not layout.db.artifact_path("stage", request_id).exists()
            assert not layout.db.artifact_path("stage", request_id, companion=suffix).exists()
        finally:
            _close_case(session, control)


def test_bundle_rollback_refuses_ambiguous_collision_before_restoring_previous_main(
    tmp_path: Path, monkeypatch
) -> None:
    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        layout = build_layout(config)
        original_db = layout.db.active.read_bytes()
        previous = service._pre_trees_for(request_id, layout)
        session.provider.fence(request_id=request_id)
        control.transition_request(request_id, to_phase="switching")
        service._switch_resources(request_id, layout)
        target_db = layout.db.active.read_bytes()
        target_wal = Path(str(layout.db.active) + "-wal")
        target_wal.write_bytes(b"synthetic-target-wal")
        target_wal.chmod(0o600)
        collision = layout.db.artifact_path("stage", request_id, companion="-wal")
        collision.write_bytes(b"synthetic-collision")
        collision.chmod(0o600)
        attempt = control.begin_rollback_attempt(request_id)
        with pytest.raises(SystemRecoveryError):
            service._restore_previous_resources(request_id, layout, previous, attempt_no=attempt.attempt_no)
        assert layout.db.artifact_path("old", request_id).exists()
        assert layout.db.active.read_bytes() == target_db
        assert target_wal.read_bytes() == b"synthetic-target-wal"
        assert collision.read_bytes() == b"synthetic-collision"
        assert layout.db.active.read_bytes() != original_db
    finally:
        _close_case(session, control)


def test_bundle_rollback_reconciles_rename_before_result_and_allows_next_attempt(tmp_path: Path, monkeypatch) -> None:
    import src.services.system_recovery_storage as storage_module

    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        layout = build_layout(config)
        original_db = layout.db.active.read_bytes()
        previous = service._pre_trees_for(request_id, layout)
        session.provider.fence(request_id=request_id)
        control.transition_request(request_id, to_phase="switching")
        real_rename = storage_module.rename_durable
        called = {"n": 0}

        def rename_then_fail(source, destination):
            real_rename(source, destination)
            if Path(source) == layout.db.active and Path(destination) == layout.db.artifact_path("old", request_id):
                called["n"] += 1
                raise OSError(5, "synthetic rename result loss")
            return None

        monkeypatch.setattr(storage_module, "rename_durable", rename_then_fail)
        with pytest.raises(SystemRecoveryError):
            service._switch_resources(request_id, layout)
        assert called["n"] == 1
        old_db = layout.db.artifact_path("old", request_id)
        assert old_db.exists() and not layout.db.active.exists()
        monkeypatch.setattr(storage_module, "rename_durable", real_rename)
        with pytest.raises(SystemRecoveryError):
            service._restore_previous_resources(request_id, layout, previous, attempt_no=0)
        assert old_db.exists() and not layout.db.active.exists()
        attempt = control.begin_rollback_attempt(request_id)
        service._restore_previous_resources(request_id, layout, previous, attempt_no=attempt.attempt_no)
        assert layout.db.active.read_bytes() == original_db
        assert not old_db.exists()
    finally:
        _close_case(session, control)


def test_attempt_lookup_errors_propagate_instead_of_falling_back_to_zero(tmp_path: Path, monkeypatch) -> None:
    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:

        def failing_attempts(_request_id):
            raise RuntimeError("synthetic attempt lookup fault")

        monkeypatch.setattr(control, "list_attempts", failing_attempts)
        with pytest.raises(RuntimeError, match="synthetic attempt lookup fault"):
            service._attempt_no(request_id)
        source = tmp_path / "source.bin"
        target = tmp_path / "target.bin"
        source.write_bytes(b"source")
        with pytest.raises(RuntimeError, match="synthetic attempt lookup fault"):
            service._journal_rename(
                request_id, "database", "restore_old", source, target, label="propagate-attempt-fault"
            )
        assert source.exists() and not target.exists()
    finally:
        _close_case(session, control)


def test_rollback_intent_labels_stay_within_11_switch_plus_14_per_attempt_contract(tmp_path: Path, monkeypatch) -> None:
    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        layout = build_layout(config)
        for suffix in ("-wal", "-shm", "-journal"):
            path = Path(str(layout.db.active) + suffix)
            path.write_bytes(f"previous{suffix}".encode("utf-8"))
            path.chmod(0o600)
        previous = service._pre_trees_for(request_id, layout)
        session.provider.fence(request_id=request_id)
        control.transition_request(request_id, to_phase="switching")
        service._switch_resources(request_id, layout)
        attempt = control.begin_rollback_attempt(request_id)
        service._restore_previous_resources(request_id, layout, previous, attempt_no=attempt.attempt_no)
        kinds = ("logos", "organization_logos", "history_objects")
        switch_labels = [
            "db-main-park",
            "dbwal-park",
            "dbshm-park",
            "dbjournal-park",
            "db-main-activate",
        ]
        for kind in kinds:
            switch_labels.extend([f"{kind}-park", f"{kind}-activate"])
        rollback_labels = [
            "db-main-restore-staged",
            "db-wal-restore-staged",
            "db-shm-restore-staged",
            "db-journal-restore-staged",
            "db-main-restore-old",
            "db-wal-restore-old",
            "db-shm-restore-old",
            "db-journal-restore-old",
        ]
        for kind in kinds:
            rollback_labels.extend([f"{kind}-restore-staged", f"{kind}-restore-old"])
        assert len(switch_labels) <= 11 and len(rollback_labels) == 14
        intents = control.list_switch_intents(request_id)
        switch_ids = {recovery_service_module._step_id(request_id, label, 0) for label in switch_labels}
        rollback_ids = {recovery_service_module._step_id(request_id, label, 1) for label in rollback_labels}
        observed = {item.step_id for item in intents}
        assert observed.issubset(switch_ids | rollback_ids)
        assert len(observed & rollback_ids) <= 14
        assert len([item for item in intents if item.step_id in rollback_ids]) <= 14
        assert len(intents) <= 39
    finally:
        _close_case(session, control)


def test_verify_previous_dirs_has_no_blanket_rollback_lineage_companion_exemption(tmp_path: Path, monkeypatch) -> None:
    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        layout = build_layout(config)
        previous = service._pre_trees_for(request_id, layout)
        pair = service._load_plan_pair(request_id)
        baseline = {suffix for suffix in ("-wal", "-shm", "-journal") if Path(str(layout.db.active) + suffix).exists()}
        extra = Path(str(layout.db.active) + "-wal")
        extra.write_bytes(b"synthetic-unplanned-wal")
        extra.chmod(0o600)
        with pytest.raises(SystemRecoveryError):
            service._verify_previous_dirs(layout, previous, lineage="rollback", rollback_plan=pair.rollback)
        with pytest.raises(SystemRecoveryError):
            service._verify_previous_dirs(layout, previous, lineage="pre", rollback_plan=pair.rollback)
        for suffix in ("-wal", "-shm", "-journal"):
            if suffix not in baseline:
                candidate = Path(str(layout.db.active) + suffix)
                if candidate.exists():
                    candidate.unlink()
        service._verify_previous_dirs(layout, previous, lineage="pre", rollback_plan=pair.rollback)
    finally:
        _close_case(session, control)


def _switched_case(tmp_path: Path, monkeypatch, name: str = "case"):
    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(
        tmp_path / name, monkeypatch
    )
    layout = build_layout(config)
    original_db = layout.db.active.read_bytes()
    previous = service._pre_trees_for(request_id, layout)
    session.provider.fence(request_id=request_id)
    control.transition_request(request_id, to_phase="switching")
    service._switch_resources(request_id, layout)
    return (
        config,
        snapshot,
        session,
        control,
        service,
        request_id,
        actor,
        proof,
        layout,
        previous,
        original_db,
    )


def test_should_refuse_unproven_target_companion_before_pre_restore_moves_and_preserve_evidence(
    tmp_path: Path, monkeypatch
) -> None:
    for suffix in ("-wal", "-shm", "-journal"):
        config, snapshot, session, control, service, request_id, actor, proof, layout, previous, original_db = (
            _switched_case(tmp_path, monkeypatch, suffix[1:])
        )
        try:
            target_db = layout.db.active.read_bytes()
            companion = Path(str(layout.db.active) + suffix)
            payload = f"synthetic-unproven{suffix}".encode("utf-8")
            companion.write_bytes(payload)
            companion.chmod(0o600)
            intents_before = len(control.list_switch_intents(request_id))
            attempt = control.begin_rollback_attempt(request_id)
            with pytest.raises(SystemRecoveryError):
                service._restore_previous_resources(request_id, layout, previous, attempt_no=attempt.attempt_no)
            assert layout.db.artifact_path("old", request_id).read_bytes() == original_db
            assert layout.db.active.read_bytes() == target_db
            assert companion.read_bytes() == payload
            assert not layout.db.artifact_path("stage", request_id).exists()
            assert not layout.db.artifact_path("stage", request_id, companion=suffix).exists()
            assert len(control.list_switch_intents(request_id)) == intents_before
            assert control.get_request(request_id).phase == "rolling_back"
        finally:
            _close_case(session, control)


def test_should_refuse_unproven_companion_after_previous_main_restored_and_keep_stage_evidence(
    tmp_path: Path, monkeypatch
) -> None:
    config, snapshot, session, control, service, request_id, actor, proof, layout, previous, original_db = (
        _switched_case(tmp_path, monkeypatch)
    )
    try:
        first = control.begin_rollback_attempt(request_id)
        service._restore_previous_resources(request_id, layout, previous, attempt_no=first.attempt_no)
        assert layout.db.active.read_bytes() == original_db
        staged_main = layout.db.artifact_path("stage", request_id)
        staged_bytes = staged_main.read_bytes()
        sentinel = Path(str(layout.db.active) + "-wal")
        sentinel.write_bytes(b"synthetic-unproven-post-restore")
        sentinel.chmod(0o600)
        control.fail_rollback_attempt(request_id, first.attempt_no, detail_code="rollback_failed")
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "b" * 32)
        second = control.begin_rollback_attempt(request_id)
        intents_before = len(control.list_switch_intents(request_id))
        with pytest.raises(SystemRecoveryError):
            service._restore_previous_resources(request_id, layout, previous, attempt_no=second.attempt_no)
        assert staged_main.read_bytes() == staged_bytes
        assert sentinel.read_bytes() == b"synthetic-unproven-post-restore"
        assert not layout.db.artifact_path("stage", request_id, companion="-wal").exists()
        assert len(control.list_switch_intents(request_id)) == intents_before
        assert control.get_request(request_id).phase == "rolling_back"
    finally:
        _close_case(session, control)


def test_should_not_self_attest_unproven_companion_across_attempts(tmp_path: Path, monkeypatch) -> None:
    config, snapshot, session, control, service, request_id, actor, proof, layout, previous, original_db = (
        _switched_case(tmp_path, monkeypatch)
    )
    try:
        target_db = layout.db.active.read_bytes()
        sentinel = Path(str(layout.db.active) + "-wal")
        sentinel.write_bytes(b"synthetic-unproven-self-attest")
        sentinel.chmod(0o600)
        first = control.begin_rollback_attempt(request_id)
        with pytest.raises(SystemRecoveryError):
            service._restore_previous_resources(request_id, layout, previous, attempt_no=first.attempt_no)
        assert not any(item.action == "restore_staged" for item in control.list_switch_intents(request_id))
        control.fail_rollback_attempt(request_id, first.attempt_no, detail_code="rollback_failed")
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "b" * 32)
        second = control.begin_rollback_attempt(request_id)
        with pytest.raises(SystemRecoveryError):
            service._restore_previous_resources(request_id, layout, previous, attempt_no=second.attempt_no)
        assert not any(item.action == "restore_staged" for item in control.list_switch_intents(request_id))
        assert sentinel.read_bytes() == b"synthetic-unproven-self-attest"
        assert layout.db.active.read_bytes() == target_db
        assert layout.db.artifact_path("old", request_id).read_bytes() == original_db
        assert not layout.db.artifact_path("stage", request_id).exists()
    finally:
        _close_case(session, control)


def test_should_refuse_invalid_or_mismatched_target_companion_provenance(tmp_path: Path, monkeypatch) -> None:
    from src.services.system_recovery_storage import path_identity

    for variant in ("wrong_request", "wrong_role", "wrong_resource", "wrong_identity", "replaced_identity"):
        config, snapshot, session, control, service, request_id, actor, proof, layout, previous, original_db = (
            _switched_case(tmp_path, monkeypatch, variant)
        )
        try:
            target_db = layout.db.active.read_bytes()
            companion = Path(str(layout.db.active) + "-wal")
            payload = b"synthetic-provenance-check"
            companion.write_bytes(payload)
            companion.chmod(0o600)
            identity = path_identity(companion)
            label = "db-wal-restore-staged"
            step = recovery_service_module._step_id(request_id, label, 0)
            action = "restore_staged"
            kind = "database"
            expected = identity
            if variant == "wrong_request":
                step = recovery_service_module._step_id("2" * 32, label, 0)
            elif variant == "wrong_role":
                action = "restore_old"
            elif variant == "wrong_resource":
                kind = "logos"
            elif variant == "wrong_identity":
                expected = "f" * 64 if identity != "f" * 64 else "e" * 64
            else:
                control.record_switch_intent(
                    request_id,
                    resource_kind="database",
                    action="restore_staged",
                    expected_identity_sha256=identity,
                    step_id=step,
                )
                replaced = b"synthetic-replaced-same-path-bytes"
                companion.write_bytes(replaced)
                companion.chmod(0o600)
                assert path_identity(companion) != identity
                payload = replaced
            if variant != "replaced_identity":
                control.record_switch_intent(
                    request_id,
                    resource_kind=kind,
                    action=action,
                    expected_identity_sha256=expected,
                    step_id=step,
                )
            intents_before = len(control.list_switch_intents(request_id))
            attempt = control.begin_rollback_attempt(request_id)
            with pytest.raises(SystemRecoveryError):
                service._restore_previous_resources(request_id, layout, previous, attempt_no=attempt.attempt_no)
            assert companion.read_bytes() == payload
            assert layout.db.active.read_bytes() == target_db
            assert layout.db.artifact_path("old", request_id).read_bytes() == original_db
            assert not layout.db.artifact_path("stage", request_id).exists()
            assert not layout.db.artifact_path("stage", request_id, companion="-wal").exists()
            assert len(control.list_switch_intents(request_id)) == intents_before
        finally:
            _close_case(session, control)


def test_should_allow_recorded_pending_target_companion_move_replay(tmp_path: Path, monkeypatch) -> None:
    from src.services.system_recovery_storage import path_identity

    config, snapshot, session, control, service, request_id, actor, proof, layout, previous, original_db = (
        _switched_case(tmp_path, monkeypatch)
    )
    try:
        companion = Path(str(layout.db.active) + "-wal")
        payload = b"synthetic-pending-companion"
        companion.write_bytes(payload)
        companion.chmod(0o600)
        identity = path_identity(companion)
        label = "db-wal-restore-staged"
        attempt = control.begin_rollback_attempt(request_id)
        step_id = recovery_service_module._step_id(request_id, label, attempt.attempt_no)
        control.record_switch_intent(
            request_id,
            resource_kind="database",
            action="restore_staged",
            expected_identity_sha256=identity,
            step_id=step_id,
        )
        service._restore_previous_resources(request_id, layout, previous, attempt_no=attempt.attempt_no)
        staged = layout.db.artifact_path("stage", request_id, companion="-wal")
        assert staged.read_bytes() == payload
        assert not companion.exists()
        assert layout.db.active.read_bytes() == original_db
        intents = [item for item in control.list_switch_intents(request_id) if item.step_id == step_id]
        assert len(intents) == 1 and intents[0].result_code == "verified" and intents[0].matched
    finally:
        _close_case(session, control)


def test_should_allow_recorded_failed_target_companion_move_replay_next_attempt(tmp_path: Path, monkeypatch) -> None:
    from src.services import system_recovery_storage as storage_module
    from src.services.system_recovery_storage import path_identity

    config, snapshot, session, control, service, request_id, actor, proof, layout, previous, original_db = (
        _switched_case(tmp_path, monkeypatch)
    )
    try:
        companion = Path(str(layout.db.active) + "-wal")
        staged = layout.db.artifact_path("stage", request_id, companion="-wal")
        payload = b"synthetic-failed-companion"
        companion.write_bytes(payload)
        companion.chmod(0o600)
        real_rename = storage_module.rename_durable

        def fail_companion_move(source, destination):
            if Path(source) == companion and Path(destination) == staged:
                raise OSError(5, "synthetic companion rename fault")
            return real_rename(source, destination)

        monkeypatch.setattr(storage_module, "rename_durable", fail_companion_move)
        first = control.begin_rollback_attempt(request_id)
        label = "db-wal-restore-staged"
        failed_id = recovery_service_module._step_id(request_id, label, first.attempt_no)
        control.record_switch_intent(
            request_id,
            resource_kind="database",
            action="restore_staged",
            expected_identity_sha256=path_identity(companion),
            step_id=failed_id,
        )
        with pytest.raises(SystemRecoveryError):
            service._restore_previous_resources(request_id, layout, previous, attempt_no=first.attempt_no)
        failed_row = next(item for item in control.list_switch_intents(request_id) if item.step_id == failed_id)
        assert failed_row.result_code == "failed"
        control.fail_rollback_attempt(request_id, first.attempt_no, detail_code="rollback_failed")
        monkeypatch.setattr(storage_module, "rename_durable", real_rename)
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "b" * 32)
        second = control.begin_rollback_attempt(request_id)
        service._restore_previous_resources(request_id, layout, previous, attempt_no=second.attempt_no)
        assert staged.read_bytes() == payload
        assert not companion.exists()
        assert layout.db.active.read_bytes() == original_db
        assert not layout.db.artifact_path("old", request_id).exists()
        rows = control.list_switch_intents(request_id)
        assert next(item for item in rows if item.step_id == failed_id).result_code == "failed"
        verified_id = recovery_service_module._step_id(request_id, label, second.attempt_no)
        verified = next(item for item in rows if item.step_id == verified_id)
        assert verified.result_code == "verified" and verified.matched
    finally:
        _close_case(session, control)


def test_should_allow_recorded_verified_target_companion_target_replay(tmp_path: Path, monkeypatch) -> None:
    from src.services import system_recovery_storage as storage_module
    from src.services.system_recovery_storage import path_identity

    config, snapshot, session, control, service, request_id, actor, proof, layout, previous, original_db = (
        _switched_case(tmp_path, monkeypatch)
    )
    try:
        companion = Path(str(layout.db.active) + "-wal")
        staged = layout.db.artifact_path("stage", request_id, companion="-wal")
        payload = b"synthetic-verified-target-companion"
        companion.write_bytes(payload)
        companion.chmod(0o600)
        old_db = layout.db.artifact_path("old", request_id)
        real_rename = storage_module.rename_durable

        def fail_restore_old_main(source, destination):
            if Path(source) == old_db and Path(destination) == layout.db.active:
                raise OSError(5, "synthetic restore-old main fault")
            return real_rename(source, destination)

        monkeypatch.setattr(storage_module, "rename_durable", fail_restore_old_main)
        first = control.begin_rollback_attempt(request_id)
        control.record_switch_intent(
            request_id,
            resource_kind="database",
            action="restore_staged",
            expected_identity_sha256=path_identity(companion),
            step_id=recovery_service_module._step_id(request_id, "db-wal-restore-staged", first.attempt_no),
        )
        with pytest.raises(SystemRecoveryError):
            service._restore_previous_resources(request_id, layout, previous, attempt_no=first.attempt_no)
        assert staged.read_bytes() == payload
        control.fail_rollback_attempt(request_id, first.attempt_no, detail_code="rollback_failed")
        monkeypatch.setattr(storage_module, "rename_durable", real_rename)
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "b" * 32)
        second = control.begin_rollback_attempt(request_id)
        service._restore_previous_resources(request_id, layout, previous, attempt_no=second.attempt_no)
        assert staged.read_bytes() == payload
        assert not companion.exists()
        assert layout.db.active.read_bytes() == original_db
        assert not old_db.exists()
    finally:
        _close_case(session, control)


def test_should_allow_recorded_failed_target_companion_target_replay(tmp_path: Path, monkeypatch) -> None:
    from src.services import system_recovery_storage as storage_module
    from src.services.system_recovery_storage import path_identity

    config, snapshot, session, control, service, request_id, actor, proof, layout, previous, original_db = (
        _switched_case(tmp_path, monkeypatch)
    )
    try:
        companion = Path(str(layout.db.active) + "-wal")
        staged = layout.db.artifact_path("stage", request_id, companion="-wal")
        payload = b"synthetic-failed-target-companion"
        companion.write_bytes(payload)
        companion.chmod(0o600)
        identity = path_identity(companion)
        label = "db-wal-restore-staged"
        first = control.begin_rollback_attempt(request_id)
        step_id = recovery_service_module._step_id(request_id, label, first.attempt_no)
        intent = control.record_switch_intent(
            request_id,
            resource_kind="database",
            action="restore_staged",
            expected_identity_sha256=identity,
            step_id=step_id,
        )
        control.complete_switch_intent(
            request_id,
            intent.intent_seq,
            actual_identity_sha256=identity,
            verified=False,
        )
        storage_module.rename_durable(companion, staged)
        control.fail_rollback_attempt(request_id, first.attempt_no, detail_code="rollback_failed")
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "b" * 32)
        second = control.begin_rollback_attempt(request_id)
        service._restore_previous_resources(request_id, layout, previous, attempt_no=second.attempt_no)
        assert staged.read_bytes() == payload
        assert not companion.exists()
        assert layout.db.active.read_bytes() == original_db
        assert not layout.db.artifact_path("old", request_id).exists()
        rows = control.list_switch_intents(request_id)
        assert next(item for item in rows if item.step_id == step_id).result_code == "failed"
        new_id = recovery_service_module._step_id(request_id, label, second.attempt_no)
        assert next(item for item in rows if item.step_id == new_id).result_code == "verified"
    finally:
        _close_case(session, control)


def test_should_restore_recorded_previous_companion_across_second_rollback_attempt(tmp_path: Path, monkeypatch) -> None:
    from src.services import system_recovery_storage as storage_module

    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        layout = build_layout(config)
        original_companions = {}
        for suffix in ("-wal", "-shm", "-journal"):
            path = Path(str(layout.db.active) + suffix)
            payload = f"previous{suffix}".encode("utf-8")
            path.write_bytes(payload)
            path.chmod(0o600)
            original_companions[suffix] = payload
        original_db = layout.db.active.read_bytes()
        previous = service._pre_trees_for(request_id, layout)
        assert set(previous.db_companions) == {"-wal", "-shm", "-journal"}
        session.provider.fence(request_id=request_id)
        control.transition_request(request_id, to_phase="switching")
        service._switch_resources(request_id, layout)
        old_wal = layout.db.artifact_path("old", request_id, companion="-wal")
        real_rename = storage_module.rename_durable

        def fail_old_wal_restore(source, destination):
            if Path(source) == old_wal:
                raise OSError(5, "synthetic old WAL restore fault")
            return real_rename(source, destination)

        monkeypatch.setattr(storage_module, "rename_durable", fail_old_wal_restore)
        first = control.begin_rollback_attempt(request_id)
        with pytest.raises(SystemRecoveryError):
            service._restore_previous_resources(request_id, layout, previous, attempt_no=first.attempt_no)
        assert layout.db.active.read_bytes() == original_db
        assert old_wal.exists()
        control.fail_rollback_attempt(request_id, first.attempt_no, detail_code="rollback_failed")
        monkeypatch.setattr(storage_module, "rename_durable", real_rename)
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "b" * 32)
        second = control.begin_rollback_attempt(request_id)
        service._restore_previous_resources(request_id, layout, previous, attempt_no=second.attempt_no)
        assert layout.db.active.read_bytes() == original_db
        for suffix, payload in original_companions.items():
            assert Path(str(layout.db.active) + suffix).read_bytes() == payload
            assert not layout.db.artifact_path("old", request_id, companion=suffix).exists()
        assert layout.db.artifact_path("stage", request_id).exists()
    finally:
        _close_case(session, control)


def test_should_restore_active_previous_companion_when_switch_failed_before_parking_it(
    tmp_path: Path, monkeypatch
) -> None:
    from src.services import system_recovery_storage as storage_module

    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        layout = build_layout(config)
        companion = Path(str(layout.db.active) + "-wal")
        payload = b"synthetic-active-previous-wal"
        companion.write_bytes(payload)
        companion.chmod(0o600)
        original_db = layout.db.active.read_bytes()
        previous = service._pre_trees_for(request_id, layout)
        assert "-wal" in previous.db_companions
        session.provider.fence(request_id=request_id)
        control.transition_request(request_id, to_phase="switching")
        old_wal = layout.db.artifact_path("old", request_id, companion="-wal")
        real_rename = storage_module.rename_durable

        def fail_companion_park(source, destination):
            if Path(source) == companion and Path(destination) == old_wal:
                raise OSError(5, "synthetic companion park fault")
            return real_rename(source, destination)

        monkeypatch.setattr(storage_module, "rename_durable", fail_companion_park)
        with pytest.raises(SystemRecoveryError):
            service._switch_resources(request_id, layout)
        assert companion.read_bytes() == payload
        assert layout.db.artifact_path("old", request_id).read_bytes() == original_db
        monkeypatch.setattr(storage_module, "rename_durable", real_rename)
        attempt = control.begin_rollback_attempt(request_id)
        service._restore_previous_resources(request_id, layout, previous, attempt_no=attempt.attempt_no)
        assert layout.db.active.read_bytes() == original_db
        assert companion.read_bytes() == payload
        assert not layout.db.artifact_path("old", request_id).exists()
    finally:
        _close_case(session, control)


def test_should_converge_faulted_two_attempt_rollback_without_unknown_companions(tmp_path: Path, monkeypatch) -> None:
    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        layout = build_layout(config)
        previous = service._pre_trees_for(request_id, layout)
        assert not previous.db_companions
        failed = {"readiness": False}

        def readiness(context):
            if context.direction == "target" and not failed["readiness"]:
                failed["readiness"] = True
                raise RuntimeError("synthetic target readiness fault")
            return _readiness_hook(context)

        service._callbacks = RecoverySecurityCallbacks(
            soft_revoke_agent_credentials=_revoke_hook,
            verify_admin_readiness=readiness,
        )
        real_complete = control.complete_rollback_attempt
        complete_failed = {"done": False}

        def fail_complete(*args, **kwargs):
            if not complete_failed["done"]:
                complete_failed["done"] = True
                raise SystemRecoveryError("SYSTEM_RECOVERY_BUSY", "synthetic complete fault", 409)
            return real_complete(*args, **kwargs)

        monkeypatch.setattr(control, "complete_rollback_attempt", fail_complete)
        with pytest.raises(SystemRecoveryError):
            service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        assert failed["readiness"] and complete_failed["done"]
        assert control.get_request(request_id).phase == "rolling_back"
        attempts = control.list_attempts(request_id)
        assert len(attempts) == 1 and attempts[0].status == "failed"
        monkeypatch.setattr(control, "complete_rollback_attempt", real_complete)
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "b" * 32)
        callbacks = RecoverySecurityCallbacks(
            soft_revoke_agent_credentials=_revoke_hook,
            verify_admin_readiness=_readiness_hook,
        )
        outcome = resume_incomplete_recovery(
            _startup_context(config),
            callbacks=callbacks,
            process_instance_id="b" * 32,
        )
        assert outcome.direction == "rollback"
        assert control.get_request(request_id).phase == "rolled_back"
        attempts = control.list_attempts(request_id)
        assert len(attempts) == 2 and attempts[-1].status == "verified"
    finally:
        _close_case(session, control)


def test_should_allow_proven_pending_companion_move_after_previous_main_restored(tmp_path: Path, monkeypatch) -> None:
    from src.services.system_recovery_storage import path_identity

    config, snapshot, session, control, service, request_id, actor, proof, layout, previous, original_db = (
        _switched_case(tmp_path, monkeypatch)
    )
    try:
        first = control.begin_rollback_attempt(request_id)
        service._restore_previous_resources(request_id, layout, previous, attempt_no=first.attempt_no)
        control.fail_rollback_attempt(request_id, first.attempt_no, detail_code="rollback_failed")
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "b" * 32)
        second = control.begin_rollback_attempt(request_id)
        companion = Path(str(layout.db.active) + "-wal")
        payload = b"synthetic-proven-pending-post-restore"
        companion.write_bytes(payload)
        companion.chmod(0o600)
        identity = path_identity(companion)
        label = "db-wal-restore-staged"
        step_id = recovery_service_module._step_id(request_id, label, second.attempt_no)
        control.record_switch_intent(
            request_id,
            resource_kind="database",
            action="restore_staged",
            expected_identity_sha256=identity,
            step_id=step_id,
        )
        service._restore_previous_resources(request_id, layout, previous, attempt_no=second.attempt_no)
        staged = layout.db.artifact_path("stage", request_id, companion="-wal")
        assert staged.read_bytes() == payload
        assert not companion.exists()
        assert layout.db.active.read_bytes() == original_db
        rows = [item for item in control.list_switch_intents(request_id) if item.step_id == step_id]
        assert len(rows) == 1 and rows[0].result_code == "verified"
    finally:
        _close_case(session, control)


def test_should_allow_proven_target_companion_after_previous_main_restored(tmp_path: Path, monkeypatch) -> None:
    from src.services.system_recovery_storage import path_identity

    config, snapshot, session, control, service, request_id, actor, proof, layout, previous, original_db = (
        _switched_case(tmp_path, monkeypatch)
    )
    try:
        first = control.begin_rollback_attempt(request_id)
        service._restore_previous_resources(request_id, layout, previous, attempt_no=first.attempt_no)
        control.fail_rollback_attempt(request_id, first.attempt_no, detail_code="rollback_failed")
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "b" * 32)
        second = control.begin_rollback_attempt(request_id)
        staged = layout.db.artifact_path("stage", request_id, companion="-wal")
        payload = b"synthetic-proven-target-present"
        staged.write_bytes(payload)
        staged.chmod(0o600)
        identity = path_identity(staged)
        label = "db-wal-restore-staged"
        first_step = recovery_service_module._step_id(request_id, label, first.attempt_no)
        intent = control.record_switch_intent(
            request_id,
            resource_kind="database",
            action="restore_staged",
            expected_identity_sha256=identity,
            step_id=first_step,
        )
        control.complete_switch_intent(
            request_id,
            intent.intent_seq,
            actual_identity_sha256=identity,
            verified=True,
        )
        intents_before = len(control.list_switch_intents(request_id))
        service._restore_previous_resources(request_id, layout, previous, attempt_no=second.attempt_no)
        assert staged.read_bytes() == payload
        assert layout.db.active.read_bytes() == original_db
        assert len(control.list_switch_intents(request_id)) == intents_before
    finally:
        _close_case(session, control)


def test_should_refuse_restored_main_when_recorded_identity_no_longer_matches(tmp_path: Path, monkeypatch) -> None:
    config, snapshot, session, control, service, request_id, actor, proof, layout, previous, original_db = (
        _switched_case(tmp_path, monkeypatch)
    )
    try:
        first = control.begin_rollback_attempt(request_id)
        service._restore_previous_resources(request_id, layout, previous, attempt_no=first.attempt_no)
        control.fail_rollback_attempt(request_id, first.attempt_no, detail_code="rollback_failed")
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "b" * 32)
        second = control.begin_rollback_attempt(request_id)
        staged_main = layout.db.artifact_path("stage", request_id)
        staged_bytes = staged_main.read_bytes()
        tampered = b"synthetic-replaced-restored-main"
        layout.db.active.write_bytes(tampered)
        layout.db.active.chmod(0o600)
        with pytest.raises(SystemRecoveryError):
            service._restore_previous_resources(request_id, layout, previous, attempt_no=second.attempt_no)
        assert layout.db.active.read_bytes() == tampered
        assert staged_main.read_bytes() == staged_bytes
    finally:
        _close_case(session, control)


def test_should_allow_failed_main_restore_replay_without_opening_transformed_database(
    tmp_path: Path, monkeypatch
) -> None:
    config, snapshot, session, control, service, request_id, actor, proof, layout, previous, original_db = (
        _switched_case(tmp_path, monkeypatch)
    )
    try:
        first = control.begin_rollback_attempt(request_id)
        service._restore_previous_resources(request_id, layout, previous, attempt_no=first.attempt_no)
        control.fail_rollback_attempt(request_id, first.attempt_no, detail_code="rollback_failed")
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "b" * 32)
        second = control.begin_rollback_attempt(request_id)
        from src.services.system_recovery_storage import path_identity

        identity = path_identity(layout.db.active)
        label = "db-main-restore-old"
        step_id = recovery_service_module._step_id(request_id, label, second.attempt_no)
        intent = control.record_switch_intent(
            request_id,
            resource_kind="database",
            action="restore_old",
            expected_identity_sha256=identity,
            step_id=step_id,
        )
        control.complete_switch_intent(
            request_id,
            intent.intent_seq,
            actual_identity_sha256=identity,
            verified=False,
        )
        service._restore_previous_resources(request_id, layout, previous, attempt_no=second.attempt_no)
        assert layout.db.active.read_bytes() == original_db
        rows = [item for item in control.list_switch_intents(request_id) if item.step_id == step_id]
        assert len(rows) == 1 and rows[0].result_code == "failed"
    finally:
        _close_case(session, control)


def test_should_refuse_failed_main_restore_intent_even_when_transformed_state_matches(
    tmp_path: Path, monkeypatch
) -> None:
    config, snapshot, session, control, service, request_id, actor, proof, layout, previous, original_db = (
        _switched_case(tmp_path, monkeypatch)
    )
    try:
        pair = service._load_plan_pair(request_id)
        first = control.begin_rollback_attempt(request_id)
        service._restore_previous_resources(
            request_id, layout, previous, rollback_plan=pair.rollback, attempt_no=first.attempt_no
        )
        apply_fixed_activation_plan(
            layout.db.active,
            pair.rollback,
            _revoke_hook,
            expected_plan_sha256=pair.rollback_record.plan_sha256,
        )
        control.fail_rollback_attempt(request_id, first.attempt_no, detail_code="rollback_failed")
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "b" * 32)
        second = control.begin_rollback_attempt(request_id)
        from src.services.system_recovery_storage import path_identity

        active_identity = path_identity(layout.db.active)
        step_id = recovery_service_module._step_id(request_id, "db-main-restore-old", second.attempt_no)
        intent = control.record_switch_intent(
            request_id,
            resource_kind="database",
            action="restore_old",
            expected_identity_sha256=active_identity,
            step_id=step_id,
        )
        control.complete_switch_intent(
            request_id,
            intent.intent_seq,
            actual_identity_sha256=active_identity,
            verified=False,
        )
        active_before = layout.db.active.read_bytes()
        with pytest.raises(SystemRecoveryError):
            service._restore_previous_resources(
                request_id, layout, previous, rollback_plan=pair.rollback, attempt_no=second.attempt_no
            )
        assert layout.db.active.read_bytes() == active_before
    finally:
        _close_case(session, control)


def test_should_refuse_unresolved_main_restore_intent_history(tmp_path: Path, monkeypatch) -> None:
    config, snapshot, session, control, service, request_id, actor, proof, layout, previous, original_db = (
        _switched_case(tmp_path, monkeypatch)
    )
    try:
        first = control.begin_rollback_attempt(request_id)
        service._restore_previous_resources(request_id, layout, previous, attempt_no=first.attempt_no)
        control.fail_rollback_attempt(request_id, first.attempt_no, detail_code="rollback_failed")
        monkeypatch.setattr(recovery_control_module, "current_process_instance_id", lambda: "b" * 32)
        second = control.begin_rollback_attempt(request_id)
        from src.services.system_recovery_storage import path_identity

        identity = path_identity(layout.db.active)
        step_id = recovery_service_module._step_id(request_id, "db-main-restore-old", second.attempt_no)
        control.record_switch_intent(
            request_id,
            resource_kind="database",
            action="restore_old",
            expected_identity_sha256=identity,
            step_id=step_id,
        )
        intents_before = len(control.list_switch_intents(request_id))
        with pytest.raises(SystemRecoveryError):
            service._restore_previous_resources(request_id, layout, previous, attempt_no=second.attempt_no)
        assert len(control.list_switch_intents(request_id)) == intents_before
        assert layout.db.active.read_bytes() == original_db
    finally:
        _close_case(session, control)


def test_should_report_unknown_terminal_generation_without_fallback_or_current_substitution(
    tmp_path: Path, monkeypatch
) -> None:
    from src.services import system_recovery_protection as protection_module

    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        completed = service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        view = control.get_request(request_id)
        real_read = recovery_service_module.read_private_bytes

        def receipt_read_fault(path, *args, **kwargs):
            if Path(path).name == request_id + "-completed.json":
                raise SystemRecoveryError("SYSTEM_RECOVERY_INTEGRITY_FAILED", "synthetic receipt read fault", 409)
            return real_read(path, *args, **kwargs)

        def anchor_probe_fault(_config):
            raise SystemRecoveryError("SYSTEM_RECOVERY_INTEGRITY_FAILED", "synthetic anchor read fault", 409)

        monkeypatch.setattr(recovery_service_module, "read_private_bytes", receipt_read_fault)
        monkeypatch.setattr(protection_module, "probe_control", anchor_probe_fault)
        outcome = service._terminal_outcome_after_publish(request_id, view)
        assert outcome is not None and outcome.phase == "completed"
        assert outcome.receipt_sha256 is None
        assert outcome.generation is None
        assert outcome.generation != completed.generation
        assert outcome.generation != view.generation
    finally:
        _close_case(session, control)


def test_should_not_use_unrelated_later_generation_for_terminal_outcome(tmp_path: Path, monkeypatch) -> None:
    from src.services.system_recovery_generation import _write_marker
    from src.services.system_recovery_types import InstallationMarker

    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        completed = service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        view = control.get_request(request_id)
        receipt = Path(config.system_backup_root) / "recovery" / "receipts" / f"{request_id}-completed.json"
        original_receipt = receipt.read_bytes()
        evidence = control.get_request_fence(request_id)
        assert evidence is not None
        assert evidence.request_id == request_id
        assert evidence.pre_generation == view.generation
        assert evidence.post_counter == evidence.pre_counter + 1
        assert evidence.post_generation == completed.generation
        assert json.loads(original_receipt.decode("utf-8"))["generation"] == evidence.post_generation
        prepared = control.prepare_generation_fence()
        _write_marker(
            config,
            InstallationMarker(
                installation_id=prepared.installation_id,
                control_id=prepared.control_id,
                fence_counter=prepared.counter,
            ),
            replace=True,
        )
        later = control.complete_generation_fence(
            expected_counter=prepared.counter, expected_generation=prepared.generation
        )
        assert later.generation != completed.generation
        assert later.counter == evidence.post_counter + 1
        outcome = service._terminal_outcome_after_publish(request_id, view)
        assert outcome is not None and outcome.phase == "completed"
        assert outcome.generation == evidence.post_generation == completed.generation
        assert outcome.generation != view.generation
        assert outcome.generation != later.generation
        assert control.get_request_fence(request_id) == evidence
        assert receipt.read_bytes() == original_receipt
        assert control.get_request(request_id).phase == "completed"
    finally:
        _close_case(session, control)


def test_should_refuse_conflicting_or_pre_fence_terminal_generation_fallback(tmp_path: Path, monkeypatch) -> None:
    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        completed = service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        view = control.get_request(request_id)
        receipt = Path(config.system_backup_root) / "recovery" / "receipts" / f"{request_id}-completed.json"
        original_receipt = receipt.read_bytes()
        conflict = "f" * 64 if completed.generation != "f" * 64 else "e" * 64
        for fallback in (conflict, view.generation, 123, "not-hex"):
            with pytest.raises(SystemRecoveryError):
                service._terminal_outcome_after_publish(request_id, view, fallback_generation=fallback)
            assert control.get_request(request_id).phase == "completed"
            assert receipt.read_bytes() == original_receipt
    finally:
        _close_case(session, control)


def test_should_use_validated_projection_or_known_fallback_for_rolled_back_outcome(tmp_path: Path, monkeypatch) -> None:
    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        real_transition = control.transition_request

        def fail_completion(rid, *, to_phase):
            if to_phase == "completed":
                raise SystemRecoveryError("SYSTEM_RECOVERY_BUSY", "synthetic completion fault", 409)
            return real_transition(rid, to_phase=to_phase)

        monkeypatch.setattr(control, "transition_request", fail_completion)
        rolled = service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        assert rolled.phase == "rolled_back"
        view = control.get_request(request_id)
        outcome = service._terminal_outcome_after_publish(request_id, view, fallback_generation=rolled.generation)
        assert outcome is not None and outcome.phase == "rolled_back"
        assert outcome.generation == rolled.generation
        assert outcome.rollback_attempt == 1
        assert outcome.receipt_sha256 is not None

        def failing_attempts(_request_id):
            raise RuntimeError("synthetic attempt lookup fault")

        monkeypatch.setattr(control, "list_attempts", failing_attempts)
        fallback_outcome = service._terminal_outcome_after_publish(
            request_id, view, fallback_generation=rolled.generation
        )
        assert fallback_outcome is not None and fallback_outcome.phase == "rolled_back"
        assert fallback_outcome.generation == rolled.generation
        assert fallback_outcome.rollback_attempt is None
        assert fallback_outcome.receipt_sha256 is None
    finally:
        _close_case(session, control)


def test_should_preserve_known_post_fence_generation_for_rolled_back_read_faults(tmp_path: Path, monkeypatch) -> None:
    from src.services import system_recovery_protection as protection_module

    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        real_transition = control.transition_request

        def fail_completion(rid, *, to_phase):
            if to_phase == "completed":
                raise SystemRecoveryError("SYSTEM_RECOVERY_BUSY", "synthetic completion fault", 409)
            return real_transition(rid, to_phase=to_phase)

        monkeypatch.setattr(control, "transition_request", fail_completion)
        rolled = service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        view = control.get_request(request_id)
        assert rolled.generation != view.generation
        real_read = recovery_service_module.read_private_bytes

        def receipt_read_fault(path, *args, **kwargs):
            if Path(path).name == request_id + "-rolled_back.json":
                raise SystemRecoveryError("SYSTEM_RECOVERY_INTEGRITY_FAILED", "synthetic receipt read fault", 409)
            return real_read(path, *args, **kwargs)

        def anchor_probe_fault(_config):
            raise SystemRecoveryError("SYSTEM_RECOVERY_INTEGRITY_FAILED", "synthetic anchor read fault", 409)

        monkeypatch.setattr(recovery_service_module, "read_private_bytes", receipt_read_fault)
        monkeypatch.setattr(protection_module, "probe_control", anchor_probe_fault)
        outcome = service._terminal_outcome_after_publish(request_id, view, fallback_generation=rolled.generation)
        assert outcome is not None and outcome.phase == "rolled_back"
        assert outcome.generation == rolled.generation
        assert outcome.generation != view.generation
        assert outcome.receipt_sha256 is None
        assert outcome.rollback_attempt == 1
    finally:
        _close_case(session, control)
