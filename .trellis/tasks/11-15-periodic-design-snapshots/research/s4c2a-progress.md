# C6 S4c-2a — Restore Preview and Expired-Proposal Retirement Step: Progress and Evidence

## Authority / Approach

- Existing task `11-15-periodic-design-snapshots`; worktree `/home/decade/crf-editor-c6-s1a`, branch `task/periodic-design-snapshots`; everything uncommitted.
- Plan: `research/s4-plan.md`, "S4c-2a — Restore preview and expired-proposal retirement (no apply)" (lines 289–323), and "Shared Rules" (lines 380–401). Started after S4c-1 acceptance (2026-12-05). The lead implements; Opus reviews are advisory.
- Frontend only. Backend read, not changed: `backend/src/schemas/design_quick_restore.py` (preview, review, table, exclusion and advisory Literals and the retirement response; parsed by the node test), `backend/src/schemas/design_comparison.py` (`DifferenceCounts`, parsed by the node test), `backend/src/schemas/design_baseline.py:54` (history `kind` is `formal_pair` | `data_only`), the §18 S3a preview matrix (contract lines 1759–1782) and the S3b-1 retirement matrix (lines 1853–1865).
- Start state: 10 backups in `/tmp/crf-c6-s4c2a-bak/` (dotfiles visible with `ls -A`), hashes in `/tmp/crf-c6-s4c2a-bak.sha256`, status in `/tmp/crf-c6-s4c2a-status-start.txt` (138 entries). One later addition, see "Backup slip" below.

## Scope (files)

- New `frontend/src/components/DesignComparisonGroups.vue` (step 1: the change groups extracted from `DesignBaselineComparison.vue`, behaviour-preserving), `frontend/src/composables/useQuickRestoreReview.js` and `frontend/src/components/QuickRestoreReviewDialog.vue`.
- `frontend/src/composables/useDesignBaselineComparison.js`: `COMPARISON_CATEGORIES` (moved with the groups), `COMPARISON_COUNT_LABELS` and `comparisonCountText`.
- `frontend/src/components/DesignBaselineComparison.vue`: renders the groups through the new component (open, `comparison-change` anchors) and the counts through `comparisonCountText`.
- `frontend/src/composables/quickHistoryLabels.js`: the restore-preview and retirement section (labels, validators, texts), plus two comment fixes (header; receipt item).
- `frontend/src/components/DesignBaselinesView.vue`: dialog mount (`ref="restoreReview"`, keyed by project), `previewRestore(row)`, and the quick-row actions as `<template v-else-if="row.kind === 'data_only'">` with 预览恢复 before 删除记录.
- Tests:
  - `tests/quickHistoryLabels.test.js` (new describe '恢复预览与过期提案作废的展示规则', 8 tests);
  - `tests/designBaselineComparison.test.js` (count-label test; the colour and source guards include the groups component);
  - new `tests/component/quickRestoreFixtures.js` (shared by node and vitest), `tests/component/QuickRestoreReview.spec.js` (107), `tests/component/QuickRestoreReviewHost.spec.js` (6);
  - updated `tests/component/DesignBaselinesView.spec.js` (quick-row buttons; absent-entry regex) and `tests/component/QuickHistoryDeletion.spec.js` (quick-row buttons).
- Docs: contract §18 "C6 S4c-2a Restore Preview and Expired-Proposal Retirement Step", plus a one-clause note in the S4c-1 test list about the narrowed regex; `frontend/.claude/CLAUDE.md` (new entry after the S4c-1 one; the archive-host and comparison entries amended); `.claude/index.json` (6 paths).

## Decisions (recorded in the contract)

1. **Token not retained (deviation from plan line 294).** The plan keeps the token "in a non-reactive closure". 2a has no reader, and a stored but unread credential is dead state that only widens exposure. So `isRestorePreview` checks its format, the composable drops `review` and keeps only `expires_at`. S4c-2b adds retention together with its only reader, the apply. The plan's check "serialize the exposed state" is kept: the token is absent from the DOM, the setup state and storage writes.
2. **Ownership.** The dialog owns the composable. The host opens it through `defineExpose({ preview })` and keys it by project. It renders only while it has a target, like the host's detail dialog, so existing host tests that assert no `[role="dialog"]` stay valid.
3. **Groups.** The shared `DesignComparisonGroups.vue` renders collapsed in the preview with a per-instance `useId` anchor prefix, so it can coexist with the open archive comparison.
4. **Late retirement outcomes (deviation from S4b-2's `if (!disposed)`).** The not-sent warning and the late outcome toast appear even after the dialog unmounted. The dialog is keyed per project, so disposal usually means a project switch, and a write's outcome must not vanish; both toasts name the project (the not-sent one since the review fix round, A3). Late preview results (read-only) are dropped silently.
5. **Failure text.** Transport loss reads "连接中断或无法读取服务器响应". An HTTP failure with an empty message reads "请求失败": `useApi._parseError` yields an empty message for an empty error body, for example a gateway 502.
6. **Next-step priority** after a retirement: repreview (Y ≤ 5000, so the preview is no longer blocked, even if more could be retired), then again (X > 0), then blocked.
7. **One footer 重新预览**, shown after a valid preview and for the refusal kinds where a new preview can change the outcome (`proposals`, `retry_later`, `not_pinned`, `malformed`); never for `too_large`, `target_missing`, `project_missing` or `cannot_restore`.
8. **Validation beyond the plan's minimum** (project and target ids): the whole closed DTO, including per-table rebound counts equal to the rebound items, form references that resolve, roles current → planned and `remaining ≤ proposal_count`; ranges come from the backend DTOs.
9. **Reuse.** `COMPARISON_COUNT_LABELS` / `comparisonCountText` are shared by the comparison and the preview; the fixtures are shared by the node and vitest suites.
10. **Host copy.** The F-1 alert keeps "暂不提供恢复" (still true: nothing restores) until S4c-2b. The absent-entry regex becomes `^(恢复|确认恢复|清理快速|保存策略)`.
11. **Table slot.** Element Plus renders each column's default slot once with `row = {}` into `.hidden-columns` and copies a fragment's children there (`element-plus/es/components/table/src/table-column/index.mjs:139-158`). The two-button quick fragment is therefore guarded by `v-else-if="row.kind === 'data_only'"`; the backend `kind` has only the two values.
12. **Missing record.** `QUICK_SNAPSHOT_NOT_FOUND` emits `target-missing`; the host re-reads the current page (`loadHistory(page)`), as plan line 307 asks.
13. **Wording.** The proposal refusal says the restore retires all pending or approved, unapplied proposals, unexpired ones included, at most 5000 at a time. The blocked text names waiting past 2 h, and owner rejection in Agent 授权 only for pending, unexpired proposals whose project content has not changed (`agent_access_service.decide_change` refuses approved, expired and stale-baseline ones; corrected after review A3). The too-large text says 目前不能恢复这条记录, because the limit also depends on the current design (review C3).
14. **Header X and Esc (review A1).** Element Plus 2.13.2 emits `update:modelValue(false)` only in `afterLeave`, after the leave animation, so a result settling during the animation landed in the closing dialog without a toast and was then wiped. The dialog routes X and Esc through `:before-close="close"`, the footer button's synchronous `close()`; `@update:model-value="close"` stays as a fallback.
15. **Stale counts (review A2).** Each retirement run clears the previous counts and failure text when its POST is sent (after the confirmation and the departure check), so a later failed or malformed run never shows earlier counts as current; a cancelled confirmation keeps them (wording and a test added after the delta check, a2).

## RED-First / Verification Board

| Step | Command / evidence | Result |
|---|---|---|
| Step 1 refactor (groups extraction) | comparison specs → `/tmp/crf-c6-s4c2a-refactor-vitest.log`; node → `…-refactor-node.log`; eslint → `…-refactor-lint.log` | 131/131; 13/13; eslint no output |
| RED (node) | `node --test tests/quickHistoryLabels.test.js tests/designBaselineComparison.test.js` → `/tmp/crf-c6-s4c2a-red-node.log` | 9 failed / 23 passed (32): the 8 new label tests, and `designBaselineComparison.test.js` at import (`DIFFERENCE_COUNT_KEYS` not exported) |
| RED (component) | `QuickRestoreReview.spec.js` → `/tmp/crf-c6-s4c2a-red-component.log` | Failed at import (`QuickRestoreReviewDialog.vue` missing); no tests ran |
| RED (host) | host + view specs → `/tmp/crf-c6-s4c2a-red-host.log` | 7 failed / 57 passed (64): all six host tests and the view spec's quick-row button list |
| GREEN (labels) | node → `/tmp/crf-c6-s4c2a-green1-node.log`, `…-green2-node.log` | 44/45 and 30/31: only the source guard failed, with ENOENT on the not-yet-written composable (expected order) |
| GREEN (composable + dialog) | node → `…-green3-node.log`; dialog spec → `…-green1-component.log` | 45/45; 104/104 |
| GREEN (host) | three specs → `…-green-host.log` | 5 failed / 163 passed (168): existing view tests asserting no `[role="dialog"]` found the closed dialog's element. Fixed by decision 2 (`v-if="target"`) |
| GREEN (host) | → `…-green-host2.log`, `…-green-host3.log`; node → `…-green4-node.log` | 168/168; 168/168; 45/45 |
| Lint (changed files) | → `/tmp/crf-c6-s4c2a-lint-changed.log`, after `prettier --write` on the slice's own files → `…-lint-changed2.log` | 4 errors / 13 warnings, then exit 0. The 4 errors are pre-existing test-file errors (`DesignBaselinesView.spec.js:500/530/548` `globalThis` no-undef; `quickHistoryLabels.test.js` numeric separators), confirmed by linting the start-state backups; tests are outside `npm run lint`. Pre-prettier copies in `/tmp/crf-c6-s4c2a-lintcheck/`: only the slice's lines changed |
| Related specs r1 | 11 specs → `/tmp/crf-c6-s4c2a-related.log` | 3 failed / 404 passed (407), all in `QuickHistoryDeletion.spec.js`: one expected quick-row button list, and two that found an extra `删除记录 #undefined` button (decision 11) |
| RED (hidden column) | host spec with a new assertion on the table's quick-row `aria-label`s → `/tmp/crf-c6-s4c2a-red-hidden.log` | 1 failed / 5 passed: `预览恢复记录 #undefined` and `删除记录 #undefined` present |
| GREEN (hidden column) | `v-else-if`; deletion spec button list updated; 11 specs → `…-related2.log`; eslint → `…-lint-hidden.log` | 407/407; one Prettier warning at `QuickHistoryDeletion.spec.js:137`, pre-existing (present in the reconstructed pre-edit copy) |
| Backup slip | `QuickHistoryDeletion.spec.js` (untracked S4b-2 file) was edited before a backup. Reconstructed pre-edit copy → `/tmp/crf-c6-s4c2a-bak-extra/frontend_tests_component_QuickHistoryDeletion.spec.js.pre` | SHA-256 `0c678efc…` equals the S4b-2 record (`/tmp/crf-c6-s4b2-delta-prereview.sha256`): byte-exact. Hash appended to `/tmp/crf-c6-s4c2a-bak.sha256` |
| Verification r1 | `/tmp/crf-c6-s4c2a-verify.sh` → `/tmp/crf-c6-s4c2a-verify/` (`summary.txt`) | node 1184/1184; `npm run lint` 0 errors, 3185 warnings (= baseline); build exit 0, 5.96 s; coverage run 70 files, 1484/1484; `npm test` exit 1: 1 failed / 1484 passed (1485) |
| r1 `npm test` failure | `DeferredResponseIdentityT5.spec.js` 5000 ms default timeout ("快捷新增单位：写入在途时切换表单 A→B→A…"); alone → `/tmp/crf-c6-s4c2a-verify/t5-alone.log` | 1/1. Neither the spec nor `FormDesignerTab.vue` is modified; same file and pattern as S4b-2 r4 and S4c-1 r3 (environmental load) |
| Coverage r1 | `/tmp/crf-c6-s4c2a-coverage-20261205` vs S4c-1 final `post4` | Nothing decreased (table below). New files: dialog 33/33 branches, groups 11/11, composable 47/49 (the double-click guard and a cancel after a departure). One new uncovered arm in `quickHistoryLabels.js:350` (the empty-message fallback) |
| Coverage gaps closed | double-click retirement test → `/tmp/crf-c6-s4c2a-dblclick.log`; empty-message node assertions; cancel-after-departure test → `…-review-spec.log`, `…-labels-node.log` | 1/1; dialog spec 106/106; labels node 31/31 |
| Mutation probes | `/tmp/crf-c6-s4c2a-mutate.py` → `/tmp/crf-c6-s4c2a-mutants/` (`summary.txt`, one log per mutant) | 31 mutants (16 composable, 4 dialog, 2 host, 9 validators/texts): 28 killed. Survivors: C5 (a cancelled confirmation leaves the button loading), C14 (a superseded request's `finally` ends the new request's loading), C16 (an earlier failure text survives a successful retry) |
| Mutation gaps closed | cancel test asserts a usable button and 重新预览; the newer-preview test asserts the loading line while the newer request is pending; new retry-after-failure test → `…-review-spec2.log`; rerun → `/tmp/crf-c6-s4c2a-mutants/summary-rerun.txt` | 107/107; C5, C14 and C16 killed. Every run restored the four sources byte-exact (`sha256sum -c /tmp/crf-c6-s4c2a-mutants-pre.sha256` OK) |
| Cross-stack runtime evidence | `/tmp/crf-c6-s4c2a-xstack/`: `test_xstack_dump.py` reuses the backend test helpers to dump real responses (`run.sh`: `pytest -c pytest.ini --rootdir=tests -p conftest`, the hermetic conftest temp root, removed at exit); `check.mjs` runs the frontend validators and classifiers on them → `run.log`, `check.log` | Backend 9 passed. `CROSS-STACK OK`: 7 real previews (identical, rename, protection origin, rebound, added form, advisory, bound proposals) accepted and rejected for a wrong target or project; 3 refusals classified `target_missing`, `project_missing`, `proposals`; retirements `retire_nothing` / `retire_some` accepted, missing project → "项目不存在或已进入回收站，未作废提案。" No backend file changed; this is runtime evidence against the real routes, not a live browser |
| Opus review no-write check | status before/after (`/tmp/crf-c6-s4c2a-review-status-before.txt` / `-after.txt`); `sha256sum -c /tmp/crf-c6-s4c2a-review-sha-before.txt` | Status identical (145 entries); all 145 hashes OK. The reviewer's vitest runs refreshed only the git-ignored `node_modules/.vite/vitest` cache |
| Fix round: review text and backups | review extracted verbatim → `/tmp/crf-c6-s4c2a-review-extract.md`; 9 files → `/tmp/crf-c6-s4c2a-fix-bak/` with `/tmp/crf-c6-s4c2a-fix-bak.sha256`; start status → `/tmp/crf-c6-s4c2a-fixround-status-start.txt` | Backups byte-identical (9/9); start status identical to the post-review status (145) |
| Fix round: RED | new and changed tests against the unchanged code → `/tmp/crf-c6-s4c2a-fix-red-spec.log`, `…-fix-red-node.log` | Spec 16 failed / 101 passed (117): six real-transition X/Esc tests (`expected true to be false`: the dialog stayed open), two stale-count tests, the legend, the seven not-sent toasts. Node 2 failed / 30 passed (32): the blocked text (A3) and 目前不能 (C3). The production-401 tests, the constant pins and the stronger guard passed at once (characterization) |
| Fix round: GREEN | `before-close`; counts cleared at run start; three texts; `notSent(project)` → `…-fix-green-spec.log`, `…-fix-green-node.log` | 117/117; 32/32 |
| Fix round: mutation | `/tmp/crf-c6-s4c2a-fix-mutate.py` → `/tmp/crf-c6-s4c2a-fix-mutants/` (`summary.txt`; F2 re-anchored → `summary-rerun.txt`) | 14 probes, 14 killed, each by the intended tests: F1 (no `before-close`) by exactly the six X/Esc tests; F2 (counts kept) by the two stale-count tests; F3 not-sent text; F4 legend; F5 blocked text; F6 目前不能; F7 frontend limit 4999, F8 审阅 15 分钟, F9 3 小时 in the confirmation, by the constant pins; F10 (auth listener without `discard`) by both production-401 tests and the auth departures; G1 quoted `api.post`, G2 a second `useApi` import in the groups component, G3 `XMLHttpRequest`, G4 `console.` in the groups component, by the source guard. Sources restored byte-exact (`/tmp/crf-c6-s4c2a-fix-mutants-pre.sha256` OK) |
| Fix round: format and lint | `prettier --check` / `eslint --no-cache` on the five touched files → `/tmp/crf-c6-s4c2a-fix-prettier.log`, `…-fix-eslint.log`; Prettier preview copies in `/tmp/crf-c6-s4c2a-fix-prettier/` | Sources clean. The two test files needed wrapping only in S4c-2a's own lines (line 307 of the node test was added by this slice: absent from the start-state backup); after `prettier --write` both equal the previewed output. Remaining eslint finding: the pre-existing numeric-separator parse error (`quickHistoryLabels.test.js:55`) |
| Fix round: cross-stack recheck | `node /tmp/crf-c6-s4c2a-xstack/check.mjs` → `check2.log` (same real backend dumps; backend unchanged) | `CROSS-STACK OK` |
| Fix round: verification | `/tmp/crf-c6-s4c2a-verify-fix.sh` → `/tmp/crf-c6-s4c2a-verify-fix/` (`summary.txt`) | Related 6 specs 291/291; node 1185/1185; `npm run lint` 0 errors / 3185 warnings (= baseline); build exit 0, 5.09 s; coverage 70 files, 1497/1497; nothing decreased versus S4c-1 `post4` (table below); `npm test` exit 0 (node 1185/1185, vitest 1497/1497; the T5 timeout did not recur). New files: composable 49/49 branches (r1: 47/49), dialog 33/33, groups 11/11 |
| Fix round: close side effects | X / Esc now unmount the dialog while Element Plus still holds it open. Source: `focus-trap` `onBeforeUnmount` → `stopTrap()` returns focus; `use-lockscreen` `onScopeDispose` → cleanup removes the body class after 200 ms. Scratch probe outside the repository (`/tmp/crf-c6-s4c2a-lock-scratch/`, `lock.out.json`) | Class added on open, focus moved into the dialog; after X focus back on the trigger at once, class gone after 250 ms |
| Fix round: focus and lock test | new `it.each(closeControls)` test; first run → `/tmp/crf-c6-s4c2a-fix-focuslock.log`; after draining earlier dialogs' 200 ms timers → `…-focuslock-run1..3.log` | First run 2 failed / 117 passed: an earlier test's pending unlock timer removed the shared body class (test-order interference, not a product defect). Then 119/119 three times; Prettier and eslint clean |
| Post-delta: backups | 5 files → `/tmp/crf-c6-s4c2a-postdelta-bak/` with `/tmp/crf-c6-s4c2a-postdelta-bak.sha256` | 5/5 copied; worktree unchanged by the delta reviewer (145 status entries, 145 hashes OK) |
| Post-delta: tests | cancelled-second-confirmation test (characterization, GREEN at once); hardened guard and pins → `/tmp/crf-c6-s4c2a-postdelta-node.log`, `…-postdelta-spec.log` | Node 32/32; spec 120/120; Prettier clean |
| Post-delta: mutation | `/tmp/crf-c6-s4c2a-postdelta-mutate.py` → `/tmp/crf-c6-s4c2a-postdelta-mutants/` (`summary.txt`) | 16 probes, 16 killed by the intended tests. PD1 (counts cleared on click) by the new cancel test. G1–G11 by the guard: quoted POST, groups import, XHR, `console.`, double-quoted alias import, extensionless import, optional chaining, destructuring, passing `api`, `WebSocket`, dynamic import. P1–P4 by the pins: the second "2 小时" in the dialog and in the confirmation (exactly the unpinned spots the delta check named), "已不超过 4000 条", the blocked text's second "2 小时". Sources restored byte-exact (`/tmp/crf-c6-s4c2a-postdelta-mutants-pre.sha256` OK) |
| Final runs | `/tmp/crf-c6-s4c2a-verify-final.sh` → `/tmp/crf-c6-s4c2a-verify-final/` (`summary.txt`, `compare.log`); coverage → `/tmp/crf-c6-s4c2a-coverage-final` | All seven steps exit 0. Related 6 specs 294/294; node 1185/1185; `npm run lint` 0 errors / 3185 warnings (= baseline); build exit 0, 4.20 s; coverage 70 files, 1500/1500, totals equal to the fix round (the post-delta changes touch tests and docs only); nothing decreased versus S4c-1 `post4` (table below); `npm test` exit 0 (node 1185/1185, vitest 1500/1500 in 59.23 s; the T5 timeout did not recur). New files at 100% on all four metrics: composable 108/108 lines and 49/49 branches, dialog 29/29 and 33/33, groups 8/8 and 11/11 |
| Acceptance pre-check | status → `/tmp/crf-c6-s4c2a-accept-status-now.txt`; `sha256sum -c /tmp/crf-c6-s4c2a-delta-sha-before.txt`; record backups → `/tmp/crf-c6-s4c2a-accept-bak/` with `/tmp/crf-c6-s4c2a-accept-bak.sha256` | 145 status entries, identical to the delta-check snapshot; exactly the five post-delta files differ from it (those in `/tmp/crf-c6-s4c2a-postdelta-bak/`), so no foreign edits. Four record files backed up byte-identical before the acceptance edits |

Coverage against the S4c-1 final run (`post4`):

| Scope | Lines | Statements | Functions | Branches |
|---|---|---|---|---|
| Total, S4c-1 final | 8032/8614 (93.24%) | 9368/10444 (89.70%) | 2637/2891 (91.21%) | 7147/8605 (83.06%) |
| Total, S4c-2a r1 | 8257/8839 (93.42%) | 9637/10714 (89.95%) | 2731/2985 (91.49%) | 7333/8794 (83.39%) |
| `src`, S4c-1 final | 7755/8328 (93.12%) | 9029/10086 (89.52%) | 2537/2787 (91.03%) | 6951/8384 (82.91%) |
| `src`, S4c-2a r1 | 7961/8534 (93.29%) | 9277/10335 (89.76%) | 2618/2868 (91.28%) | 7128/8564 (83.23%) |
| Total, S4c-2a fix round | 8258/8840 (93.42%) | 9640/10716 (89.96%) | 2732/2986 (91.49%) | 7335/8794 (83.41%) |
| `src`, S4c-2a fix round | 7962/8535 (93.29%) | 9280/10337 (89.77%) | 2619/2869 (91.29%) | 7130/8564 (83.26%) |
| Total, S4c-2a final | 8258/8840 (93.42%) | 9640/10716 (89.96%) | 2732/2986 (91.49%) | 7335/8794 (83.41%) |
| `src`, S4c-2a final | 7962/8535 (93.29%) | 9280/10337 (89.77%) | 2619/2869 (91.29%) | 7130/8564 (83.26%) |

## Reviews

### Self-review of the diff (lead; not independent)

- Checked against plan lines 289–323 and the Shared Rules; decisions 1 and 4 are the deliberate deviations.
- Found and fixed: the hidden-column fragment (decision 11, RED-first); the malformed-preview text lacked the closing "。" used by every other refusal (text and its test constant); three test gaps found by mutation (C5, C14, C16) and two coverage gaps.
- Checked and not a defect: `close()` ignores the dialog's `update:model-value` argument (the dialog only ever emits `false`); Vue's default whitespace condensing keeps the Prettier-wrapped template texts ("每次最多 5000 条", "当前设计 → 恢复后设计") intact; a production 401 dispatches `crf:auth-expired` before the response settles, so the late result is dropped like other departures (as in S4c-1).
- Missed by this self-review, found by the Opus review: the header X / Esc animation window (A1); stale counts after a failed later run (A2); the contract and module doc still said 401 toasts "被拒绝：…" and emits `access-lost`, contradicting the note above (A4).

### Security review (self-review, not independent)

- Review token: format-checked only; never kept in reactive state, rendered, logged, stored or sent. The source guard forbids `.token`, `v-html`, `fetch(`, `XMLHttpRequest`, `sendBeacon`, browser storage, `console.` and computed `api[…]`; only the composable imports `useApi.js`, and every `api.` access is one of the two backtick POSTs.
- Requests: two fixed POST routes with body `{}`; the URL parts are the numeric `projectId` prop and the id of a host row whose identity the host already checks. Authorization stays on the server; 403 clears the dialog and reaches the host through `access-lost`; a 401 for the still-stored token fires `crf:auth-expired` first, which clears the dialog and leaves the expired login to the application shell; a 401 for a token renewed in the same tab meanwhile arrives without the event and is handled like 403.
- Writes: retirement needs an explicit confirmation naming its scope and terminal effect, sends one POST per click, never runs automatically, and reports an outcome that arrives after a departure (including the header X or Esc) instead of dropping it.
- Rendering: server strings (error messages, design labels and values in the comparison) only through text interpolation.
- No backend change; no credentials or fake secrets in tests (the review token fixture is built at runtime).

### Opus review

Independent, read-only and advisory; report extracted verbatim to `/tmp/crf-c6-s4c2a-review-extract.md`. No CRITICAL or HIGH; 1 MEDIUM and LOW items. Each finding was verified against the code before any fix:

- **A1 MEDIUM, confirmed and fixed** (decision 14). Evidence: `element-plus/es/components/dialog/src/use-dialog.mjs` (`afterLeave` emits the model update; `handleClose` calls `beforeClose(hide)` when given), and Esc reaches `handleClose` through the focus trap's `release-requested`. Six real-transition tests.
- **A2 LOW, confirmed and fixed** (decision 15). Two tests.
- **A3 LOW, confirmed and fixed.** Blocked-text conditions (`decide_change`); the 保留 legend's 访视-表单关联 clause (`design_restore_plan._same_identity`); the not-sent toast names the project.
- **A4 LOW, confirmed and fixed.** Contract matrices and the module doc now separate 403 from the production 401 path (`useApi._checkStatus` calls `_handle401()` before it throws); two production-path tests; the source guard covers the groups component and allows only the two backtick POSTs.
- **Pre-existing B1–B4:** backlog below; B3 is also an S4c-2b handoff in the contract.
- **Optional:** C1 adopted as an S4c-2b handoff (contract known limits: block closing while an apply is pending or unknown, or move that state to the host). C3 adopted (decision 13). C4 adopted: `REVIEW_SECONDS`, `MAX_RETIRABLE_PROPOSALS`, `RETIREMENT_BATCH`, `RETIREMENT_MARGIN` and `COUNT_CAP` are parsed from the backend services and drive the boundary checks and the displayed numbers. C2 declined: a late toast after a session change carries only a project id and a count, in the same browser, and a write's outcome must not vanish (decision 4). C5 declined: the validity sentence is plan-mandated and already says the page does not restore.

### Opus delta check (fix round)

Independent, read-only and advisory; report extracted verbatim to `/tmp/crf-c6-s4c2a-delta-review-extract.md`. No CRITICAL, HIGH or MEDIUM. The reviewer confirmed A1 complete (every Element Plus 2.13.2 internal close path goes through `handleClose` → `beforeClose`; overlay click is disabled), no harmful unmount side effects (focus, scroll lock, z-index, overlay, events, warnings, listeners), A2–A4 correct, deterministic tests (three shuffled seeds 119/119; against a pre-fix dialog copy exactly nine tests fail). Lead no-write check: status identical (145) and all 145 hashes OK (`/tmp/crf-c6-s4c2a-delta-status-before.txt`, `…-delta-sha-before.txt`). Each finding verified before acting:

- **a1 LOW (doc), confirmed and fixed.** `_checkStatus` calls `_handle401()` only for the still-stored token, and `_storeRefreshedToken` updates the known token without a new session generation (`useApi.js:86-92`, `:106-110`), so a 401 after a same-tab renewal arrives without the event and takes the 403 path. Contract, module doc, spec comment and the security review now state the condition.
- **a2 LOW (doc), confirmed and fixed.** Counts are cleared when the POST is sent; wording corrected (decision 15) and a new test pins that a cancelled second confirmation keeps the counts.
- **a3 LOW (bookkeeping), fixed** by the final runs below (spec 120 tests).
- **b1 LOW, pre-existing for 关闭 since the slice began, newly reachable from X / Esc; recorded** as a contract known limit and in the backlog. Mechanism verified in `use-lockscreen/index.mjs` (the new instance finds the shared class present and does not own it; the closed instance's pending cleanup removes it). Cosmetic; the same holds for any `v-if`-mounted Element Plus dialog in the app.
- **c1 optional, adopted.** The guard now strips exactly the one allowed import and the two allowed POSTs from the composable and then forbids any `useApi` reference or `api` identifier in all three files, plus `WebSocket` / `EventSource`.
- **c2 optional, adopted.** Every hour, batch and limit number in the restore texts must equal the parsed backend constants. The `remaining` bound stays implied by `remaining ≤ proposal_count ≤ 5001` (harmless, as the reviewer noted).

These post-delta changes touch tests and docs only (no product code); they were self-verified (mutation probes below), not independently re-reviewed.

## Backlog

- Times are shown as the server's UTC strings (as in S4c-1).
- A pinned review stays valid on the server for up to 600 s after the dialog closes; S4c-2b's apply consumes it, and a new preview supersedes it.
- Pre-existing observations: `QuickHistoryDeletion.spec.js:137` Prettier wrapping, `DesignBaselinesView.spec.js:500/530/548` `globalThis` no-undef, `quickHistoryLabels.test.js` numeric separators (tests are not part of `npm run lint`); test-timeout fragility of `DeferredResponseIdentityT5.spec.js` under full-suite load.
- README and operator text → S5.
- Pre-existing, found by the Opus review (not introduced here; not fixed in this slice):
  - B1: `useApi._parseError` passes a non-JSON error body through as the message, so an HTML 502/504 page from a proxy would appear (escaped) inside "作废结果未确认（…）" or "恢复预览未完成…". A shared `useApi` follow-up.
  - B2: any codeless 404, including a proxy or missing-route 404, reads as "项目不存在或已进入回收站"; earlier slices use the same pattern.
  - B3: a token renewal in another tab resets the dialog (the S4a-2 limit); in S4c-2b this would drop an in-flight apply.
  - B4: collapsed `<details>` still render every change (up to 20,000 items with `<pre>`), inherited from the C3 comparison.
- Reopen scroll-lock race (delta check b1, LOW, cosmetic): reopening within about 200 ms of a close can leave the reopened dialog without the body scroll lock. Recorded as a contract known limit; a fix would need one long-lived dialog instance or Element Plus changes, which conflicts with decision 2.
- S4c-2b handoffs (also in the contract's known limits): block closing (关闭, X and Esc via `before-close`) while an apply is pending or unknown, or move that state to the host (review C1); B3 must not drop an apply outcome; retain the review token together with the apply.

## Not Run / Boundaries

- No live browser (S4d is human-gated); component mounts are not live-browser evidence.
- Backend suites not rerun: no backend file changed.
- No commit, merge, push, deployment, Trellis archive or worktree removal.

## Acceptance

**Accepted 2026-12-05** by the lead under the human's standing delegation ("后面的任务由你fable主导，需要审阅的交给opus，opus给出的意见仅作为参考"; "fable审阅后执行，直到当前子任务全部完成").

- Opus review: 1 MEDIUM (A1) and 3 LOW (A2–A4) introduced, all fixed RED-first; B1–B4 pre-existing and backlogged; C1 handed to S4c-2b; C3 and C4 adopted; C2 and C5 declined with reasons.
- Opus delta check: no MEDIUM+ introduced. Its three doc and bookkeeping LOW points (a1–a3) are fixed; the pre-existing reopen scroll-lock race (b1, LOW) is a recorded known limit; both optional items (c1, c2) are adopted.
- The post-delta round (tests and docs only) is self-verified (16/16 mutants killed), not independently re-reviewed.
- Final runs green; coverage not decreased; the three new files at 100%.
- Not run: live browser (S4d, human-gated); backend suites (backend unchanged).
- Next: S4c-2b (second confirmation, apply and outcomes), carrying the handoffs in the backlog and the contract's known limits.
- `/tmp/crf-c6-s4c2a-*` artifacts await the human's cleanup decision.
