# C6 S4b-1 — Explicit Quick Deletion: Progress and Evidence

## Authority / Approach

- Existing task `11-15-periodic-design-snapshots`; worktree `/home/decade/crf-editor-c6-s1a`, branch `task/periodic-design-snapshots`; everything uncommitted.
- Plan: `research/s4-plan.md`, "S4b-1 — Explicit quick deletion" (M-4 a) and "Shared Rules". Started after S4a-2 acceptance (2026-12-04). The lead implements; Opus reviews are advisory.
- Frontend only. Backend read, not changed: `backend/src/routers/design_baselines.py:418-427`, `backend/src/schemas/design_quick_history.py:56-72`, `backend/src/services/design_quick_deletion_service.py`.

## Scope (files)

- `frontend/src/composables/useDesignBaselines.js`: `removeQuick` and its helpers. `frontend/src/components/DesignBaselinesView.vue`: the row button and the F-1 copy. `frontend/src/composables/useQuickHistoryControls.js`: `isDefiniteRefusal` exported (no behavior change).
- Tests: new `frontend/tests/component/QuickHistoryDeletion.spec.js`. Expectation edits in `DesignBaselinesView.spec.js` (describe and test titles, quick-row buttons, absent-entry regex) and `QuickHistoryControls.spec.js` (F-1 copy).
- Docs: contract §18 "C6 S4b-1 Explicit Quick Deletion" and two S4a-1 sentences; `frontend/.claude/CLAUDE.md:70`; `.claude/index.json`.

## Decisions (recorded in the contract)

1. `deleting` is shared with the formal pair delete and set before the confirmation: one deletion of either kind at a time within a page scope. Leaving the scope resets it (as before S4b-1); an old request's late outcome never clears a newer flag, and the server's per-project removal lease (`project_history_removal`, verified in `design_baseline_state_service.py:52-62`) answers 409 to overlapping same-project deletes.
2. Outcome classes: a 4xx (`isDefiniteRefusal`, now exported from `useQuickHistoryControls.js` and reused) is a definite refusal, "快速记录 #N 未执行删除：…", which never claims the record still exists. A 5xx, transport loss, an unreadable body or a mismatched/null 200 is unknown. The formal `remove()` wording is unchanged.
3. A 200 counts as success only when `deleted`, `id`, `capture_seq` and `origin` match the row (`stored_bytes` is a size, not identity). Any 200 closes that row's open detail; a matched one also clears the error banner.
4. A matched 200 refreshes page 1, as the formal delete does; every other current-scope outcome refreshes the row's page, so the row can be checked. On 401/403, `report()` clears the project and the refresh is skipped.
5. A confirmation accepted after a departure warns that nothing was sent (the S4a-2 decision 14 pattern); it is silent after unmount.
6. A DELETE that settles after a departure refreshes nothing and warns once by outcome (the S4a-2 decisions 10/16 pattern).
7. F-1 copy (F-4): "本页可查看快速记录，也可逐条永久删除；暂不提供恢复".
8. The owner phrase (项目「name」的快速记录, or `项目 #id 的快速记录` when the selected project is not in the loaded project list) is captured at click time and used in the confirmation and in every late or not-sent warning, because quick labels are constants and sequence numbers repeat across projects.
9. The new button's accessible name is "删除记录 #N" (visible label first).
10. The history pager stays mounted while `page > 1` (`v-if="total > 20 || page > 1"`): when a refresh finds the list shrunk below the current page, Element Plus's own correction (`pagination.mjs:246-248`, `current-change`) moves to the last existing page and reads it, one more read. This closes both the S4b-1 row-page refresh path and the pre-existing 刷新记录 path to an empty page without a pager.

## RED-First / Verification Board

| Step | Command / evidence | Result |
|---|---|---|
| RED | 3 specs → `/tmp/crf-c6-s4b1-red-vitest.log` | 31 failed / 117 passed (148): all 29 new tests, plus the two edited expectations (quick-row buttons, F-1 copy). Reasons: missing 删除记录 button, old button list, old copy |
| GREEN | same 3 specs → `/tmp/crf-c6-s4b1-green-vitest.log` | 148/148 passed |
| Related specs | `AppDesignBaselines`, `DesignBaselineComparison`, `QuickCleanupPreview` → `/tmp/crf-c6-s4b1-related-vitest.log` | 78/78 passed |
| node | `designBaselineComparison.test.js`, `quickHistoryLabels.test.js` → `/tmp/crf-c6-s4b1-node.log` | 33/33 passed |
| Lint (`src`) | `npm run lint` → `/tmp/crf-c6-s4b1-lint.log` | Exit 0; 0 errors; 3185 warnings (= baseline); no finding in the two changed source files |
| Full suite r1 | `npm test` → `/tmp/crf-c6-s4b1-npm-test-r1-20261204.log` | **Exit 1**: node 1172/1172 (5.1 s); vitest 2 failed / 1301 passed (1303), both "Test timed out in 5000ms" in pre-existing deferred-response specs (`DeferredResponseIdentityT5.spec.js`, `DeferredResponseIdentity.spec.js`); 160 s on the slowed host (see `s4a2-progress.md`, r7–r10) |
| Timed-out specs alone | → `/tmp/crf-c6-s4b1-deferred-alone.log` | 19/19 passed (20 s) |
| Coverage attempt 1 | S4a-1 flags plus `--maxWorkers=4` → `/tmp/crf-c6-s4b1-post1-coverage-run.log` | Exit 1: 1302/1303, T5 timed out again (266 s, while the review ran one spec); vitest writes no report after a failure |
| Coverage (measurement) | S4a-1 flags plus `--maxWorkers=4 --testTimeout=15000` (CLI only; config and T5 untouched) → `/tmp/crf-c6-s4b1-post2-coverage-20261204`, run log `/tmp/crf-c6-s4b1-post2-coverage-run.log` | Exit 0: 65 files, 1303 tests, 266 s. Compare vs S4a-2 final `post6` → `/tmp/crf-c6-s4b1-cov-compare-vs-s4a2.log` and vs the pre-S4a-2 baseline → `/tmp/crf-c6-s4b1-cov-compare-vs-base.log`: nothing decreased |
| Build | `npm run build` → `/tmp/crf-c6-s4b1-build.log` | Exit 0, no warnings, 12.31 s |

Coverage (after = `post2`):

| Scope | Lines | Statements | Functions | Branches |
|---|---|---|---|---|
| Total, S4a-2 final | 7873/8455 (93.12%) | 9171/10248 (89.49%) | 2583/2838 (91.01%) | 7000/8458 (82.76%) |
| Total, after | 7911/8493 (93.15%) | 9220/10297 (89.54%) | 2591/2846 (91.04%) | 7035/8493 (82.83%) |
| `src`, S4a-2 final | 7596/8169 (92.99%) | 8832/9890 (89.30%) | 2483/2734 (90.82%) | 6804/8237 (82.60%) |
| `src`, after | 7634/8207 (93.02%) | 8881/9939 (89.36%) | 2491/2742 (90.85%) | 6839/8272 (82.68%) |

`useDesignBaselines.js`: lines 207/212 → 244/249, functions 27/27 → 33/33, branches 146/174 → 178/206 (every added line, function and branch covered). `DesignBaselinesView.vue`: lines 63/65, branches 123/127.

### Review-fix round

| Step | Command / evidence | Result |
|---|---|---|
| RED | `QuickHistoryDeletion.spec.js` → `/tmp/crf-c6-s4b1-fix1-red-vitest.log` | 28 failed / 7 passed (35), each at a new expectation: project-named confirmation and warnings, record-named text, "未执行删除", row-page refresh, banner clearing, accessible names, the real-401 and leave-and-return cases. The 7 passing are unchanged guards (success, other-row detail, page-2 success, unmount ×2, double click, shared disabling) |
| GREEN | 3 specs → `/tmp/crf-c6-s4b1-fix1-green-vitest.log` | 154/154 passed |
| Related / node | → `/tmp/crf-c6-s4b1-fix1-related-vitest.log`, `/tmp/crf-c6-s4b1-fix1-node.log` | 78/78; 33/33 |
| Lint | `npm run lint` → `/tmp/crf-c6-s4b1-fix1-lint.log` | Exit 0; 0 errors; 3185 warnings (= baseline); no finding in the three changed source files |
| Full suite r2 | `npm test` → `/tmp/crf-c6-s4b1-npm-test-r2-20261204.log` | **Exit 1**: node 1172/1172 (5.2 s); vitest 1 failed / 1308 passed (1309), "Test timed out in 5000ms" in the pre-existing `DeferredResponseIdentityT5.spec.js` (environment-bound, as in r1); 141 s |
| Coverage (measurement) | same flags as `post2` → `/tmp/crf-c6-s4b1-post3-coverage-20261204`, run log `/tmp/crf-c6-s4b1-post3-coverage-run.log`; compare vs S4a-2 final → `/tmp/crf-c6-s4b1-cov-compare-r3-vs-s4a2.log` | Exit 0: 65 files, 1309 tests, 226 s; nothing decreased at total or `src` level. Per file, `useDesignBaselines.js` branches went 178/206 → 177/206: listing the uncovered arms with `/tmp/crf-c6-s4b1-uncovered.cjs` shows the only new one is the `projectLabel` fallback (`项目 #id`); the rest are older arms that only moved lines |
| Fallback test | new test: the selected project is missing from a refreshed project list (another page, or removed) → `/tmp/crf-c6-s4b1-fallback-vitest.log` | 36/36 passed. Written after the code, so there is no RED run (the source was not mutated to fake one); the assertion requires `项目 #11的快速记录`, which only the fallback arm produces. The fallback is reachable: neither the project pager nor 刷新项目 clears the selection |
| Build | `npm run build` → `/tmp/crf-c6-s4b1-build2.log` | Exit 0, no warnings, 5.50 s |
| Coverage (after fallback test) | same flags → `/tmp/crf-c6-s4b1-post4-coverage-20261204`, run log `/tmp/crf-c6-s4b1-post4-coverage-run.log`; compare → `/tmp/crf-c6-s4b1-cov-compare-r4-vs-s4a2.log` | Exit 0: 65 files, 1310 tests, 115 s (the host sped up); nothing decreased. `useDesignBaselines.js` lines 252/257, statements 285/302, functions 35/35, branches 178/206 (the fallback arm covered; the remaining arms near the new code, `:292`, belong to the formal `remove()`); `DesignBaselinesView.vue` functions 52/55 → 53/55 (the new test also clicks 刷新项目) |
| Full suite r3 | `npm test` → `/tmp/crf-c6-s4b1-npm-test-r3-20261204.log` | **Exit 0**: node 1172/1172 (2.7 s); vitest 1310/1310 (96 s). With the host fast again, the r1/r2 timeouts did not recur, which supports the environmental diagnosis |

### Delta-check fix round

| Step | Command / evidence | Result |
|---|---|---|
| RED | `QuickHistoryDeletion.spec.js`, `DesignBaselinesView.spec.js` → `/tmp/crf-c6-s4b1-fix2-red-vitest.log` | 3 failed / 95 passed (98), each at the intended assertion: the owner phrase spacing ("项目 #11 的快速记录"), the page-2 refusal after the list shrank (3 history reads instead of 4: no pager correction), and the host 刷新记录 after the list shrank (last read still `offset=20`). The three LOW-2 tests passed: they lock in existing behavior and could only fail against a mutated source, which was not created |
| GREEN | the 2 specs plus `QuickHistoryControls.spec.js` → `/tmp/crf-c6-s4b1-fix2-green-vitest.log` | 160/160 passed, no Vue warning |
| Related / node | → `/tmp/crf-c6-s4b1-fix2-related-vitest.log`, `/tmp/crf-c6-s4b1-fix2-node.log` | 78/78; 33/33 |
| Lint | `npm run lint` → `/tmp/crf-c6-s4b1-fix2-lint.log` | Exit 0; 0 errors; 3185 warnings (= baseline); no finding in the two changed source files |
| Build | `npm run build` → `/tmp/crf-c6-s4b1-build3.log` | Exit 0, no warnings, 5.84 s |
| Coverage (final) | same flags → `/tmp/crf-c6-s4b1-post5-coverage-20261204`, run log `/tmp/crf-c6-s4b1-post5-coverage-run.log`; compare → `/tmp/crf-c6-s4b1-cov-compare-r5-vs-s4a2.log` | Exit 0: 65 files, 1315 tests, 116 s; nothing decreased (table below). `useDesignBaselines.js` lines 252/257, statements 285/302, functions 35/35, branches 178/206, every S4b-1 arm covered; `DesignBaselinesView.vue` lines 64/66, statements 76/78, functions 53/55, branches 123/127 → 125/129 (both new pager arms covered) |
| Full suite r4 | `npm test` → `/tmp/crf-c6-s4b1-npm-test-r4-20261204.log` | **Exit 0**: node 1172/1172 (2.9 s); vitest 1315/1315 (90 s) |

Final coverage (`post5`) against the S4a-2 final run (`post6`):

| Scope | Lines | Statements | Functions | Branches |
|---|---|---|---|---|
| Total, S4a-2 final | 7873/8455 (93.12%) | 9171/10248 (89.49%) | 2583/2838 (91.01%) | 7000/8458 (82.76%) |
| Total, S4b-1 final | 7920/8502 (93.15%) | 9229/10305 (89.56%) | 2594/2848 (91.08%) | 7037/8495 (82.84%) |
| `src`, S4a-2 final | 7596/8169 (92.99%) | 8832/9890 (89.30%) | 2483/2734 (90.82%) | 6804/8237 (82.60%) |
| `src`, S4b-1 final | 7643/8216 (93.03%) | 8890/9947 (89.37%) | 2494/2744 (90.89%) | 6841/8274 (82.68%) |

Observed, not investigated (outside S4b-1): every vitest log, including the S4a-2 final `post6` run, carries a pre-existing Vite compile warning "<tr> cannot be child of <table>" for the unchanged `src/components/DesignerWordPreview.vue`.

Static mutation argument (the runner stays blocked, see `s4a2-progress.md`): an unconditional `deleting.value = false` in `removeQuick`'s `finally` makes the leave-and-return test fail at "the first late outcome does not end the second flight"; dropping the scope check after the confirmation fails the departure tests; a refresh of page 1 for failures fails the page-2 cases.

## Reviews

- Lead self-review of the actual code before the Opus review (not independent): checked against the backend route, schema and service; `ElMessageBox` and `ElMessage` render strings as text; all requests go through `api`; no storage.
- Opus advisory review (read-only; ran the new spec once, 29/29). No CRITICAL/HIGH/MEDIUM; 4 LOW introduced, 2 LOW pre-existing plus a README note, 3 optional. The no-write claim was verified: `git status -uall` and SHA-256 of all 129 changed files matched the pre-review snapshot (`/tmp/crf-c6-s4b1-prereview-*`); the only new entry was this board, written by the lead. Each finding verified against the code:
  - LOW-1 late warnings did not name the project — confirmed (constant labels `design_quick_capture_service.py:50`, `design_restore_apply_service.py:85`; per-project sequences `design_quick.py:49`). Fixed (decision 8).
  - LOW-2 single flight across a departure — confirmed (`resetProject()` clears `deleting`). Behavior kept (blocking another project's buttons on a stalled request would be worse; the removal lease serializes same-project deletes); contract and decision 1 reworded; leave-and-return test added.
  - LOW-3 (a) unknown text without the record and a page-1 refresh, (b) "未删除" for a 404, (c) a stale banner after a later success — confirmed. Fixed (decisions 2–4).
  - LOW-4 401 matrix row, the frontend doc's refresh wording, the S4a-2 F-1 contract bullet — confirmed. Fixed; real-401 test added.
  - Pre-existing LOW, Element Plus focuses the confirm button by default (Enter confirms), for both deletes — confirmed (`message-box/src/index.vue2.mjs:91`). Backlog to the S4c-2b safe-focus work; recorded as a known limit.
  - Pre-existing LOW, generic accessible names on row buttons — the new button now has "删除记录 #N" (decision 9); the other buttons are backlog.
  - Note: README lines contradict the UI (`README.md:321`, `:325`, `:326`, `:328`, `:329`; `README.en.md:321`, `:326`, `:328`) — S5 per F-3.
  - Optional: reuse `isDefiniteRefusal` — adopted; name the project in the confirmation — adopted; the two extra tests — adopted.
- Opus advisory delta check of the review fixes (read-only; ran `QuickHistoryDeletion.spec.js` once, 35/35, before the fallback test was added, then read that test without running it). No CRITICAL/HIGH/MEDIUM introduced; 3 LOW introduced, 2 LOW pre-existing, 3 optional. No-write verified: `git status -uall` identical to the pre-check snapshot (`/tmp/crf-c6-s4b1-precheck-*`); of the 130 hashed files only the lead's two post-snapshot edits differed, each equal to the hash recorded right after the edit (`/tmp/crf-c6-s4b1-lead-edit-after-precheck.txt`), and removing each inserted block reproduced the snapshot hash. Each finding verified against the code:
  - LOW-1 a row-page refresh after a failure can strand the admin on an empty page without a pager — confirmed (`DesignBaselinesView.vue` `v-if="total > 20"`; Element Plus only corrects the page while the pager is mounted). Fixed by decision 10; tests: the page-2 refusal after the list shrank, and the host 刷新记录 case.
  - LOW-2 three surviving mutations (detail on a mismatched 200, the refresh target on a mismatched 200, the click-time page) — confirmed. Tests added for each; they pass on the current code and fail on the named mutation by construction.
  - LOW-3 contract wording (reset triggers, "disabled until the outcome settles", `access-lost`, the Tests Required list) — confirmed. Fixed in the contract.
  - Pre-existing LOW, the same dead end through 刷新记录 — closed by decision 10 and tested. Pre-existing LOW, the flag stays set after a session change without an auth event (the formal delete shares it) — recorded as a known limit (the safe direction; the app shell always pairs a session change with an unmount or an event).
  - Optional: banner clearing on success — accepted and recorded (a pending formal capture keeps its own card at `DesignBaselinesView.vue:263-283`; `openCapture` clears the banner the same way); the fallback spacing — adopted (the helper now returns the owner phrase); the two-tab limit — cross-referenced in the contract's known limits.
  - The final fixes (decision 10, the owner phrase, the four tests and the wording) were self-reviewed by the lead, not independently reviewed.

## Not Run / Boundaries

- No live browser: S4b-1 was verified with happy-dom mount tests only; live-browser acceptance belongs to the human-gated S4d.
- Backend tests not rerun: no backend file changed in S4b-1 (the route, schema and service were only read).
- No mutation runner (blocked since S4a-2); sensitivity rests on the RED runs, the static mutation argument above and the delta check's mutation analysis.
- No live DELETE, real data, `config.yaml`, 8888/systemd, commit, merge, push or deployment.
- The r1/r2 full-suite timeouts are recorded as environmental: the same suite passed in r3 and r4 once the host sped up; the runner config and the deferred-response specs were not changed.

## Acceptance

Accepted by the lead on 2026-12-04: the first Opus review and the delta check found no CRITICAL/HIGH/MEDIUM introduced; every LOW and optional item is fixed, recorded as a known limit or backlogged (default confirm focus → S4c-2b; generic names on other row buttons; README lines → S5); the final standard `npm test` (r4), lint (baseline), build and coverage (no decrease) all pass. The last fix round is self-reviewed only. Next slice: S4b-2 (mixed comparison).
