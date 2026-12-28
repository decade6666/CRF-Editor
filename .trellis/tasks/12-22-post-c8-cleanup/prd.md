# C8 合并后的后端收尾清理

Parent: `12-22-code-slimming` (ownership map and session rules).

**Blocked until `11-15-system-backup-recovery` is merged into `main`.** Do not start or create a worktree before then. All names below were found on `5ef0335`; re-scan after the merge, because C8 may have started using them.

## Goal

Finish the cleanup in files that C8 is changing now, and settle code that only tests use.

## Requirements

1. Delete if still unreferenced: `background_jobs.py` `system_backup_available`; `system_backup_inventory.py` `_refuse_nonregular`, `_open_regular`.
2. Remove unused imports and variables in the former C8 files, such as `database.py` and `routers/import_docx.py`. Remove repeated local `import logging` / `import re` in `database.py`. Migration behavior stays unchanged.
3. Classify each item referenced only by tests as *used by C8*, *kept on purpose* or *dead*, and show the user the table. Remove a dead item and its dedicated tests only after approval:
   - `system_backup_*`: `with_changes`, `release_active_owner`, `attempts_for`, `file_bytes`, `active_projects`, `list_records`, `reset_previews`, `reset_policy_previews`, `protect_latest`, `make_tick`, `startup_grace_remaining`, `control_path`, `remove_known_tree`, `RunIdentity`, `acquire_owner`, `system_provenance_available`
   - others: `policy_to_control`, `save_config`, `no_store`, `update_inline_mark`, `restorable_design_hash`, `invalidate_project_design`, `_set_task`, `windows_worker_job`, `plan_unified_table_width`, `decision_allows_publication`

## Acceptance criteria

- [ ] C8's merge commit is recorded here before work starts.
- [ ] Every item above has a recorded outcome.
- [ ] Upgrading an old database and starting twice gives the same schema and data as before the change.
- [ ] Full backend suite passes; coverage is at least 80% and not below the pre-change figure.

## Handoff
