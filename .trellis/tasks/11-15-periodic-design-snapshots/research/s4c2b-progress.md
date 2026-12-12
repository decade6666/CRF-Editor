# C6 S4c-2b — Second Confirmation, Apply and Outcomes: Progress and Evidence

## Authority / Approach

- Existing task `11-15-periodic-design-snapshots`; worktree `/home/decade/crf-editor-c6-s1a`, branch `task/periodic-design-snapshots`; everything uncommitted.
- Plan: `research/s4-plan.md`, "S4c-2b — Second confirmation, apply and outcomes" (lines 325–369), the review dispositions H-1, M-2, M-3, M-4 c (lines 71–101) and "Shared Rules" (lines 380–401). Started after S4c-2a acceptance (2026-12-05) on the human's "继续". The lead implements; Opus reviews are advisory.
- Frontend only. Backend read, not changed: the S3b-2b apply matrix (contract `:2074–2093`), "C6 S3b-3 Restore Route, Receipt Lookup and List" (`:2161–2258`), `backend/src/schemas/design_quick_restore.py` (`RestoreApplyRequest`, `RestoreReceipt`, `ReceiptDetail`), `backend/src/services/design_restore_plan.py` (`PROJECT_RESTORE_COLUMNS`).
- Handoffs taken over: S4c-1 contract `:2580–2581` (refresh after an outcome starts a new lifetime and respects `active`); S4c-2a contract `:2734` and `:2739` (token retention with the apply; block closing while pending or unknown, or move the state to the host); S4c-2a backlog B3 (a cross-tab renewal must not drop an apply outcome); S4b-1 backlog (default confirm focus).
- Start state: 15 backups in `/tmp/crf-c6-s4c2b-bak/` (dotfiles visible with `ls -A`), hashes in `/tmp/crf-c6-s4c2b-bak.sha256`, status in `/tmp/crf-c6-s4c2b-status-start.txt` (145 entries, identical to the S4c-2a acceptance snapshot).

## Scope (files)

- `frontend/src/composables/useQuickRestoreReview.js`: the apply state machine (confirmation, send, outcomes, lookup, lock).
- `frontend/src/components/QuickRestoreReviewDialog.vue`: the confirmation step, outcome panels, close lock; emits `restored` and `outcome-unknown`.
- `frontend/src/composables/quickHistoryLabels.js`: the closed `RestoreReceipt` validator, the outcome table and texts, the ten Project field labels.
- `frontend/src/components/DesignBaselinesView.vue`: refresh after a confirmed restore, receipt refresh after an unknown outcome, F-2 copy.
- `frontend/src/composables/useQuickRestoreReceipts.js` + `QuickRestoreReceipts.vue`: `reload()` (new lifetime, respects `active`), exposed.
- `frontend/src/components/QuickHistoryControls.vue`: exposes `refreshIfOpen()` (reads only while the card is expanded).
- `frontend/src/composables/useDesignBaselines.js`: the formal archive's request-id minting becomes the exported `newRequestId()`, reused by the apply.
- Tests:
  - new: `tests/quickRestoreApply.test.js` (node), `tests/component/QuickRestoreApply.spec.js`, `tests/component/QuickRestoreApplyHost.spec.js`, and the shared non-spec `tests/component/quickRestoreHarness.js`;
  - updated:
    - `quickRestoreFixtures.js` (receipts);
    - `QuickRestoreReview.spec.js` (helpers moved to the harness; preview-only copy);
    - `QuickRestoreReviewHost.spec.js` (host helpers moved to the harness);
    - `QuickHistoryControls.spec.js` (F-2 host alert);
    - `DesignBaselinesView.spec.js` (F-2 quick-detail line);
    - `QuickRestoreReceipts.spec.js` (two direct `reload()` tests);
    - `quickHistoryLabels.test.js` (source guard and number pins).
- Docs: contract §18 new subsection "C6 S4c-2b Second Confirmation, Apply and Outcomes" plus pointers in the S4c-1 and S4c-2a known limits; `frontend/.claude/CLAUDE.md`; `.claude/index.json`.

## Decisions (to be recorded in the contract)

1. **Close lock (S4c-2a handoff, first option).** While the apply POST is in flight or its outcome is unknown (including the lookup), the dialog cannot be closed: no header X (`show-close`), Esc ignored (`close-on-press-escape`), `before-close` and the `update:model-value` fallback refuse, and 关闭 is hidden. The composable's `close()` and `preview()` refuse while locked, so 预览恢复 cannot replace an unresolved apply. The host sits behind the modal, so no host read runs while an apply is in flight. Rejected: moving the state to the host, which adds host state for a rare case while the plan already lets lifetime ends clear it.
2. **Inline confirmation step.** The second confirmation is a step inside the same dialog. 返回审阅 receives focus through the button's exposed native element; there is no Enter handler, so Enter activates the focused 返回审阅. Rejected: `ElMessageBox`, which focuses its confirm button by default (S4b-1 backlog).
3. **Token hold.** `{ review_id, token }` lives in one non-reactive closure variable from preview publication until the apply settles. The apply body is that object plus `request_id`. It is dropped at a new preview, any lifetime end, a definite refusal, an unknown outcome (nothing is re-sent) and success.
4. **Request id.** One per review, minted at the first confirm by `newRequestId()` (`crypto.getRandomValues`, 32 lowercase hex), reused with an identical body and path for the re-confirmation after a first-attempt busy.
5. **Outcome table (M-2)** in a pure classifier; success needs the closed `RestoreReceipt` whose `request_id`, `target.id` and `detail.review_id` all match.
6. **Unknown (M-3).** One automatic lookup and one receipt refresh (reads only); 查询恢复结果 sends one GET per click; never a POST. A lookup 200 that matches is success; a coded `RESTORE_REQUEST_NOT_FOUND` shows the server's text and offers only 重新预览.
7. **Late outcomes.** A lifetime end while the POST is in flight leads to one toast naming the project and the outcome (completed, not applied, or unconfirmed); nothing is shown in the page and no lookup runs. A lifetime end while unknown toasts once that the outcome is still unconfirmed. A late lookup result is not shown, except that a matching receipt still clears the read cache and toasts the completion (a confirmed commit is never silently dropped).
8. **Host refresh on success.** Comparison context bump, history page 1, project list, receipts (new lifetime, respects `active`), and the status card only when expanded. The read cache is cleared on every confirmed commit, current or late.
9. **F-2.** The host alert and the quick-detail hash line stop saying that restore is unavailable.

## RED-First / Verification Board

| Step | Command / evidence | Result |
|---|---|---|
| Start backups | 15 files → `/tmp/crf-c6-s4c2b-bak/`; hashes `/tmp/crf-c6-s4c2b-bak.sha256`; status `/tmp/crf-c6-s4c2b-status-start.txt` | 15/15 byte-identical; 145 entries, identical to the S4c-2a acceptance snapshot |
| Step 1: behaviour-preserving refactor (S4c-2a spec helpers → `tests/component/quickRestoreHarness.js`; formal-archive request-id minting → exported `newRequestId()`) | vitest 3 specs `/tmp/crf-c6-s4c2b-step1-vitest.log`; eslint `/tmp/crf-c6-s4c2b-step1-lint.log`; prettier `--check` | 184/184 pass; eslint exit 0; prettier clean |
| Step 2a: host helpers (`quickRow`, `selectProject`, `previewButton`, `REVISION`) moved into the harness; the S4c-2a host spec imports them. Two more backups first (`DesignBaselinesView.spec.js`, `QuickRestoreReviewHost.spec.js`; 17 in total) | `/tmp/crf-c6-s4c2b-step2-move.log` | 126/126 pass |
| RED node (`tests/quickRestoreApply.test.js` new; `tests/quickHistoryLabels.test.js` number pin and source guard updated) | `/tmp/crf-c6-s4c2b-red-node.log` | 41 tests: 10 fail, 31 pass. Failures are the missing `isRestoreReceipt`, `describeApplyFailure`, `describeOutcomeLookupFailure` and `RESTORE_PROJECT_FIELD_LABELS`, plus the guard's missing apply POST. The backend code/status pin passes from the start (it checks static backend constants) |
| RED vitest (new `QuickRestoreApply.spec.js` and `QuickRestoreApplyHost.spec.js`; copy assertions updated in `QuickRestoreReview.spec.js`, `QuickHistoryControls.spec.js`, `DesignBaselinesView.spec.js`) | `/tmp/crf-c6-s4c2b-red-vitest.log` | 6 files, 324 tests: 80 fail, 244 pass. New dialog spec 69/70 fail (no 确认恢复… step yet; the one pass is the negative "no 确认恢复… while loading or refused" case). New host spec 8/8 fail. One copy assertion fails in each of the three updated specs. `QuickRestoreReviewHost.spec.js` passes |
| GREEN node | `/tmp/crf-c6-s4c2b-green-node-labels.log` (labels first), `/tmp/crf-c6-s4c2b-green-node.log` | 9/9, then 41/41 (`quickRestoreApply.test.js` + `quickHistoryLabels.test.js`) |
| GREEN vitest: dialog template, receipts `reload()` + expose, controls `refreshIfOpen()` expose, host refs / `onRestored` / `@outcome-unknown`, both F-2 copies | `/tmp/crf-c6-s4c2b-green-vitest.log` | 8 files (the 6 RED files plus `QuickRestoreReceipts.spec.js` and `QuickRestoreReceiptLink.spec.js`): 367/367. The only Vite note is the `<tr>` warning compiled from the untouched `DesignerWordPreview.vue`, already present in the S4c-2a logs |
| Lint / format on the 18 changed files | `/tmp/crf-c6-s4c2b-green-lint-src.log`, `/tmp/crf-c6-s4c2b-green-lint-tests.log`, `/tmp/crf-c6-s4c2b-green-prettier.log` | ESLint over the 8 `src` files (the project lint scope is `eslint --ext .js,.vue src`): exit 0, 0 warnings. `prettier --write` was applied only to 4 files whose findings were all on lines this slice added (dialog validity line, host detail line, the two new test files); the start backups were Prettier-clean; then `prettier --check` was clean on all 18. The test files outside the lint scope still report 7 errors under the `ecmaVersion: 2020` config: 5 `no-undef` `globalThis` (3 already in `DesignBaselinesView.spec.js`; 2 in the new spec, following that `globalThis.crypto` spy convention) and 2 numeric-separator parse errors (already present, same counts as the backups) |
| Added after GREEN: two direct `reload()` tests in `QuickRestoreReceipts.spec.js` (backup #18 first) | `/tmp/crf-c6-s4c2b-green-receipts.log` | 33/33; Prettier clean. Written after the implementation, so the mutation probe M15 below stands in for RED |
| Mutation probes (temporary `/tmp/crf-c6-s4c2b-mutate.py`; each mutation applied alone, then the exact bytes restored and hash-checked) | `/tmp/crf-c6-s4c2b-mutation-summary.txt`, `/tmp/crf-c6-s4c2b-mutation.log` | 27/27 killed: M1 5xx read as not applied; M2a/M2b one automatic re-POST after an apply 404 or a lookup 404; M3a token in reactive state; M3b token rendered; M4 no cache clear; M4b no cache clear on a late commit; M5 reset on unknown; M6 id regenerated; M7 lock removed; M8 first-attempt rule removed; M9a/b/c each identity check removed; M10 late-success toast removed; M11 still-unknown toast removed; M12 automatic lookup removed; M13 confirmation step skipped; M14 focus not moved; M15 `reload()` ignoring `active`; M16–M18 each host refresh removed; M19 outcome-unknown wiring removed; M20 `refreshIfOpen` a no-op; M21 second busy kept as busy; M22 a mismatched lookup accepted. All 6 files restored and verified. The first run hung on an unbounded re-POST loop (M2a without a bound; it was detected but never finished); its 3 orphaned vitest processes were stopped, the files were verified restored, and the script was fixed (process-group kill on a 240 s timeout; M2a/M2b bounded to one automatic re-POST) and re-run in full |
| Docs | contract §18 "C6 S4c-2b Second Confirmation, Apply and Outcomes" (7 parts) plus amendments in S4c-1 (click-only clause, refresh handoff) and S4c-2a (preview-only note, token-retention and close-lock handoffs, source guard); `frontend/.claude/CLAUDE.md` (new S4c-2b entry; S4a-2, S4c-1, S4c-2a and comparison entries corrected); `.claude/index.json` (4 new test files, including the harness, which was missing) | Backups before editing: `.claude/index.json`, this board, `s4-plan.md`, `task.json`, `session.log` (24 entries in total). Process slip, self-reported: the contract was edited before it was backed up. `/tmp/crf-c6-s4c2b-contract-rebuild.py` rebuilt the exact pre-edit file by reversing this slice's edits (every anchor unique, no S4c-2b residue, 2964 lines = the pre-edit `wc -l`) and stored it as backup #19 |
| Round-1 full verification (`/tmp/crf-c6-s4c2b-verify.sh r1`, before the Opus review) | `/tmp/crf-c6-s4c2b-verify-r1/` (summary, per-step logs, `compare.log`); coverage `/tmp/crf-c6-s4c2b-coverage-r1` | All 7 steps exit 0. Related 11 specs 479/479; node 1194/1194; lint 0 errors / 3185 warnings (the baseline); build OK; component coverage 72 files 1580/1580; `npm test` OK. Against `/tmp/crf-c6-s4c2a-coverage-final`, nothing decreased in total or `src`: total lines 93.42→93.50%, statements 89.96→90.10%, functions 91.49→91.54%, branches 83.41→83.68% |
| Fix round RED (Opus round 1, below): same-tick double clicks; lookup 401 session-path test; late-lookup table; result-handling test (composable mounted directly); sequential re-repair host test (`hostRoutes` gains `preview`/`url`) | `/tmp/crf-c6-s4c2b-fix-red.log` | 2 files, 87 tests: 1 fails, 86 pass. The failure is the result-handling test: "promise resolved 'undefined' instead of rejecting", plus "TypeError: Cannot read properties of null (reading 'project')", the exact path the review predicted. The other new or changed tests pass on the unchanged code, so they characterize existing behaviour; their RED stand-ins are the fix-round probes (MF1, MF2, MF3, MF6) |
| Fix round GREEN: only the `await` stays inside the `try` in `apply()` and `checkOutcome()`; the receipt check and the completed / unconfirmed handling run after it, while `settleFailure` and `settleLookupFailure` stay in the `catch` (wording corrected after the Opus delta check, C2) | `/tmp/crf-c6-s4c2b-fix-green.log` | 87/87. `prettier --write` on the two new specs (line wrapping only, all on lines this slice added; preview diffs `/tmp/crf-c6-s4c2b-pretty-*.spec.js`), then 87/87 again; ESLint on the composable exit 0; node label and source-guard suites 41/41 (`/tmp/crf-c6-s4c2b-fix-node.log`) |
| Added after GREEN, from my own check of the probe plan: a 403 row in the unknown-departure table (+6 across the six departures, with `access-lost` now asserted absent), a lookup-side result-handling test (+1), and a busy → 重新预览 row (+1; the stale-refusal test became an `it.each`) | `/tmp/crf-c6-s4c2b-fix-green.log` | 95/95 (apply 86, host 9); Prettier clean. Without them MF4b and MF3b would have survived; those probes are their RED stand-ins. MF6 was already caught by the lookup-401 test from the RED step (its 7 failures are that test plus the six new 403 rows), so the 403 rows extend the late-lookup check to a plain refusal. I first claimed MF6 would have survived; the Opus delta check corrected it (A2) |
| Fix-round mutation probes (`/tmp/crf-c6-s4c2b-mutate-fix.py`): every round-1 probe again against the final code (M22 re-anchored as M22r, since its old anchor sat inside the wide `try`), plus MF1 apply guard reduced to the token, MF2 lookup in-flight guard removed, MF3/MF3b/MF3c request-id reset removed (both / `discard()` only / completion only), MF4/MF4b result handling back inside the `try` (apply / lookup), MF5 no lifetime check before the mismatched-lookup text, MF6 late lookup failure still classified | `/tmp/crf-c6-s4c2b-mutation-fix-summary.txt`, `/tmp/crf-c6-s4c2b-mutation-fix.log` | 36 probes, all as expected: 34 killed. 2 equivalent mutants survive as predicted and are documented in the contract: MF3c (every path out of 恢复已完成 passes through `discard()`) and MF5 (unobservable through the dialog: the stale text is written after the departing lifetime's reset and cleared by the next preview or lookup, though the composable's returned `checkMessage` holds it meanwhile; reason corrected after the Opus delta check, Q3). 6 files restored and hash-verified; no test process left running |
| Docs (fix round) | contract §18 S4c-2b: Access rewritten (403 or a 401 without `crf:auth-expired` is access; the still-stored-token 401 takes the session path: a late 未执行 toast on the apply, only the departure toast on the lookup); both 401 matrix rows; new Classification-scope bullet; departure row; two known limits (lookup-404 lease caveat, expiry after a first-attempt busy); Tests Required counts and items; fix-round probes and the two equivalent mutants; one Wrong/Correct pair. `frontend/.claude/CLAUDE.md`: one classification-scope sentence | My grep for the old counts and 401 wording (contract, module doc, `.claude/index.json`, this board) missed one unqualified "401/403 means access loss" sentence in the contract's Unconfirmed bullet. The Opus delta check found it (B1); the post-delta round fixed it |
| Post-delta round (Opus delta check, below): the re-repair host test made faithful. `hostRoutes` gains `history`. The list shows only #9 until the first restore, then also protection #10, which the first receipt names. The second restore goes back to #10, and its receipt names a new protection #11 | `/tmp/crf-c6-s4c2b-postdelta-green.log` | 95/95 (apply 86, host 9); Prettier clean. A characterization test: its RED stand-ins are M17 (no history refresh, so row #10 never appears) and MF3 |
| Post-delta probes (`/tmp/crf-c6-s4c2b-mutate-postdelta.py`): every probe that runs the host spec again (M4, M5, M12, M16–M20, MF3, MF3c), plus MF3d (`refuse()` keeps the request id) | `/tmp/crf-c6-s4c2b-mutation-postdelta-summary.txt`, `/tmp/crf-c6-s4c2b-mutation-postdelta.log` | 11 probes, all as expected: 9 killed. M17 now fails the rewritten re-repair test, and MF3 fails it and the busy → 重新预览 row. MF3c and MF3d survive as equivalent mutants. 3 files restored and hash-verified |
| Docs (post-delta) | contract: the lookup-results 401 sentence (B1); the apply and lookup double-click mechanisms, stated separately (A1); the `checkMessage` claim narrowed to the lookup-side test (C2); the equivalent-mutant reasons, with MF5 stated as unobservable through the dialog (Q3) and MF3d added (C3); the re-repair test item; the `outcome-unknown` listener note (B2). This board: the corrections marked above | — |
| Final verification: `/tmp/crf-c6-s4c2b-verify.sh final` (before the post-delta test change), then `final2` on the final tree | `/tmp/crf-c6-s4c2b-verify-final/`, `/tmp/crf-c6-s4c2b-verify-final2/`; coverage `/tmp/crf-c6-s4c2b-coverage-final`, `/tmp/crf-c6-s4c2b-coverage-final2` | Both runs: all 7 steps exit 0, with identical numbers. Related 11 specs 496/496; node 1194/1194; lint 0 errors / 3185 warnings (the baseline); build OK; component coverage 72 files 1597/1597; `npm test` OK. Against `/tmp/crf-c6-s4c2a-coverage-final` nothing decreased: total lines 93.42→93.50%, statements 89.96→90.12%, functions 91.49→91.54%, branches 83.41→83.71%; `src` branches 83.26→83.55%. `useQuickRestoreReview.js` has 100% lines, statements and functions, and branches 102/104 (the two defensive arms in the Backlog); the dialog and the receipts composable are at 100% |

## Reviews

### Opus round 1 (independent, read-only, advisory)

No-write check: the 150 status entries and the pre-review hash snapshot (`/tmp/crf-c6-s4c2b-prereview.sha256`) were unchanged afterwards. The reviewer ran no tests; it checked Element Plus 2.13.2, Vue 3.5.29 and Vue Test Utils behaviour in the installed sources.

Verdict: no CRITICAL, HIGH or MEDIUM. Three LOW findings, two limits and four optional items. I checked each finding against the code before acting on it.

| Item | My check | Disposition |
|---|---|---|
| LOW-1: both double-click tests miss their guards. `trigger` awaits `nextTick`, so the second click hits an unmounted button (`emit` returns early) or a disabled loading button (Vue Test Utils skips it) | Confirmed | Fixed: both double clicks are dispatched in the same tick; MF1 and MF2 now fail the suite |
| LOW-2: the contract overstates the 401. A 401 for the stored token removes the token and fires `crf:auth-expired` before rejecting, so the apply gets a late 未执行 toast and the lookup only the departure toast | Confirmed (`useApi.js` `_checkStatus`; the dialog's auth listener) | Fixed: Access bullets and both matrix rows; new lookup-401 test |
| LOW-3: plan M-4 c (A→B→A through a protection) only approximated | Confirmed | Fixed: a sequential host test. After the Opus delta check (A3) it is faithful: the first receipt's protection #10 appears only in the refreshed list, and the second restore goes back to it with a new review and request id |
| Limit: a lookup 404 relies on in-process leases; a POST not yet admitted could commit after it | Confirmed (`design_baseline_state_service.py`) | Known limit in the contract; accepted S3 server behaviour |
| Limit: a cross-tab renewal still resets the dialog | Already documented | No change |
| Optional: result handling inside the `try` turns an exception (a dev-build host listener error) into transport loss | Confirmed: `main.js` sets no `app.config.errorHandler`, and the RED run hit the predicted null `request.project` | Implemented in both `apply()` and `checkOutcome()`, with RED evidence and MF4/MF4b |
| Optional: late toasts name the project only as `项目 #id` | Confirmed; same form as the S4c-2a retirement toasts | Backlog |
| Optional (a11y): focus is not moved after the POST settles, and `restore-done` has no live region | Confirmed | Backlog to S4d |
| Optional: expiry after a first-attempt busy reads 结果未确认 until the lookup settles it | Confirmed; follows plan M-2 | Known limit in the contract |

### Self-review (not independent)

- I reviewed the fix-round diff myself. Checking the probe plan before running it showed two gaps that no test would have caught:
  - a lookup-side `try` widened again (MF4b);
  - the busy-kept request id surviving a re-preview (MF3b, an H-1 path).
- I also expected a third gap, a late lookup failure still being classified (MF6). The lookup-401 test added in the RED step already catches it (Opus delta check, A2). The six 403 rows remain as broader coverage.
- I closed each gap with a test, and the fix-round run confirmed it (above).
- Security (self-review): the fix round adds no endpoint, request or stored state. The token still lives only in the closure, which the node source guard checks. All text is still interpolated (no `v-html`). A host error now reaches the console instead of a hidden message; it carries no token or response body.

### Opus delta check (round 2, independent, read-only, advisory)

No-write check: afterwards all 150 hashes in `/tmp/crf-c6-s4c2b-delta.sha256` matched, there were still 150 status entries, HEAD was unchanged and the stash was untouched. The reviewer ran no tests.

Verdict: no CRITICAL, HIGH or MEDIUM. The narrowed `try` / `catch` / `finally` is correct, and round-1 items 1–3 and the optional hardening are resolved. It found three LOW issues from the fix round, one LOW from earlier in this slice, and some optional points. I checked each against the code or the probe logs.

| Item | My check | Disposition |
|---|---|---|
| A1 LOW: the contract says an awaited second 确认恢复 click hits a disabled button. It actually lands on the replaced element: the footer's `v-if` swaps in 正在恢复, and the unmounted instance no longer emits. Only the lookup button is the disabled case | Confirmed | Fixed: the two mechanisms are stated separately |
| A2 LOW: the board says MF6 would have survived without the 403 rows, but the lookup-401 test already kills it | Confirmed in the probe log: 7 failures = that test plus the six 403 rows | Fixed: the evidence row and the self-review corrected |
| A3 LOW: the re-repair test's #8 is in the static list from the start, while the first receipt names protection #10 | Confirmed (`protection_capture_seq: 10` in `quickRestoreFixtures.js`; the static `ROWS`) | Fixed: the faithful test (post-delta rows above) |
| B1 LOW, from earlier in this slice: "401/403 means access loss" under Unconfirmed → Lookup results | Confirmed; my grep pattern missed it | Fixed |
| B2 optional: `onOutcomeUnknown()` runs before `void checkOutcome()`, so in a development build a throwing listener skips the automatic lookup | Confirmed. The only listener, `reload()`, does not throw synchronously; 查询恢复结果 still works; production builds log the error and continue | Contract note; Backlog |
| C2 optional: the board's "settle calls run after it"; the contract's `checkMessage` claim covers only the lookup-side test | Confirmed | Fixed (wording) |
| C3 optional: `refuse()`'s `request = null` is equivalent too | Confirmed by probe MF3d, which survives | Documented with MF3c |
| Q3: MF5 is unobservable through the dialog but not strictly equivalent, and the stated reason was off | Confirmed | Reason corrected in the contract; MF5 stays documented, not tested |

### Post-delta round (self-reviewed, not re-reviewed)

- Scope: one test rewrite (A3) and doc corrections; no production code changed after the delta check.
- Evidence: the post-delta rows above and the final verification. The same practice was used for the last fix rounds of S4c-1 and S4c-2a.

## Backlog

- Late toasts name the project only as `项目 #id` (Opus round 1, optional). This page shows `name（owner）`, and S4b-1 already resolves names. Fix it together with the S4c-2a retirement toasts, which use the same form.
- a11y after the POST settles: focus is not moved (the focused button disappears), and `restore-done` has no live region. The refused and unknown panels already use `role=alert`, and sending uses `role=status`. Decide during the S4d live walk.
- Uncovered defensive arms: `startConfirm()` while `canConfirm` is false and `cancelConfirm()` outside the confirmation step (`useQuickRestoreReview.js:166`, `:169`). The UI renders those buttons only in valid states. Note only.
- Equivalent mutants MF3c and MF3d, and MF5, which is unobservable through the dialog, are documented in the contract rather than tested.
- `onOutcomeUnknown()` runs before `void checkOutcome()` (Opus delta check, B2). If a future `outcome-unknown` listener can throw synchronously, start the lookup first or isolate the listener. Today's only listener does not throw synchronously.
- The default host `ROWS` in `QuickRestoreApplyHost.spec.js` still lists `PROTECTION_ID` as #8, while the receipt fixture names that id as protection #10. Only the re-repair test navigates to a protection row, and it now supplies its own list. Note only.

## Not Run / Boundaries

- No live browser (S4d is human-gated); component mounts are not live-browser evidence.
- Backend suites not rerun: no backend file changes.
- No commit, merge, push, deployment, Trellis archive or worktree removal.

## Acceptance

Accepted 2026-12-05.
- **Opus round 1 (independent):** no MEDIUM+. Its 3 LOW findings were all fixed; the two limits were recorded; the optional hardening was implemented; 2 optional items went to the Backlog.
- **Opus delta check (independent):** no MEDIUM+ introduced. A1–A3 and B1 were fixed; B2 got a contract note and a Backlog entry; C2, C3 and Q3 were fixed or documented.
- **Post-delta round:** self-reviewed and verified by probes; not re-reviewed.
- **Final verification on the final tree:** green, and coverage did not decrease (row above).
- **Not run:** live browser (S4d) and the backend suites (no backend change).
- **Next:** S4d, a human-gated live walk. Disposable credentials need a formal AskUserQuestion first. Then S5 (README and docs sync).
