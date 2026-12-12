"""Online-only quick design history, review bindings, committed receipts and progress."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from . import Base
from .design_baseline import _hash_constraint

CAPTURE_STATUS_CODES = (
    "captured",
    "unchanged",
    "checked",
    "skipped_busy",
    "skipped_recycled",
    "skipped_unowned",
    "skipped_changed",
    "deadline_exceeded",
    "failed_limit",
    "failed_invalid",
    "failed_storage",
    "failed_internal",
)
CLEANUP_STATUS_CODES = ("cleanup_complete", "cleanup_partial", "cleanup_suspended", "limits_unmet")
ROUND_STATUS_CODES = ("disabled", "completed", "stopped", "failed_internal")


def _status_constraint(column: str, choices: tuple[str, ...]) -> CheckConstraint:
    values = ",".join(f"'{value}'" for value in choices)
    return CheckConstraint(f"{column} IS NULL OR {column} IN ({values})")


class DesignQuickSnapshot(Base):
    __tablename__ = "design_quick_snapshot"
    __table_args__ = (
        UniqueConstraint("project_id", "capture_seq", name="uq_design_quick_snapshot_sequence"),
        UniqueConstraint("project_id", "id", name="uq_design_quick_snapshot_project_id"),
        CheckConstraint("length(id)=32 AND id NOT GLOB '*[^0-9a-f]*'"),
        CheckConstraint("typeof(capture_seq)='integer' AND capture_seq>=1"),
        CheckConstraint(
            "kind='data_only' AND origin IN ('scheduled','restore_protection') AND storage_source='live_history'"
        ),
        CheckConstraint("codec='quick-zlib-v1' AND snapshot_schema=1 AND restorable_version=1"),
        CheckConstraint("typeof(stored_bytes)='integer' AND stored_bytes BETWEEN 1 AND 33554432"),
        CheckConstraint("typeof(expanded_bytes)='integer' AND expanded_bytes BETWEEN 1 AND 33554432"),
        CheckConstraint("typeof(payload)='blob' AND length(payload)=stored_bytes"),
        CheckConstraint("length(source_revision) BETWEEN 1 AND 160"),
        CheckConstraint("length(label) BETWEEN 1 AND 100 AND length(remark)<=2000 AND length(creator_name)<=255"),
        *(_hash_constraint(name) for name in ("stored_hash", "content_hash", "restorable_hash")),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("project.id", ondelete="CASCADE"), index=True)
    capture_seq: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    source_revision: Mapped[str] = mapped_column(String(160))
    creator_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    creator_name: Mapped[str] = mapped_column(String(255))
    label: Mapped[str] = mapped_column(String(100))
    remark: Mapped[str] = mapped_column(Text, default="")
    kind: Mapped[str] = mapped_column(String(16), default="data_only")
    origin: Mapped[str] = mapped_column(String(24))
    storage_source: Mapped[str] = mapped_column(String(16), default="live_history")
    codec: Mapped[str] = mapped_column(String(24))
    snapshot_schema: Mapped[int] = mapped_column(Integer)
    restorable_version: Mapped[int] = mapped_column(Integer)
    stored_bytes: Mapped[int] = mapped_column(Integer)
    expanded_bytes: Mapped[int] = mapped_column(Integer)
    stored_hash: Mapped[str] = mapped_column(String(64))
    content_hash: Mapped[str] = mapped_column(String(64))
    restorable_hash: Mapped[str] = mapped_column(String(64))
    payload: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)


class DesignQuickReview(Base):
    __tablename__ = "design_quick_review"
    __table_args__ = (
        ForeignKeyConstraint(
            ("project_id", "target_id"),
            ("design_quick_snapshot.project_id", "design_quick_snapshot.id"),
            ondelete="CASCADE",
        ),
        CheckConstraint("length(id)=32 AND id NOT GLOB '*[^0-9a-f]*'"),
        CheckConstraint("typeof(proposal_count)='integer' AND proposal_count BETWEEN 0 AND 5000"),
        *(
            _hash_constraint(name)
            for name in (
                "token_hash",
                "target_hash",
                "current_hash",
                "result_hash",
                "contract_hash",
                "proposal_digest",
            )
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("project.id", ondelete="CASCADE"), index=True)
    actor_user_id: Mapped[int] = mapped_column(Integer, index=True)
    owner_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_id: Mapped[str] = mapped_column(String(32), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    target_hash: Mapped[str] = mapped_column(String(64))
    source_revision: Mapped[str] = mapped_column(String(160))
    current_hash: Mapped[str] = mapped_column(String(64))
    result_hash: Mapped[str] = mapped_column(String(64))
    contract_hash: Mapped[str] = mapped_column(String(64))
    proposal_digest: Mapped[str] = mapped_column(String(64))
    proposal_count: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class DesignRestoreRequest(Base):
    """Presence means committed success; scalar snapshot references survive payload loss."""

    __tablename__ = "design_restore_request"
    __table_args__ = (
        UniqueConstraint("project_id", "actor_user_id", "request_id", name="uq_design_restore_request_identity"),
        CheckConstraint("length(request_id)=32 AND request_id NOT GLOB '*[^0-9a-f]*'"),
        CheckConstraint("length(target_id)=32 AND target_id NOT GLOB '*[^0-9a-f]*'"),
        CheckConstraint("length(protection_id)=32 AND protection_id NOT GLOB '*[^0-9a-f]*'"),
        CheckConstraint("target_origin IN ('scheduled','restore_protection')"),
        CheckConstraint("typeof(retired_proposals)='integer' AND retired_proposals BETWEEN 0 AND 5000"),
        CheckConstraint("length(CAST(receipt_json AS BLOB)) BETWEEN 1 AND 4096"),
        CheckConstraint("length(resulting_revision) BETWEEN 1 AND 160 AND length(actor_username)<=255"),
        *(_hash_constraint(name) for name in ("input_hash", "target_hash", "protection_hash")),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("project.id", ondelete="CASCADE"), index=True)
    actor_user_id: Mapped[int] = mapped_column(Integer)
    actor_username: Mapped[str] = mapped_column(String(255))
    request_id: Mapped[str] = mapped_column(String(32))
    input_hash: Mapped[str] = mapped_column(String(64))
    committed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    target_id: Mapped[str] = mapped_column(String(32))
    target_origin: Mapped[str] = mapped_column(String(24))
    target_hash: Mapped[str] = mapped_column(String(64))
    protection_id: Mapped[str] = mapped_column(String(32))
    protection_hash: Mapped[str] = mapped_column(String(64))
    resulting_revision: Mapped[str] = mapped_column(String(160))
    retired_proposals: Mapped[int] = mapped_column(Integer)
    receipt_json: Mapped[str] = mapped_column(Text)


QUICK_ACCOUNTING_MAX = 2**53 - 1
QUICK_ACCOUNTING_COLUMNS = (
    "scheduled_stored_bytes",
    "protection_stored_bytes",
    "scheduled_snapshot_count",
    "protection_snapshot_count",
)


def _accounting_constraint(column: str) -> CheckConstraint:
    return CheckConstraint(f"typeof({column})='integer' AND {column} BETWEEN 0 AND {QUICK_ACCOUNTING_MAX}")


class DesignQuickSafetyState(Base):
    """Private accounting only; H1 does not enforce or configure admission budgets."""

    __tablename__ = "design_quick_safety_state"
    __table_args__ = (
        CheckConstraint("id=1 AND typeof(id)='integer'"),
        CheckConstraint("accounting_version=1 AND typeof(accounting_version)='integer'"),
        CheckConstraint(
            "(scheduled_limit_bytes IS NULL AND protection_limit_bytes IS NULL) OR "
            "(scheduled_limit_bytes IS NOT NULL AND protection_limit_bytes IS NOT NULL "
            "AND typeof(scheduled_limit_bytes)='integer' AND typeof(protection_limit_bytes)='integer' "
            f"AND scheduled_limit_bytes BETWEEN 1 AND {QUICK_ACCOUNTING_MAX} "
            f"AND protection_limit_bytes BETWEEN 1 AND {QUICK_ACCOUNTING_MAX})"
        ),
        *(_accounting_constraint(name) for name in QUICK_ACCOUNTING_COLUMNS),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    accounting_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    scheduled_limit_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    protection_limit_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    scheduled_stored_bytes: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    protection_stored_bytes: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    scheduled_snapshot_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    protection_snapshot_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class DesignQuickStatus(Base):
    __tablename__ = "design_quick_status"
    __table_args__ = (
        UniqueConstraint("project_id", name="uq_design_quick_status_project"),
        CheckConstraint("typeof(last_capture_seq)='integer' AND last_capture_seq>=0"),
        CheckConstraint(
            "(project_id IS NULL AND key='round' AND last_capture_seq=0 AND capture_status IS NULL AND cleanup_status IS NULL) "
            "OR (project_id IS NOT NULL AND key='project:'||project_id AND round_status IS NULL)"
        ),
        _status_constraint("capture_status", CAPTURE_STATUS_CODES),
        _status_constraint("cleanup_status", CLEANUP_STATUS_CODES),
        _status_constraint("round_status", ROUND_STATUS_CODES),
        *(_accounting_constraint(name) for name in QUICK_ACCOUNTING_COLUMNS),
        CheckConstraint(
            "project_id IS NOT NULL OR (" + " AND ".join(f"{name}=0" for name in QUICK_ACCOUNTING_COLUMNS) + ")"
        ),
    )

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("project.id", ondelete="CASCADE"), nullable=True)
    last_capture_seq: Mapped[int] = mapped_column(Integer, default=0)
    last_checked_revision: Mapped[str | None] = mapped_column(String(160), nullable=True)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_captured_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    failed_revision: Mapped[str | None] = mapped_column(String(160), nullable=True)
    capture_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    cleanup_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    round_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    cleanup_reason: Mapped[str | None] = mapped_column(String(48), nullable=True)
    scheduled_stored_bytes: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    protection_stored_bytes: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    scheduled_snapshot_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    protection_snapshot_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
