# C6 S4c-1 — Receipts and Protection Link: Progress and Evidence

## Authority / Approach

- Existing task `11-15-periodic-design-snapshots`; worktree `/home/decade/crf-editor-c6-s1a`, branch `task/periodic-design-snapshots`; everything uncommitted.
- Plan: `research/s4-plan.md`, "S4c-1 — Receipts and protection link (read-only)" (lines 280–287), and "Shared Rules" (lines 380–401). Started after S4b-2 acceptance (2026-12-04). The lead implements; Opus reviews are advisory.
- Frontend only. Backend read, not changed: `backend/src/schemas/design_quick_restore.py:150-186` (`RestoreReceiptItem`, `RestoreReceiptList`), `backend/src/schemas/design_baseline.py:9` (`OpaqueId`), `backend/src/schemas/design_comparison.py:12` (`Digest`), `design_quick_restore.py:16` (`RestoreOrigin`), `backend/src/models/design_quick.py:134` (`uq_design_restore_request_identity`: project, administrator, request), and the retirement set (`design_restore_plan.py:75-77` `PROPOSAL_RETIREMENT`, `design_restore_preview_service.py:148-149`, `design_restore_apply_service.py:512-526`).

## Scope (files)

- New `frontend/src/composables/useQuickRestoreReceipts.js` and `frontend/src/components/QuickRestoreReceipts.vue`.
- `frontend/src/composables/quickHistoryLabels.js`: `isRestoreReceiptItem`, `shortDigest`, `shortRevision` (header comment widened).
- `frontend/src/composables/useQuickHistoryControls.js`: `isAccessLoss`, `failureText`, `listenForAuthChange` exported (bodies unchanged).
- `frontend/src/components/DesignBaselinesView.vue`: mounts the section after the cleanup preview; `detailReceipt` sentence in restore-protection details (bound to the detail's id); `loseArchiveAccess` comment.
- Tests: `tests/quickHistoryLabels.test.js` (new `describe('恢复回执的展示规则')`), new `tests/component/QuickRestoreReceipts.spec.js` (31), new `tests/component/QuickRestoreReceiptLink.spec.js` (12).
- Docs: contract §18 "C6 S4c-1 Receipts and Protection Link"; `frontend/.claude/CLAUDE.md` (new entry after the S4a-2 one); `.claude/index.json` (4 paths).

## Decisions (recorded in the contract)

1. Click-only loading, as the cleanup preview: no GET on mount, project selection or history refresh. Existing host specs keep their GET counts and their throw on unrouted GETs.
2. Button texts never start with 恢复 (读取/刷新恢复回执, 查看目标记录/查看保护快照, 较新/较早的回执), so the host's anchored absent-entry regex `^(恢复|预览恢复|清理快速|保存策略)` still guards against a restore entry before S4c-2.
3. Keyset paging: 较早 sends the server's `next_before`; 较新 pops the cursor stack this page followed (the server has no "after" cursor); refresh returns to page 1. The stack changes only on a published success.
4. Publication scope: one `lifetime` counter, incremented synchronously by every departure (project/`active` watch with `flush: 'sync'`, `crf:auth-expired`, `crf_token` storage events, a session-generation change seen before or after a read, unmount). `loading` admits one read per lifetime, so there is no per-request ticket: the Shared Rules' tickets drop superseded reads, and within one lifetime there is never a second read. A click after a silent session change clears the old list and reads with the current session.
5. Messages: failures inline (warning `el-alert`); a toast only for access loss, because that clears the section. Busy, other failures and malformed lists keep the previous page and say "列表未更新"; a 404 clears it.
6. Protection link: the detail already carries the receipt item, so it shows the receipt inline as one sentence (no extra read) instead of linking to the list entry, and only when `protection.id` equals the detail's `id` (otherwise "恢复回执与这条快照不对应，未显示"). The other direction is the list's 查看保护快照 / 查看目标记录 (per-record `aria-label`s), which open rows on the host's current history page only (no cross-page lookup).
7. Validation rejects the whole list when any item fails `isRestoreReceiptItem` (closed DTO; strings are type-checked before regex tests, so `['…']` does not pass as an id). `shortRevision` returns an unrecognised tag unchanged.
8. Reuse: `isAccessLoss`, `failureText` and `listenForAuthChange` are exported from `useQuickHistoryControls.js` instead of copied.
9. Wording of the retired count: "失效的 Agent 共享定义变更提案", matching the backend's "待失效的 Agent 共享定义变更提案". The note says these are all of the project's pending or approved, unapplied proposals at restore time, unexpired ones included, shown as 已拒绝 in Agent access (the §16 disclosure that "S4 copy may clarify"). It avoids 撤销 (the editor's undo) and 过期.
10. Items are keyed by position: `request_id` is unique only per project and administrator, and each page is replaced whole.
11. A target that is not on the current page reads "（不在当前历史页；可能在其他页，也可能已被删除）", because the item carries no existence flag; a retained protection keeps "（不在当前历史页）".
12. Zero retired proposals: the detail sentence says the project had no such proposals at the restore ("该次恢复时项目中没有待审批或已批准、尚未应用的 Agent 共享定义变更提案，没有提案失效"). This is exact, because apply rejects precisely the set it rereads, which must equal the reviewed set (`design_restore_apply_service.py` `_check_binding` `:243-256`, `_retire_proposals` `:512-528`).

## RED-First / Verification Board

| Step | Command / evidence | Result |
|---|---|---|
| RED (node) | `node --test tests/quickHistoryLabels.test.js` → `/tmp/crf-c6-s4c1-red-node.log` | 3 failed / 20 passed (23): `labels.isRestoreReceiptItem is not a function`, `labels.shortDigest is not a function`, ENOENT on `useQuickRestoreReceipts.js` (source guard) |
| RED (component) | both new specs → `/tmp/crf-c6-s4c1-red-vitest.log` | 2 files failed at import (`QuickRestoreReceipts.vue` missing); no tests ran |
| GREEN 1 | node → `/tmp/crf-c6-s4c1-green1-node.log`; component spec → `/tmp/crf-c6-s4c1-green1-component.log` | 23/23; 25/25 |
| RED (host, assertion level) | link spec before the host wiring → `/tmp/crf-c6-s4c1-red-host.log` | 7 failed / 1 passed (8): three detail cases at the missing receipt line, the section-visibility case at `exists()`, three cases at the missing 读取恢复回执 button. The passing case is the scheduled-detail negative guard, by design |
| GREEN (host) | link + component specs → `/tmp/crf-c6-s4c1-green1-host.log` | 33/33 |
| Related / node | 10 specs (App, comparison ×2, preview, host, cleanup, status, deletion, receipts ×2) → `/tmp/crf-c6-s4c1-related.log`; 3 node files → `/tmp/crf-c6-s4c1-related-node.log` | 296/296; 48/48 |
| Lint (changed files) | `eslint` on the changed and new files → `/tmp/crf-c6-s4c1-lint-changed.log`, after rewrapping → `/tmp/crf-c6-s4c1-lint-changed2.log` | Sources: 0 problems. New specs: 4 Prettier wrapping warnings, rewrapped (a `selectProject` helper in the link spec) → exit 0. `tests/quickHistoryLabels.test.js:54` parse error is S4a-2's numeric separator (`999_999`); tests are outside `npm run lint`, node runs the file |
| Lint (full) | `npm run lint` → `/tmp/crf-c6-s4c1-lint-full.log` | Exit 0, 0 errors, 3185 warnings (= baseline) |
| Build | `npm run build` → `/tmp/crf-c6-s4c1-build.log` | Exit 0, 5.92 s |
| Coverage 1 | `post1` → `/tmp/crf-c6-s4c1-post1-coverage-20261204` (run log `/tmp/crf-c6-s4c1-post1-coverage.log`); compare vs S4b-2 `post4` → `/tmp/crf-c6-s4c1-post1-compare.txt` | 68 files, 1364 tests; nothing decreased; total branches 83.02%. New component 36/36 branches; host +6 branches, all covered. Gaps: the composable's unused default `onAccessLost` and its untested late-failure guard; the raw-tag arm of `shortRevision` (node-only) |
| Coverage fix | default removed; 3 tests added (unparsable revision; late 403 and 500 after deactivation) | Mutation check by hand: with the catch guard removed both late-failure tests fail → `/tmp/crf-c6-s4c1-mutation-check.log` (2 failed / 26 skipped); guard restored |
| GREEN 3 | → `/tmp/crf-c6-s4c1-green3.log` | 36/36; lint exit 0 |
| Coverage 2 | `post2` → `/tmp/crf-c6-s4c1-post2-coverage-20261204` (run log `/tmp/crf-c6-s4c1-post2-coverage.log`) | 68 files, 1367 tests; nothing decreased; total branches 83.05%; no uncovered arm in the new code |
| Full suite r1 | `npm test` → `/tmp/crf-c6-s4c1-npmtest-r1.log` | **Exit 0**: node 1175/1175; vitest 1367/1367 |
| Self-review fix: RED | the note claimed a receipt holds only ids, hashes and counts (it also shows time and administrator) → `/tmp/crf-c6-s4c1-red-wording.log` | 1 failed / 36 passed (37) at the note text. The new close-dialog test passed on unchanged code: it pins the teardown path (no error when a protection detail closes), not a defect |
| Self-review fix: GREEN | receipts, link and host specs → `/tmp/crf-c6-s4c1-green4.log` | 95/95; lint exit 0 |
| Review fix: backups | pre-fix copies → `/tmp/crf-c6-s4c1-fix-*.bak` (component, host, contract, frontend CLAUDE.md); source/doc delta → `/tmp/crf-c6-s4c1-fix-delta.diff` (216 lines) | Hashes printed before editing |
| Review fix: RED | node → `/tmp/crf-c6-s4c1-fix-red-node.log`; two specs → `/tmp/crf-c6-s4c1-fix-red-vitest.log` | Node 23/23 (the 3 new invalid ids were already rejected: pinning). Vitest 7 failed / 35 passed (42), each at the intended assertion: the note and item wording (A1), the per-record `aria-label`s (C3), the target's not-on-page text (A2), the shared `request_id` refresh failing on Vue's "Duplicate keys found during update" warning (A3), the detail sentence (A1) and the identity mismatch (C2) |
| Review fix: GREEN | receipts, link and host specs → `/tmp/crf-c6-s4c1-fix-green-vitest.log`; lint on changed files → `/tmp/crf-c6-s4c1-fix-lint-changed.log` | 100/100; eslint exit 0 |
| Review fix: pinning checks (A4) | one-line mutations, each reverted: host `:active` removed → `/tmp/crf-c6-s4c1-fix-mut1-active.log`; start-of-`load` `syncSession()` removed → `…-mut2-session.log`; `typeof` check removed → `…-mut3-typeof.log`; cursor stack set before the request → `…-mut4-cursor.log` | Each fails: the KeepAlive test (1/11); the session-before-click test (1/31); the receipt-shape node test (1/23); the failed-older test and all five malformed first reads (6/31). Reverts verified: both composables match the pre-review SHA-256 snapshot, the host has `:active="active"` again |
| Review fix: related / node | 10 specs → `/tmp/crf-c6-s4c1-fix-related.log`; 3 node files → `/tmp/crf-c6-s4c1-fix-node.log` | 305/305; 48/48 |
| Review fix: lint / build | `npm run lint` → `/tmp/crf-c6-s4c1-fix-lint.log`; `npm run build` → `/tmp/crf-c6-s4c1-fix-build.log` | 0 errors, 3185 (= baseline), nothing in the changed files; build exit 0, 5.11 s |
| Coverage 3 | `post3` → `/tmp/crf-c6-s4c1-post3-coverage-20261205` (run log `/tmp/crf-c6-s4c1-post3-coverage.log`); compares → `/tmp/crf-c6-s4c1-post3-compare-vs-s4b2.txt`, `/tmp/crf-c6-s4c1-post3-compare-vs-post2.txt` | 68 files, 1373 tests; nothing decreased against S4b-2 final or `post2`. `QuickRestoreReceipts.vue` 17/17 lines, 20/20 statements, 13/13 functions, 36/36 branches; `useQuickRestoreReceipts.js` 65/65, 80/80, 15/15, 33/33; new label helpers fully covered; `DesignBaselinesView.vue` 133/137 branches (the 4 uncovered arms predate S4c-1) |
| Full suite r2 | `npm test` → `/tmp/crf-c6-s4c1-npmtest-r2.log` | **Exit 0**: node 1175/1175; vitest 1373/1373 |
| Delta fix: backups | pre-fix copies → `/tmp/crf-c6-s4c1-delta-fix-*.bak` (receipts spec, link spec, host, contract, frontend CLAUDE.md); delta → `/tmp/crf-c6-s4c1-delta-fix.diff` (110 lines); final hashes → `/tmp/crf-c6-s4c1-final-sha.txt` | Hashes printed before editing; frontend CLAUDE.md needed no change (byte-identical to its backup) |
| Delta fix: RED | receipts + link specs → `/tmp/crf-c6-s4c1-delta-fix-red.log` | 1 failed / 42 passed (43): the zero-count detail wording (C-2). The strengthened session test (A-1, deferred second GET, cleared list asserted while pending) passed on the unchanged code: a pinning test |
| Delta fix: pinning check (A-1) | mutation: start-of-`load()` `syncSession()` → silent `session = getApiSessionGeneration()` → `/tmp/crf-c6-s4c1-delta-fix-mut5-session-adopt.log` | 1 failed / 30 skipped: "expected [ Array(1) ] to deeply equal []" (old list visible while the read is pending). Reverted from `/tmp/crf-c6-s4c1-delta-mut-receipts.js.bak`; SHA-256 equals the pre-review snapshot |
| Delta fix: GREEN | receipts, link and host specs → `/tmp/crf-c6-s4c1-delta-fix-green.log`; eslint on the changed files → `/tmp/crf-c6-s4c1-delta-fix-lint-changed.log` | 101/101; eslint exit 0, no output |
| Delta fix: related / node | 10 specs → `/tmp/crf-c6-s4c1-delta-fix-related.log`; 3 node files → `/tmp/crf-c6-s4c1-delta-fix-node.log` | 306/306; 48/48 |
| Delta fix: lint / build | `npm run lint` → `/tmp/crf-c6-s4c1-delta-fix-lint.log`; `npm run build` → `/tmp/crf-c6-s4c1-delta-fix-build.log` | 0 errors, 3185 warnings (= baseline), none in the changed files; build exit 0, 5.46 s |
| Delta fix: comment order | self-review moved the new helper's comment above it (comment-only; it landed while coverage `post4` was running) → eslint `/tmp/crf-c6-s4c1-delta-fix-lint-host.log` | eslint exit 0; behaviour unchanged; the full suite r3 below runs on the final text |
| Coverage (final) | `post4` → `/tmp/crf-c6-s4c1-post4-coverage-20261205` (run log `/tmp/crf-c6-s4c1-post4-coverage.log`); compares → `/tmp/crf-c6-s4c1-post4-compare-vs-post3.txt`, `/tmp/crf-c6-s4c1-post4-compare-vs-s4b2.txt` | Exit 0; 68 files, 1374 tests, 108.88 s; nothing decreased against `post3` or the S4b-2 final run. `DesignBaselinesView.vue` 135/139 branches: both arms of the new helper covered; the 4 uncovered arms (project pager, capture Logo, two width fallbacks) predate S4c-1 |
| Full suite r3 | `npm test` → `/tmp/crf-c6-s4c1-npmtest-r3.log` | **Exit 1**: node 1175/1175; vitest 1 failed / 1373 passed (1374). The failure is a 5000 ms default-timeout in `DeferredResponseIdentityT5.spec.js` ("快捷新增单位：写入在途时切换表单 A→B→A…"), unmodified against HEAD; it imports only `FormDesignerTab.vue`, `useApi.js` and its design-server fixture, none of which this slice touches. Alone it passes (1/1, 2.73 s → `/tmp/crf-c6-s4c1-t5-alone.log`). Same file and pattern as S4b-2's r4 (environmental load; backlog "test-timeout fragility") |
| Full suite r4 | `npm test` → `/tmp/crf-c6-s4c1-npmtest-r4.log` | **Exit 0**: node 1175/1175; vitest 68 files, 1374/1374 |

Final coverage (`post4`) against the S4b-2 final run (`post4`):

| Scope | Lines | Statements | Functions | Branches |
|---|---|---|---|---|
| Total, S4b-2 final | 7931/8513 (93.16%) | 9245/10321 (89.57%) | 2603/2857 (91.11%) | 7052/8510 (82.87%) |
| Total, S4c-1 final | 8032/8614 (93.24%) | 9368/10444 (89.70%) | 2637/2891 (91.21%) | 7147/8605 (83.06%) |
| `src`, S4b-2 final | 7654/8227 (93.04%) | 8906/9963 (89.39%) | 2503/2753 (90.92%) | 6856/8289 (82.71%) |
| `src`, S4c-1 final | 7755/8328 (93.12%) | 9029/10086 (89.52%) | 2537/2787 (91.03%) | 6951/8384 (82.91%) |

## Reviews

### Self-review of the diff (lead; not independent)

- Checked against the plan (lines 280–287) and the Shared Rules; decisions 4 and 6 are the two deliberate deviations in form.
- Found and fixed: the note's "只记录编号、校验值和数量" omitted time and administrator (RED-first, above).
- Checked and not a defect: `detailReceipt` reads `detail.value.restore_receipt`; closing the dialog unmounts its subscriber first (new close test, no Vue warning).
- Delta-fix round (lead; not independent): the 110-line diff touches two tests, one helper and four contract places. The held-open GET is always resolved inside the test; the zero test also pins the clause order ("…没有提案失效，恢复后版本 r42"). One readability slip, a comment above the wrong declaration, was fixed (comment-only). The frontend CLAUDE.md entry states neither counts nor the exact sentence, so it stays accurate.

### Opus review (2026-12-04)

- **Setup:** read-only, scope the S4c-1 delta. Introduced: 1 MEDIUM, 3 LOW; 4 optional items. The text is kept in `/tmp/crf-c6-s4c1-review-extract.md`.
- **No-write check:** status before and after identical (`/tmp/crf-c6-s4c1-review-status-before.txt` vs `…-after.txt`); `sha256sum -c` against `/tmp/crf-c6-s4c1-review-sha-before.txt` passed for all 137 files. The lead made no edits during the review.

Dispositions (each finding verified against the code first):

| Item | Disposition |
|---|---|
| A1 MEDIUM "撤销的过期提案" | Confirmed (the apply rejects every pending or approved, unapplied proposal, unexpired included). Fixed: decision 9, in the item, note, detail sentence and contract; RED-first |
| A2 LOW deleted target reads "不在当前历史页" | Confirmed. Fixed: decision 11 |
| A3 LOW duplicate `request_id` keys | Confirmed (`uq_design_restore_request_identity`). Fixed: decision 10; RED on Vue's duplicate-key warning |
| A4 LOW weak pins | Confirmed. Fixed: 3 invalid-id variants, malformed first reads assert no summary or empty claim, failed 较早 keeps page and stack, KeepAlive host test, session-before-click test; each shown to bite by a reverted mutation |
| C1 S4c-2b refresh handoff | Recorded in the contract's known limits (new lifetime before reading, respect `active`, amend click-only) |
| C2 bind the detail receipt to the detail id | Adopted (decision 6), with a test |
| C3 per-record `aria-label`s | Adopted, with a test |
| C4 extra `active` / `projectId` guards in `load()` | Declined: every departure already increments the lifetime synchronously, a deactivated KeepAlive page cannot be clicked, and `projectId` is a required prop under the host's `v-if`; the guards would be unreachable arms. S4c-2b's programmatic refresh must respect `active` (C1) |

### Opus delta check (2026-12-05)

- **Setup:** read-only, scope the review-fix delta (`/tmp/crf-c6-s4c1-fix-delta.diff`) plus the slice. Verdict: no CRITICAL, HIGH or MEDIUM; 2 LOW, 2 optional. A1–A4 resolved; C2 and C3 adopted; C1's handoff accurate; C4's decline holds (no defect). Text kept in `/tmp/crf-c6-s4c1-delta-extract.md`.
- **No-write check:** status before and after identical (`/tmp/crf-c6-s4c1-delta-status-before.txt` vs `…-after.txt`, 137 entries); `sha256sum -c /tmp/crf-c6-s4c1-delta-sha-before.txt` passed for all 137 files. The lead made no worktree edits during the check.

Dispositions (each verified against the code first):

| Item | Disposition |
|---|---|
| A-1 LOW: the silent-session test checked only the end state (an immediate GET) | Confirmed. Fixed: the second GET is held open and the test asserts no items and no summary while it is pending; a silent-adoption mutation now fails it |
| A-2 LOW: the "较早的回执 fails" matrix row claimed the page is kept for every failure | Confirmed (404 clears, 401/403 reset). Fixed: the row names busy, other failures, transport loss and malformed lists, and defers 404 and 401/403 to their rows |
| C-1 the test title said 撤销提案数 | Fixed: 失效提案数 |
| C-2 a zero count read "全部…失效（共 0 条，含未过期的）" | Adopted (decision 12), RED-first, with a host test; contract sentence extended |

The delta-fix round itself is self-reviewed (last bullet of the self-review section above), as in S4b-1 and S4b-2.

### Security review (self-review, not independent)

- Read-only: one `api.get` route; the source guard forbids `v-html`, `fetch(`, browser storage, token code and POST/PUT/PATCH/DELETE in the new files.
- URL: numeric `projectId` prop and a cursor validated as a positive safe integer, encoded by `URLSearchParams`.
- Rendering: server strings (actor names, error messages, revision tags) only through text interpolation or escaped attributes.
- 401/403 clear the section and reach the host through `access-lost`; late results publish nothing.
- The detail sentence asserts a relationship only after the receipt's protection id matches the shown snapshot.
- No backend change; no credentials or fake secrets in tests.

## Backlog

- Receipt links resolve only within the host's current history page (by design; a cross-page lookup would need extra reads).
- The list does not refresh after later restores, deletions or cleanup; S4c-2b refreshes it after its own restore outcome, starting a new lifetime first (contract known limits).
- Pre-existing observation: `tests/quickHistoryLabels.test.js:54` uses numeric separators that the repository ESLint parser rejects; tests are not part of `npm run lint`.
- README and operator text → S5 (including the retired-proposal explanation).

## Not Run / Boundaries

- No live browser (S4d is human-gated); component mounts are not live-browser evidence.
- Backend suites not rerun: no backend file changed.
- No commit, merge, push, deployment, Trellis archive or worktree removal.

## Acceptance

Accepted 2026-12-05 by the lead.
- The Opus review found 1 MEDIUM and 3 LOW introduced, all fixed. The Opus delta check found no MEDIUM+ introduced; its 2 LOW and 2 optional items were fixed or adopted. The last fix round is self-reviewed.
- Final verification:
  - `npm test` r4 green (node 1175/1175, vitest 1374/1374). The r3 timeout is recorded above.
  - Coverage `post4` not decreased (total branches 83.06%).
  - Lint at baseline, with nothing in the changed files; build clean.
- Next: S4c-2a (restore preview and expired-proposal retirement, no apply).
- The `/tmp/crf-c6-s4c1-*` logs, coverage directories, backups and hash snapshots await the human's cleanup decision.
