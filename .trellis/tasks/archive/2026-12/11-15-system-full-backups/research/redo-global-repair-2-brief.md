# Final Global Repair Round2/2 — A F1 Dispatch Brief

## Authority / No Scope Expansion

Human directed “agy审查一遍派发的信息再交给sonnet”. agy reviewed the minimized de-identified brief (process0, structured SUCCESS,0tool events); content NEEDS_CHANGES. Main adopted all necessary briefing corrections in this document; actual11file whitelist is restored below. This is ONE Sonnet successor taking over from host-completed c7A-repair1, not a parallel A writer. Main owns review/acceptance/task metadata. External review did not authorize extra files/architecture/rounds, and did not inspect or approve code. Current C7 still Full, all earlier production/privacy/Git limits remain.

This is **global round2 of2 across A–F**, not new task/local budget. Stable F1 has one unsuccessful targeted repair, evidence `redo-round1-main-recheck.md` and `/tmp/c7-main-A-r1-recheck-zo3flgjq/report.json` (original exit1). Initial setup refusal now works; after cached initialization, replacing root with a symlink still lets save_policy write another synthetic DB. Original criterion is ALL catalog access safe before unintended side effects. F2 required provenance and F3 common owner must not regress. Existing default/bounds unchanged.

## Precise Whitelist (11 source/test files +1 status)

1. `backend/src/services/system_backup_errors.py`
2. `backend/src/services/system_backup_types.py`
3. `backend/src/services/system_backup_storage.py`
4. `backend/src/services/system_backup_manifest.py`
5. `backend/src/services/system_backup_control.py`
6. `backend/src/config.py`
7. `backend/tests/test_test_environment_isolation.py`
8. `backend/tests/test_system_backup_control.py`
9. `backend/tests/test_system_backup_manifest.py`
10. `backend/tests/test_system_backup_storage_safety.py`
11. `backend/tests/test_system_backup_config.py`

Only actual F1 necessary subset may change; do not touch unrelated items merely because listed. Sole writable task exception parent `relay-progress-A.md`. Everything else, including this/other research, PRD/design/manifests/task.json, main relay-state/session.log, all B–F source/progress and frontend is read-only. No new helper/test/source paths, packages, runtime service, driver/VFS/deployment change or synthetic OS permissions widening without main/human scope gate. Do not change expected safety assertions just to get green.

## Gate0 — Feasibility Before Production Changes

Read actual returned A control/storage and relevant existing platform primitives. Before patching production, verify whether existing Python SQLite binding and supported OS primitives can establish safe identity for ALL catalog opens/transactions/reconnections, including main DB and WAL/SHM/journal paths and open/recovery side effects. Generic current official docs and bounded isolated synthetic probes are allowed. Do not invent SQLite URI flags or claim a valid FD for main DB also secures companion names. A process-only mutex cannot prevent filesystem path substitution.

If the available technique cannot close the original criterion within existing source/dependency/platform contract, **stop BLOCKED before production patch**, with original process exits, minimal synthetic proof/target hashes, affected platform/primitive limitations and proposed next plan. Do not manufacture GREEN via static pre-checks, after-write validation, disabled writes, silently disabling the feature or assuming a different threat/platform contract. Main decides any material redesign with human; diagnosis does not grant a third repair.

## Implementation and Test Boundary

If Gate0 is feasible, write owned regressions first and prove RED, then minimal F1 correction, then GREEN. All entry paths: initialize, cached subsequent get/save and other control reads/writes, transaction establishment, reconnect and reused store/connection. Pin/validate root, ancestor/control file identities before unintended filesystem/SQLite effects, with explicit permission/safe-platform refusal. Retain no-follow/no-hardlink/nonregular/overlap bounds, private semantics, F2 closed provenance/source-final distinction and F3 transactional full/restore exclusivity.

Test initial root/file link failures AND post-initialization root/ancestor/file rename/substitution; hardlink/nonregular/permission failures; safe unchanged repeated usage and concurrent/transaction paths. Include a deterministic check/open race where supported technique claims protection. Hooks/injection must be test-controlled/internal, no public endpoint/env flag/production semantics bypass or new dependency. Failure assertions check target bytes/metadata and no stray DB/journal writes outside owned target, not just an error after damage. No actual private/production data or service/file-picker/browser actions.

External HTTP/JSON/API contracts are frozen. Necessary internal owned seam changes may be returned with exact signature/semantics for main to freeze before any dependent; no B/C/D/E source changes by successor. If necessary edits or platform guarantees lie outside whitelist/contract, stop with precise BLOCKED report, not a second unplanned integration writer.

## Verification / Finish-or-Stop

Use existing venv, isolated `/tmp/c7-redo-A-r2-<unique>` basetemp/cache/pycache, scoped proxy unset and CRF_DISABLE_BACKGROUND_JOBS=1. Run owned4new suites+test_test_environment_isolation/test_config/test_design_quick_policy_config and exact original path-substitution reproduction. Format/F-check ONLY changed owned files; source state/hash/original exits/log paths preserved. No coverage/full-suite/baseline replacement or independent-review claim. Main reruns original criterion on returned exact state.

Success: quiescent handback with exact files, RED/GREEN/original exits, all catalog entries covered, source-state/evidence and internal seam changes. BLOCKED/FAIL: same evidence plus unsupported primitive/platform/counter/untouched-target diagnostics; no false “safe”, no silent refusal of all normal operation to pass. Return English<=25lines Files Modified / Verification Results / Open Questions; no full logs/diffs/transcripts. No peers/agy/recursive tests/review writers; denial stops, never reroute permissions.

If this last round fails the same criterion, global2/2 exhausted and F1 reaches two failed repairs: main applies independent diagnosis protocol but NO third implementation without new human authority. If verification blocked, record BLOCKED, never count it as success/failure evidence or reset budget. B/C/D/F remain unlaunched until proper predecessor success; full task-wide T and final two-perspective audit still await every slice completion, not this handback alone. No commit/merge/push/reset/clean/task archive/worktree/branch deletion, new dependencies/runners/CI/providers/settings, production/real DB/config/credentials or deployment.
