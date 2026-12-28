# D1 Progress and Evidence

Date: 2026-12-17
Worktree: `/home/decade/crf-editor-c8-exec`
Branch: `task/system-backup-recovery-exec`
Base HEAD: `e32c466`
Scope: D1 only — new `backend/src/services/system_recovery_auth.py` and new
`backend/tests/test_system_recovery_auth*.py`; own `research/D-contract.md` and this
file. No existing auth/JWT/router/Agent-owner/route/config/database/jobs/UI/test files
were edited. No commit, full suite, build, install, clean, helper/agy/external
transfer, real config/data/credentials/accounts, or 8888/systemd action was performed.

## Files delivered

- `backend/src/services/system_recovery_auth.py` — verified runtime binding,
  strict generation claim helpers, target-admin proof with A's atomic budget,
  activation soft-revocation transform, read-only readiness/digest helpers.
- `backend/tests/test_system_recovery_auth_helpers.py` — synthetic real B session,
  legacy/blocked session, candidate SQLite helpers (no real paths/credentials).
- `backend/tests/test_system_recovery_auth_binding.py` — real B/A provider/anchor
  binding, fence/PID/lifecycle/provider loss, overlap/close, legacy unsupported mode.
- `backend/tests/test_system_recovery_auth_proof.py` — backup-era admin proof,
  login semantics, password byte bound, generic denial, atomic 5/20/900s budget,
  restart persistence, concurrency, interruption/recording failure, account digest.
- `backend/tests/test_system_recovery_auth_readiness.py` — target-vs-rollback
  principal readiness, proof/digest/plan/generation/connection/lifecycle failures,
  no config/healing/writes.
- `backend/tests/test_system_recovery_auth_transform.py` — single-transaction Agent
  credential soft revocation preserving identity/history/FKs/design state, rollback
  with design state, transaction requirement and SQL failure behavior.
- `.trellis/tasks/11-15-system-backup-recovery/research/D-contract.md` — public D1
  contract for B bridge, D2 cutover and C injection.

## RED / GREEN

All test runs used `/tmp/crf-a1-pytest.sh` (unsets proxy vars, `cd` to worktree
backend, runs `/home/decade/.venvs/crf-editor/bin/python -m pytest`). Evidence logs
are under `/tmp/crf-c8-exec-8J0sYD/` (private D1-* files).

1. RED before implementation:
   `command: /tmp/crf-a1-pytest.sh tests/test_system_recovery_auth_binding.py tests/test_system_recovery_auth_proof.py tests/test_system_recovery_auth_readiness.py tests/test_system_recovery_auth_transform.py -q`
   original log: `/tmp/crf-c8-exec-8J0sYD/D1-red.log`
   original exit: `2` — all 4 modules failed collection with
   `ImportError: cannot import name 'system_recovery_auth'` (module did not exist yet).
2. GREEN iteration 1 after initial implementation:
   original log: `/tmp/crf-c8-exec-8J0sYD/D1-green1.log`
   original exit: `1` — `16 failed, 14 passed` (binding stored context mode instead of
   B session mode; transform test helper exhausted global Agent issue rate bucket
   across tests). Fixed binding session-mode tracking and test helper limiter isolation.
3. GREEN iteration 2:
   original log: `/tmp/crf-c8-exec-8J0sYD/D1-green2.log`
   original exit: `1` — `2 failed, 28 passed` (validate callback failure did not call
   invalidate/close-admission; overlap test rebound invalidated provider without B
   `load()`). Fixed `_validate_once` invalidation and test reload.
4. GREEN iteration 3:
   original log: `/tmp/crf-c8-exec-8J0sYD/D1-green3.log`
   original exit: `0` — `30 passed, 1 warning`.
5. Final D1 run after formatting/lint cleanup (with focused coverage):
   `command: COVERAGE_FILE=/tmp/crf-c8-exec-8J0sYD/D1-final.coverage /tmp/crf-a1-pytest.sh tests/test_system_recovery_auth_binding.py tests/test_system_recovery_auth_proof.py tests/test_system_recovery_auth_readiness.py tests/test_system_recovery_auth_transform.py --cov=src.services.system_recovery_auth --cov-report=term-missing --cov-report=json:/tmp/crf-c8-exec-8J0sYD/D1-final-coverage.json -q`
   original log: `/tmp/crf-c8-exec-8J0sYD/D1-final-tests.log`
   original exit: `0` — `30 passed, 1 warning`, coverage
   `src/services/system_recovery_auth.py: 470 stmts, 40 miss, 91%`.

## Regression, static and whitespace verification

- Existing focused auth/Agent regression:
  `command: /tmp/crf-a1-pytest.sh tests/test_auth.py tests/test_agent_access.py tests/test_agent_access_concurrency.py tests/test_agent_access_exports.py -q`
  original log: `/tmp/crf-c8-exec-8J0sYD/D1-regressions.log`
  original exit: `0` — `77 passed, 83 warnings` (existing warnings only; no failure).
- Scoped formatting:
  `command: /home/decade/.venvs/crf-editor/bin/python -m ruff format <6 new files>`
  original exit: `0` — `4 files reformatted, 2 files left unchanged`.
  `command: ... ruff format --check <6 new files>`
  original log: `/tmp/crf-c8-exec-8J0sYD/D1-format-check2.log`
  original exit: `0` — `6 files already formatted`.
- Scoped pyflakes:
  `command: ... ruff check --select F <6 new files>`
  original log: `/tmp/crf-c8-exec-8J0sYD/D1-lint-F2.log`
  original exit: `0` — `All checks passed!`.
- Whitespace:
  `command: cd /home/decade/crf-editor-c8-exec && git diff --check`
  original log: `/tmp/crf-c8-exec-8J0sYD/D1-diff-check.log`
  original exit: `0` (note: new files are untracked, so diff does not scan them; format
  and lint passed on all six).

## Binding, B bridge and D2 dependencies recorded for main

- Binding requires explicit `register_recovery_auth_binding(real_B_session, ...)`;
  runtime starts unbound/fail-closed, reads only the registered A provider snapshot
  under lifecycle checks, rejects blocked sessions, and requires B's fresh/anchorless
  `normal_unavailable` shape for the legacy exception. No global fake epoch/lazy
  provider/circular `main` import.
- B/main-owned auth bridge dependency: register after startup succeeds and before
  serving auth/requests; call `binding.close()` before session shutdown releases the
  provider/lifecycle lock. `ApplicationBootstrapSession.snapshot` is stale after
  `provider.fence()`; D1 invalidates on fence and calls `close_admission` once, and
  in-process re-enable needs B-owned refreshed session/binding (no auto-advance).
- D2 hard dependencies: central `create_access_token` keeps its 3-argument signature
  and attaches the server claim via helper; strict decode/refresh/dependencies and
  Agent owner routes use the strict verifier; D2 adds full cutover regressions against
  a real temporary B session; central behavior remains unchanged in D1.
- C dependency: inject `soft_revoke_agent_credentials(connection)` inside C's ONE
  activation transaction (no commit/connect), verify revocation again before commit,
  and bind readiness expectation from fixed target/rollback plans plus B's explicit
  `verified_generation`; target direction requires matching backup-era proof, rollback
  forbids it and uses previous-state admin digest.

## Quiescence and limits

- All new tests use synthetic SQLite/session roots under pytest `tmp_path` and close
  every session/binding/control/connection in `finally`; no background services,
  servers, systemd, real database/config/credentials, or persistent runtime bindings
  remain. Registry is left empty after the suite.
- Full backend suite, build, install, clean, full C8 integration, security sign-off and
  production enablement were NOT RUN under this D1 slice and are not claimed.
- Context7 was unavailable per dispatch and was not retried; no new dependency and no
  external transfer occurred; existing project password/JWT APIs were reused.
