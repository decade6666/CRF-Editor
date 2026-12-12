"""Opt-in C6 S3b-1 measurement (A-L7): one 5000-row retirement hold on hermetic synthetic data.

Run only with CRF_C6_S3B_MEASURE=1 and pytest -s. It prints one ``C6_S3B_RESULT=`` JSON line;
the database lives under pytest's ``tmp_path``. Assertions pin outcomes only; timings are
recorded, not gated. ``stop`` marks a writer hold or a competing writer's wait of 5 s or more,
which returns the decision to the human instead of changing any threshold.
"""

from __future__ import annotations

import json
import os
import platform
import time
from datetime import datetime

import pytest
from sqlalchemy import insert
from sqlalchemy.orm import Session

from src.models.agent_access import AgentCredential, AgentOperation
from src.services import design_proposal_retirement_service as retirement
from test_design_restore_preview_measurement import (  # noqa: F401  (fixture)
    PRODUCTION_BUSY_MS,
    STOP_SECONDS,
    _scope,
    _WriterProbe,
    measure_db,
)
from tests.quick_capture_helpers import PROJECT, QuickDb

pytestmark = pytest.mark.skipif(
    os.environ.get("CRF_C6_S3B_MEASURE") != "1", reason="explicit C6 S3b measurement opt-in required"
)
# Long expired under any realistic host clock, so the measurement needs no frozen time.
LONG_AGO = datetime(2020, 1, 1)


def _seed_expired(db: QuickDb, count: int) -> None:
    with Session(db.engine) as session:
        credential = AgentCredential(
            project_id=PROJECT,
            owner_id=2,
            name="synthetic-retirement-measure",
            token_hash="7" * 64,
            permission="read_write",
            expires_at=datetime(2027, 1, 1),
        )
        session.add(credential)
        session.commit()
        credential_id = credential.id
    rows = [
        {
            "credential_id": credential_id,
            "project_id": PROJECT,
            "request_id": f"synthetic-retire-{number}",
            "tool_name": "crf_preview_shared_definition_change",
            "input_digest": f"{number:064x}",
            "status": "done",
            "change_kind": "shared_definition",
            "approval_state": "pending",
            "after_fingerprint": None,
            "result_json": "x" * 4096,
            "expires_at": LONG_AGO,
        }
        for number in range(count)
    ]
    with db.engine.begin() as connection:
        connection.execute(insert(AgentOperation), rows)


def test_should_measure_a_5000_row_retirement_hold(measure_db: QuickDb) -> None:
    _seed_expired(measure_db, retirement.RETIREMENT_BATCH + 1)

    with _WriterProbe(measure_db.path) as probe, Session(measure_db.engine) as session:
        started = time.perf_counter()
        result = retirement.retire_expired_proposals(_scope(session))
        writer_s = time.perf_counter() - started

    assert result == {"retired": 5000, "remaining": 1, "proposal_count": 1}
    probe_max_wait_s = max(probe.waits, default=0.0)
    values = {
        "writer_s": round(writer_s, 4),
        "probe_max_wait_s": round(probe_max_wait_s, 4),
        "probe_samples": len(probe.waits),
        "probe_errors": probe.errors,
        "stop": writer_s >= STOP_SECONDS or probe_max_wait_s >= STOP_SECONDS,
    }
    context = {"python": platform.python_version(), "machine": platform.machine(), "busy_ms": PRODUCTION_BUSY_MS}
    print("C6_S3B_RESULT=" + json.dumps({"scenario": "retire_5000", **context, **values}, sort_keys=True), flush=True)
