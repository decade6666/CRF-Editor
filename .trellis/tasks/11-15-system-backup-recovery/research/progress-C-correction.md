# C Correction Round 5 — Progress and Evidence

- Task: `11-15-system-backup-recovery`
- Worktree/branch: `/home/decade/crf-editor-c8-exec`, `task/system-backup-recovery-exec`, HEAD `e32c466` (no commit).
- Authority: human selected "批准 C 限定一次（推荐）" — one C-only correction, total corrective rounds used = 5 (no autonomous 6th/reset).
- Scope kept: sole product writer; no main product edits. Product files changed: 4 C service modules. Test files changed: 3 owned C tests. `design_revision_service.py` and `recovery_storage_helpers.py` unchanged (hashes match `C-correction-worker-before.json`). No A/control/types/generation/B/main/auth/Agent/C7/database/UI/config/deps/runners/other tests/new modules/worktrees touched.

## Files changed

- `/home/decade/crf-editor-c8-exec/backend/src/services/system_recovery_storage.py`
  - `PHASE_SECONDS`, `WorkGuard`, `phase_guard`, `_guard_from`, `_cancelled`; real `time.monotonic` defaults propagated through chunked copy/hash/read/rename/scan.
  - `hash_file_stream` bounded streaming SHA-256; `read_file_verified` max-bytes+guard; `copy_file_verified`/`rename_durable`/`scan_tree` deadlines and stop; `scan_tree` fails closed on `os.walk` errors.
  - `h2_admission_reserve`: per-defined-side reserve with NULL/unconfigured side paused and contributing 0, final MAX; refuses broken/half-NULL/out-of-range.
  - `build_layout` / `_validate_namespace_device`: per-namespace active/parent/sibling same-device, trusted-report device, mount-boundary refusal; distinct namespaces may differ.
- `/home/decade/crf-editor-c8-exec/backend/src/services/system_recovery_protection.py`
  - Guard/deadline/stop propagation; SQLite backup API `pages=256` with progress cancellation; streaming DB hash (removed whole-DB `read_bytes`).
  - `current_trusted_snapshot`; `load_protection` binds immutable provenance to current trusted installation/control identity and accepts earlier counters as history while refusing future counter, same-counter wrong generation, foreign install/control.
  - Inventory capture limit `BackupLimits(max_active_projects=100000)` for approved 100000 project states.
- `/home/decade/crf-editor-c8-exec/backend/src/services/system_recovery_verify.py`
  - Guard/deadline/stop/clock through resolve/preview/verify; SQLite progress handler; streaming DB hashing; 100000 state cap.
  - Candidate verification now runs schema fingerprint, required tables/triggers, H2, project states and reference closure before expensive `integrity_check`/`foreign_key_check`.
- `/home/decade/crf-editor-c8-exec/backend/src/services/system_recovery_service.py`
  - Constructor `clock`/`stop`; phase guards bounded by per-phase limits and 1800 s overall deadline; rollback guard additionally bounded by durable attempt deadline; guards propagated through all public phase paths and I/O.
  - Attempt-aware deterministic step IDs (`attempt` in hash), immutable failed intents, prior-step reconciliation by recorded identity, retry allowed only on a new permitted attempt; bounded under 64 intents.
  - Companion verification allows consumed/changed WAL/SHM/journal only when active DB is verified transformed to rollback states with zero unrevoked credentials (or lineage already rollback); second-boot convergence tested.
  - Post-fence finalization covers target activation/receipt/completion in the rollback try; `OUTCOME_UNKNOWN` does lookup first, never undoes durable `completed`, returns authoritative outcome or raises unknown without rollback; proven non-completed rolls back.
  - Receipts record `control_phase`, `rollback_attempt`, `authority` (`tentative`→`authoritative`); new public `read_authoritative_receipt(...)` requires authoritative terminal phase/receipt and rejects tentative/stale/mismatched/missing receipts.
  - Idempotent fixed-plan/switch/intent sidecar rewrites; real D1 `soft_revoke_agent_credentials` hook exercised in one activation transaction.
- `/home/decade/crf-editor-c8-exec/backend/tests/test_system_recovery_storage.py` (+6 tests: mixed H2 MAX, deadline/stop chunk boundaries, sibling device/mount refusal, scan fail-closed, phase guard/streaming hash, schema-before-integrity guard).
- `/home/decade/crf-editor-c8-exec/backend/tests/test_system_recovery_protection.py` (+5 tests: historical provenance after later fence/refusals, streaming+guard capture, trusted snapshot/missing marker, oversized inventory cleanup, 100000 project states).
- `/home/decade/crf-editor-c8-exec/backend/tests/test_system_recovery_switch.py` (+14 tests: rename retry immutable history, post-fence activation/receipt/completion rollback, OUTCOME_UNKNOWN lookup, WAL consumed after rollback commit convergence, stop/deadline public propagation, fresh-service disk reload, reconcile ambiguous/unproven, abort stale/fence, resume tampered/missing sidecars, second rollback failure block/evidence, complete-attempt fault convergence, repeated cycle/tampered sidecars, authoritative receipt reader, actual D1 hook).
- `/home/decade/crf-editor-c8-exec/.trellis/tasks/11-15-system-backup-recovery/research/C-contract.md` updated with correction contracts/evidence/limits.
- This file added.

## RED → GREEN evidence

- Before correction, main-owned private read-only probes recorded 7 failing protective tests (6 priority + 1 device), each with 5 environment-isolation guards passing, no fixture/import errors.
- After storage-only implementation, probe run was 4 failed / 3 passed; after full implementation final run: `7 passed in 3.19s`, exit 0 (`/tmp/crf-c8-exec-8J0sYD/C-correction-final-main7-01.txt`). Probes were never edited; both SHA-256 hashes match `C-correction-main-before.json` (`3da49af3…`, `667f6268…`).
- Owned C tests: baseline original 30 passed; final 55 passed (`test_system_recovery_storage.py` 17, `test_system_recovery_protection.py` 12, `test_system_recovery_switch.py` 26). The 25 added owned tests were authored alongside the fix (no separate pre-fix RED run for them); the main probes and existing baseline were the RED oracle.

## Commands and original exits (final)

- C-only tests:
  `cd /home/decade/crf-editor-c8-exec/backend && /tmp/crf-a1-pytest.sh tests/test_system_recovery_storage.py tests/test_system_recovery_protection.py tests/test_system_recovery_switch.py -q`
  → exit 0, `55 passed, 1 warning in 34.64s` (`/tmp/crf-c8-exec-8J0sYD/C-correction-final-C30plus-01.txt`).
- Main immutable probes:
  `/tmp/crf-a1-pytest.sh /tmp/crf-c8-exec-8J0sYD/test_C_main_priority_repros.py /tmp/crf-c8-exec-8J0sYD/test_C_main_device_repro.py -q`
  → exit 0, `7 passed in 3.19s` (`C-correction-final-main7-01.txt`).
- Combined C tests + probes with focused coverage:
  `... tests/test_system_recovery_{storage,protection,switch}.py /tmp/crf-c8-exec-8J0sYD/test_C_main_priority_repros.py /tmp/crf-c8-exec-8J0sYD/test_C_main_device_repro.py -q --cov=src.services.system_recovery_verify --cov=src.services.system_recovery_storage --cov=src.services.system_recovery_protection --cov=src.services.system_recovery_service --cov=src.services.design_revision_service --cov-report=term-missing --cov-report=json:/tmp/crf-c8-exec-8J0sYD/C-correction-cov-final-02.json`
  → exit 0, `62 passed, 1 warning in 39.34s` (`C-correction-final-tests-cov-02.txt`).
- Bridge/D1/auth regression set → exit 0, `412 passed in 26.23s` (`C-correction-bridge-regressions-final.txt`).
- C6 regression set (`test_design_revision.py`, `test_design_revision_boundary.py`, `test_design_restore_apply_graph.py`, `test_design_restore_apply_api.py`) → exit 0, `154 passed in 19.74s` (`C-correction-C6-regressions-final.txt`).
- Extra C6/control/generation (`test_design_revision_report.py`, `test_design_revision_storage.py`, `test_design_revision_transition.py`, `test_system_recovery_control.py`, `test_system_recovery_generation.py`) → exit 0, `139 passed in 16.50s` (`C-correction-extra-c6-control-final.txt`).
- Scoped `ruff check --select F` on 9 owned files → exit 0 (`C-correction-final-lint-F-01.txt`).
- Scoped `ruff format --check` on 9 owned files → exit 0 (`C-correction-final-format-01.txt`).
- `git diff --check` → exit 0 (`C-correction-final-diff-check-01.txt`).

## Focused coverage (final JSON)

- `system_recovery_storage.py`: 549/655 = 83.82%
- `system_recovery_protection.py`: 436/505 = 86.34%
- `system_recovery_verify.py`: 361/448 = 80.58%
- `system_recovery_service.py`: 1095/1357 = 80.69%
- Four new C modules combined: 2441/2965 = 82.33%
- `design_revision_service.py` full file: 298/355 = 83.94% (C8 appended section unchanged)

Only focused coverage was measured; no global coverage floor claim.

## Source freeze / scope invariants

- Compared `C-correction-main-before.json` and `C-correction-worker-before.json`: changed paths are exactly the 4 C product files and 3 owned C test files. No non-owned frozen source changed; helper and `design_revision_service.py` unchanged.
- `design_revision_service.py` old C6 non-import AST prefix unchanged; appended C8 names do not shadow existing names.
- No commit/push/merge/worktree/branch action; no background jobs, servers or dangling test processes left running.

## Public contract notes

- New optional keyword arguments (`deadline`, `stop`, `clock`) on public I/O/resolve/preview/protection/service paths preserve existing call compatibility.
- New exports: `PHASE_SECONDS`, `WorkGuard`, `phase_guard`, `hash_file_stream`; `current_trusted_snapshot`; `SystemRecoveryService.read_authoritative_receipt`.
- Receipt JSON gains `control_phase`, `rollback_attempt`, `authority`; consumers must use `read_authoritative_receipt` and refuse tentative receipts.

## Unowned seams retained (not fixed here)

- A2: `TARGET_KINDS` only `full_set` (protection kind needs A2 extension); control projection lacks target-admin proof fields (temporary read-only SQL seam) and catalog/epoch/pin binding; C7 epoch/drain adapter absent; no catalog-hash field in protection v1.
- B: `RecoveryStartupCallbacks` auth adapter, pre-fence boot admin readiness, post-resume `artifact_count == 0` conflict with retained evidence; no production coordinator/startup wiring.
- D: production `ActivatedAdminExpectation` adapter (plan id/principal/account digest/generation snapshot/lifecycle validator) not built; only `soft_revoke_agent_credentials` hook is injected and tested in C transactions.
- C7: only verified read-only package use; no C7 run creation/mutation/fake provenance.

## Bounded evidence and crash limits

- Main probes use synthetic later snapshot, fixture boot IDs, injected kernel `stat` device values and whole-DB read guard; they are NOT an actual OOM, OS reboot or real mount-topology test.
- Deadlines/stops are cooperative: checked between bounded chunks and via SQLite progress handlers; a single blocking kernel `fsync`/syscall cannot be interrupted mid-call. Chunked streaming/backup eliminates whole-DB application buffers (8 GiB path is bounded, not load-tested at scale).
- No real power-cut/filesystem crash consistency, native Word/WPS, HTTP/browser coordinator, production-scale, full backend suite, full coverage, build/install, security review, or C8/production PASS is claimed. Original A/B/D/C7 contracts and residuals remain unwired dependencies.

## Quiescence

- Work stopped after the one approved correction; no automatic sixth round requested or started. No commit was made; main worktree untouched.
