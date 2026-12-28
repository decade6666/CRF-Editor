# Progress — B auth bridge (original planned wiring)

Date: 2026-12-17. Worktree: `/home/decade/crf-editor-c8-exec`, branch
`task/system-backup-recovery-exec`, base HEAD `e32c466`. Authority:
`research/B-auth-bridge-brief.md` (D1 gate satisfied; original planned work, not a
repair round). Contract: `research/B-auth-bridge-contract.md`; B-wide contract addendum:
`research/B-contract.md` §O9.

## Files changed (this slice)

- `backend/src/services/system_recovery_bootstrap.py` — optional legacy-fresh
  verification flag; public `bind_recovery_auth`, `close_recovery_auth_binding`,
  `recovery_auth_binding`, `recovery_auth_blocked`, `validate_recovery_auth_lifecycle`,
  `block_after_auth_binding_failure`; managed bind/close/admission callbacks;
  shutdown closes owned binding before provider/registration/lock with bounded failure
  retention; legacy fresh flag set only at verified fresh `start_application` returns.
- `backend/main.py` — lifespan explicit managed registration per real mode before
  ordinary startup; binding failure converts to blocked generic shell; finally calls
  shutdown and logs bounded retained reason.
- `backend/tests/test_system_recovery_lifecycle_auth_bridge.py` (new, 23 tests).
- `backend/tests/test_system_recovery_lifecycle_bootstrap.py` — only the existing
  stop-failure fixture now closes the managed binding before its test-only manual
  registration/lock release.
- Task docs: this file, `research/B-auth-bridge-contract.md`, `research/B-contract.md`
  §O9 addendum.

No other product/test/doc files modified. No D1/C/A/C7/central-auth/conftest changes.

## RED / GREEN record

Test runner: `/tmp/crf-a1-pytest.sh` (unsets proxy variables, cd into
`/home/decade/crf-editor-c8-exec/backend`, uses
`/home/decade/.venvs/crf-editor/bin/python -m pytest "$@"`). Private evidence root:
`/tmp/crf-c8-exec-8J0sYD/`.

- RED (after test-file fixture correction, before product code): 22 failed, 0 passed,
  exit 1; log `/tmp/crf-c8-exec-8J0sYD/B-auth-bridge-RED.log`. A prior RED attempt hung
  because the new cancellation test awaited a readiness event that old code never set;
  it was a test-fixture bug, fixed with `FIRST_COMPLETED` task/ready race handling before
  capturing the final RED. Rerun after implementation had 23 passed.
- Targeted GREEN: `B-auth-bridge-GREEN-targeted3.log`, exit 0, 23 passed.
- Combined focused suites + coverage (`B-auth-bridge-final-focus.log`, JSON
  `B-auth-bridge-final-focus-coverage.json`): exit 0, 418 passed in 50.88s, including
  new bridge 23, B bootstrap/route suites (82 B lifecycle incl. bootstrap + 14 route
  drain), D1 core 39 + environment guards 5 (44), and affected auth/Agent/main/startup
  regressions 255.
- Earlier all-B lifecycle+route run before adding the last startup-exception test:
  `B-auth-bridge-lifecycle-all.log`, exit 0, 118 passed; final combined run covers all
  119 (82+14+23) plus the rest.
- Unchanged main development probe: `B-auth-bridge-main-dev-probe.log`, exit 0,
  6 passed.
- D1 core + env guards: `B-auth-bridge-D1-core.log`, exit 0, 44 passed.
- Affected auth/Agent/main/startup regressions: `B-auth-bridge-regressions.log`, exit
  0, 255 passed.

## Coverage (scoped focused run only)

From `B-auth-bridge-final-focus-coverage.json`, synthetic temp paths only:

- `main.py`: 257 statements, 48 missed, 81%.
- `src/services/system_recovery_bootstrap.py`: 717 statements, 100 missed, 86%.
- Focused TOTAL: 974 statements, 148 missed, 85%.

Global coverage floors/config unchanged and global no-decrease not measured here (C
active; no full suite/build/install/clean run in this slice). Main final integration
owns full-suite/global-floor verification.

## Static/scope checks

- Scoped `ruff format --check` on the four changed Python files:
  `B-auth-bridge-format-check3.log`, exit 0 ("4 files already formatted").
- Scoped `ruff check --select F` on the four changed Python files:
  `B-auth-bridge-lint-F2.log`, exit 0 ("All checks passed!").
- `git diff --check`: `B-auth-bridge-diff-check2.log`, exit 0.

## Source provenance / quiescence

- Frozen pre-slice input manifest: `B-auth-bridge-main-before.json` (35 frozen inputs).
  Compared after implementation, only the three owned source/test files changed:
  `backend/main.py` `0d6b7ef4...` → `50c0eb59c4e97f41fe4870a23a8718e126f0f25fe0549f7e64cad8b92c464d45`;
  `backend/src/services/system_recovery_bootstrap.py` `f5835108...` →
  `b28b09767c1a9e56d31543aeeb3cdb226ca30cf9a0cd2dd2cf8fd19989402c7e`;
  `backend/tests/test_system_recovery_lifecycle_bootstrap.py` `93551734...` →
  `3ac4159cb934ffae815b520502164c133885962922398669f69220f629a2638a`.
  D1 `backend/src/services/system_recovery_auth.py` unchanged `34f9b906...`.
- C is independently active in the shared worktree; `design_revision_service.py`
  was observed `605da3c3ea8bbc549fe516b2b39e0e27fee1b43866c6b21304d1176a2a45f707`
  (C work since base freeze; disjoint from this slice's files). This is a slice
  provenance record, not a whole-tree freeze claim.
- Quiescence: all tests used hermetic synthetic temp DB/files/sessions; every real B
  session was shut down and managed bindings closed; D1 global registry left unbound;
  process locks released. No real config/data/credentials/accounts/services/8888/systemd
  touched; no background pytest process left; no commit/push/merge; no helpers/agy/
  private upload; no full build/install/clean.
- Remaining work/dependencies are listed in `B-auth-bridge-contract.md`; main owns final
  acceptance, source review, full-suite/global-floor verification and integration.
