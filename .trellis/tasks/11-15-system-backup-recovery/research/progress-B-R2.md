# B ROUND2/2 consolidated safety repair — progress record

Task: `11-15-system-backup-recovery`, worktree `/home/decade/crf-editor-c8-exec`,
branch `task/system-backup-recovery-exec`, base HEAD `e32c466`. No commit/push/merge by B.

Authority: `research/B-round2-brief.md`; stricter implementation contract is appended as O8 in
`research/B-contract.md`; R2 executable matrix is appended in `research/B-entry-matrix.md`.
`progress-B.md`, `progress-A1*.md`, initial/A1/R1 reports and logs were preserved untouched.

## Scope actually changed (B-owned paths only)

Product (6 modified / 2 new; `await_drain.py` and `tests/conftest.py` were already modified from
prior approved rounds and were not changed further this round):

- `backend/src/services/system_maintenance.py` (new) — worker handle whitelist/fail-closed
  observation, `CompletionSignalledWorker`, durable `_DrainProof` bound to A installation/control/
  generation/status/request identities/phases/journals, lock verification, journal/phase-bound
  pre-fence reopen authority, controller registration stack with in-place replace/no resurrection.
- `backend/src/services/system_recovery_bootstrap.py` (new) — recovery capability runtime gate,
  audit-only mode, provisional blocked controller under lock before inspection/provider/callbacks,
  no-gap final replacement, path validation before lock parent creation, lock identity verify,
  mountinfo major:minor/`st_dev` overmount selection, A FRESH non-Linux rule, bounded retained
  shutdown, coherent cancellation/failure cleanup.
- `backend/main.py` — audit-only/blocked/unavailable lifespan skips ordinary mkdir/init_db/jobs/
  cleanup; normal shutdown preserves `stop_background_jobs` failure and runs screenshot purge only
  when stop succeeded and owned work is proven drained.
- `backend/src/database.py` — engine event gates at `do_connect`/`connect`/`checkout` with current
  engine identity/process/lifecycle generation; ungated `checkin`; unknown DB path and fd-scan
  error refusal; explicit `:memory:`/`file::memory:` no-file mode proof.
- `backend/src/background_jobs.py` — real completion event worker, scheduling failure closes only
  its own loop/scheduler ticket/resources, host shutdown failure propagated/not swallowed.
- `backend/src/services/docx_screenshot_service.py` — child/task cleanup on ticket/Thread start
  failure only when still owned by this call.
- `backend/tests/recovery_lifecycle_helpers.py`
- `backend/tests/test_system_recovery_lifecycle_admission.py`
- `backend/tests/test_system_recovery_lifecycle_bootstrap.py`
- `backend/tests/test_system_recovery_lifecycle_drain.py`

Owned docs:

- `research/B-contract.md` (appended O8)
- `research/B-entry-matrix.md` (added R2 matrix/counts)
- `research/progress-B-R2.md` (this file, new)

No routes, A/A1, C/D/E/F, C7, auth/Agent/storage/UI/deps/config/runners or other worktrees were
edited. Main private repro files under `/tmp/crf-c8-exec-8J0sYD/` were not edited.

## RED → GREEN evidence (original command exits recorded)

All runs used existing venv via `/tmp/crf-a1-pytest.sh` (cwd `backend`), with private new evidence
names under `/tmp/crf-c8-exec-8J0sYD/`. No skips/xfails/timeouts/coverage-scope weakening.

1. RED lifecycle baseline (before R2 implementation):
   - `/tmp/crf-a1-pytest.sh tests/test_system_recovery_lifecycle_admission.py tests/test_system_recovery_lifecycle_bootstrap.py tests/test_system_recovery_lifecycle_drain.py -c pytest.ini -p no:cacheprovider -q --tb=short > /tmp/crf-c8-exec-8J0sYD/B-R2-red-lifecycle.log 2>&1`
   - exit 1: `27 failed, 35 passed` (new/strengthened R2 REDs; matches expected missing guards).
2. RED main-owned safety repros (before R2 implementation):
   - `/tmp/crf-a1-pytest.sh /tmp/crf-c8-exec-8J0sYD/test_B_main_safety_repros.py -c pytest.ini -p no:cacheprovider -q --tb=short > /tmp/crf-c8-exec-8J0sYD/B-R2-red-main-repros.log 2>&1`
   - exit 1: `7 failed, 2 passed` (the 7 verified missing-guard counterexamples; 2 context PASS).
3. GREEN final lifecycle + focused coverage:
   - `CRF_DISABLE_BACKGROUND_JOBS=1 PYTHONDONTWRITEBYTECODE=1 COVERAGE_FILE=/tmp/crf-c8-exec-8J0sYD/B-R2-final.coverage /tmp/crf-a1-pytest.sh tests/test_system_recovery_lifecycle_admission.py tests/test_system_recovery_lifecycle_bootstrap.py tests/test_system_recovery_lifecycle_drain.py -c pytest.ini -p no:cacheprovider -q --tb=short --junitxml=/tmp/crf-c8-exec-8J0sYD/B-R2-final-lifecycle.xml --cov=src.services.system_maintenance --cov=src.services.system_recovery_bootstrap --cov-report=json:/tmp/crf-c8-exec-8J0sYD/B-R2-final-coverage.json --cov-report=term-missing:skip-covered > /tmp/crf-c8-exec-8J0sYD/B-R2-final-lifecycle.log 2>&1`
   - exit 0: `76 passed, 1 warning`.
   - coverage: total `1123/1278 = 87.87%` (display 88%), missing 155, excluded 4;
     `system_maintenance.py` `600/666 = 90.09%`; `system_recovery_bootstrap.py`
     `523/612 = 85.46%`. Brief's pre-R2 focused baseline was `821/963 = 85.2544%`; this round's
     reported command measures the post-change two-module statement set (`1278`) and remains above
     that percentage. Whole-project floor is main/F acceptance scope, not claimed here.
4. GREEN affected regressions:
   - `/tmp/crf-a1-pytest.sh tests/test_test_environment_isolation.py tests/test_await_drain.py tests/test_background_jobs_flag.py tests/test_quick_history_loop.py tests/test_docx_screenshot_service.py tests/test_docx_temp_isolation.py tests/test_main_reload_flag.py tests/test_utils.py tests/test_app_security.py tests/test_phase0_ordering_contracts.py tests/test_form_design_notes.py tests/test_temp_dir_single_source.py tests/test_system_recovery_control.py tests/test_system_recovery_generation.py tests/test_system_backup_control.py tests/test_system_backup_storage_safety.py tests/test_system_backup_jobs.py /tmp/crf-c8-exec-8J0sYD/test_A1_gate_repros.py -c pytest.ini -p no:cacheprovider -q --tb=short --junitxml=/tmp/crf-c8-exec-8J0sYD/B-R2-final-regressions.xml > /tmp/crf-c8-exec-8J0sYD/B-R2-final-regressions.log 2>&1`
   - exit 0: `406 passed`.
5. Main-owned safety+context repros:
   - default test environment command:
     `/tmp/crf-a1-pytest.sh /tmp/crf-c8-exec-8J0sYD/test_B_main_safety_repros.py /tmp/crf-c8-exec-8J0sYD/test_B_main_context_repros.py -c pytest.ini -p no:cacheprovider -q --tb=short > /tmp/crf-c8-exec-8J0sYD/B-R2-final-main-repros.log 2>&1`
     -> exit 1: `2 failed, 7 passed` (legitimate fixture mismatch, see below; not a product
     assertion failure).
   - isolated synthetic production env:
     `CRF_ENV=production CRF_AUTH_SECRET_KEY="synthetic-r2-check-key-not-a-secret" /tmp/crf-a1-pytest.sh /tmp/crf-c8-exec-8J0sYD/test_B_main_safety_repros.py /tmp/crf-c8-exec-8J0sYD/test_B_main_context_repros.py -c pytest.ini -p no:cacheprovider -q --tb=short > /tmp/crf-c8-exec-8J0sYD/B-R2-final-main-repros-prod-env.log 2>&1`
     -> exit 0: `9 passed`.
   - dev-env test1 isolated with only synthetic auth secret (to confirm it reaches the capability
     assertion rather than import error):
     `CRF_AUTH_SECRET_KEY="synthetic-r2-dev-key-not-a-secret" /tmp/crf-a1-pytest.sh /tmp/crf-c8-exec-8J0sYD/test_B_main_safety_repros.py::test_should_keep_recovery_resume_boot_out_of_ordinary_init_db -c pytest.ini -p no:cacheprovider -q --tb=short > /tmp/crf-c8-exec-8J0sYD/B-R2-final-main-test1-dev-env.log 2>&1`
     -> exit 1: assertion `session.starts_business` is False because capability gate requires
     production; confirms the exact fixture environment mismatch.
6. Format / lint / whitespace:
   - `/home/decade/.venvs/crf-editor/bin/python -m ruff format --check` on the 12 B files
     (`/tmp/crf-c8-exec-8J0sYD/B-R2-format-final.log`) -> exit 0, `12 files already formatted`.
     (Earlier formatting run is in `B-R2-format.log`; it formatted 3 files.)
   - `/home/decade/.venvs/crf-editor/bin/python -m ruff check --select F` on the 12 B files
     (`/tmp/crf-c8-exec-8J0sYD/B-R2-lint-F-final.log`) -> exit 1, exactly 2 preexisting HEAD
     findings remain: `src/database.py` unused `Optional` and
     `src/services/docx_screenshot_service.py` field shadow (`F402`). This round's 5 introduced
     unused imports/locals were removed; no unrelated baseline cleanup was done, so lint is
     truthfully reported as exit 1 / preexisting 2 FAIL, not clean PASS.
   - `git diff --check` -> exit 0 (`/tmp/crf-c8-exec-8J0sYD/B-R2-diff-check-final.log`).

Intermediate logs retained under `/tmp/crf-c8-exec-8J0sYD/` (`B-R2-green*.log`,
`B-R2-lifecycle*.log`, `B-R2-regressions.log`, etc.); no old evidence was overwritten/deleted.

## Main-owned fixture mismatch (exact requirement, no product weakening)

The strengthened runtime capability gate is intentional (`RecoveryCapability.available` requires
supported platform/filesystems + production env + no `--reload` + process lock), and recovery
callbacks must not be invoked when unavailable. The main repro files are run from `/tmp/...`, so
`backend/tests/conftest.py` is not collected for them; in the default dev environment:

1. `test_should_keep_recovery_resume_boot_out_of_ordinary_init_db` imports `main` without a
   configured/synthetic auth secret, causing `RuntimeError: config.yaml 缺少 auth.secret_key` in
   default env. Providing only `CRF_AUTH_SECRET_KEY` lets import proceed but startup correctly
   returns blocked (`starts_business=False`) because production capability is unavailable.
2. `test_should_keep_engine_fenced_during_recovery_startup_callback` runs in dev env and expects
   callbacks to be invoked and observe fenced engine; with the capability gate callbacks are
   correctly not invoked (`recovery_unavailable`), so observed `[] != ['fenced']`.

Required main fixture adjustment (without weakening guard or editing private assertions):
run these main-owned repros with an isolated synthetic production config BEFORE `import main`,
e.g. set `CRF_ENV=production`, a synthetic (non-real, session-random) `CRF_AUTH_SECRET_KEY`, and
`sys.argv` without `--reload` (or equivalent approved synthetic production test config). With
external `CRF_ENV=production` and synthetic `CRF_AUTH_SECRET_KEY`, all `9` main safety+context
repros pass; test1 alone also fails at the capability assertion in dev env as expected. No
production bypass or no-op resume exemption was added.

## Unresolved scope / platform / caller contracts (unchanged ownership)

- No actual C/D restore/rollback/switch, coordinator thread, target-auth proof or B-final startup
  callback wiring was implemented; fail-closed seams remain.
- No C7 files or typed `system_backup` adapter were added; `require_backend("system_backup")`
  still refuses drain with `adapter_unadapted` until A2/C7 supplies a real adapter. No fake
  adapter or false drained claim.
- Restart of stopped background loops/C7 host after a legitimate proven pre-fence abort reopen
  remains a B-final/A2 dependency; `reopen_pre_fence` does not restart them.
- Unowned direct route `run_in_threadpool` calls remain outside B sole-writer scope; no routes
  amended.
- Explicit non-file SQLite mode is limited to `:memory:` / `file::memory:` direct quiesce targets;
  unknown DB paths still refuse. No production bypass.
- Native Windows/macOS/Word/WPS acceptance remains NOT RUN; Linux synthetic only.
- Future recovery accept/resume/coordinator callers must invoke
  `require_recovery_capability()`/capability gate before authoritative action, use narrow C/D
  handles rather than cached `get_engine`, and keep C+D/A2/B-final wiring required.
- This is the last approved ROUND2/2 concentrated round; any remaining issues go to main
  acceptance/stop decision, no autonomous Round3.

## Quiescence

No background jobs, helper agents, subprocesses or persistent test servers were left running by
this slice. Test subprocess cases were joined/reaped, session registrations closed, lifecycle
locks released (or explicitly retained only inside isolated assertions and cleaned by the test),
and pytest temporary roots are per-test. No Git commit/push/merge/branch/worktree operation was
performed. Existing pre-run unrelated worktree deletions shown by `git status` belong to other
slices/operations and were not touched.
