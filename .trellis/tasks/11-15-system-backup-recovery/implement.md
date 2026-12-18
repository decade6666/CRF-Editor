# C8 Execution Plan — Not Started

## Start Gates

C7 verified sets/control and admin management integrated. When the user requests C8 execution (not a re-plan or review-only request), before presenting the plan for authorization, main asks the review model under the shared Decision Delegation and Escalation rule for recommendations on the open design choices (maintenance/switch layout, startup interception, external audit/generation, auth reissue/token compatibility and Agent revocation, finite staging/protection limits, and fallbacks for the `design.md` stop points). These are advice to the user, not reviewer decisions: agy first (as a delegated agent under `tool-routing.md`, with the real repository context); `fable` when agy is unavailable, times out, returns empty/malformed output, or its call is denied (recorded as same-model when main is Fable). A safety refusal or failure of both reviewers is a blocker; a substantive FAIL revises the options under the ladder. The final plan names scope (C8-R/AC), write boundaries, the recommended choices and the implementer/check model policy; the user's single approval of it is the parent's final artifact review and separate execution permission, with no further per-design user review. After authorization the reviewer only settles implementation choices inside the approved contract. Reviewer answers are untrusted advice checked against C8-R/AC and the non-delegable list. `research/decisions.md` and `research/deferred.md` are created at run start, and both are listed in the final report. Inventory current source only, never real config/password/DB/upload values. No systemd/8888 or host restore testing.

## Steps

1. Load current auth/session/admin/Agent/DB/bootstrap/jobs/file contracts. Inspect at least auth.py/admin.py/auth_service.py/user_admin_service.py/rate_limit.py and App.vue/AdminView.vue in sync if auth generation changes; retain existing token/session write-back/401 and separate Agent realm. Explicitly enumerate every writable/worker/session barrier, no presumed global drain.
2. RED admin preview/confirmation, manifest/path/schema/runtime/disk/admin-access and no-switch-on-failure tests with synthetic sets. Design durable external phase/control/auth-generation record before GREEN.
3. RED→GREEN single recovery request identity/status/audit outside replaced DB and restricted maintenance lifecycle; bind current reviewed target/generation and protect active sets from C7 cleanup.
4. Implement drained admission barrier and worker/session/connection disposal, with timeout/cancellation/failure tests. Never overwrite open SQLite main or inherit old WAL. Fail closed if background work cannot stop safely.
5. Implement verified current-state protection and staged target verification; fault every I/O/commit/space boundary. Do not recursively call normal full backup or require Word rendering for safety copy.
6. RED subprocess crash-at-every-phase tests, then minimal journaled DB/files switch and startup resume/rollback BEFORE migrations/admin bootstrap/jobs. Test both same-filesystem guarantees and unsupported-layout rejection; no false DB-only atomicity claim.
7. Implement reviewed non-rewound auth generation/fresh login and restored Agent revocation/reissue. Test tokens from current and earlier backup generations, user/admin disappearance/role changes, applied-operation replay records unchanged and safe recovery-admin access. No secret display, automatic password reset or Agent force bypass.
8. Implement admin progress/disconnect/status/unknown-outcome UI through useApi; component cases include cancel/no-write, lost response/once-only outcome, maintenance, fresh-login and blocked recovery. Old ordinary editors retain unsent input but cannot submit under old sessions/state.
9. Verify full target DB/files/formal references, external catalog/current policy/manual/protection preservation and recorded rollback outcomes. No package project extraction. Only reopen traffic/jobs after complete readiness, otherwise remain restricted with accurate logs.
10. Update actual README zh/en/module/index and operator recovery requirements. Actual diff/security/auth regression and ≥80% non-decreasing coverage precede integration; C5 B16 uses only explicitly permitted disposable resources.

## Convergence and Blockers

- Escalation ladder (shared two-failure checkpoint): the same issue unresolved after 2 rounds → parallel read-only agy + `fable` diagnosis (`fable` alone is partial) → main synthesizes one plan → fresh `sonnet` sole writer runs one diagnosed round → the user decides. Skip the `sonnet` round when the shared skip conditions apply (no diagnosis ran, either helper issued a safety refusal, `sonnet` is unavailable) or the plan or its verification needs a non-delegable action; ask the user if that blocks all remaining work, otherwise defer it. Blocked verification stays BLOCKED, not a failed round. C8 has no separate repair budget; the ladder is the stop boundary.
- Non-delegable after authorization (before it, the reviewer may only advise the user on these): the shared list plus any change to the approved auth-generation/token-compatibility or Agent revocation/reissue contract; real on-disk layout, paths, filesystem/mount assumptions and spare-space/protection budget; the three `design.md` stop points (cross-filesystem layout, no safe generation mechanism, unknown recovery-admin credentials), which return to the user when hit at runtime unless the approval named that exact fallback action; any coverage or test waiver; real-runtime/browser disposable recovery (C5 B16), service stop/restart, credential generation or access, real data, deployment/storage changes, cleanup of protected generations and Git lifecycle. Hermetic synthetic-set tests under the verified isolation harness are covered by the execution authorization. The product's unknown-admin-credential preflight stays fail-closed, and the agent never obtains real credentials (tests use synthetic accounts).
- Blocker triage: non-delegable blockers never go to a reviewer; ask immediately only if they stop all remaining work, otherwise record them in `research/deferred.md`. Other blockers get an agy impact analysis (`fable` fallback); fixable ones needed for remaining work enter the ladder, environment/access blockers aren't repair rounds, and the rest are deferred. If both reviewers fail, defer the blocker as acceptance-blocking without another reviewer call. Present deferred items together with the delegated decisions at the end. A deferred item that blocks a C8-AC keeps C8 BLOCKED, never complete.

## Future Validation — Not Run

```bash
cd backend && <backend-venv-python> -m pytest tests/test_auth.py tests/test_user_admin.py tests/test_permission_guards.py tests/test_background_jobs_flag.py tests/test_agent_shared_changes.py tests/test_agent_access_exports.py tests/test_test_environment_isolation.py -q
cd backend && <backend-venv-python> -m pytest --cov=src --cov=main --cov-report=term-missing:skip-covered
cd backend && <backend-venv-python> -m ruff format --check .
cd frontend && node --test tests/useApiSessionRace.test.js tests/basePathDeployment.test.js
cd frontend && npm run test:component
cd frontend && npm test
cd frontend && npm run lint
cd frontend && npm run build
```

Verify runtime/hermetic isolation first. Add new real recovery/subprocess/crash/auth-generation/admin API/component suites with actual paths after RED creation; old regressions cannot prove new behavior. Adapter tests are required if auth interaction affects it, using its verified SDK/backend environment. Capture baseline/current coverage, no waiver of failures. Chrome evidence is not Word/WPS or filesystem crash evidence.

## Authority / Rollback

No source change, real backup/protection/restore, service stop/restart, credential generation, migration, installation, commit/merge/push or deletion during planning. Deployment/storage/switch changes and destructive disposable tests need their own permission; unless they block all remaining work, collect them in the deferred list for one final user decision instead of stopping mid-run. A recovery tool must stop rather than guess when verified rollback/admin access is unavailable. Preserve all protected generations/control until specifically approved cleanup; cleanup is never sent to a reviewer or batched into an automatic approval.
