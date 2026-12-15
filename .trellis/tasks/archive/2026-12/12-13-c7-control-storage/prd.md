# C7A — Private Control and Storage

## Goal / Authority

Provide the durable private primitives for C7, not a backup job. Parent `11-15-system-full-backups` R1/R5/R7/R8 and AC1/4/5/6/7/9 apply. Full-tier slice of ONE multi-task relay; no task-wide acceptance on this return. Human approved the six-task graph and, after the two-failure diagnosis, the trusted-directory continuation in parent `research/redo-trusted-directory-continuation.md`. That document owns revised F1 acceptance, concrete permission/ancestor/durability rules and ONE additional consolidated round3; historical failed2/2 and issue evidence remain, no reset or automatic round4.

## Requirements

- Implement only A paths/resources in parent `research/multi-task-restart.md`; read its frozen seam contract. No captured business data or product-export changes.
- Private external control catalog/policy/due/request/result, safe roots, immutable manifest/limits/leases and faithful provenance. Current source `database_export_service.py:7–9` is product-only and is NOT a full-backup primitive.
- Config root/env must stay hermetic; strict existing quick YAML unchanged. Reject unsafe links/aliases/case collisions, no overwrite, no arbitrary traversal; actual sensitive content never enters public DTO/logs.

## Acceptance

1. RED→GREEN tests prove request replay/conflict/single-active ownership, phase transitions, date claims, non-rewound policy and atomic control outcomes.
2. Safe root/manifest/lease/count/byte/time boundaries tested exact/+1, link/path/shared-member/missing/hash failures; preserve unknown files. Revised F1 requires trusted ancestors, service-owned0700 root/layout and0600 control/companions, access-time substitution refusal, explicit WAL+FULL and crash-recovery tests, terminal close; same-UID within-gap mutation remains historical out-of-scope FAIL, never PASS.
3. Config/env isolation test passes without real config; five compatibility checks preserve source legacy values/identity/case/free text, import/export behavior and source rollback.
4. Return stable seam signatures/evidence/exit codes and quiesce. Only then main may approve C/D consumption; no successor edits A files.

## Scope / Dependencies

Ready with approved frozen spec, independent of B/E. Exact exclusive paths and progress `relay-progress-A.md` are centralized in parent restart plan §A; all other task artifacts read-only. Local test `python -m pytest tests/test_system_backup_control.py tests/test_system_backup_manifest.py tests/test_system_backup_storage_safety.py tests/test_system_backup_config.py tests/test_test_environment_isolation.py` under the existing venv, per-slice temp/cache. No new dependencies, production/Git/cleanup actions. Scope or seam doubt returns to main before editing.
