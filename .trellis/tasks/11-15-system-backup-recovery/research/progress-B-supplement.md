# B Supplement progress record (implementer evidence, pending main acceptance)

Task: `11-15-system-backup-recovery`, worktree `/home/decade/crf-editor-c8-exec`,
branch `task/system-backup-recovery-exec`, base HEAD `e32c466`. No commit/push/merge by this
implementer. Authority: `research/B-supplement-brief.md` and approved Fable plan integrated in
`research/B-supplement-plan.md` (one bounded supplemental round, total round 3, not a reset).

All earlier evidence/logs were preserved untouched. New evidence only uses `/tmp/crf-c8-exec-8J0sYD/B-supplement-*`.

## Scope actually changed

Allowed code/test paths (10): 7 modified, 1 new, 2 unchanged.

Product (5 modified):

- `backend/src/routers/import_docx.py` — wrapped all 5 direct `run_in_threadpool` offloads with
  existing `await_with_drain`: preview `parse_full` (`:237`), preview `DocxScreenshotService.start`
  (`:258`), screenshot-start fallback `parse_full` (`:390`), screenshot `start` (`:409`), cleanup
  (`:515`). Auth/rate-limit/body/order/exceptions/envelopes/response headers/single execution
  preserved; no retry or Agent wire change.
- `backend/src/routers/agent_tools.py` — wrapped dispatch `_execute_tool` (`:125`) and result lookup
  `_load_operation_result` (`:279`) with `await_with_drain(run_in_threadpool(...))`. Envelopes,
  `no-store`, error mapping and single execution preserved; no retry or wire change.
- `backend/src/services/system_recovery_bootstrap.py` — before constructing/replacing the final
  controller and opening admission, `start_application` now checks
  `provisional.has_owned_work()` (`:941`); leftovers return the existing blocked session path with
  `reason_code="owned_work_active"`, keeping provisional controller/registration/process lock.
  Repeated `shutdown()` already retained until real work ended; verified unchanged and now reached
  by this refusal.
- `backend/src/database.py` — per-`ConnectionPoolEntry` persistent marker
  `record_info["_crf_c8_checked_out"]` (`:61`): successful `checkout` sets marker and increments
  exactly once under `_engine_stats_lock`; `checkin` pops only that record's marker and decrements
  when owned. Rejected checkout raises before marker set, so its failed checkin cannot debit another
  held connection. Marker remains correct across invalidation/reconnect; checkin stays ungated.
- `backend/src/background_jobs.py` — `_await_owned_thread` keeps `asyncio.to_thread` and adds a
  guarded `pending -> running | abandoned` claim under a lock. Worker closes its owned child in
  `finally`; an exception closes the ticket only if the claim was still `pending` and atomically
  marks `abandoned`; a submitted/ambiguous worker is never closed early. No new executor/service/
  helper API; `_run_round_draining` unchanged.

Tests (1 modified-pair + new; 2 allowed paths unchanged):

- `backend/tests/test_system_recovery_route_drain.py` (new, 14 tests) — real FastAPI apps with real
  `import_docx`/`agent_tools` routers, real `MaintenanceAdmissionMiddleware`, async dependency
  overrides, real AnyIO threadpool workers, native `asyncio.Task.cancel`; only service/I/O
  boundaries stubbed. Covers cancellation ordering (`worker_finished < upload_discarded <
  session_closed`), repeated cancellation, queued cancellation via exhausted AnyIO limiter, single
  worker call, screenshot child ownership/ContextVar parent propagation through real
  `DocxScreenshotService.start`, normal envelopes/headers, 400/409 mappings, fallback behavior.
- `backend/tests/test_system_recovery_lifecycle_bootstrap.py` — appended 2 tests: callback leftover
  worker blocks handoff (`mode=blocked`, `starts_business=False`, `reason_code=owned_work_active`),
  retains controller+lock through shutdown/`ProcessLockBusy`, releases after thread join; clean
  callback audit still starts without owned work.
- `backend/tests/test_system_recovery_lifecycle_drain.py` — appended 4 tests: rejected checkout
  cannot decrement other held connection; invalidation/reconnect tracks and decrements exactly once;
  rejected submission closes child and propagates error; ambiguous submitted/claimed worker is not
  released early and runs exactly once.
- Unchanged allowed paths: `backend/tests/test_system_recovery_lifecycle_admission.py`,
  `backend/tests/recovery_lifecycle_helpers.py`.

Reports owned: `research/progress-B-supplement.md` (this new file), addendum appended to
`research/B-contract.md` and `research/B-entry-matrix.md`.

Freeze verification against `/tmp/crf-c8-exec-8J0sYD/B-supplement-main-before.json` after all edits:
only the 5 allowed product files and 2 allowed existing test files changed; the new route test is
added; all other listed A1/B sources, allowed-unchanged tests/helper and all four private probes
are hash-identical. No out-of-scope product/test/spec edits were made.

## RED -> GREEN evidence (original exits)

All pytest runs use `/tmp/crf-a1-pytest.sh` (unsets local proxies, explicit backend cwd, existing
`/home/decade/.venvs/crf-editor`), `CRF_DISABLE_BACKGROUND_JOBS=1 PYTHONDONTWRITEBYTECODE=1`,
`-c pytest.ini -p no:cacheprovider -q --tb=short`, and junit XML. No skips/xfails/timeout inflation/
coverage exclusions/floor relaxation.

1. RED new 20 tests before implementation (route file + 6 new lifecycle tests):
   command shape: `/tmp/crf-a1-pytest.sh tests/test_system_recovery_route_drain.py
   tests/test_system_recovery_lifecycle_bootstrap.py::test_callback_leftover_worker_should_block_handoff_and_retain_lock_until_joined
   tests/test_system_recovery_lifecycle_bootstrap.py::test_clean_callback_audit_should_still_start_without_owned_work
   tests/test_system_recovery_lifecycle_drain.py::test_rejected_checkout_should_not_decrement_other_held_connection
   tests/test_system_recovery_lifecycle_drain.py::test_pool_invalidation_should_track_reconnect_and_decrement_exactly_once
   tests/test_system_recovery_lifecycle_drain.py::test_await_owned_thread_should_close_child_when_submission_never_starts
   tests/test_system_recovery_lifecycle_drain.py::test_await_owned_thread_should_not_release_claimed_running_worker_early`
   plus `--junitxml=/tmp/crf-c8-exec-8J0sYD/B-supplement-red-newtests.xml` and log redirect to
   `B-supplement-red-newtests.log`.
   - exit 1: **10 failed, 10 passed** (expected protective REDs: route cancellation/child gaps,
     bootstrap leftover returned audit, rejected checkout count, rejected submission child leak).
2. GREEN same 20 new tests after implementation:
   - log `B-supplement-green-newtests.log`, XML `...green-newtests.xml`.
   - exit 0: **20 passed, 1 warning** (Starlette `BlockingPortal` deprecation warning from installed
     dependency).
3. GREEN full B lifecycle suite (76 + 6 new = 82):
   - tests: `tests/test_system_recovery_lifecycle_admission.py
     tests/test_system_recovery_lifecycle_bootstrap.py tests/test_system_recovery_lifecycle_drain.py`
   - log `B-supplement-lifecycle.log`, XML `...lifecycle.xml`, coverage JSON
     `...lifecycle-coverage.json`; coverage flags over the two lifecycle modules plus four edited
     product modules.
   - exit 0: **82 passed, 1 warning**.
4. GREEN combined focused suite (82 lifecycle + 14 route = 96):
   - tests: route file + the three lifecycle files.
   - log `B-supplement-focused.log`, XML `...focused.xml`, coverage JSON `...focused-coverage.json`.
   - exit 0: **96 passed, 1 warning**.
5. GREEN affected regressions (same 18 suites + A1 gate probe):
   - suites: `test_test_environment_isolation`, `test_await_drain`, `test_background_jobs_flag`,
     `test_quick_history_loop`, `test_docx_screenshot_service`, `test_docx_temp_isolation`,
     `test_main_reload_flag`, `test_utils`, `test_app_security`,
     `test_phase0_ordering_contracts`, `test_form_design_notes`, `test_form_paper_orientation`,
     `test_temp_dir_single_source`, `test_system_recovery_control`,
     `test_system_recovery_generation`, `test_system_backup_control`,
     `test_system_backup_storage_safety`, `test_system_backup_jobs`, and
     `/tmp/crf-c8-exec-8J0sYD/test_A1_gate_repros.py`.
   - log `B-supplement-regressions-417.log`, XML `...regressions-417.xml`.
   - exit 0: **417 passed, 141 warnings** (dependency deprecation warnings).
6. GREEN extra Agent/auth/import/threadpool suites:
   - suites: `test_async_heavy_threadpool`, `test_agent_access`, `test_agent_access_concurrency`,
     `test_agent_access_exports`, `test_agent_authoring_contract`,
     `test_agent_shared_changes`, `test_agent_tools_edit`, `test_agent_tools_read`, `test_auth`,
     `test_docx_import_contract`, `test_docx_import_rules`,
     `test_docx_import_synthetic_tables`, `test_streaming_docx_upload`,
     `test_streaming_db_upload`, `test_import_service`, `test_project_import`.
   - log `B-supplement-affected-extra.log`, XML `...affected-extra.xml`.
   - exit 0: **366 passed, 386 warnings**.
7. GREEN main safety/context probes + isolation:
   - tests: `/tmp/crf-c8-exec-8J0sYD/test_B_main_safety_repros.py`,
     `/tmp/crf-c8-exec-8J0sYD/test_B_main_context_repros.py`,
     `tests/test_test_environment_isolation.py`.
   - log `B-supplement-safety.log`, XML `...safety.xml`.
   - exit 0: **14 passed, 1 warning** (7 safety + 2 context + 5 isolation; probe files unchanged).
8. GREEN main postreview 3 criteria on original unchanged fixture:
   - test: `/tmp/crf-c8-exec-8J0sYD/test_B_postreview_repros.py` (sha256 unchanged
     `42ee7bf4e951a04ef29e2e2a12926dfd708944df93f16c6e08a6c9b57a607f96`).
   - log `B-supplement-postreview.log`, XML `...postreview.xml`.
   - exit 0: **3 passed, 1 warning** — callback worker handoff, checkout accounting, scheduling
     failure criteria all pass.
9. Negative-control offload probe intentionally preserved FAIL:
   - tests: `/tmp/crf-c8-exec-8J0sYD/test_B_unowned_offload_probe.py` +
     `tests/test_test_environment_isolation.py` (probe unchanged).
   - log `B-supplement-offload-probe.log`, XML `...offload-probe.xml`.
   - exit 1: **1 failed, 5 passed** (expected bare-unwrapped negative control; NOT a GREEN oracle
     and not globally patched). Real route tests above prove the wrapper fix.
10. Format / lint / whitespace:
    - `/home/decade/.venvs/crf-editor/bin/python -m ruff format --check` on the 10 allowed
      code/test paths -> exit 0: `10 files already formatted` (`B-supplement-format-check.log`).
    - `/home/decade/.venvs/crf-editor/bin/python -m ruff check --select F` on the same 10 paths ->
      exit 1 with **4 preexisting HEAD findings only** (`B-supplement-lint-F.log`): unused
      `typing.Optional` in `backend/src/database.py`; unused `verify_form_owner`, unused `Project`,
      and unused local `project` in `backend/src/routers/import_docx.py`. All verified present in
      `git show HEAD:<file>` at base e32c466. No new findings introduced; no unrelated cleanup done.
      Lint reported honestly as FAIL/preexisting, not clean PASS.
    - `git diff --check` -> exit 0, empty output (`B-supplement-diff-check.log`).

## Focused coverage (statistics only; global floor not claimed)

From `B-supplement-focused-coverage.json` for the 96-test focused command:

- total (6 edited/lifecycle modules): `1700/2519 = 67.49%` (display 67%), missing 819, excluded 4.
- `src/services/system_maintenance.py`: `600/666 = 90.09%`.
- `src/services/system_recovery_bootstrap.py`: `525/614 = 85.50%` (R2 measured two-module
  `1123/1278 = 87.87%`; post-change two-module `1125/1280 = 87.89%`).
- `src/background_jobs.py`: `202/299 = 67.56%`.
- `src/database.py`: `183/553 = 33.09%`.
- `src/routers/import_docx.py`: `135/196 = 68.88%`.
- `src/routers/agent_tools.py`: `55/191 = 28.80%`.

Whole-project coverage floors (`total 20032/21441`, `src 19847/21222`) are reserved for main final
integration and were not measured or claimed from this focused run.

## Fixture alignment / scheduling primitive

None required. The implementation kept `asyncio.to_thread` (rather than switching to
`loop.run_in_executor`), so the original main-owned postreview scheduling fixture that monkeypatches
`background_jobs.asyncio.to_thread` remains valid. Unchanged fixture passes 3/3, and the new guarded
claim tests cover pre-start rejection plus claimed-running ambiguity. No private probe was edited,
copied, skipped, xfailed, or relaxed; all four probe hashes remained unchanged.

## Residual dependencies / not done (owned elsewhere)

- C7 typed `system_backup` drain adapter is still pending; B continues to report blocked/unadapted
  instead of fake success.
- Actual C/D restore/rollback/switch, coordinator thread, and auth callback implementation remain
  unimplemented by this slice; no actual restore or coordinator enablement was added.
- B-final wiring to restart background loops / C7 host after successful pre-fence abort reopen
  remains pending.
- Main-owned post-return fresh source/security review, independent acceptance, integration,
  final global coverage and commit are not performed here.
- Negative-control `test_B_unowned_offload_probe.py` remains intentionally FAIL as diagnostic.
- Native Windows/macOS, real Word/WPS, real production deployment/services/8888/systemd were NOT RUN.

## Quiescence

No background jobs/processes, helper agents, agy invocations, external transfers, real config/data/
credentials/service operations, Git lifecycle actions (commit/merge/push/archive/remove), or manual
cleanup were run or left behind by this worker. Tests were hermetic synthetic runs using temporary
directories; evidence logs under `/tmp/crf-c8-exec-8J0sYD/B-supplement-*` were preserved untouched.
