"""C8 A2b-C0 public control-evidence adoption tests for the recovery service."""

from __future__ import annotations

import json
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Iterator

import pytest

from src.services.system_recovery_errors import (
    SYSTEM_RECOVERY_HISTORY_UNAVAILABLE,
    SYSTEM_RECOVERY_INTEGRITY_FAILED,
    SYSTEM_RECOVERY_OUTCOME_UNKNOWN,
    SYSTEM_RECOVERY_STALE_STATE,
    SYSTEM_RECOVERY_STORAGE_INVALID,
    SystemRecoveryError,
)
from src.services.system_recovery_service import SystemRecoveryService
from src.services.system_recovery_types import (
    MAX_RETENTION_PAIRS,
    RequestFenceEvidence,
    canonical_bytes,
)
from tests.recovery_control_helpers import direct_control_connect
from tests.recovery_storage_helpers import (
    configured_installation_id,
    make_config,
    manifest_sha256,
    seed_business_database,
    write_sealed_full_set,
)
from tests.test_system_recovery_switch import (
    _accept_request,
    _close_case,
    _ready_service_case,
)


@contextmanager
def _raw_control(config) -> Iterator[object]:
    connection = direct_control_connect(config)
    try:
        yield connection
    finally:
        connection.close()


def _control_rows(config, query: str, params: tuple = ()) -> list[tuple]:
    connection = direct_control_connect(config)
    try:
        return [tuple(row) for row in connection.execute(query, params).fetchall()]
    finally:
        connection.close()


def _receipt_path(config, request_id: str) -> Path:
    return Path(config.system_backup_root) / "recovery" / "receipts" / f"{request_id}-completed.json"


def _alternate_hex(value: str, width: int) -> str:
    return ("f" if value != "f" * width else "e") * width


def _two_request_case(tmp_path: Path, monkeypatch) -> dict:
    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    first = service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
    assert first.phase == "completed"
    first_receipt = _receipt_path(config, request_id).read_bytes()
    first_fence = control.get_request_fence(request_id)
    assert isinstance(first_fence, RequestFenceEvidence)

    source_config = make_config(tmp_path / "source2")
    source = seed_business_database(source_config, project_revisions={1: 12, 2: 5}, target_admin=True)
    directory = write_sealed_full_set(
        config,
        source,
        set_id="b" * 32,
        run_id="d" * 32,
        installation_id_override=configured_installation_id(config),
    )
    manifest_sha = manifest_sha256(directory)
    current_snapshot = session.provider.snapshot()
    request2 = "2" * 32
    _view2, actor2, proof2 = _accept_request(
        control,
        current_snapshot,
        target_id="b" * 32,
        manifest_sha=manifest_sha,
        request_id=request2,
    )
    control.transition_request(request2, to_phase="admission_closed")
    control.transition_request(request2, to_phase="quiescent")
    second_service = SystemRecoveryService(config, session=session, control=control, callbacks=service._callbacks)
    second_service.create_pre_protection(request2)
    second_service.stage_target(request2)
    second_service.prepare_activation_plans(request2)
    second = second_service.apply_recovery(request2, previous_admin=actor2, target_admin_proof=proof2)
    assert second.phase == "completed"
    second_receipt = _receipt_path(config, request2).read_bytes()
    second_fence = control.get_request_fence(request2)
    assert isinstance(second_fence, RequestFenceEvidence)
    return {
        "config": config,
        "snapshot": snapshot,
        "session": session,
        "control": control,
        "service": service,
        "request_id": request_id,
        "request2": request2,
        "actor": actor,
        "proof": proof,
        "actor2": actor2,
        "proof2": proof2,
        "first": first,
        "second": second,
        "first_fence": first_fence,
        "second_fence": second_fence,
        "first_receipt": first_receipt,
        "second_receipt": second_receipt,
    }


def test_two_actual_requests_keep_independent_receipts_fences_and_active_pairs(tmp_path: Path, monkeypatch) -> None:
    case = _two_request_case(tmp_path, monkeypatch)
    try:
        config = case["config"]
        snapshot = case["snapshot"]
        session = case["session"]
        control = case["control"]
        service = case["service"]
        request_id = case["request_id"]
        request2 = case["request2"]
        first = case["first"]
        second = case["second"]
        first_fence = case["first_fence"]
        second_fence = case["second_fence"]
        assert first_fence.request_id == request_id
        assert first_fence.pre_counter == snapshot.counter
        assert first_fence.pre_generation == snapshot.generation
        assert first_fence.post_counter == snapshot.counter + 1
        assert first_fence.post_generation == first.generation
        assert second_fence.request_id == request2
        assert second_fence.pre_counter == first_fence.post_counter
        assert second_fence.pre_generation == first_fence.post_generation
        assert second_fence.post_counter == first_fence.post_counter + 1
        assert second_fence.post_generation == second.generation
        assert second_fence.post_generation != first_fence.post_generation

        rows = _control_rows(
            config,
            "SELECT request_id,pre_counter,pre_generation,post_counter,post_generation"
            " FROM recovery_request_fence ORDER BY post_counter",
        )
        assert rows == [
            (
                request_id,
                first_fence.pre_counter,
                first_fence.pre_generation,
                first_fence.post_counter,
                first_fence.post_generation,
            ),
            (
                request2,
                second_fence.pre_counter,
                second_fence.pre_generation,
                second_fence.post_counter,
                second_fence.post_generation,
            ),
        ]
        page = control.list_retained_pairs(limit=10)
        assert page.total == 2 and len(page.items) == 2
        assert all(item.state == "active" for item in page.items)
        assert {item.request_id for item in page.items} == {request_id, request2}

        fresh = SystemRecoveryService(config, session=session, control=control, callbacks=service._callbacks)
        first_projection = fresh.read_authoritative_receipt(request_id)
        second_projection = fresh.read_authoritative_receipt(request2)
        assert first_projection is not None and second_projection is not None
        assert first_projection["generation"] == first_fence.post_generation == first.generation
        assert second_projection["generation"] == second_fence.post_generation == second.generation
        assert first_projection["generation"] != second_fence.post_generation
        assert first_projection["authority"] == "authoritative"
        assert first_projection["control_phase"] == "completed"
        assert canonical_bytes(first_projection) == case["first_receipt"]
        assert canonical_bytes(second_projection) == case["second_receipt"]
        assert _receipt_path(config, request_id).read_bytes() == case["first_receipt"]
        assert _receipt_path(config, request2).read_bytes() == case["second_receipt"]
        assert control.get_request_fence(request_id) == first_fence
        assert (
            fresh.read_authoritative_receipt(request_id, expected_generation=first_fence.post_generation)
            == first_projection
        )
        with pytest.raises(SystemRecoveryError) as wrong_generation:
            fresh.read_authoritative_receipt(request_id, expected_generation=second_fence.post_generation)
        assert wrong_generation.value.code == SYSTEM_RECOVERY_INTEGRITY_FAILED
    finally:
        _close_case(case["session"], case["control"])


def test_receipt_generation_and_binding_must_match_own_fence_not_current_active_generation(
    tmp_path: Path, monkeypatch
) -> None:
    case = _two_request_case(tmp_path, monkeypatch)
    try:
        config = case["config"]
        session = case["session"]
        control = case["control"]
        service = case["service"]
        request_id = case["request_id"]
        request2 = case["request2"]
        first_fence = case["first_fence"]
        second_fence = case["second_fence"]
        original = case["first_receipt"]
        path = _receipt_path(config, request_id)
        document = json.loads(original.decode("utf-8"))
        assert document["generation"] == first_fence.post_generation
        fresh = SystemRecoveryService(config, session=session, control=control, callbacks=service._callbacks)
        assert fresh.read_authoritative_receipt(request_id) is not None
        assert fresh.read_authoritative_receipt(request2) is not None

        mutated_generation = dict(document)
        mutated_generation["generation"] = second_fence.post_generation
        raw_generation = canonical_bytes(mutated_generation)
        path.write_bytes(raw_generation)
        with pytest.raises(SystemRecoveryError) as generation_mismatch:
            fresh.read_authoritative_receipt(request_id)
        assert generation_mismatch.value.code == SYSTEM_RECOVERY_INTEGRITY_FAILED
        assert path.read_bytes() == raw_generation
        path.write_bytes(original)
        assert fresh.read_authoritative_receipt(request_id) is not None

        mutated_binding = dict(document)
        mutated_binding["binding_digest"] = _alternate_hex(document["binding_digest"], 64)
        raw_binding = canonical_bytes(mutated_binding)
        path.write_bytes(raw_binding)
        with pytest.raises(SystemRecoveryError) as binding_mismatch:
            fresh.read_authoritative_receipt(request_id)
        assert binding_mismatch.value.code == SYSTEM_RECOVERY_INTEGRITY_FAILED
        assert path.read_bytes() == raw_binding
        path.write_bytes(original)
        assert path.read_bytes() == original
    finally:
        _close_case(case["session"], case["control"])


def test_corrupted_fence_evidence_relations_and_bindings_refuse(tmp_path: Path, monkeypatch) -> None:
    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        outcome = service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        assert outcome.phase == "completed"
        receipt_path = _receipt_path(config, request_id)
        original_receipt = receipt_path.read_bytes()
        fence = control.get_request_fence(request_id)
        assert isinstance(fence, RequestFenceEvidence)
        original_row = _control_rows(
            config,
            "SELECT installation_id,control_id,pre_counter,pre_generation,post_counter,"
            "post_generation,committed_at FROM recovery_request_fence WHERE request_id = ?",
            (request_id,),
        )[0]
        fresh = SystemRecoveryService(config, session=session, control=control, callbacks=service._callbacks)
        mutations = [
            (
                "wrong_pre_counter",
                "UPDATE recovery_request_fence SET pre_counter = ? WHERE request_id = ?",
                (fence.pre_counter + 5, request_id),
            ),
            (
                "wrong_pre_generation",
                "UPDATE recovery_request_fence SET pre_generation = ? WHERE request_id = ?",
                (_alternate_hex(fence.pre_generation, 64), request_id),
            ),
            (
                "future_post_counter",
                "UPDATE recovery_request_fence SET pre_counter = ?, post_counter = ? WHERE request_id = ?",
                (fence.post_counter + 10, fence.post_counter + 11, request_id),
            ),
            (
                "same_post_generation",
                "UPDATE recovery_request_fence SET post_generation = pre_generation WHERE request_id = ?",
                (request_id,),
            ),
            (
                "wrong_post_generation",
                "UPDATE recovery_request_fence SET post_generation = ? WHERE request_id = ?",
                (_alternate_hex(fence.post_generation, 64), request_id),
            ),
            (
                "wrong_installation",
                "UPDATE recovery_request_fence SET installation_id = ? WHERE request_id = ?",
                ("9" * 32, request_id),
            ),
            (
                "wrong_control",
                "UPDATE recovery_request_fence SET control_id = ? WHERE request_id = ?",
                ("8" * 32, request_id),
            ),
        ]
        for label, sql, params in mutations:
            with _raw_control(config) as raw:
                raw.execute("PRAGMA ignore_check_constraints = ON")
                raw.execute(sql, params)
            try:
                with pytest.raises(SystemRecoveryError) as refused:
                    fresh.read_authoritative_receipt(request_id)
                assert refused.value.code == SYSTEM_RECOVERY_STORAGE_INVALID, label
                assert receipt_path.read_bytes() == original_receipt
            finally:
                with _raw_control(config) as raw:
                    raw.execute(
                        "UPDATE recovery_request_fence SET installation_id = ?,control_id = ?,"
                        "pre_counter = ?,pre_generation = ?,post_counter = ?,post_generation = ?,"
                        "committed_at = ? WHERE request_id = ?",
                        (*original_row, request_id),
                    )
                    raw.execute("PRAGMA ignore_check_constraints = OFF")
        assert fresh.read_authoritative_receipt(request_id) is not None
        assert receipt_path.read_bytes() == original_receipt
    finally:
        _close_case(session, control)


def test_service_rejects_fence_evidence_inconsistent_with_independent_anchors(tmp_path: Path, monkeypatch) -> None:
    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        outcome = service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        assert outcome.phase == "completed"
        fence = control.get_request_fence(request_id)
        assert isinstance(fence, RequestFenceEvidence)
        fresh = SystemRecoveryService(config, session=session, control=control, callbacks=service._callbacks)
        inconsistent = [
            replace(fence, request_id="8" * 32),
            replace(fence, installation_id="9" * 32),
            replace(fence, control_id="7" * 32),
            replace(fence, pre_counter=fence.pre_counter + 1),
            replace(fence, pre_generation=_alternate_hex(fence.pre_generation, 64)),
            replace(fence, post_counter=fence.post_counter + 1),
            replace(fence, post_generation=fence.pre_generation),
            replace(fence, post_counter=fence.post_counter + 5),
            replace(fence, post_generation=_alternate_hex(fence.post_generation, 64)),
        ]
        for fake in inconsistent:
            monkeypatch.setattr(control, "get_request_fence", lambda _request_id, value=fake: value)
            with pytest.raises(SystemRecoveryError) as refused:
                fresh.read_authoritative_receipt(request_id)
            assert refused.value.code == SYSTEM_RECOVERY_INTEGRITY_FAILED
    finally:
        _close_case(session, control)


def test_legacy_missing_fence_history_refuses_without_read_repair(tmp_path: Path, monkeypatch) -> None:
    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        outcome = service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        assert outcome.phase == "completed"
        path = _receipt_path(config, request_id)
        original = path.read_bytes()
        fresh = SystemRecoveryService(config, session=session, control=control, callbacks=service._callbacks)
        assert fresh.read_authoritative_receipt(request_id) is not None

        with _raw_control(config) as raw:
            raw.execute("DELETE FROM recovery_request_fence WHERE request_id = ?", (request_id,))
        with pytest.raises(SystemRecoveryError) as missing_row:
            fresh.read_authoritative_receipt(request_id)
        assert missing_row.value.code == SYSTEM_RECOVERY_HISTORY_UNAVAILABLE
        assert _control_rows(config, "SELECT COUNT(*) FROM recovery_request_fence")[0][0] == 0
        assert path.read_bytes() == original

        with _raw_control(config) as raw:
            raw.execute("DROP TABLE recovery_request_fence")
        with pytest.raises(SystemRecoveryError) as missing_table:
            fresh.read_authoritative_receipt(request_id)
        assert missing_table.value.code == SYSTEM_RECOVERY_HISTORY_UNAVAILABLE
        assert (
            _control_rows(
                config,
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'recovery_request_fence'",
            )
            == []
        )
        assert path.read_bytes() == original
    finally:
        _close_case(session, control)


def test_receipt_refuses_missing_fence_and_propagates_typed_fence_error(tmp_path: Path, monkeypatch) -> None:
    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        outcome = service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        assert outcome.phase == "completed"
        fresh = SystemRecoveryService(config, session=session, control=control, callbacks=service._callbacks)
        error = SystemRecoveryError(SYSTEM_RECOVERY_OUTCOME_UNKNOWN, "合成待定代际结果", 500)

        def raise_unknown(_request_id: str):
            raise error

        monkeypatch.setattr(control, "get_request_fence", raise_unknown)
        with pytest.raises(SystemRecoveryError) as propagated:
            fresh.read_authoritative_receipt(request_id)
        assert propagated.value is error
        assert propagated.value.code == SYSTEM_RECOVERY_OUTCOME_UNKNOWN
        assert propagated.value.detail == "合成待定代际结果"

        monkeypatch.setattr(control, "get_request_fence", lambda _request_id: None)
        with pytest.raises(SystemRecoveryError) as missing:
            fresh.read_authoritative_receipt(request_id)
        assert missing.value.code == SYSTEM_RECOVERY_INTEGRITY_FAILED
    finally:
        _close_case(session, control)


def test_closed_control_target_proof_refuses_and_missing_maps_to_stale(tmp_path: Path, monkeypatch) -> None:
    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        with pytest.raises(SystemRecoveryError) as missing:
            service._control_target_proof("9" * 32)
        assert missing.value.code == SYSTEM_RECOVERY_STALE_STATE
        assert missing.value.detail == "恢复请求目标管理员信息缺失"
        control.close()
        with pytest.raises(SystemRecoveryError) as closed_public:
            control.get_request_target_proof(request_id)
        assert closed_public.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
        with pytest.raises(SystemRecoveryError) as closed_service:
            service._control_target_proof(request_id)
        assert closed_service.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
    finally:
        _close_case(session, control)


def test_invalid_stored_target_proof_type_refuses_without_coercion(tmp_path: Path, monkeypatch) -> None:
    config, snapshot, session, control, service, request_id, actor, proof = _ready_service_case(tmp_path, monkeypatch)
    try:
        view = control.get_request(request_id)
        original = _control_rows(
            config,
            "SELECT target_admin_user_id,typeof(target_admin_user_id) FROM recovery_request WHERE request_id = ?",
            (request_id,),
        )[0]
        assert type(original[0]) is int and original[1] == "integer"
        for stored, expected_type in ((proof.target_user_id + 0.5, "real"), ("not-an-integer", "text")):
            with _raw_control(config) as raw:
                raw.execute(
                    "UPDATE recovery_request SET target_admin_user_id = ? WHERE request_id = ?",
                    (stored, request_id),
                )
            rows = _control_rows(
                config,
                "SELECT target_admin_user_id,typeof(target_admin_user_id) FROM recovery_request WHERE request_id = ?",
                (request_id,),
            )
            assert rows[0][0] == stored and rows[0][1] == expected_type
            assert type(rows[0][0]) is not int
            with pytest.raises(SystemRecoveryError) as corrupt:
                service._validate_target_proof(view, proof)
            assert corrupt.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
            with _raw_control(config) as raw:
                raw.execute(
                    "UPDATE recovery_request SET target_admin_user_id = ? WHERE request_id = ?",
                    (original[0], request_id),
                )
        assert service._control_target_proof(request_id) == proof
    finally:
        _close_case(session, control)


def test_retained_pair_scope_and_incomplete_projection_refusals(tmp_path: Path, monkeypatch) -> None:
    case = _two_request_case(tmp_path, monkeypatch)
    try:
        config = case["config"]
        session = case["session"]
        control = case["control"]
        service = case["service"]
        request_id = case["request_id"]
        request2 = case["request2"]
        fresh = SystemRecoveryService(config, session=session, control=control, callbacks=service._callbacks)
        assert fresh.read_authoritative_receipt(request_id) is not None
        assert fresh.read_authoritative_receipt(request2) is not None
        page = control.list_retained_pairs(limit=MAX_RETENTION_PAIRS)
        first_pair = next(item for item in page.items if item.request_id == request_id)
        original_pair = (
            first_pair.state,
            first_pair.protection_id,
            first_pair.old_generation_id,
            first_pair.activated_at,
        )

        with _raw_control(config) as raw:
            raw.execute(
                "UPDATE recovery_retained_pair SET state = 'incomplete', protection_id = NULL,"
                " old_generation_id = NULL, activated_at = NULL WHERE request_id = ?",
                (request_id,),
            )
        try:
            with pytest.raises(SystemRecoveryError) as incomplete:
                fresh.read_authoritative_receipt(request_id)
            assert incomplete.value.code == SYSTEM_RECOVERY_INTEGRITY_FAILED
            assert fresh.read_authoritative_receipt(request2) is not None
        finally:
            with _raw_control(config) as raw:
                raw.execute(
                    "UPDATE recovery_retained_pair SET state = ?, protection_id = ?,"
                    " old_generation_id = ?, activated_at = ? WHERE request_id = ?",
                    (*original_pair, request_id),
                )

        for column, value in (
            ("protection_id", _alternate_hex(first_pair.protection_id, 32)),
            ("old_generation_id", _alternate_hex(first_pair.old_generation_id, 32)),
        ):
            with _raw_control(config) as raw:
                raw.execute(
                    f"UPDATE recovery_retained_pair SET {column} = ? WHERE request_id = ?",
                    (value, request_id),
                )
            try:
                with pytest.raises(SystemRecoveryError) as mismatched:
                    fresh.read_authoritative_receipt(request_id)
                assert mismatched.value.code == SYSTEM_RECOVERY_INTEGRITY_FAILED
                assert fresh.read_authoritative_receipt(request2) is not None
            finally:
                with _raw_control(config) as raw:
                    raw.execute(
                        "UPDATE recovery_retained_pair SET protection_id = ?, old_generation_id = ?"
                        " WHERE request_id = ?",
                        (original_pair[1], original_pair[2], request_id),
                    )

        real_list = control.list_retained_pairs
        full = real_list(limit=MAX_RETENTION_PAIRS)
        truncated = replace(full, items=full.items[:1])
        with monkeypatch.context() as patch:
            patch.setattr(control, "list_retained_pairs", lambda *, limit=MAX_RETENTION_PAIRS: truncated)
            with pytest.raises(SystemRecoveryError) as incomplete_projection:
                fresh.read_authoritative_receipt(request_id)
            assert incomplete_projection.value.code == SYSTEM_RECOVERY_INTEGRITY_FAILED

        with _raw_control(config) as raw:
            for index in range(1, MAX_RETENTION_PAIRS):
                raw.execute(
                    "INSERT INTO recovery_retained_pair(pair_id,request_id,state,protection_id,"
                    "old_generation_id,created_at,activated_at) VALUES(?,?,'incomplete',NULL,NULL,"
                    "'2026-12-17T12:00:00Z',NULL)",
                    (f"{index:02x}" + "0" * 30, f"{index:02x}" + "1" * 30),
                )
        assert control.count_retained_pairs() > MAX_RETENTION_PAIRS
        with pytest.raises(SystemRecoveryError) as over_cap:
            fresh.read_authoritative_receipt(request_id)
        assert over_cap.value.code == SYSTEM_RECOVERY_INTEGRITY_FAILED
    finally:
        _close_case(case["session"], case["control"])
