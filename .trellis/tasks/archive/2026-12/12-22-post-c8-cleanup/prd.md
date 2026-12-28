# C8 合并后的后端收尾清理

Parent: `12-22-code-slimming` (ownership map and session rules).

C8 is on main via 190c762 (first-parent, archived e18a39e); no separate merge required. All names below were found on `5ef0335`; re-scan after the merge, because C8 may have started using them.

## Goal

Finish the cleanup in files that C8 is changing now, and settle code that only tests use.

## Requirements

1. Keep live `system_backup_available` (background_jobs.py:382). Delete if still unreferenced: `system_backup_inventory.py` `_refuse_nonregular`, `_open_regular`.
2. Remove unused imports and variables in the former C8 files, such as `database.py` and `routers/import_docx.py`. Remove repeated local `import logging` / `import re` in `database.py`. Migration behavior stays unchanged.
3. Classify each item referenced only by tests as *used by C8*, *kept on purpose* or *dead*, and show the user the table. Remove a dead item and its dedicated tests only after approval:
   - `system_backup_*`: `with_changes`, `release_active_owner`, `attempts_for`, `file_bytes`, `active_projects`, `list_records`, `reset_previews`, `reset_policy_previews`, `protect_latest`, `make_tick`, `startup_grace_remaining`, `control_path`, `remove_known_tree`, `RunIdentity`, `acquire_owner`, `system_provenance_available`
   - others: `policy_to_control`, `save_config`, `no_store`, `update_inline_mark`, `restorable_design_hash`, `invalidate_project_design`, `_set_task`, `windows_worker_job`, `plan_unified_table_width`, `decision_allows_publication`

## Acceptance criteria

- [x] C8's merge commit is recorded here before work starts.
- [x] Every item above has a recorded outcome.
- [x] Upgrading an old database and starting twice gives the same schema and data as before the change.
- [x] Full backend suite passes; coverage is at least 80% and not below the pre-change figure.

## Handoff — 190c762 integrated, archive e18a39e

| Disposition | Names | Evidence / rationale |
| --- | --- | --- |
| Used by C8 | `file_bytes`, `remove_known_tree` | `system_recovery_protection.py:587`, `system_recovery_rollback_proof.py:147,178` |
| Keep | `with_changes`, `release_active_owner`, `attempts_for`, `list_records`, `reset_previews`, `reset_policy_previews` | Policy fixtures, owner and retry probes, bounded reader and test isolation |
| Keep | `plan_unified_table_width`, `restorable_design_hash`, `invalidate_project_design`, `windows_worker_job`, `save_config`, `decision_allows_publication` | Cross-stack parity, codec and revision contracts, platform coverage, file mutation inventory and separate release policy. No current runtime call found; do not infer safe removal. |
| No production reference found; retirement candidates only | `active_projects`, `protect_latest`, `make_tick`, `startup_grace_remaining`, `control_path`, `RunIdentity`, `acquire_owner`, `system_provenance_available`, `policy_to_control`, `no_store`, `update_inline_mark`, `_set_task` | Test references; require separate approval before deleting any code or tests. |

All 26 retained. `system_backup_available` remains live. 190 targeted cases passed, including restart and migration paths.

Verification: [integrated evidence and scope](../12-22-code-slimming/implement.md).
