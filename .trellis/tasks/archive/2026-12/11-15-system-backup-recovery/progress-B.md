# B progress — authorized initial lifecycle slice

## Baseline / scope

- Shared worktree: `/home/decade/crf-editor-c8-exec`, branch `task/system-backup-recovery-exec`,
  HEAD `e32c4663fa4a67aa47ffec4a5641d6b1f20d679d` (`/tmp/crf-c8-exec-8J0sYD/B-baseline-head.txt`).
- Baseline git snapshot (`B-baseline-status.txt`, `B-baseline-owned-diff.txt`,
  `B-baseline-owned-hashes.txt`) had pre-existing A1 uncommitted files and task artifacts; B did
  not modify those. Baseline owned existing-file hashes recorded before edits.
- B changed only its authorized paths; no commit/merge/push/cleanup, no other worktree, no real
  config/env/DB/account/8888/systemd. All private evidence uses new `B-*` names under
  `/tmp/crf-c8-exec-8J0sYD`; initial A1/R1 evidence untouched.

## TDD / implementation timeline

1. **RED** (`B-red-tests.log`, exit `2`): wrote B tests first; collection failed with missing new
   modules (`system_maintenance`, `system_recovery_bootstrap`) — expected initial RED.
2. Implemented B modules and integrations; first GREEN run (`B-green-1.log`, exit `1`, 11 failed/
   27 passed) exposed internal missing ticket id, adapter method mismatch, premature worker prune,
   copy-on-write config symlink detection, and test setup/streaming issues. Fixed within B scope.
3. Second GREEN run (`B-green-2.log`, exit `1`, 1 failed/37 passed) exposed fake ASGI receive
   returning disconnect too early; fixed test harness. Third run (`B-green-3.log`, exit `0`,
   `38 passed in 2.20s`).
4. Affected regressions first run (`B-regress-1.log`, exit `1`, 5 failed/246 passed): existing
   screenshot test `_ImmediateThread` requires keyword `args=()` and loop coroutine cancellation
   produced unawaited warnings. Fixed screenshot thread construction and lazy loop factory.
   Regression rerun (`B-regress-2.log`, exit `0`, `251 passed in 15.94s`), B rerun
   (`B-green-4.log`, exit `0`, 38 passed).
5. Final cleanup: scoped `ruff format` changed only B-owned files (12 files formatted); removed
   unused B imports; reran tests/coverage/format/lint with final evidence below.

Repair budget: no repeated failed repair verification of the same symptom reached the two-failure
checkpoint; no concentrated repair consumed by B (A1's one used/verified repair remains the only
used budget). No helper/agy/external transfer.

## Final verification evidence

- B lifecycle tests:
  `/tmp/crf-a1-pytest.sh tests/test_system_recovery_lifecycle_admission.py tests/test_system_recovery_lifecycle_bootstrap.py tests/test_system_recovery_lifecycle_drain.py -q`
  -> exit `0`, `38 passed, 1 warning in 2.14s` (`B-final-tests.log` / `.exit`).
- Focused coverage:
  `/tmp/crf-a1-pytest.sh ... --cov=src.services.system_maintenance --cov=src.services.system_recovery_bootstrap --cov-report=term-missing --cov-report=json:/tmp/crf-c8-exec-8J0sYD/B-coverage.json -q`
  -> exit `0`, `38 passed`, `system_maintenance.py 86% (68 miss)`, `system_recovery_bootstrap.py
  85% (74 miss)`, total `963 stmts / 142 miss = 85%` (`B-coverage.log` / `.exit` / `B-coverage.json`).
  Coverage is focused on the two new modules; no exclusions/threshold relaxations.
- Affected regressions:
  `/tmp/crf-a1-pytest.sh tests/test_test_environment_isolation.py tests/test_await_drain.py tests/test_background_jobs_flag.py tests/test_quick_history_loop.py tests/test_docx_screenshot_service.py tests/test_docx_temp_isolation.py tests/test_main_reload_flag.py tests/test_utils.py tests/test_app_security.py tests/test_phase0_ordering_contracts.py tests/test_form_design_notes.py tests/test_form_paper_orientation.py tests/test_temp_dir_single_source.py tests/test_system_recovery_control.py tests/test_system_recovery_generation.py -q`
  -> exit `0`, `251 passed, 141 warnings in 14.62s` (`B-final-regress.log` / `.exit`).
  Includes hermetic isolation guard, existing await_drain, background jobs flag, quick history
  loop, screenshot/temp isolation, lifespan reload flag, security headers, startup-related and A1
  control/generation tests.
- Scoped format:
  `python -m ruff format --check <12 B-owned files>`
  -> exit `0`, `12 files already formatted` (`B-final-format.log` / `.exit`).
- Scoped F lint:
  `python -m ruff check --select F <12 B-owned files>`
  -> exit `1`, only two **pre-existing baseline** findings remain: `database.py:8` unused
  `typing.Optional` and `docx_screenshot_service.py:716` loop variable `field` shadowing imported
  `field`; both reproduced on `HEAD` (`B-lint-baseline-database.txt` /
  `B-lint-baseline-screenshot.txt`, each baseline exit `1`). B introduced no new F findings and did
  not make unrelated baseline edits (`B-final-lint.log` / `.exit`).
- Targeted test/format/lint only; no full suite/build/install/clean. Package/lock/config untouched.

## Files changed

Product:
- NEW `backend/src/services/system_maintenance.py` — pure-ASGI admission middleware, atomic ticket
  controller, explicit child/worker tracking, typed drain adapter protocol, bounded drain and
  proven pre-fence reopen.
- NEW `backend/src/services/system_recovery_bootstrap.py` — flock lifecycle lock, trusted path/
  filesystem/containment checks, fail-closed inspection-first startup, blocked/normal session,
  C+D callback-gated incomplete-recovery seam, hermetic initializer.
- `backend/main.py` — lifespan calls bootstrap before startup work; blocked shell skips ordinary
  startup/cleanup; normal behavior preserved; outer admission middleware registered.
- `backend/src/database.py` — fenced `get_engine`, checkout count, `/proc/self/fd` DB handle scan,
  quiesce proof and no-init reopen-after-abort.
- `backend/src/background_jobs.py` — loop/scheduler root tickets, owned worker child tickets,
  background drain adapter, C7 required-backend seam.
- `backend/src/services/await_drain.py` — child ticket ownership around shielded awaitable and
  cancellation drain.
- `backend/src/services/docx_screenshot_service.py` — screenshot child ticket before thread start,
  worker attach, thread binding/cleanup and start-failure cleanup.
- `backend/tests/conftest.py` — isolated real C8 anchor/control initialization before import main,
  keeping existing env/config/auth isolation and no new forced env keys.

Tests/evidence:
- NEW `backend/tests/recovery_lifecycle_helpers.py`
- NEW `backend/tests/test_system_recovery_lifecycle_admission.py`
- NEW `backend/tests/test_system_recovery_lifecycle_bootstrap.py`
- NEW `backend/tests/test_system_recovery_lifecycle_drain.py`
- Owned reports: `research/B-contract.md`, `research/B-entry-matrix.md`, `progress-B.md`.

## Omissions / dependencies / decisions requiring main review

- **Unsupported platform/filesystem compatibility decision**: FRESH anchorless non-Linux or
  unsupported FS preserves ordinary startup as `normal_unavailable` without controller/lock/anchors;
  initialized/anchored state is blocked. Recovery capability reports false (`supported_platform`
  or `supported_filesystems` false). This avoids silently blocking ordinary non-recovery installs
  while refusing recovery support; main must confirm this interpretation against A assumptions.
- **Unowned route executor gaps** (outside B sole-writer scope): direct `run_in_threadpool` in
  `backend/src/routers/projects.py:103,130,160`,
  `backend/src/routers/import_docx.py:235,254,384,403,509`,
  `backend/src/routers/agent_tools.py:124,278`; wrap with `await_with_drain` (and bind parent
  around screenshot start) in a later authorized slice.
- **C7 adapter dependency**: C7 host/worker/retention is not drained by B; B requires backend
  `system_backup` and blocks until C7 supplies a typed `MaintenanceDrainAdapter` covering
  `system_backup_worker.py`/host/retention. C7 files untouched.
- **C/D callbacks + B-final wiring**: actual rollback/switch/recovery startup callback
  implementations and coordinator thread are not part of this initial slice. `main.lifespan`
  currently passes no callbacks, so incomplete/fenced recovery stays in generic blocked shell.
  Activation/pre-fence reopen/restart of stopped loops/host awaits C+D/A2/B-final wiring; absent
  either callback must remain blocked, never no-op success.
- No whole-C8 acceptance, production readiness, actual C/D restore/switch/rollback proof, or
  target-auth proof is claimed by this worker.

## Quiescence

All B tests completed; no B background loops, threads, subprocesses, TestClients or helper
processes were left running by the final runs. B test processes exited cleanly (`B-final-tests`,
`B-final-regress`, `B-coverage` exits `0`), pytest temp roots are cleaned by fixtures/atexit, and
lock files held by test sessions were released on lifespan shutdown (re-acquisition asserted in
bootstrap tests). No commit performed.
