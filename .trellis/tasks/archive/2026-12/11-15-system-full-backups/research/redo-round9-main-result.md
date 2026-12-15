# Round9 D/E return gate — 2026-12-15

## Verdict / authority

**FAIL / STOP: D2 remains incomplete.** E's narrowed3file correction passed main's local gate; D1/D3–D7 original probes now pass, but D2's explicit-delete/corruption/warning branches still violate the approved same-round acceptance. No D/E production changes were made by main during checking. Both native writers host-completed/quiescent. No F/T/final audit launch, no automatic round10. Keep both deltas and evidence, no rollback/deletion/reset. Historical failed rounds/extra approvals/E incident are unchanged.

Human's latest genuine authority was “继续” following the round9 proposal; automated handbacks/completion notifications grant nothing further. Main issue-counter classification: these remaining D2 checks are verification of round9, not a second repair or authority for another one; prior initial reproduction is not a failed repair. No two-failure diagnostic claim is made.

## State and ownership

- Task worktree `/home/decade/crf-editor-c7`, branch `task/system-full-backups`, HEAD `f96a75ad1f7ee6506177b4713e69f9380cc9f090` unchanged.
- Before54source snapshot `/tmp/c7-round9-before-_5czjxfz`; main after state `/tmp/c7-round9-main-D-f1AL4c/state.json` and `status.txt`. Map SHA256 `dc41b2663b34699a05f21d25c435d5eca90a1fd0f23066559f72d48b0bee7693`; status SHA256 `e9d7f7fda40e348f20b98290394129304efd614831229c52d92b9bc763653f1d`. All mapped A/B/C predecessors remain unchanged; exact8D +3E paths changed, no outside mapped source delta. Status snapshot preserves tracked and untracked state; the pre-existing source hash map alone does not attribute possible new unrelated paths.
- D `c7D-round9-safety/aee31291e2eebca39`, E `c7E-round9-identity/af1a2240cd9b49302`: host completion evidence, requested Sonnet, actual identities not exposed. Main checks are not fresh independent testing/review or model-diversity evidence.
- Main reviewed actual production diff (D4/E2 predicate fixes, capacity helper, JSON parser, worker authorization/retention lifecycle, retention reader/pins/cleanup), not only reports. D changed8/17paths; E3/3. Main inventory remains unchanged and passes6tests; no new mutation classification needed.

## Remaining D2 failures — all confirmed using synthetic data

1. **No safe point does not block explicit delete.** Generate a valid explicit-delete preview; corrupt every set's database member; execute same target. `_hold_last_good` yields `None`, but the explicit-delete branch continues to `_remove_set`, tombstones target and reaches `_unlink_exact`. A fault spy raises BEFORE any unlink. No real set/member deletion was performed. Source `backend/src/services/system_backup_retention.py:801–824`; the scheduled/cleanup branch has a no-safe-point guard but explicit-delete branch lacks it.
2. **Detected corrupt candidates retain catalog usability.** `_verify_usable` returns corrupt IDs, but `build_verified_candidates` discards `_corrupt`, reconstructing `Candidate.usable` and protection only from catalog. Corrupt40day-old set remains age-eligible with a newer good set present. Source `system_backup_retention.py:264–305` and `_candidates_with_latest:216–237`. This violates round9 D2 “verification failures are not zero/usable” and fail-safe corrupt/unknown retention; fixing only last-good selection was insufficient.
3. **Lost-safe-point execution has no required warning.** Make a normal cleanup preview, then corrupt every candidate. Execution refuses deletion with `cleanup_complete:false` but returns `warnings:[]`, because `_cleanup_result` hardcodes the empty list and execution discards verification warnings. Source `system_backup_retention.py:827–833,863–869`. Round9 explicitly required doing nothing **with a warning**, not a silent incomplete flag.

Temporary test `/tmp/c7-main-D-recheck-IFWp/test_round9_remaining.py` contains the exact3checks. Uses existing hermetic conftest and tiny sealed synthetic member fixtures; tests routing/hash/protection, not full SQLite recovery acceptance. Production data/config/credentials/uploads/services were not accessed.

## Commands and results (main)

Use `/home/decade/.venvs/crf-editor/bin/python`, explicit task `backend/` cwd, test-only proxy scrub, unique `PYTHONPYCACHEPREFIX`, `--basetemp`, `-p no:cacheprovider`.

- **PASS original0,7passed/68warnings/1.21s:** `PYTHONPATH=<task>/backend/tests:<task>/backend python -m pytest -p conftest /tmp/c7-main-D-recheck-IFWp/test_boundaries.py -q --tb=short -p no:cacheprovider --basetemp=/tmp/c7-main-D-recheck-IFWp/round9-probes`; log `round9-probes.log`. Original seven assertions now pass; this does not cover all approved branch acceptance.
- **FAIL original1,3failed/19warnings/.28s:** same isolated invocation with `/tmp/c7-main-D-recheck-IFWp/test_round9_remaining.py`, `--basetemp=/tmp/c7-main-D-recheck-IFWp/round9-remaining`; log `round9-remaining.log`. All three are target assertion failures, no setup/import failure.
- **PASS original0,180passed/108warnings/19.14s:** `python -m pytest tests/test_system_backup_api.py tests/test_system_backup_jobs.py tests/test_system_backup_scheduler.py tests/test_system_backup_retention.py tests/test_system_backup_transport.py tests/test_restore_writer_inventory.py tests/test_background_jobs_flag.py tests/test_quick_history_loop.py tests/test_docx_temp_isolation.py tests/test_system_backup_file_mutations.py -q --tb=short -p no:cacheprovider --basetemp=/tmp/c7-round9-main-D-f1AL4c/pytest`; log `assigned.log` there. D174 + inventory6.
- **PASS original0:** `python -m ruff check --select F` and `python -m ruff format --check` on the8changed D files; `git diff --check`0. No all-repo lint claim.
- **PASS E:** `node /tmp/c7-main-D-recheck-IFWp/test_incarnations.mjs` now both hextrue/integerfalse; node tests `systemBackups.test.js useApiSystemBackupDownload.test.js`32pass, Vitest `SystemBackupsPanel.spec.js SystemBackupsHost.spec.js`22pass/2files, all original0; actual E3file diff checked. `/tmp/c7-round9-main-E-ADWgvZ` contains output and frontend8path map `8296a0d97d6d5f1d6b253fb244d570f0f22369c28c4d53f468a58d0c40301576`.

Coverage unmeasured: neither >=80% nor no-decrease established by focused passes. F integration/docs, fresh task-wide Sonnet T/full backend/frontend/build/comparable coverage, final primary agy/Fable fallback + separate Fable audits, C5 real browser, Windows/Word/WPS/macOS/power-cut/production/large-data: **NOT RUN**. No commit/merge/push/reset/clean/dependency/production/service operations.

## Proposed next action (not authorized)

One explicit additional round10 confined to `backend/src/services/system_backup_retention.py` and `backend/tests/test_system_backup_retention.py`, one named writer and no concurrent edits. Close the three D2 omissions with durable RED tests, shared eligibility/safe-point guard across cleanup/delete/automatic paths, propagated warnings and existing error/pin/lease guarantees. Do not weaken tests, change HTTP shapes, touch A/C or add dependencies. Preserve current D1/D3–D7/E1 work and rerun original seven plus these three probes and affected regressions. If capability genuinely requires another file, stop for scope approval. No implementation, ownership transfer or additional round is authorized by this proposal; user direction required before writing.
