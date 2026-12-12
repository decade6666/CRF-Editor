# C6 S4a-2 — Truthful Copy, Global Status and Policy, Cleanup Preview

## Authority / Approach

- Plan: `s4-plan.md` → "S4a-2 — Truthful copy, global status and policy, cleanup preview (GO 2026-12-04)" and "Shared Rules". The lead (main session) is the only writer, in `/home/decade/crf-editor-c6-s1a` on `task/periodic-design-snapshots`, under the human's standing continuation ("fable审阅后执行，直到当前子任务全部完成"). Opus reviews are advisory and every finding is verified by the lead.
- No backend, API, schema, dependency, runner or build-script change. No Git lifecycle, deployment, 8888/systemd, real data, credentials or live policy PUT.

## Scope (files)

- New source: `frontend/src/composables/quickHistoryLabels.js`, `frontend/src/composables/useQuickHistoryControls.js`, `frontend/src/components/QuickHistoryControls.vue`, `frontend/src/components/QuickCleanupPreview.vue`.
- Edited source: `frontend/src/components/DesignBaselinesView.vue` (F-1 alert copy; both components mounted; `loseArchiveAccess()` clears `projectId` and `projects` on `access-lost`). The line-289 restorable-hash wording is unchanged (F-2 belongs to S4c-2b).
- New tests: `frontend/tests/quickHistoryLabels.test.js` (node, 20), `frontend/tests/component/QuickHistoryControls.spec.js`, `frontend/tests/component/QuickCleanupPreview.spec.js`.
- Edited tests: `DesignBaselinesView.spec.js` (only the `:843` copy assertion), `AppDesignBaselines.spec.js` (no quick-history GET on admin mount; ordinary users never GET/PUT `/api/admin/quick-history`).
- Docs: contract §18 "C6 S4a-2 Status, Policy and Cleanup-Preview Host" plus one pointer line under S4a-1 §3; `frontend/.claude/CLAUDE.md` (former `:72` producer sentence and a new bullet); `.claude/index.json` (7 paths, timestamp); F-3 wording in `post-s1b-continuation.md:105`, `s3b-plan.md:569` and the `task.json` description.

## Decisions and Deviations (recorded in the contract)

1. **Tightening confirmation (deviation, accepted by the lead).** Newly enabling a rule, fewer days, lower bytes or no baseline requires an `ElMessageBox.confirm` before the PUT. A saved policy may delete more scheduled snapshots from the next round and deletion is irreversible; loosening needs no extra step.
2. **Refusal class widened from 422 to every non-auth 4xx.** The server's pre-auth 400/413 are as definite as 422; all keep the input and send no re-read.
3. **Text inputs, strict decimal parsing.** Days and bytes accept 1..2^53−1 exactly; `el-input-number` would round large values. Days stay required while the age rule is off because the server requires complete rules.
4. **Unknown outcome includes a malformed or mismatched 200**, not only 5xx/transport: the summary is replaced only by a 200 equal to the sent body.
5. **One PUT in flight across collapse.** `saving` is cleared only by the request's own `finally`; `reset()` never clears it.
6. **Cleanup-preview signature** is one options object `({projectId, active}, onAccessLost)` instead of the plan's positional arguments.
7. **Host access loss** clears both `projectId` and `projects`; the comparison's own handler is unchanged.
8. **(Review fix) Saves and status reads are mutually exclusive**, and a matching 200 invalidates any in-flight status read before publishing the confirmed policy.
9. **(Review fix) Every unknown outcome gets its own post-save policy GET**; earlier readings are invalidated and cleared; manual re-read is disabled while saving.
10. **(Review fix, new behavior) Unconfirmed-save notice.** A PUT that settles after the card was reset publishes nothing; while still mounted the page shows one neutral warning that the save is unconfirmed on this page; after unmount nothing.
11. **(Review fix) Copy.** "可能删除更多定时快照"; live lines "在本服务进程中运行 / 未在本服务进程中运行"; the size rule is "存储上限" (stored bytes only); `skipped_changed`/`changed` read as a design or project-state change.
12. **(Review fix) Cleanup preview shows "依据的保留策略"** and rejects a malformed `policy`, so an older preview is not read as the current policy.
13. **(Delta-review fix) Possibly stale summary after a post-reset settlement.** If the card was re-expanded before an old PUT settled, `summaryUnconfirmed` marks the summary ("此摘要可能早于该保存"), refuses edit and save (UI and code) and records the current status ticket; only a successful status read issued afterwards (刷新状态 or paging) or a reset clears it. The post-reset warning now names 「刷新状态」 as well as expanding.
14. **(Delta-review fix) Confirmation accepted after a reset** sends no PUT and, while mounted, warns "确认期间本页已重置，保存请求未发送，策略未保存"; cancel and unmount stay silent.
15. **(Check fixes) Unknown-outcome baseline and mark.** An unknown outcome marks the summary when it settles. A re-save in that editor is confirmed when the body tightens against any policy the page has read since — the post-settlement `serverPolicy` reading, or a summary that 刷新状态 refreshed afterwards ("此前的保存结果未确认；新策略比页面上已读取到的策略更严格"). It is always confirmed when there is no reading ("未能确认服务器当前策略"). Round 3 compared only with `serverPolicy`; the round-3 check showed this let 30 → 10 pass unconfirmed after a refresh. A confirmed 200 clears the mark. 取消编辑 keeps the mark, so editing again needs a successful 刷新状态. One composable `saveBlocked`, also used by the button, refuses saves during status reads and manual re-reads, and while the summary is marked outside that editor.
16. **(Check optional, adopted) Post-reset definite refusal.** A 4xx that settles after a reset is reported as "策略未保存" without a mark; other settlements keep the unconfirmed warning.
17. **(Check fix) Wording "此前的保存结果未确认"** in the summary note and the unknown-outcome paragraph. A later re-save in the editor may itself be definitely refused, so "most recent save" would be wrong.

## RED-First / Verification Board

| Step | Command / evidence | Result |
|---|---|---|
| RED node | `node --test tests/quickHistoryLabels.test.js` → `/tmp/crf-c6-s4a2-red-node.log` | Failed as expected (`ERR_MODULE_NOT_FOUND`) |
| RED vitest | focused specs → `/tmp/crf-c6-s4a2-red-vitest.log` | 3 files failed / 1 passed; 1 test failed / 59 passed (as expected) |
| GREEN focused | 5 files → `/tmp/crf-c6-s4a2-green-vitest.log`; node → `/tmp/crf-c6-s4a2-green-node.log` | 173 passed; node 19/19 |
| Strengthened late-result tests (M4) | `/tmp/crf-c6-s4a2-m4fix-vitest.log` | 40/40 passed; Prettier check passed |
| Review-fix RED | node → `/tmp/crf-c6-s4a2-fix-red-node.log`; 2 specs → `/tmp/crf-c6-s4a2-fix-red-vitest.log` | node 3 failed / 17 passed; vitest 18 failed / 53 passed, every failure an intended new expectation |
| Review-fix GREEN | node → `/tmp/crf-c6-s4a2-fix-green-node.log`; 4 specs incl. host → `/tmp/crf-c6-s4a2-fix-green-vitest.log` | node 20/20; vitest 4 files, 131 passed |
| Lint (`src`, project script scope) | `npm run lint` → `/tmp/crf-c6-s4a2-fix-lint2.log` | Exit 0; 0 errors; 3185 warnings (= baseline); no finding in any changed file, so `prettier/prettier` is clean for `src` |
| Full suite | `npm test` → `/tmp/crf-c6-s4a2-npm-test-r3-20261204.log` | Exit 0: node 1172/1172 (27 suites); vitest 64 files, 1262 tests, 71.17 s |
| Coverage | same flags, `--coverage.reportsDirectory=/tmp/crf-c6-s4a2-post3-coverage-20261204`; compare → `/tmp/crf-c6-s4a2-cov-compare-r3.log` | Exit 0; nothing decreased (below) |
| Build | `npm run build` → `/tmp/crf-c6-s4a2-fix-build.log` | Exit 0, no warnings, 5.09 s |
| Delta-fix RED | `QuickHistoryControls.spec.js` → `/tmp/crf-c6-s4a2-fix2-red-vitest.log` | 4 failed / 48 passed, exactly the four new expectations (post-confirm warning, 「刷新状态」 wording, stale-summary mark ×2); the new unmount-during-confirmation case passed and stays as a guard |
| Delta-fix GREEN | 4 specs → `/tmp/crf-c6-s4a2-fix2-green-vitest.log`; node → `/tmp/crf-c6-s4a2-fix2-green-node.log` | vitest 4 files, 133 passed; node 20/20. The `DesignerWordPreview.vue` vite:vue notice in the log predates S4a-2 (present in the earlier GREEN logs; file untouched) |
| Delta-fix lint | `npm run lint` → `/tmp/crf-c6-s4a2-fix2-lint.log` | Exit 0; 0 errors; 3185 warnings (= baseline); no finding in any changed file |
| Delta-fix full suite | `npm test` → `/tmp/crf-c6-s4a2-npm-test-r4-20261204.log` | Exit 0: node 1172/1172 (27 suites); vitest 64 files, 1264 tests, 63.62 s |
| Delta-fix coverage | same flags, `--coverage.reportsDirectory=/tmp/crf-c6-s4a2-post4-coverage-20261204`; compare → `/tmp/crf-c6-s4a2-cov-compare-r4.log` | Exit 0; nothing decreased (below) |
| Delta-fix build | `npm run build` → `/tmp/crf-c6-s4a2-fix2-build.log` | Exit 0, 4.51 s |
| Check-fix RED | `QuickHistoryControls.spec.js` → `/tmp/crf-c6-s4a2-fix3-red-vitest.log` | 4 failed / 55 passed (59), each at its intended assertion: re-save baseline, missing-reading baseline, unknown-outcome mark, post-reset 4xx wording. Four guard tests passed as expected: refresh clears, confirmed re-save clears, unmount stays silent, normal-baseline wording |
| Check-fix GREEN | 4 specs → `/tmp/crf-c6-s4a2-fix3-green-vitest.log`; node → `/tmp/crf-c6-s4a2-fix3-green-node.log` | vitest 4 files, 140 passed; node 20/20 |
| Check-fix lint | `npm run lint` → `/tmp/crf-c6-s4a2-fix3-lint.log` | Exit 0; 0 errors; 3185 warnings (= baseline); no finding in any changed file |
| Check-fix full suite | `npm test` → `/tmp/crf-c6-s4a2-npm-test-r5-20261204.log` | Exit 0: node 1172/1172 (27 suites); vitest 64 files, 1271 tests, 59.27 s |
| Check-fix coverage | same flags, `--coverage.reportsDirectory=/tmp/crf-c6-s4a2-post5-coverage-20261204`; compare → `/tmp/crf-c6-s4a2-cov-compare-r5.log` | Exit 0; nothing decreased (below) |
| Check-fix build | `npm run build` → `/tmp/crf-c6-s4a2-fix3-build.log` | Exit 0, 4.37 s |
| Round-4 RED | `QuickHistoryControls.spec.js` → `/tmp/crf-c6-s4a2-fix4-red-vitest.log` | 4 failed / 58 passed (62), each at its intended assertion: unknown-mode wording, refreshed-summary tightening not confirmed (the MEDIUM reproduced), save not blocked during a manual re-read, "此前的保存结果未确认". The reworked re-read invalidation test passed as a guard |
| Round-4 GREEN | 4 specs → `/tmp/crf-c6-s4a2-fix4-green-vitest.log`; node → `/tmp/crf-c6-s4a2-fix4-green-node.log` | vitest 4 files, 143 passed; node 20/20 |
| Round-4 lint | `npm run lint` → `/tmp/crf-c6-s4a2-fix4-lint.log` | Exit 0; 0 errors; 3185 warnings (= baseline); no finding in any changed file |
| Round-4 full suite | `npm test` → `/tmp/crf-c6-s4a2-npm-test-r6-20261204.log` | Exit 0: node 1172/1172 (27 suites); vitest 64 files, 1274 tests, 59.43 s |
| Round-4 coverage | same flags, `--coverage.reportsDirectory=/tmp/crf-c6-s4a2-post6-coverage-20261204`; compare → `/tmp/crf-c6-s4a2-cov-compare-r6.log` | Exit 0; nothing decreased (below) |
| Round-4 build | `npm run build` → `/tmp/crf-c6-s4a2-fix4-build.log` | Exit 0, 4.54 s |
| Copy assertions (tests only) | `QuickHistoryControls.spec.js` → `/tmp/crf-c6-s4a2-final-spec-vitest.log` | 62/62 passed |
| Full suite r7–r10 (source as in r6) | `npm test` → `/tmp/crf-c6-s4a2-npm-test-r{7,8,9,10}-20261204.log` | **Exit 1 each**: node 1172/1172; vitest 1 failed / 1273 passed, always the pre-existing `DeferredResponseIdentityT5.spec.js` case 快捷新增单位… at its 5000 ms timeout. vitest 132–148 s and the single-process node suite 5.5 s, against 59 s and 1.7 s in r6: the whole VM slowed (host side; no guest process or memory pressure found) |
| T5 alone / 4 workers | `/tmp/crf-c6-s4a2-t5-alone{,2}.log`; `npx vitest run --maxWorkers=4` → `/tmp/crf-c6-s4a2-vitest-diag-w4.log` | Passed alone twice; 4 workers: exit 0, 64 files, 1274 tests, 177 s. T5 and the runner config untouched (out of scope) |

Coverage against the pre-S4a-2 baseline `/tmp/crf-c6-s4a2-baseline-coverage-20261204` (after = round-4 run `post6`):

| Scope | Lines | Statements | Functions | Branches |
|---|---|---|---|---|
| Total before | 7503/8082 (92.84%) | 8753/9808 (89.24%) | 2490/2741 (90.84%) | 6646/8072 (82.33%) |
| Total after | 7873/8455 (93.12%) | 9171/10248 (89.49%) | 2583/2838 (91.01%) | 7000/8458 (82.76%) |
| `src` before | 7226/7796 (92.69%) | 8414/9450 (89.04%) | 2390/2637 (90.63%) | 6450/7851 (82.16%) |
| `src` after | 7596/8169 (92.99%) | 8832/9890 (89.30%) | 2483/2734 (90.82%) | 6804/8237 (82.60%) |

New files: `QuickCleanupPreview.vue` lines 22/22, branches 24/26; `QuickHistoryControls.vue` lines 47/47, branches 84/84; `quickHistoryLabels.js` lines 57/58, branches 70/82; `useQuickHistoryControls.js` lines 242/244, branches 175/193; host `DesignBaselinesView.vue` lines 62/64, branches 120/124. (`policyTightens(null, …)` is covered by the node suite; the component path now handles a missing reading before calling it.)

Note: running ESLint directly on the new test files reports a parse error on numeric separators (`1_500_000`). Tests are outside the project's lint scope (`eslint --ext .js,.vue src`), and the committed `tests/component/SmallComposableBranches.spec.js` gives the same parse error; vitest and node accept the syntax. No change made.

## Mutation Probes (isolated copy `/tmp/crf-c6-s4a2-mutants/`, runner `/tmp/crf-c6-s4a2-mutants-run.mjs`)

- Round 1 (`/tmp/crf-c6-s4a2-mutants-r1.log`): 11 of 12 killed — M1 automatic re-PUT, M2 5xx as not saved, M3 load on mount, M5 preview on project switch, M6 no tightening confirmation, M7 mismatched 200 accepted, M8 host keeps project list, M9 422 as unknown, M10 null as success, M11 no `crf:auth-expired` listener, M12 omitted `bytes`. Control after restore: node 0, vitest 0.
- **M4 survived** (status success path without `current(scope)`): a collapsed card renders nothing, so stale state was hidden; it surfaces when the card is re-expanded while a new read is pending. The code was correct; the tests lacked the observable. Both late-result tests now re-expand with a pending read and assert no stale row.
- Round 2 (re-check M4, new M13 for the cleanup success path, and the review-fix guards): **blocked, not run.** The auto-mode safety check refused the runner command because of earlier conversation content; it was not retried or reworked. The isolated copy predates the review fixes, so running it later needs the current `src` and spec files copied in first (outside auto mode), then `node /tmp/crf-c6-s4a2-mutants-run.mjs` (M13 and a `MUTANTS` filter are already in the runner). Until then the kills are static arguments only: under M4 a late result publishes into `status` after collapse and `toggle()` does not clear `status` before the new read; the review-fix tests call the handlers directly (`emitClick`, `ElPagination.vm.$emit`) or click twice before re-render, so each removed guard changes an asserted count or text.

## Reviews

- Lead self-review of the actual diff (not independent): no defect found before the Opus review. Checked against `backend/src/schemas/design_quick_history.py:93-192`: required cleanup-preview objects, nullable `past_age_count`/round/capture fields, open-string `cleanup_reason` (fallback "其他"), 500-row/64 MiB batch wording. Security: no `v-html`, no browser storage, no `fetch`, admin routes only through `api`, error text limited to `useApi` messages.
- Opus advisory delta review (read-only, static): no CRITICAL/HIGH; 1 MEDIUM, 3 LOW introduced, 2 pre-existing, 5 optional. The lead verified each against the code:
  - MEDIUM stale status after save — confirmed (refresh/paging stayed enabled during a save; `archive_scope` binds config at admission). Fixed (decision 8).
  - LOW second unknown outcome skipped its own re-read — confirmed. Fixed (decision 9).
  - LOW copy overstatements — confirmed. Fixed (decision 11).
  - LOW test adequacy (disabled-button double click, collapse+re-expand, 404 over an existing preview, the race) — confirmed. Tests added.
  - Pre-existing: every authenticated response refreshes the token (`backend/src/dependencies.py:32-33`), and `useApi.getApiSessionGeneration` treats any token change from another tab as a new session (same-tab refresh keeps the generation, `useApi.js:56-90`). A request in another tab therefore resets this card. Mitigated for the write path (decision 10); the identity-based fix is a §3 change, out of scope, backlog.
  - Pre-existing: a confirmation dialog left open after a reset sends nothing when confirmed. Not changed: a global `ElMessageBox.close()` could close unrelated boxes; same pattern as `useDesignBaselines.remove()`. Recorded in the contract.
  - Optional: preview policy line and stored-bytes wording and `skipped_changed` wording — adopted (decisions 11, 12; backend facts verified at `design_quick_retention.py:51` and `design_quick_capture_service.py:385-391`). Host-level 403 symmetry and a persistent host error after `loseArchiveAccess` — not adopted (no demotion path; the child already reports the refusal).
- Opus delta re-review of the fixes (advisory, static): fixes for decisions 8–10 correct, no stuck flags, no vacuous tests; 2 LOW, both verified by the lead and fixed RED-first:
  - LOW the post-reset warning only said to expand, and a summary on a re-expanded card could predate the settled save while edit/save (and the tightening comparison) still used it — confirmed; fixed (decision 13).
  - LOW a confirmation accepted after a reset gave no feedback — confirmed; fixed (decision 14).
- Opus check of the delta fix (advisory, static; its vitest run 52/52): no introduced defect. It confirmed the ticket logic and found no stuck mark. Dispositions, each verified by the lead against the code:
  - LOW (inside this slice; pre-existing only relative to the delta) — confirmed and fixed (decision 15). A re-save after an unknown outcome was judged against the pre-save summary, and 取消编辑 let the editor reopen from it. If the failed write had committed, a stricter save skipped the tightening confirmation.
  - Note — acceptable, no change. In the real App, a 401 on the PUT fires `crf:auth-expired` synchronously and unmounts the admin branch before `putPolicy` resumes, so the page stays silent and shows login.
  - Optional, post-reset 4xx wording — adopted (decision 16).
  - Optional, `role="status"` note inserted by `v-if` may not be announced — not adopted. It follows the existing unknown-outcome note pattern, the toast announces the event, and disabled buttons are skipped by Tab, so `aria-describedby` adds little. Kept as a possible follow-up.
  - Optional, an already-open editor keeps its old seed after the mark clears — not adopted. Tightening is still confirmed against the refreshed policy, loosening needs no confirmation by design, and the last writer wins.
  - Verifying the subagent's no-write claim. Its safety classifier was unavailable during the run. The repository-wide `find -newer`/`git status` check was blocked by the auto-mode safety check and not retried. The lead's later exact-match edits in the three S4a-2 source and spec files succeeded, and the full suite passed. `App.vue`, `setup.js` and `useApi.js` were not re-checked.
- Opus check of the check fix (advisory, static; its vitest run 59/59): problems 2 and 3 fixed on every traced path; tests non-vacuous. Dispositions, each verified by the lead against the code:
  - MEDIUM, introduced by round 3 — confirmed and reproduced by a RED test; fixed (decision 15). In the unknown-outcome editor the baseline stayed the older `serverPolicy` after 刷新状态 had brought a newer summary, so 30 → 10 passed without the tightening confirmation (the code before round 3 asked). A save during a manual re-read also used the previous reading.
  - LOW wording "最近一次保存…" contradicting a later definite refusal — confirmed; fixed (decision 17).
  - LOW, pre-existing: a late 401/403 after a reset never triggers `access-lost`, as with every late result. Not changed; recorded in the contract's known limits.
  - Optional test where the refreshed summary and the reading differ — adopted (the round-4 RED test).
- Opus check of the round-4 fix (advisory, read-only): the round-3 MEDIUM is fixed; no MEDIUM+ introduced. Dispositions, each verified by the lead against the code:
  - LOW, introduced: while the summary is marked it still counts as a tightening baseline, so a re-save can ask for one unnecessary confirmation. Safe side; not changed (the fix removes confirmations and no independent check would follow). Backlog: compare the summary only when `!summaryUnconfirmed`.
  - LOW, pre-existing: "策略未保存" can appear beside "可能已保存"; the "此前的" prefix (decision 17) separates them. Backlog.
  - Optional: a missing reading always confirms — kept (conservative). The unconfirmed body is not compared with later readings (a late commit after the post-save read) — recorded as a known limit in the contract. Untested copy — adopted as assertions only (no source change).

## Not Run / Boundaries

- Mutation round 2: blocked (above).
- Prettier check of the three changed test files: blocked by the same safety check after the review fixes; not retried. `src` formatting is covered by lint's `prettier/prettier` rule (clean after the delta fix too); the test files are outside lint scope, so their formatting after the review fixes is unverified (they were Prettier-clean before the fixes).
- Browser: no live-browser acceptance; component mounts under happy-dom are not browser evidence (S4d is human-gated).
- Backend suites: not rerun (no backend file changed), per Shared Rules.
- `task.json` `notes` is already 22,830 characters, above the 20,000-character change-log threshold, so no entry was appended there this slice; only the 1,312-character description is corrected, with a byte backup at `/tmp/crf-c6-s4a2-task.json.bak-20261204`. Archiving the notes needs its own decision.

## Acceptance

Accepted 2026-12-04 by the lead. Criterion: an Opus check finds no MEDIUM+ issue introduced and every LOW/optional item is fixed or backlogged; the round-4 check met it. The last green standard full suite is r6 on the accepted source; r7–r10 fail only the environment-bound T5 timeout above, so the standard `npm test` is not green on this host right now. Backlog: marked-summary extra confirmation; refusal/unknown wording side by side; identity-based multi-tab sessions (§3); `aria-describedby` for inserted notes; mutation round 2 and the test-file Prettier check (run outside auto mode); T5 timeout headroom (pre-existing).
