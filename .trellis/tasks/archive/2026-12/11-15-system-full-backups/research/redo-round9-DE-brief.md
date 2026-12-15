# Approved additional round9 — D/E repairs (2026-12-14)

## Authority, lifecycle and model

Human said “继续” directly after main proposed ONE additional consolidated round9 fixing confirmed D1–D7 and E1 only. This authorizes the proposed bounded correction and successful downstream continuation, NOT a reset or unlimited round10. Original D/E writers have host completion evidence and no reachable agents remain at prelaunch. Main owns task metadata/inventory/final acceptance; two fresh Sonnet-requested native implementers own disjoint D/E scopes below. Actual identities are not exposed; no verified model-diversity claim. No recursive dispatch or worker agy invocation. Duration unknown. Concurrency budget2 retained. D backend and E frontend temporary test resources are separate.

Latest maintained relay now resides in primary checkout `.claude/skills/trellis-relay/SKILL.md`; earlier user-level path is absent. Its simplified defaults do not cancel this task's already-approved explicit model choices, independent-testing/final-two-audit gates or accumulated repair caps. Keep all stronger task-specific guards. Do not create another task/worktree or reinitialize relay. Worktree `/home/decade/crf-editor-c7`, branch `task/system-full-backups`, HEAD `f96a75ad1f7ee6506177b4713e69f9380cc9f090`.

## Read context

Read own child manifests/PRD/design/implement, this brief, parent `research/redo-D-main-recheck.md`, frozen `research/multi-task-contracts.md`, parent design:31–59/75–105, and relevant backend/frontend specs. Old status/repair proposals are history when inconsistent with this brief. Predecessor A/B/C code is stable read-only input. E MUST NOT read backend source while D writes; use frozen contract and the confirmed real lower-hex32 identity fact.

## Exclusive write scopes

### D owner: original17 paths only

1. `backend/src/services/system_backup_admin.py`
2. `backend/src/services/system_backup_worker.py`
3. `backend/src/services/system_backup_scheduler.py`
4. `backend/src/services/system_backup_retention.py`
5. `backend/src/routers/system_backups.py`
6. `backend/src/schemas/system_backup.py`
7. `backend/main.py`
8. `backend/src/background_jobs.py`
9. `backend/tests/test_restore_writer_inventory.py`
10. `backend/tests/test_background_jobs_flag.py`
11. `backend/tests/test_quick_history_loop.py`
12. `backend/tests/test_docx_temp_isolation.py`
13. `backend/tests/test_system_backup_api.py`
14. `backend/tests/test_system_backup_jobs.py`
15. `backend/tests/test_system_backup_scheduler.py`
16. `backend/tests/test_system_backup_retention.py`
17. `backend/tests/test_system_backup_transport.py`

Task-artifact exception ONLY parent `relay-progress-D.md`. No A/B/C/frontend/new source/test files. Especially do not edit main-owned `test_system_backup_file_mutations.py`. All17 are allowed only as needed for D1–D7, not blanket refactor/lint cleanup. Preserve each original test's behavior unless its fixture demonstrably conflicts with truthful stronger verification; add real positive fixtures, never weaken an assertion to get GREEN.

### E owner: exactly3 paths

- `frontend/src/composables/useSystemBackups.js`
- `frontend/tests/systemBackups.test.js`
- `frontend/tests/component/SystemBackupsPanel.spec.js`

Task-artifact exception ONLY parent `relay-progress-E.md`. No other frontend/backend/task files, no extra temporary copies in repository. Prior E out-of-scope creation/removal incident remains recorded and must not recur. E can read original frontend8 scope read-only. No useApi/host/panel/component behavior changes except tests within3paths; unexpected further fixture impact => report BLOCKED.

## D acceptance (all seven; tests first)

D1 Exact deletion binding: `cleanup(...target_set_id=B)` must reject stored A preview with409 `SYSTEM_BACKUP_PREVIEW_MISMATCH` BEFORE ANY tombstone/pin/deletion mutation. Preserve actor/auth-generation/operation/id/hash/TTL/policy/current-protection checks. Add service AND real HTTP negative test; positive same-target deletion remains covered.

D2 Last-good safety: identify newest fully content-verified usable set, not merely catalog `usable=True`; retain its proof/reader lease and necessary durable pin through destructive cleanup. Corrupt newer sets cannot make sole older good point eligible. If no safe point can be established, select/delete nothing and expose an existing closed warning (existing response warnings, or explicit safe bounded host logging where no warning response exists). Keep manual/protection/current reader/active/C8 pins protected. Verification failures are not zero/usable. Cover all-corrupt/no-good, newer-corrupt/older-good, valid positive cleanup, concurrent reader/removal protections. Preview/execution must agree safely; do not make `build_preview` return unsafe eligibility and rely on execution alone. Reuse A/C read-only pin/lease/verified-member primitives. Internal D-only signatures may change if all D callers are updated; do not alter HTTP contracts or A/C files. A necessary unowned primitive change => BLOCKED with exact need.

D3 Transport reserve: before substantial spool allocation, validate actual target device against live DB device; same-volume admission `free >= 1GiB + 2*unused validated C6 protection headroom + bounded immediate output`; different-volume floor+output with device identity proved. Unknown device/accounting, missing/broken row and OS errors fail closed; insufficient/unknown space507 `SYSTEM_BACKUP_STORAGE_FULL` consistent with existing safe errors, no raw paths. Reuse existing C safety helper read-only where suitable; no C6 ledger mutation. Preserve total16GiB payload+128MiB header envelope, bounded stream and read lease. Add same/different/unknown device and valid/corrupt/missing reserve tests with realistic synthetic data. This is not general ZIP64/transport redesign.

D4 Manual admission: same actor/request/input replay remains first and returns existing outcome even if unavailable. A genuinely new unavailable request must not leave accepted run/active owner. A submission failure after claim must terminalize/release safely, preserving observable outcome and allowing later independent requests; do not terminalize already-running/replayed work. Cover unavailable, busy/submission exception and successful/replayed cases through HTTP. Keep409 UNAVAILABLE/BUSY and existing closed `{detail,code}` errors, no automatic resubmission/queue.

D5 Startup authorization: BEFORE publishing reconciliation can create new usable manual result, re-read current user existence, is_admin, username and auth_version. Revoked/removed/demoted/mismatched/unverifiable actor fails closed; terminate owned manual run as `failed` using existing `SYSTEM_BACKUP_INVALID_INPUT`/safe auth-expired detail convention, preserve stored actor/due/time/request provenance, no fabricated success or file deletion. Scheduled/system runs do not need an online admin. Cover actual synthetic current-user DB changes as well as recording callback ordering. No saved-token replay, no new auth API or predecessor changes.

D6 Duplicate JSON: all owned control request bodies reject repeated object keys at every nesting depth with400 `SYSTEM_BACKUP_INVALID_INPUT`, existing `{detail,code}`, no-store. Preserve bounded bodies (existing64KiB control and256KiB general limits, no new constants/config) and existing size-limit413. Preserve ordinary invalid JSON/type/unknown-key and auth semantics; use local duplicate detection before lossy normal schema parsing. Public HTTP top-level AND nested duplicates (same and differing values), legitimate body and oversize tests.

D7 Automatic retention: connect successful scheduled completion to CURRENT external retention policy. No cleanup before/instead of backup admission; no manual auto-eviction. Hold verified last-good protection as D2. On cleanup failure complete backup remains complete/usable; report separate honest existing warning/log evidence with bounded safe detail, not silent pass. Respect stop/drain; cleanup must be part of owned worker lifecycle, not detached background tasks. Cover actual host scheduled success + real tiny sealed-set cleanup, disabled age/size, failed/interrupted/stopping/no-safe-point and cleanup failure preserving backup outcome. Do not mock the retention code under test when proving this flow; spies/wrappers may observe, real implementation must execute.

## E acceptance (E1 only)

In `isSetProject` field `incarnation` and `isRecordDetail` field `project_incarnation`, use existing strict predicate matching `^[0-9a-f]{32}$`; reject integers, uppercase, short/long, whitespace, empty, null, missing. Validators return bool as before. Do not coerce or fabricate identity, alter integer project_id semantics or loosen other DTOs. Correct integer fixtures in both assigned test files and add two-field invalid/valid cases plus component browsing/record detail proof with realistic hex identity. Preserve polling/download/session/selection lifecycle behavior.

## RED/GREEN / resource rules

Workers first add durable regressions inside assigned test files, RUN targeted RED and retain original output, then minimal fixes, then affected GREEN/regressions. Read reproduction evidence rather than rewriting success criteria. Evidence root per writer: `tempfile.mkdtemp(prefix='c7-round9-D-' or 'c7-round9-E-')` outside repository. D: interpreter `/home/decade/.venvs/crf-editor/bin/python`; explicit `cd /home/decade/crf-editor-c7/backend` for every command; scrub proxy variables ONLY for test processes; per-root `PYTHONPYCACHEPREFIX`, pytest `--basetemp`, `-p no:cacheprovider`. Do not apply proxy scrub to agy (workers do not invoke agy).

D GREEN command: `python -m pytest tests/test_system_backup_api.py tests/test_system_backup_jobs.py tests/test_system_backup_scheduler.py tests/test_system_backup_retention.py tests/test_system_backup_transport.py tests/test_restore_writer_inventory.py tests/test_background_jobs_flag.py tests/test_quick_history_loop.py tests/test_docx_temp_isolation.py -q --tb=short -p no:cacheprovider --basetemp=<D-root>/green`. Also changed-file `python -m ruff format --check ...`, `python -m ruff check --select F ...`; report pre-existing omissions truthfully. No full backend suite/coverage during concurrent slice work.

E GREEN from `frontend/`: `node --test tests/systemBackups.test.js tests/useApiSystemBackupDownload.test.js`; `npm run test:component -- tests/component/SystemBackupsPanel.spec.js tests/component/SystemBackupsHost.spec.js`. Existing dependencies only; no npm install/full npm test/lint/build/shared dist/cache mutation or browser/service startup. Targeted commands can write only their existing required ignored tool cache, not lockfiles/config.

Main owns frozen external synthetic probes `/tmp/c7-main-D-recheck-IFWp/test_boundaries.py` (seven) and `test_incarnations.mjs`; workers may READ them but MUST NOT edit/run/clean them. Main rechecks after both return. Initial D proof used tiny integrity fixtures, not restoration acceptance; durable tests should strengthen appropriate boundaries with truthful real good sets. Tests that observe the normal module being fixed must not mock away that module. Prelaunch snapshot records exact owned/predecessor hashes; main compares after return. No temporary removal/cleanup without authorization; retain evidence.

## Stop/return

One additional consolidated round9 only. No blind second production patch after targeted verification still fails original criterion; report diagnosis/BLOCKED and pause, preserve failed output/counters. Invocation/setup corrections and expected initial RED are not repair rounds. If one slice passes and other fails/BLOCKED, keep BOTH deltas recoverably in place, do NOT revert/delete/reset or start F/T/final audit; main reports and asks for direction. Missing capability or scope must be reported, not solved by widening ownership/permissions/dependencies or weak fixtures.

Compact English final: Files Modified; RED command/original exit/evidence; GREEN commands/exits/counts; tested revision+dirty-state hash; omissions/coverage NOT RUN; remaining doubts; confirmation quiescent. Update only own progress path with current step/blocker, <=25line snapshot. No code/log/token dumps. Main reads actual diff and security implications before acceptance. Successful D/E return gates allow approved F; all A–F successful/quiescent precede fresh Sonnet testing-only T and final primary agy/Fable-fallback + separate Fable read-only perspective. No local tests/labels establish independent acceptance or model identity.

## agy predispatch review disposition

Bounded de-identified abstract review from existing `/tmp`, single JSON user record3346UTF8bytes; strict session-only no-tools settings, archived read-denial capability proof. Requested `gemini-4-neon-medium`, exposed actual identity unavailable. Original exit0, stderr empty, malformed0, tool events0, structured SUCCESS/nonempty NEEDS_CHANGES. Adopted: actual exact path manifests/local baseline snapshot; concurrency+resource isolation; preserve partial failure state; explicit commands/frozen main-probe ownership; RED evidence; precise errors/formula/actor rejection/validator semantics; compact return/BLOCKED contract. Generic code/real paths/private details were NOT sent; placeholder paths expanded only locally. No second call/reviewer-shopping or code-security PASS implied.
