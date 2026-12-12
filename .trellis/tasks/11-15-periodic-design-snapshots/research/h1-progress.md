# H1 Implementation / Verification Board

## Authority and Current State

- Human formally selected **批准并实施H1（推荐）** on2026-12-06 for `post-s5-h1-contract.md`. Only private accounting/migration/delta guards, necessary code/tests/docs/specs, existing disposable test-auth fixtures and recoverable one-latest-DB cleanup are authorized. Existing C6 worktree/branch remains `task/periodic-design-snapshots`, HEAD/main `ef40884`.
- H1 cannot deploy independently. Current default capture/apply behavior stays unchanged; H2 API/admission/UI, H3 purge/pre-cleanup limits, H4 fairness, H5 final acceptance, new stress measurements, real config/data/credentials, service/browser, deployment and Git/task lifecycle remain excluded.
- Tools/logs/pre-code backups: `/tmp/crf-c6-h1-tools-kEq6VF`. This is temporary verification material, not a new persistent runner/command or committed artifact. No manual real runtime/config inspection or credential-value reads; ordinary tests use the existing hermetic conftest redirects.

## Progress

- [x] Load required task/module/spec guidelines and record formal H1 authority in PRD/design/implement/session log.
- [x] Genuine pre-H1 file/WAL migration and delta behavior tests first:14 expected failures/1 existing invariant pass.
- [x] Minimal implementation: one singleton, four status fields, physical IMMEDIATE initialization, metadata-only backfill/audit, snapshot delta guards and history-private inventory. Keep existing storage signatures/producer/APIs/defaults unchanged.
- [x] Boundary/negative tests and existing test adaptations;139 focused cases pass after review correction, model/state module statement coverage252/252.
- [x] Main actual final-diff check and independent Opus code/security review; one finding reproduced/fixed/rechecked below. Final code patch `h1-code-final.patch` preserves the accepted correction.
- [x] Corrected full backend run4207 passed/32 skipped; overall15315/16504=92.795686%, src15132/16287=92.908455%, both exact-ratio nondecreasing. Full1 remains stopped/superseded, not passed. Ruff formatting passed for296 files; F checks passed for the four H1 source files plus the new safety test only. Bandit blocked by missing installed module/CLI; no dependency added.
- [x] Necessary README zh/en/root/backend docs/index1.4.5 and executable spec/cross-stack pointer synchronized. C6 remains in_progress, H2–H5 unimplemented.
- [x] After all test processes stopped, metadata/link/open-handle checks and recoverable cleanup completed;1512 older primary paths+55 sidecars moved, one newest test DB retained. No physical-space-reclaimed claim; final source-path/keep recheck passed.
- [x] Final actual diff/JSON/path/size/scope checks passed; current168-file redacted secret scan passed with0 findings and0 mid-scan changes. The subsequent record-update freeze is identified below; command text alone is not its result.

## Implementation Slice / Review Inventory

Product files changed only in H1:
- `backend/src/models/design_quick.py`: new no-FK `DesignQuickSafetyState`, strict stored integer/range/paired-limit constraints and four integer/default0 project status projections; round projection stays zero.
- `backend/src/models/__init__.py`: model registration/export only.
- `backend/src/services/design_quick_state_service.py`: reuse existing initializer with one physical writer; first metadata-only backfill, installed schema/guard/counter/limit audit, new private delta/identity/round guards. No new service split was needed; existing file remains cohesive/below800 lines.
- `backend/src/services/design_baseline_state_service.py`: add singleton to history-private stripping inventory.
- `backend/tests/test_design_quick_safety.py`: genuine legacy schema, behavior/boundary/corruption/DDL fault cases. Three existing tests (`test_design_quick_models.py`, `test_design_quick_exchange.py`, `test_design_quick_delete_api.py`) extend privacy and separate old invariants from new mutable counters.

Pre-code source snapshots and original three test files are preserved under `before/`; initial actual patch `h1-code.patch` (before the later column-validation correction) is preserved, not relabeled final. Other existing C6 implementation remains uncommitted and is not a new H1 rewrite. Product `database.py` wiring was already correct and was not changed by H1.

## Test / Debug Record (Commands and Outcomes)

All pytest commands use `/tmp/crf-c6-h1-tools-kEq6VF/pytest.sh` (existing venv, explicit backend cwd, proxy variables unset; conftest isolates DB/config/uploads/temp and disables background jobs).

1. `...pytest.sh tests/test_design_quick_safety.py -q --tb=short` → `red.log`: **14 failed,1 passed**. Main reproduced missing `design_quick_safety_state`, absent deltas/fail-closed behavior; these are expected RED evidence, not a product release pass.
2. Same command after minimal implementation → `green1.log`: **15 passed**.
3. Initial related glob command launched from repo root → `related1.log`: **exit4, no tests**, literal `tests/test_design_quick_*.py` was not expanded. Corrected only the invocation cwd, no runner/test gate bypass.
4. From backend cwd: `...pytest.sh tests/test_design_quick_*.py tests/test_quick_history_loop.py -q --tb=short` → `related2.log`: **736 passed,2 failed,6 skipped**. Two successful-delete tests used SELECT* status as an unchanged invariant, now incorrectly including mutable H1 counters. Preserve original design/fingerprint/progress/highwater checks, separately assert exact global/project byte/count deductions. No implementation was weakened to preserve the wrong broad assertion.
5. New budget-corruption case → `focused2.log`: **89 passed,1 expected RED failure**. Installed limits corrupted through an explicit synthetic CHECK bypass were not startup-audited. Main added paired stored-value audit, preserving H1 no-admission behavior. `focused3.log`: **90 passed**.
6. Focused state/model coverage initially `focused-coverage1.log`:171 passed,241 statements/11 uncovered. Added meaningful bootstrap/installed-corruption/privacy cases; `focused-coverage2.log`: **135 passed**, state/model241/241 statements.
7. Reviewer column-definition finding (below) → `review-red.log`: **4 expected failures** (unsupported definitions accepted). After minimal column validation and matching fixture correction, `review-green.log`: **139 passed**, model106/106 +state146/146 statements = **252/252**. This focused statement coverage is not full backend coverage or production capacity evidence.
8. Full candidate1 command `...pytest.sh --cov=src --cov=main --cov-report=term-missing:skip-covered --cov-report=json:.../full-coverage1.json -q --tb=short` → `full1.log`: **STOPPED/SUPERSEDED** via TaskStop before completion when review found a real defect. Do not count partial progress or a missing coverage report as passed.
9. Same full command on corrected code with `full-coverage2.json` → `full2.log`: **4207 passed,32 skipped,3674 warnings**,705.22 s, exit0. Overall15315/16504=92.795686%; src15132/16287=92.908455%, exact cross-multiplication nondecreasing against S515170/16359 and14987/16142. Model/state252/252 statements covered; no rounded-percentage shortcut. Existing32 opt-in/environment skips remain, not a new calibration or waived acceptance gate.
10. `python -m ruff format --check .` from backend → `ruff-format.log`:296 files already formatted. `python -m ruff check --select F src/models/design_quick.py src/models/__init__.py src/services/design_quick_state_service.py src/services/design_baseline_state_service.py tests/test_design_quick_safety.py` → `ruff-f.log`: all checks passed. This F-only scope excludes the three adapted existing tests and is not a whole-backend lint claim. `python -m bandit -r src/ ...` failed before scanning because Bandit is not installed; `command -v bandit` also absent. **Environment-blocked/not run**, not a passing security scan; no install/permission workaround. Independent actual-diff security review above did run.

No third repeated unresolved fix loop occurred: each identified defect was independently reproduced then corrected incrementally. No calibration/stress profile or gate relaxation was run.

## Independent Review / Main Dispositions

- H1 contract review: five bounded Read calls, zero new must-fix findings; authority/scope not implementation acceptance.
- Actual H1 code/security review: one new MEDIUM finding, projection column definitions not validated when all four names existed with zero/no rows. REAL, unconstrained INTEGER, nullable/default1 definitions could be accepted, then cause normal writes/restart failure. Reviewer was read-only (seven Read calls reported, no tests/imports/writes); main verified the exact code and reproduced four RED cases.
- Fix: validate INTEGER/NOT NULL/default0 and known stored-integer/range CHECKs on initial acceptance and every reentry audit. A zero-row table no longer hides unsupported schema. No attempt to authenticate arbitrary sqlite_master comments or detect live out-of-band file tampering is claimed. Code model and existing legacy ALTER shapes remain supported; no FK/design/formal/Agent guard bypass.
- Correction-only independent recheck: two Read calls, original issue statically closed, zero new confirmed findings; no test/runtime acceptance claimed by reviewer. Main's139-case run supplies actual focused verification.
- Main inspected the actual final code/test patch and corrected full verification output, not only peer summaries. Final byte-for-byte regeneration confirms `h1-code-final.patch` still equals the current eight source/test files; `database.py` equals its pre-H1 backup. Peer opinion grants no authority, and no independent full performance audit is claimed.

## Documentation / Remaining Limits

README zh/en, root/backend CLAUDE, index1.4.5 and backend database spec/cross-stack pointer are synchronized to actual H1. The schema/guard executable body lives in the database guidelines; no duplicated frontend/API contract. Root stays below40000 characters; active records below20000 or preserve exact history first. H1 counts retained history but neither reserves physical disk nor enforces configured budgets; startup reconciliation/trigger overhead has no new large-scale measurement. Existing C6 partial/guest-only/file/ABA/C5/C7 evidence gates remain unchanged.

## Recoverable Test-DB Cleanup

- Completed once, after the test tasks ended and `lsof` found no open handles in the six exact generated roots listed in `/tmp/crf-c6-h1-tools-kEq6VF/cleanup.json`. No repeated cleanup or permanent removal.
- Moved **1512 older primary paths +55 sidecars**, **520.162 MiB logical**, through `gio trash` in bounded batches. Two symlink paths and two hardlink groups were inspected first; links were not followed into unintended content. The manifest records1567 moved paths and `state=completed`.
- Only retained primary: `/tmp/pytest-of-decade/pytest-682/test_concurrent_writes_no_busy0/test_wal.db`; retained sidecars:0. A final metadata-only check confirms every moved source path is absent and the retained path is a regular non-symlink file with no WAL/SHM/journal sidecar.
- This supersedes the profile-12 phase's previously retained baseline DB/sidecars; those were included in this recoverable move. Historical H0/continuation records remain their dated phase evidence. Scripts, source backups, failed/completed logs, reports and review evidence remain intact. No trash emptying or claim of physical disk space reclaimed.

## Final Checks / Scoped Local Acceptance

- `python3 -I /tmp/crf-c6-h1-tools-kEq6VF/verify_final.py first` passed: exactly8 H1 source/test files and18 necessary docs/records differ from the pre-H1 planning freeze, with no other drift. Rebuilt final code patch is byte-identical; all pre-code backup hashes match, `database.py` is unchanged, and no frontend or other product/test code changed during H1. Full2 therefore still verifies the current product code; no pytest rerun or new test DB was created for this documentation-only closing phase.
- Task JSON changes are description/notes only; status remains `in_progress`, completedAt/commit remain NULL, HEAD/main remain `ef40884`. Index1.4.5 changes only its timestamp/version and the new safety-test entry; all other index data matches the planning freeze. Required H1 seven-section spec, newly added local Markdown links/paths, root40000/active-board-log20000 limits, exact historical archive hashes and `git diff --check` passed. Final doc review also clarified that DELETE preserves progress/highwater while H1 usage counters change; this corrects stale wording, not a new API or code change.
- `python3 -I /tmp/crf-c6-s5-secret-scan.py h1final1` actually completed: **168 files, exit0,0 findings,0 files changed during scan**. Manifest `/tmp/crf-c6-s5-scan-h1final1-manifest.json`, redacted report `/tmp/crf-c6-s5-gitleaks-h1final1.json`. This board now records that result, so the first scan's hashes are not claimed to freeze its own later result paragraph.
- Final record-update verification/freeze commands are `python3 -I /tmp/crf-c6-h1-tools-kEq6VF/verify_final.py freeze` then `python3 -I /tmp/crf-c6-s5-secret-scan.py h1final2`. Their authoritative actual outcomes live outside the frozen tree at `/tmp/crf-c6-h1-tools-kEq6VF/final-check-freeze.json` and `/tmp/crf-c6-s5-scan-h1final2-manifest.json` / `/tmp/crf-c6-s5-gitleaks-h1final2.json`; do not infer success from this command text. Local H1 delivery requires a passed final-check report, scanner exit0, empty findings/changed-during-scan lists, and current hashes matching that final manifest. No deliverable is to be edited after the final freeze without revalidation.
- Run results remain139 focused and4207 backend passes/32 existing skips, nondecreasing exact coverage, Ruff formatting/F-only scope, independent actual-diff review/correction and recoverable cleanup above. Failed RED cases and the stopped full1 are preserved, not relabeled passes. **Bandit: environment-blocked/not scanned**; frontend tests/lint/build, browser/E2E, stress/calibration, host-cold/production migration/performance: **not run in H1**. Existing S5 evidence stays historical, not silently rerun.
- Acceptance is only H1's local private accounting/schema/migration/guard slice, with the final external freeze gate above. C6 remains open; H1 cannot deploy alone and NULL budgets do not pause existing capture/apply. Recommend separately reviewing the concrete H2 contract next; no H2–H5 implementation, threshold, measurement, real-state/service/browser action, deployment or Git/task/branch/worktree lifecycle is authorized by this result.
