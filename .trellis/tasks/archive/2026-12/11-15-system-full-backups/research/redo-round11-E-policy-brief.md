# Round11 E policy generation repair — Opus (2026-12-15)

## Authority / current state

User “继续” follows the explicit proposal to correct fresh policy generation0 within E's3files and then resume F. One additional consolidated round11 only; no automatic round12. Reuse user's most recent repair choice (agy dispatch review, Opus implementation); original Sonnet choice for F/fresh T and existing final-review policy remain unchanged. This model reuse is task-local, not provider/config change. Prior E/D/F writers host-completed/quiescent; no reachable agent at prelaunch. Main owns all orchestration/metadata/inventory/acceptance; one fresh E writer, no concurrent F.

Worktree `/home/decade/crf-editor-c7`, task/system-full-backups, HEAD `f96a75ad1f7ee6506177b4713e69f9380cc9f090`. No new worktree/task/branch. Old D2 failures resolved by round10 and main10probes/218regressions; do not revisit or rewrite D. F blocked on this SINGLE zero-generation mismatch, added only backend integration suite, other F outputs not done. Preserve its partial file and prior counters/E incident. Main records broader before-state snapshot and real native handle in relay-state.

## EXACT write scope

- `frontend/src/composables/useSystemBackups.js`
- `frontend/tests/systemBackups.test.js`
- `frontend/tests/component/SystemBackupsPanel.spec.js`

Sole task-file exception parent `.trellis/tasks/11-15-system-full-backups/relay-progress-E.md` (compact English). Own unique outside-repo `/tmp/c7-round11-E-<unique>` synthetic inputs/evidence/cache allowed. Everything else READ-ONLY, including backend, `frontend/src/components/SystemBackupsPanel.vue`, useApi/host/other tests/package/config, F new integration test and all other task metadata/progress. No new source/test files or copies in repo, dependency/install/new runner/global formatter, Git state mutations or artifact cleanup/removal. Read-only git status/diff/rev allowed. No helper/agy dispatch, main/peer transcript access, real data/config/credentials/uploads/browser/services/8888/systemd or real backup/restore/cleanup.

## Evidence and narrowly determined fix

Read `research/F-return-policy-generation-block.md` plus this brief; root cause is already established, not an open-ended architecture investigation. Relevant actual lines:
- Backend control initializes `generation=0`, policy request schema accepts nonnegative expected generation and save increments0→1; current API tests assert both. Backend code/state is immutable input; do not renumber or migrate it.
- E `isPolicyResponse` currently uses `isPositive(value.generation)` and unit test asserts0 invalid. `loadStatus` rejects actual fresh GET /policy. All other policy fields are valid. Main actual-response imported-validator probe exits1: `{backend_generation:0,frontend_accepts_actual:false,frontend_accepts_generation_one_control:true}`.
- Existing `isCount` already means `Number.isSafeInteger(value) && value>=0`. Use it for ONLY `isPolicyResponse.generation`; no coercion or other protocol/schema/behavior changes. Preserve positive age/size validation, strict lowerhex32 incarnation, integer project_id, current-admin/session/selection/poll/download behavior and unknown-result/no-auto-resubmission semantics.

Correct the old0-invalid test explicitly as the defect, add strict acceptance/rejection unit matrix:0 and positive safe integer pass; negative/fraction/unsafe integer/string/null/boolean/missing/NaN/Infinity fail. Do not loosen other assertions.

Add mounted real panel/composable proof of first-load policy0 → review/preview carrying expected_generation0 → explicit confirmation → PUT carrying expected_generation0 and bound previewid/hash → returned generation1 accepted → reload shows1/new policy. Exercise real component/composable/validator (api boundary stubs permitted), inspect observable UI and exact requests, not source regex/mocked validator. Keep confirmation and no automatic retry behavior intact. Prefer minimal test setup extension; fixture changes ONLY within assigned test files. No rework of production UI, backend semantics or broad input parser.

## TDD / verification / counters

Create durable owned regressions first; run targeted RED BEFORE production edit and retain original evidence. Then minimal1predicate production fix and tests/fixture changes necessary for this bug. You may correct local test setup or format within3files while implementing; once a completed targeted repair fails agreed verification against the original criterion, report FAIL/BLOCKED and STOP rather than blind re-repair/extra round. Initial RED/setup-only errors aren't failed repair rounds. Historical budgets and same-issue counters do not reset with new model/session. Unexpected caller/fixture/capability requiring fourth file => BLOCKED, not compatibility hack or unowned write. Preserve deltas/evidence; no rollback/delete.

Run with explicit `cd /home/decade/crf-editor-c7/frontend` every command. Existing dependencies only. Own unique outside tmp for logs; no full npm test/build/coverage/install. GREEN:

```bash
node --test tests/systemBackups.test.js tests/useApiSystemBackupDownload.test.js
npm run test:component -- tests/component/SystemBackupsPanel.spec.js tests/component/SystemBackupsHost.spec.js
```

Use current available project formatter/linter targeted3files only if checking formatting; don't introduce commands/config. Report original exit and count, avoid whole-project lint churn. Main owns immutable `/tmp/c7-main-D-recheck-IFWp/test_policy_generation.mjs` and F synthetic response artifacts; you may read but DO NOT run/edit/clean them. Main reruns held-back real-response probe, actual3file diff/scope/hash and targeted node/component regressions after host return. No F resume until main E gate passes; no fresh task-wide T/coverage/final audits until F later successfully completes.

## Compact return

English: Files Modified; initial RED command/original exit/evidence; GREEN commands/exits/counts; HEAD, per-file SHA256 and SHA256 of sorted compact JSON3path hash map; SHA256 git status porcelain stdout; omissions/full coverage/browser/native NOT RUN; doubts/blocker; quiescent. Only own progress-E task write. No model identity/diversity or independent acceptance claims. Minimal bounded fix, not full project review.

## agy dispatch review

Authorized deidentified abstract3014UTF8byte payload, existing `/tmp` context, single JSON user stdin event, strict session-only denies file/write/command/browser/network/MCP tools with archived observed denial proof. Requested gemini-4-neon-medium/actual identity unexposed. Original exit0, stderr empty, malformed0, tool events0, structured SUCCESS/nonempty content **GO**. No actual code/diff/log/private identifiers/paths/data transferred. Local exact files/baseline filled above. Plan GO is NOT code correctness/security acceptance; no fallback/reviewer shopping.
