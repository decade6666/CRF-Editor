# D2 Progress — Main-Reconciled Handoff

Date: 2026-12-18. Execution worktree: `/home/decade/crf-editor-c8-exec`, branch `task/system-backup-recovery-exec`, HEAD `e32c4663fa4a67aa47ffec4a5641d6b1f20d679d`.

This record was written by the main session after independent verification. The implementer supplied a hand-back report but did not create this assigned artifact; this is not represented as a worker-authored report.

## Status

D2 **core cutover accepted**, bounded to the approved source/test changes and recorded limitations. It is not whole-C8 completion, a clean F-lint result, global coverage non-decrease, actual restore enablement, deployment or Git lifecycle authorization.

## Authority and actual scope

- Original approved A–F continuation after D1/B bridge/C core foundation acceptance.
- Human formally approved the minimal `project_profile_service.py` final authentication/refreshed-token projection/import extension.
- Human then formally approved eight exact test-only fixture/assertion adaptations. The first implementer stopped before edits on those prerequisites; no failed product repair or new C repair round was counted.
- Returned requested-Sonnet implementer: `ab1c5190dcc5ca880`; all writers are quiescent. Model aliases are not verified executing identity.
- Actual change set: five product files, `test_auth.py`, eight approved existing test files, and one new `test_system_recovery_auth_cutover.py` (14 existing +1 new). All other frozen inputs and six private C oracle files stayed unchanged. No `conftest`, D1/B/C/A/C7, frontend, dependencies, configuration, schema, Agent wire or public DTO changes.

## Adopted behavior

- Exact three-argument `create_access_token` compatibility; D1 attaches the server-derived recovery-generation claim. Initialized development and counter zero remain strict; only a verified fresh unsupported legacy binding is claimless.
- Internal `TokenIdentity.recovery_context` is excluded from comparison and repr; strict decode maps only missing/mismatched token claims to ordinary invalid-token errors. Lifecycle/unbound/PID/fence errors remain typed runtime failures.
- Context-aware refresh never substitutes the current binding for an old decoded principal. General dependencies and owner routes return generic 503/no-store/no refreshed token for runtime failure; ordinary invalid tokens remain 401.
- Owner transactions validate context before the body and mint before commit. The profile writer uses the existing response channel of its final authentication, retaining transaction, revision and Logo-compensation ordering.
- General auth errors keep the existing detail-only envelope; owner 503 keeps the existing `INTERNAL` code envelope. B's coded maintenance shell is unchanged; no uniform code promise for already-admitted failures.
- Eight existing test adaptations request the existing real client lifetime or replace the obsolete claimless-initialized assertion. Business/concurrency/rollback assertions and opt-in measurement gates/scales/timers/thresholds are unchanged.

## Main independent verification

Exact runner: `/tmp/crf-c8-exec-8J0sYD/D2-main-verify.py`; results: `D2-main-check-result.json`. All test children exited 0; the aggregate runner exited **1 because F diagnostic children exited 1**, not because tests failed.

| Scope | Main result |
| --- | --- |
| D2/auth/B bridge/isolation | 69 passed |
| Expanded auth/profile/permissions with focused coverage | 258 passed |
| Existing issuer callers/C6/C7/concurrency/default measurement files | 479 passed, 25 opt-in measurement skips |
| Agent/security regressions | 191 passed |
| All recovery tests + valid private C oracles/isolation | 364 passed |
| Additional main-only real-binding sanity probes/isolation | 9 passed |
| Formatting, diff whitespace | passed |
| Product F diagnostics | exit1: one unchanged HEAD F401 |
| All15-file F diagnostics | exit1: 46 observations, including two intentional imported-fixture pattern observations in the new test file |

Scopes overlap; do not sum them as a unique global test count. Before/after 54 source hashes, product status and all six private oracle hashes match.

Focused five-product-module coverage: **487/544 = 89.5221%, zero exclusions**. Auth service89.33%, dependencies82.93%, auth router97.14%, owner router86.70%, profile94.74%. The worker's narrower dependencies57% was not hidden; main exercised existing ownership/isolation paths. Whole-project baseline floors remain unmeasured at this step.

The main-only `/tmp` probe first had four fixture setup errors because external test modules do not inherit repository fixtures. Only temporary fixture imports were corrected, including real lifecycle and Docx directory isolation; the original error result is retained. This was not a product failure or a repair round.

## TDD and review evidence

- Saved pre-product clean RED:19 failed/45 passed, including17 new behavior cases and the TTL/obsolete bridge assertions;3 new cases were already-passing characterizations. Earlier38-failure owned-test debugging log remains retained. Main inspected saved content, not a live independent pre-edit witness of every ordering.
- Fresh requested-Fable read-only owner/profile source review found no blocker; no runtime claims or private external source transfer. Main separately read central auth/dependency/login and actual profile/test diffs.
- Product F401 exists at HEAD. Existing test imports/patterns account for44 observations; the new test's reset-agent-limiter fixture import adds2 intentional structural observations. No identical pre-D2 lint run was captured, so no fabricated baseline PASS. No cleanup, suppression or configuration waiver was applied.

## Remaining gates

A2 historical generation/source catalogue/pins/epoch/drain, C7 internal hash cancellation, B retained-artifact recognition and B/D readiness, actual recovery coordinator/startup integration, E API/UI, F global regression/coverage non-decrease and browser/native/production acceptance remain incomplete. Opt-in measurements are **NOT RUN**, not accepted by default skip or fixture collection.

No commit, merge, push, service restart, real data/config/credential access, actual restore, dependency install, new project runner or cleanup was performed. Detailed evidence and residual observations: `D2-main-gate.md`.
