# D1 Correction Progress and Evidence

Date: 2026-12-17
Worktree: `/home/decade/crf-editor-c8-exec`
Branch: `task/system-backup-recovery-exec`
Base HEAD: `e32c466` (unchanged)
Authority: Human formally selected “批准 D1 限定一次（推荐）” after the original D1
main-gate hold. This is ONE bounded additional D1 correction (total approved 4, not a
reset; no automatic 5th repair). Requested native Sonnet identity is not proven by the
host; main owns independent acceptance/review.

## Scope and provenance

Exact owned edits only:

- `backend/src/services/system_recovery_auth.py` — three minimal behavior corrections.
- `backend/tests/test_system_recovery_auth_helpers.py` — development and
  production-reload synthetic session helpers (tests only).
- `backend/tests/test_system_recovery_auth_binding.py` — RED/GREEN tests for
  development/reload binding, structural capability refusal, and single validated
  expected context during registry transition.
- `backend/tests/test_system_recovery_auth_readiness.py` — RED/GREEN test for
  malformed candidate `auth_version` through public digest and readiness paths.
- `research/D-contract.md` — updated delivered contract (not acceptance).
- `research/progress-D1-correction.md` — this file.
- `test_system_recovery_auth_proof.py` and
  `test_system_recovery_auth_transform.py` remain byte-identical to the main freeze.
- No central JWT/auth_service/deps/routes/Agent/main/conftest/database/jobs/A/B/C/C7/UI/
  config/deps/runners/other-existing-tests edits. No commit, full suite, build,
  install, clean, helper/agy/external transfer, real config/data/credentials/accounts,
  services, 8888/systemd, or Git lifecycle action.

Hash provenance recorded (private worker before/after files):

- `D1-correction-worker-before.json`:
  - `system_recovery_auth.py`: `a75fd0cb...`
  - `test_system_recovery_auth_helpers.py`: `f9eee0d4...`
  - `test_system_recovery_auth_binding.py`: `d6dd77e3...`
  - `test_system_recovery_auth_proof.py`: `77d3faa5...` (unchanged after)
  - `test_system_recovery_auth_readiness.py`: `e3096e74...`
  - `test_system_recovery_auth_transform.py`: `61d94d01...` (unchanged after)
  - shared C `design_revision_service.py`: `b2efef54...`
- `D1-correction-worker-after.json`:
  - `system_recovery_auth.py`: `34f9b906...`
  - `test_system_recovery_auth_helpers.py`: `61c1d9a5...`
  - `test_system_recovery_auth_binding.py`: `18db95c4...`
  - `test_system_recovery_auth_readiness.py`: `1a09fcf7...`
  - shared C `design_revision_service.py`: `b2efef54...` (identical across our runs;
    C remains independently active, so no whole-tree freeze claim).

All private evidence is new under `/tmp/crf-c8-exec-8J0sYD/D1-correction-*`. Old
progress/D1 logs, initial REDs, main reports, and the read-only
`test_D1_main_compatibility.py` were not overwritten or edited.

## Authorized behaviors implemented

1. **Auth trust separated from destructive restore capability.**
   `_validate_generation_registration` no longer requires production-only
   `capability.available`. It still requires the real B session type, non-blocked
   initialized `normal`/`recovery_audit` mode, `starts_business`, matching
   `audit_only`, a real `RecoveryCapability` with structural trust fields
   `supported_platform`/`supported_filesystems`/`single_process_lock` all `True`, real
   provider/controller/open current-PID lock, valid hex snapshot, provider snapshot
   equality, and `lock.verify()`. `production_mode`/`reload_disabled` may be false.
   Legacy `normal_unavailable` guard is unchanged and not widened; blocked/anchorless
   or inconsistent sessions still refuse; initialized sessions never get a
   claimless/generation-zero fallback. Target proof and readiness still require a
   verified generation context; actual restore capability remains B's entry/coordinator
   gate and was not modified.
2. **Single validated expected context.** `attach_recovery_generation_claim` and
   `verify_recovery_generation_claim` now reuse the validated context returned by
   `require_recovery_auth_context` when `expected_context` is supplied, instead of
   resolving the global current context a second time. Payload/error order, copied
   payload, server-derived generation, strict claim checks, and no-mutation behavior
   are preserved.
3. **Closed malformed account-version readiness failure.** `_account_digest_from_row`
   strictly type-validates candidate row values instead of calling `int()`/`str()`
   coercions. NULL/non-integer/numeric-text/float/negative `auth_version` (and
   malformed ID/account types) now raise closed generic
   `RECOVERY_AUTH_READINESS_FAILED` with no input echo, no raw
   `TypeError`/`ValueError`, no silent sanitization, and no write/commit on the same
   read-only candidate connection.

## RED evidence (meaningful failures before product changes)

Command:
`/tmp/crf-a1-pytest.sh tests/test_system_recovery_auth_binding.py tests/test_system_recovery_auth_readiness.py -k "development_session_with_strict_claims or reload_session_when_restore or inconsistent_structural_capability or single_validated_expected_context or malformed_candidate_auth_version" -q`

- Original log: `/tmp/crf-c8-exec-8J0sYD/D1-correction-RED.log`
- Original exit: `1` — `8 failed, 1 passed, 15 deselected`.
- Failures confirming each behavior:
  - development initialized session: `RecoveryAuthError` at
    `system_recovery_auth.py:338` (capability.available gate).
  - production-with-reload session: same `RecoveryAuthError` at line 338.
  - expected-context transition: attached claim was `snapshot_b.generation` instead of
    the validated `snapshot_a.generation` (second resolution crossed to overlap B).
  - malformed `auth_version`: NULL leaked raw `TypeError`; `"abc"` leaked raw
    `ValueError`; numeric text `"2"`, float `2.5`, and `-1` were silently coerced and
    returned/no-error instead of `RECOVERY_AUTH_READINESS_FAILED`.
  - the structural-capability test passed under old code as an intentional
    protective check (old code rejected any unavailable capability), and continues
    passing after the correction by rejecting spoofed structural fields.

First post-fix targeted run exited `1` (`D1-correction-GREEN-targeted.log`) because the
new test instrumentation closed the already-closed first binding instead of the
re-registered top binding; that was a test-only wrapper mistake, fixed in the test,
with no product change. The final targeted rerun is green.

## GREEN / final verification (after final edit)

All commands use `/tmp/crf-a1-pytest.sh` (existing venv, proxy vars unset, worktree
`backend`, hermetic conftest).

- New correction tests only:
  - Log: `/tmp/crf-c8-exec-8J0sYD/D1-correction-GREEN-targeted.log`
  - Original exit `0` — `9 passed, 15 deselected`.
- Full owned D1 suite + focused coverage:
  - Command:
    `COVERAGE_FILE=/tmp/crf-c8-exec-8J0sYD/D1-correction-final.coverage /tmp/crf-a1-pytest.sh tests/test_system_recovery_auth_binding.py tests/test_system_recovery_auth_proof.py tests/test_system_recovery_auth_readiness.py tests/test_system_recovery_auth_transform.py tests/test_system_recovery_auth_helpers.py --cov=src.services.system_recovery_auth --cov-report=term-missing --cov-report=json:/tmp/crf-c8-exec-8J0sYD/D1-correction-final-coverage.json -q`
  - Log: `/tmp/crf-c8-exec-8J0sYD/D1-correction-final-D1-core.log`
  - Original exit `0` — `39 passed, 1 warning` (existing DeprecationWarning).
  - Focused coverage: `439/477 = 92.0335429769392%`, 38 missing, 3 excluded lines
    under unchanged coverage configuration; not a global/no-decrease claim.
- Unchanged main read-only compatibility probe + 5 environment guards:
  - Command:
    `/tmp/crf-a1-pytest.sh /tmp/crf-c8-exec-8J0sYD/test_D1_main_compatibility.py tests/test_test_environment_isolation.py -c pytest.ini -p no:cacheprovider -q --tb=short`
  - Log: `/tmp/crf-c8-exec-8J0sYD/D1-correction-final-main-compat.log`
  - Original exit `0` — `6 passed, 1 warning` (probe remained in development,
    `capability.available False`; no fixture/importer errors).
- Existing focused auth/Agent regressions:
  - Command:
    `/tmp/crf-a1-pytest.sh tests/test_auth.py tests/test_agent_access.py tests/test_agent_access_concurrency.py tests/test_agent_access_exports.py -q`
  - Log: `/tmp/crf-c8-exec-8J0sYD/D1-correction-final-regressions.log`
  - Original exit `0` — `77 passed, 83 warnings` (warnings existing).
- Scoped formatting:
  - `ruff format --check` on 6 D1 files: exit `0`, `6 files already formatted`
    (`D1-correction-format-check2.log`).
- Scoped F lint:
  - `ruff check --select F` on 6 D1 files: exit `0`, `All checks passed!`
    (`D1-correction-lint-F2.log`).
- Whitespace:
  - `git diff --check`: exit `0` (`D1-correction-diff-check.log`; new files are
    untracked so format/lint cover them explicitly).

## Public contract and remaining integration dependencies

- Public functional signatures and constants are unchanged. Behavioral contract
  changes are recorded in `D-contract.md`: structural capability trust vs production
  restore availability, single validated expected-context reuse, and closed
  `RECOVERY_AUTH_READINESS_FAILED` for malformed candidate account rows.
- Remaining dependencies (not fixed/claimed here): B/main-owned auth bridge
  registration/close wiring; D2 central issuer/dependency/login/Agent-owner cutover;
  B-owned refreshed `session.snapshot` after fence before re-binding; C's explicit
  activation security-hook adoption/direction readiness; D proof currently
  `full_set`-only and protection-kind adoption (D2/A2) before any feature enablement.
- No C8/security/production acceptance claim, no actual restore enablement, no commit.
  C was independently active throughout; protected/D1 source stability is scoped to
  our runs and shared C file hash was identical before/after our targeted runs, but
  no whole-tree freeze is claimed.

## Quiescence

All tests used synthetic temp SQLite/session roots and closed bindings/sessions/
controls/connections in `finally`; registry left empty; no background services,
servers, systemd, real database/config/credentials, or persistent runtime state.
Context7 was unavailable per stage and not retried; no dependencies installed.
