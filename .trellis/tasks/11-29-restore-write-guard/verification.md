# RWG Implementation Verification — 2026-11-29

## Status / Authority

**CODE VERIFICATION PASSED — full2944, coverage91.1163%, Ruff240, hashes236/236. C6 remains planning; no browser/rollout/Git authority.**

Human approval covers only `11-29-restore-write-guard` in `/home/decade/crf-editor-c6-safety-plan`, branch `task/restore-write-guard`, baseline `dcccf4f`. RWG was started; C6 stays planning. No commit, merge, push, archive, worktree/branch removal, service/deployment/8888, real database/config/upload/credential operation, browser provisioning, new dependency/runner/CI or restore engine was authorized or performed.

Main owns final acceptance and inspected actual frontend product diffs, the12 delegated legacy node-test diffs, backend products/new scope resolver and three adapted backend legacy-test diffs; this is self-review. Fable independently closed frontend F1–F4, backend L1/L2 and the four-file import delta. Final frozen backend2944 passed, coverage12472/13688=91.116306253653%, Ruff240 and236/236 hashes passed; frontend v5 remains green at unchanged product hashes. Import24/related561 and full evidence close LOW-1 and the cached-ID blocker. Code/API/component/synthetic-WAL checks are accepted, not browser/desktop/C6/production acceptance. Earlier failed results below are retained RED history; final details are in `import-verification.md`.

## Comparable Baselines

Commands used the existing project runners and dependencies. Frontend dependencies were installed from the existing lock using `npm ci --no-audit --no-fund`; no manifest/lock/runner change. Existing Node24.14.1 engine warnings were retained, not bypassed by upgrading packages. Backend uses `/home/decade/.venvs/crf-editor/bin/python` (3.10.21), hermetic test configuration and an external temporary shell wrapper that unsets proxy variables without printing values.

| Baseline | Result | Evidence |
|---|---|---|
| `cd frontend && node --test tests/*.test.js` |1140 passed,0 failed/skipped | `/tmp/crf-rwg-frontend-baseline-node.log` |
| `cd frontend && npm run test:component -- --coverage --coverage.reporter=text --coverage.reporter=json --coverage.reportsDirectory=/tmp/crf-rwg-frontend-baseline-coverage` |57 files,1076 passed | `/tmp/crf-rwg-frontend-baseline-component.log`, coverage-final.json |
| `cd backend && <venv-python> -m pytest --cov=src --cov=main --cov-report=term-missing:skip-covered --cov-report=json:/tmp/rwg-backend-baseline-20261129.json` |2260 passed,12227/13478 covered statements | worker evidence `/tmp/rwg-backend-baseline-20261129.{sh,log,json}` |

## Frontend Current Candidate (v5; Fable delta review delivered, browser limits retained)

Executed sequentially on the current frontend source using the existing runners:

```bash
cd /home/decade/crf-editor-c6-safety-plan/frontend
node --test tests/*.test.js
npm run test:component -- --coverage --coverage.reporter=text --coverage.reporter=json --coverage.reportsDirectory=/tmp/crf-rwg-frontend-candidate-v5-coverage
npm run lint
npm run build
```

- node:test: **1150 passed**,0 failed/cancelled/skipped/todo; `/tmp/crf-rwg-node-second-review-full-v2.log`.
- Components: **62 files /1163 passed**,0 failed;70.89s; `/tmp/crf-rwg-frontend-candidate-v5-component.log`.
- Lint: exit0, **0 errors /3185 warnings** (no baseline lint count was captured, so do not claim every warning is pre-existing). No bulk formatting, `--fix`, warning-gate or runner suppression. `/tmp/crf-rwg-lint-second-review.log`.
- Build: exit0,2.80s; `/tmp/crf-rwg-build-second-review.log`. Artifacts are ignored worktree outputs, not deployed or copied to main.

Raw coverage comparison uses the same configuration and statement-start-line/max-hit aggregation for line counts. All metrics exceed80% and satisfy nondecrease by integer cross multiplication, not rounded percentage comparison:

| Metric | Baseline covered/total | Current covered/total | Current percent |
|---|---:|---:|---:|
| Statements |8238/9275 |8729/9786 |89.198855508% |
| Functions |2417/2675 |2486/2737 |90.829375228% |
| Branches |6238/7598 |6608/8039 |82.199278517% |
| Lines |7081/7677 |7483/8063 |92.806647650% |

The changed source set grows70→71 files. Exact coverage data: `/tmp/crf-rwg-frontend-baseline-coverage/coverage-final.json` and `/tmp/crf-rwg-frontend-candidate-v5-coverage/coverage-final.json`.

### RED-first / review repairs and retained evidence

- API transport10 tests initially4 RED/6 passing; transport/core/session/transition group60 then passed. The current complete suite includes those cases.
- Seed helper11 behavior RED before implementation; opening-time drag/ordinal seed tests also reproduced missing behavior. No automatic write-time tag fetching or mutation retry was added.
- Fable first frontend review: one MEDIUM + four LOW introduced issues were independently reported. Main added real-control RED witnesses before fixing: Enter→blur no longer swallows an in-flight order failure; Units respects a superseded reload's false result; profile auth departure releases owned busy flags without publication; identity reorder refusal explains replacement/reload; committed unit list visibility is project-bound while editor reselection remains selection-bound.
- Additional RED: an old refused reorder could roll a newer replacement projection back if recovery reads failed. Installed-projection generations now prevent that. An older ordinal failure can report/roll back without closing a newly opened editor. An already-committed response no longer falsely reports a failed save.
- Main actual-diff review found two further visit regressions: late input during own-save reload was replaced, and an older creation could take over a reopened equal-content draft. Both were reproduced through real mounted controls and held fetch responses (`/tmp/crf-rwg-visit-editor-lifetime-red.log`:2 failures), then fixed with an explicit editor generation and unchanged-input check at reload installation. Four relevant component files/30 passed in `/tmp/crf-rwg-visit-editor-lifetime-green.log`; complete candidate-v4 includes the fixes.
- Real profile witnesses cover paired detail drafts,409+parent refresh retaining the old seed, later metadata/Logo retention, late original Logo, committed-without-tag repeat-save lockout/explicit reload, auth/disposal no-emit and owned busy release. Unit witnesses include real sortable callbacks, ordinal blur/new-editor/new-projection, batch confirmation seeds and auth departure during references/confirmation/mutation. Visit/dictionary witnesses include same-incarnation revision drift and mixed/missing identity refusal.
- Initial full integration found40 stale node-test boundary failures and122 component failures. Existing tests were adapted rather than removed/skipped: fixed read-time tags, metadata API boundaries, actual row objects, coherent project detail and existing reference/confirmation/cancellation/count/Logo assertions. Delegated node slice:181/181 focused and1150/1150 full; main reviewed its actual diff and reran the full suite.
- Candidate-v1 full component coverage had one existing heavy T5 timeout at5000ms, not an assertion failure. The unchanged test passed isolated under coverage (2.88s), then unchanged full candidates-v2/v3/v4 passed. No timeout/concurrency/clock/warning configuration was changed.
- Candidate-v2 branch coverage was81.952071892%, below baseline82.100552777%; this failed the comparison gate. Additional real auth-departure boundary tests, not metric exclusions, brought all four raw indicators above baseline. Superseded candidate counts/coverage are not final-tree evidence.
- Second review: F1–F4 were reproduced in real mounted hosts (`/tmp/crf-rwg-second-review-red.log`:10 failed/43 passed) before minimal source repairs. An additional stale-drop witness physically models Sortable's completed DOM move before `onEnd` and initially failed (`/tmp/crf-rwg-stale-drop-red.log`); opt-in table keys repaint the current model after destroying the old Sortable instance, without manual product DOM moves. This is mock-callback/DOM evidence, not real pointer or Sortable-destroy browser acceptance. Real controls cover all five reorder lists, success after intervening installs, nested selection changes, both old/new matrix delivery orders, option creation after modal reopen and deletes after selection changes, and committed missing-tag/unreadable-body feedback.
- Eight targeted component files passed213 tests (`/tmp/crf-rwg-second-review-targeted-v4.log`). Source-pin adaptation initially gave53/55 targeted node passes; exact destructuring/message pins were synchronized without deleting assertions. The first full second-review node run gave1149/1150 because a unit-table attribute-order pin matched the old prefix; restoring the unchanged attribute prefix resolved it. The `&&` chain did not run components/lint/build after that node failure. The subsequent complete v5 chain above passed; no test/runner/clock/warning gate was weakened. Fable independently reviewed this actual delta, ran224 tests in nine component files plus27 ordering-structure node tests, and checked the11 frontend product hashes against the frozen candidate. F1–F4 are closed within that bounded evidence; Fable did not independently rerun full coverage/lint/build, which main checked. Main also inspected the actual six-file frontend delta after that report. No supported new frontend defect was reported.
- Browser limits remain: happy-dom with a mocked Sortable cannot establish real pointer behavior, actual library destroy/recreate or first-frame tbody readiness after a keyed el-table remount. Existing CodelistsTab refresh can reinitialize Sortable mid-drag and was not browser-validated here. Optional, nonblocking display/resilience costs are loss of row highlight/scroll position after stale repaint and latest-started matrix read failure leaving the prior display until another refresh; neither is silently repaired or presented as browser acceptance.

## Backend Evidence and Confirmed Import Blocker

The backend worker's initial frozen-v2 tree passed:

```bash
cd backend
<venv-python> -m pytest --cov=src --cov=main --cov-report=term-missing:skip-covered --cov-report=json:/tmp/rwg-backend-final-v2-20261129.json
<venv-python> -m ruff format --check .
```

-2825 passed in516.36s; covered12433/13653 statements=91.064234966674%, versus baseline90.71820744917643%; integer nondecrease verified by the worker.
-239 Python files formatted; scoped `git diff --check` passed;16-file SHA256 unchanged before/after that run.
-Evidence: `/tmp/rwg-backend-final-v2-20261129.{sh,log,json,sha256}` and integrity log.
-Per-route tags/rotation, WAL ordering, membership/ID reuse, lifecycle/auth/current role, immutable profile publication and file/commit/compensation faults, C2 admission/publication and seeded nonempty imports were included.

**The later tests-only `test_restore_write_import_races.py` is not covered by frozen-v2 and currently returns2 failed/2 passed.** Both real source-only execute endpoints cache target IDs before a physical transaction exists. A distinct WAL connection can commit same-ID semantic replacement plus identity rotation before the importing connection's first design DML. Both imports then return200 and bind newly imported fields to the replaced unit; Word also binds the replaced dictionary/options. The template dictionary case re-resolves its signature and is not claimed to be incorrectly bound. Both no-rotation controls pass. Main inspected the failing assertions, actual log and both context-read windows. All fixtures are hermetic; no real-data incident is alleged.

Diagnostic command: `cd backend && <venv-python> -m pytest tests/test_restore_write_import_races.py -q --tb=short` with proxy variables unset. Result:2 failed,2 passed,9 warnings in1.44s. Evidence: `/tmp/rwg-backend-import-race-diagnostic-20261129.log`; per-case `import-race-evidence.json` under the two pytest-50 concurrent-rotation directories. The original16 backend hashes remain unchanged; the worker also reports240 files passing Ruff formatting. At that diagnostic checkpoint no import product fix had been applied.

Fable completed an independent actual-backend-diff/transaction/exemption review and reported915 passing targeted cases (not full current-tree coverage). The implementation worker rated the confirmed import data-integrity problem HIGH; Fable classified the pre-existing exemption gap MEDIUM. The reproduced failure and blocking effect are agreed; no CRITICAL finding is claimed. Do not waive RWG-R2/R8/AC2, accept a warning-only handoff or start C6 on the strength of the older pass count. At that freeze no approach was chosen. Human now approves the two-service/two-test minimal IMMEDIATE repair: template-source IO under writer; other saves may wait5000ms; Word parse outside. No two-phase rewrite. The2RED/full2925pass tree is a RED baseline, not new acceptance.

### Introduced review repairs / current ownership

- Backend L1: profile pre-commit refusal plus failed new-file cleanup lost the known409/428/403 in an ambiguous500. L2: batch/reorder scope-query results were ignored, so promised membership-error precedence was not actually enforced. Worker changed only the profile/scope services and existing guard/profile tests; import source/tests remain frozen. Actual RED was47 failed/22 passed/503 deselected, then both complete modified test files572 passed. The existing real relation-read race guard briefly gave1 failure/8 passes when a query projection changed; retaining real `VisitForm` row reads restored9/9 without editing that guard. Final targeted original-protocol/order/profile/Logo/permission/isolation/race coverage gave915 passed in124.02s,1628 warnings; no skipped/xfail. Two-module statistics only: profile108/114 and scope120/127, both≥80% and nondecreasing versus prior full106/112 and96/103. Ruff240 formatted and four-file py_compile passed. Logs `/tmp/rwg-l1-l2-{red,targeted-regression,ruff}-20261129.log`; raw JSON `/tmp/rwg-l1-l2-targeted-coverage-20261129.json`.
- Main inspected both service deltas against their frozen-v2-matching pre-GREEN snapshots, the precise test patches and existing route/OrderService semantics. L1 still compensates the new file; only attempted-commit uncertainty can replace the original exception. L2 preserves each reorder's old400 wording/order and checks batch references over filtered own ids only. The injected second-check428 is explicitly a collaborator fault, not a claim that a frozen HTTP header can disappear. This main security/diff pass is not independent Fable review.
- Worker stopped writes and froze17 changed paths plus236 backend sources/tests/main.py paths. Main independently verified every17/17 and236/236 SHA256 matches. Manifests `/tmp/rwg-backend-post-review-{changed-,}20261129.sha256`. The full frozen run completed:2925 passed/2 failed/2904 warnings in393.77s (pytest exit1), only the two retained import cases at line296; no new failure. Command: `<venv-python> -m pytest --cov=src --cov=main --cov-report=term-missing:skip-covered --cov-report=json:/tmp/rwg-backend-post-review-20261129.json`. Main inspected `/tmp/rwg-backend-post-review-20261129.log`, raw coverage12457/13679=91.066598435558% (≥80%, integer nondecrease from12227/13478), and unchanged17/236 post-run hashes; independent Ruff passed240 files (`/tmp/rwg-backend-post-review-20261129-ruff.log`). Fable's four-file delta review closes L1/L2 without a supported new defect:185 targeted tests passed in18.54s, including reference-delete/inventory/identity regressions. A deliberate in-memory mutation using unfiltered batch IDs caused12 intended protection-test failures (and12 unaffected controls passed); this is test-strength evidence, not a current candidate failure. Fable independently verified17/236/4/5-file manifests, unchanged existing test assertions and both exact test patches. Fable did not rerun full coverage, import races or Ruff. Nonblocking residuals: path-based future-route dispatch hardening and ordinary precommit non-HTTP fault plus cleanup-failure test coverage; no new implementation is authorized by that report.
- Review deviation retained: Fable reports unintentionally creating `/tmp/.rv_profile.cmp` and `/tmp/.rv_guard.cmp` (test diffs only, outside the repo); these were not deleted because removal is not authorized. A hung review grep was stopped. Repository/source/test manifests stayed frozen; describe this as repo-read-only review with disclosed external temporary writes, not an absolute no-file-write claim.
- Frontend F1–F4 were repaired RED-first and Fable's frozen-candidate new-delta report closes them with no supported new defect. Scope includes modal/selection-independent committed list publication, separate projection rollback/submission checks, matrix start-generation ordering and truthful committed feedback. See the frontend section for full verification and retained browser/optional limits.
- These repairs and the later human-approved minimal import IMMEDIATE slice remain RWG only. No two-phase architecture, C6, production, browser provisioning or Git authority follows. Acceptance stays blocked until the actual new import candidate is verified and independently reviewed.

## Documentation / Structure Checks Run

- Updated canonical cross-stack §§9/17/18, matching Quick Reference, README zh/en, root/backend/frontend AI context and `.claude/index.json`.
- Canonical bypass inventory is ten (App3, ProjectInfo2, organization2, login/upload/screenshot1 each); useApi remains six fetch boundaries. Former nine-site Quick Reference drift omitted organization2; no extra native transport was added.
- New normative §17 loading: C17a1286–1321/8459B and1322–1357/27730B; C17b1358–1497/22585B. C18 1498–1599/20900B; C9 649–668/3115B; C9m1727/386B. Import contracts/limits are specified, not yet verified (`import-verification.md`). Second-review ordering/README/module sync and the C6 blocker remain. Active routing index/manifests are remeasured, historical coordinates retained in session evidence. Relocate/remeasure after later edits.
- `task.py validate` passed RWG implement/check5/5 and C6 implement/check6/6. JSON parse,16/16 new indexed path existence, root context31027 Unicode characters (<40000), and whole working-tree `git diff --check` passed at this checkpoint.
- Main checkout remains clean; task branch remains `task/restore-write-guard`. No Git lifecycle or production action follows from any green check.

## Not Run / Pending / Environment Limits

- **Resolved import blocker:** prior2925pass/2fail is retained RED history. Final2944 passed,91.1163% coverage, Ruff240 and236/236 hashes pass. Fable has no new code finding; LOW-1 and six prior findings are closed. Main accepts code/API/component scope only, not browser/restore/production acceptance.
- **Environment unavailable:** Bandit (`No module named bandit`); no dependency was installed to work around it.
- **Not run by scope:** live authenticated browser/desktop/E2E, temporary browser environment/credentials and a real restore→old-page journey. Browser provisioning was explicitly reserved for separate authorization; happy-dom/API/Sortable callback results are not live DOM, pointer geometry, desktop or C6 recovery evidence.
- **Not implemented:** C6 snapshot/scheduler/retention/restore engine, C7/C8, real-data or production rollout, external-caller inventory outside the repository.
- **Not authorized/performed:** commit/merge/push/archive, service restart/deploy/8888, database identity rotation on real projects, cleanup/removal.

Next action: review the bounded C6 handoff; final evidence is in [import-verification.md](./import-verification.md). Retain old RED baselines here. No C6 start, rollout or Git lifecycle is authorized.
