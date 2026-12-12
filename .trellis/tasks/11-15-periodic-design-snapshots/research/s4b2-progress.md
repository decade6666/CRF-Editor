# C6 S4b-2 — Mixed Comparison: Progress and Evidence

## Authority / Approach

- Existing task `11-15-periodic-design-snapshots`; worktree `/home/decade/crf-editor-c6-s1a`, branch `task/periodic-design-snapshots`; everything uncommitted.
- Plan: `research/s4-plan.md`, "S4b-2 — Mixed comparison" (lines 268–278), and "Shared Rules"; requirement C6-AC5 (`prd.md:35`). Started after S4b-1 acceptance (2026-12-04). The lead implements; Opus reviews are advisory.
- Frontend only. Backend read, not changed: `backend/src/routers/design_baselines.py:336-341` (composed comparison), `backend/src/services/design_quick_reader.py:189-200`, `backend/src/schemas/design_comparison.py:15-36` (`HistoryRecordInfo` has no `capture_seq`), `backend/src/services/design_history_reader.py:80-112` (quick sides: `layout_mode` `uncaptured`, no layout/asset hash, no artifacts), `backend/src/services/design_snapshot_service.py:423-450` (`layout`/`assets` false, no originals), `backend/src/services/design_comparison_service.py:25,535-537` (`UNAVAILABLE_WARNING`). There is no composed report route.

## Scope (files)

- `frontend/src/composables/useDesignBaselineComparison.js`: `historyRecordName` and `historyRecordOptionLabel`, the kind allowlist in `recordOptions`, kind capture in the request scope, routing by kinds, the kind check in `validateResult`, `reportAvailable`, `resultNames` and the `downloadReport()` guard.
- `frontend/src/components/DesignBaselineComparison.vue`: option labels, intro copy and placeholders, the disabled report with its `aria-describedby`-linked reason, the per-side quick notes, side names in the heading and details headings, 记录 copy, the formal report note only for formal pairs.
- Tests: new `frontend/tests/component/DesignBaselineMixedComparison.spec.js`. Expectation edits in `DesignBaselineComparison.spec.js` (copy; the formal-only option test inverted; the capability-display test now selects a realistic scheduled quick row) and `DesignBaselinesView.spec.js` (comparison choices include quick ids; title).
- Docs: contract §18 "C6 S4b-2 Mixed Comparison" plus the rewritten S4a-1 sentences (signatures, contracts), §18 rule 9, the §19 frontend line and §19 rule 2; `frontend/.claude/CLAUDE.md:70,72`; root `.claude/CLAUDE.md:49`; `.claude/index.json`.

## Decisions (recorded in the contract)

1. Route by the selected kinds: two `formal_pair` sides keep `/design-baselines/comparison`; any `data_only` side uses `/design-history/comparison`. The composed route could compare formal pairs too, but keeping the formal route leaves the formal result and report binding untouched.
2. A result is published only when its `before.kind` / `after.kind` equal the selected kinds, besides the §19 checks; otherwise "比较失败：比较结果与当前选择不一致，请重新比较".
3. The Word report stays formal-only. With a quick side the button stays visible but disabled, the reason is shown as text (a disabled button cannot show a tooltip accessibly) and named by the button's `aria-describedby`, the formal report note is hidden, and `downloadReport()` refuses too.
4. Each quick side gets a visible note above the counts: "<比较起点|比较终点>是快速记录「name」，创建于 created_at（UTC）。该记录只含设计数据，没有 Word 原件，也未保存 Logo、附件或独立列宽，这些区域不参与比较。" The plan's "automatic-only layout" refers to the S4a-1 preview; in a comparison the quick layout is `uncaptured`, so the note says those areas are not compared. The backend's `UNAVAILABLE_WARNING` still appears in the warnings list.
5. Options for both kinds read `historyRecordName · kind · created_at`, where `historyRecordName` is `label [#capture_seq]`, because quick labels are constants; only `formal_pair` and `data_only` rows are offered.
6. Copy: "可选择当前项目的正式留档或快速记录；…含快速记录的比较只覆盖设计数据，不提供 Word 修订摘要。…". The placeholders, the run button (比较所选记录), the re-compare hint (改选记录或筛选后) and the details summary (记录来源) say 记录. The formal report note keeps 留档 (formal pairs only). "留档列表已变化" stays: it is tested and names the page's list.
7. Side names in the result (heading, notes, details headings) come from `resultNames`, built with `historyRecordName` from the selected rows, because the result DTO has no `capture_seq`. Every selection change clears the result synchronously, so a shown result always pairs with the compared rows.

## RED-First / Verification Board

| Step | Command / evidence | Result |
|---|---|---|
| RED | 3 specs → `/tmp/crf-c6-s4b2-red-vitest.log` | 12 failed / 110 passed (122): 9 of the 10 new tests and the 3 edited expectations (copy, inverted option test, host choices), each at the intended assertion (no quick options, so no mixed request, note or report reason; `reportAvailable` undefined). The formal–formal guard passed, as intended |
| GREEN 1 | → `/tmp/crf-c6-s4b2-green-vitest.log` | 121/122: the existing capability-display test faked a server-declared `data_only` side for two formal selections, which decision 2 now rejects. Its fixture now selects a quick row (same purpose: no differences plus the server's capture limits), and the old combination became a rejection case (start side); the original fixture is the evidence that the pre-S4b-2 code displayed such a result |
| GREEN 2 | → `/tmp/crf-c6-s4b2-green2-vitest.log` | 123/123 |
| Related / node | `AppDesignBaselines`, `QuickHistoryDeletion`, `QuickHistoryControls`, `QuickCleanupPreview` → `/tmp/crf-c6-s4b2-related-vitest.log`; `designBaselineComparison.test.js`, `quickHistoryLabels.test.js` → `/tmp/crf-c6-s4b2-node.log` | 126/126; 33/33 |
| Lint | `npm run lint` → `/tmp/crf-c6-s4b2-lint.log`, then `/tmp/crf-c6-s4b2-lint2.log` | First 3187 warnings (+2 Prettier wrapping on the new note); rewrapped → exit 0, 0 errors, 3185 (= baseline), no finding in the changed files; mixed spec 11/11 after the rewrap (`/tmp/crf-c6-s4b2-green3-vitest.log`) |
| Build | `npm run build` → `/tmp/crf-c6-s4b2-build.log` | Exit 0, no warnings, 6.40 s |
| Coverage 1 | `post1` → `/tmp/crf-c6-s4b2-post1-coverage-20261204`, run log `/tmp/crf-c6-s4b2-post1-coverage-run.log`; compare vs S4b-1 final `post5` → `/tmp/crf-c6-s4b2-cov-compare-vs-s4b1.log` | Exit 0: 66 files, 1326 tests, 122 s; nothing decreased at total or `src`. Per file, one new uncovered arm in each changed file (listed with `/tmp/crf-c6-uncovered-any.cjs`): the composable's `find(...) \|\| null` (only the inverted formal-only test reached it) and the view's dead `: []` arm in `quickSides` |
| Full suite r1 | `npm test` → `/tmp/crf-c6-s4b2-npm-test-r1-20261204.log` | **Exit 0**: node 1172/1172 (2.3 s); vitest 1326/1326 (91 s) |
| Coverage fix | `quickSides` rewritten without the dead arm; new test: unknown kinds are not offered and cannot be selected → focused coverage `/tmp/crf-c6-s4b2-focus2-coverage.log` | 124/124; the composable keeps only its 3 pre-S4b-2 uncovered arms, the view has none. The new test checks the kind allowlist; against the pre-S4b-2 filter (`kind !== 'data_only'`) it would fail, because that filter admitted unknown kinds |
| Lint / build after the fix | → `/tmp/crf-c6-s4b2-lint3.log`, `/tmp/crf-c6-s4b2-build2.log` | 0 errors, 3185 (= baseline); build exit 0, 7.39 s |
| Coverage (pre-review) | `post2` → `/tmp/crf-c6-s4b2-post2-coverage-20261204`, run log `/tmp/crf-c6-s4b2-post2-coverage-run.log`; compare vs S4b-1 final → `/tmp/crf-c6-s4b2-cov-compare2-vs-s4b1.log` | Exit 0: 66 files, 1327 tests, 137 s; nothing decreased. View branches 86/86 → 90/90; composable branches 119/122 → 126/129 (the 3 uncovered arms predate S4b-2) |
| Full suite r2 | `npm test` → `/tmp/crf-c6-s4b2-npm-test-r2-20261204.log` | **Exit 0**: node 1172/1172 (2.5 s); vitest 1327/1327 (90 s) |
| Review fix: backups | Pre-fix copies of the 7 touched files → `/tmp/crf-c6-s4b2-fix-*.bak`; fix delta → `/tmp/crf-c6-s4b2-fix-delta.diff` (487 lines) | Hashes printed before editing |
| Review fix: RED | Mixed + comparison specs → `/tmp/crf-c6-s4b2-fix-red-vitest.log` | 8 failed / 62 passed (70), each at the intended assertion: heading without `#12` (formal + quick) and `自动快照 → 自动快照` (two same-label snapshots); the three report directions at the missing reason `id`; both per-side notes (old wording); the run button text 比较留档. The route-checking mock is not RED by design: routing was already correct. A wrong route throws inside the mock, so every result assertion of that pair fails. This is reasoned, not shown by a mutation run (mutation runs were blocked earlier and not retried) |
| Review fix: GREEN | Mixed, comparison and host specs → `/tmp/crf-c6-s4b2-fix-green-vitest.log` | 128/128 |
| Review fix: lint | `npm run lint` → `/tmp/crf-c6-s4b2-fix-lint.log` | Exit 0, 0 errors, 3185 (= baseline); nothing in the changed files, the new note wrapping included |
| Review fix: related / node / build | → `/tmp/crf-c6-s4b2-fix-related-vitest.log`, `/tmp/crf-c6-s4b2-fix-node.log`, `/tmp/crf-c6-s4b2-fix-build.log` | 126/126; 33/33; build exit 0, no warnings, 5.65 s |
| Coverage (after review fixes) | `post3` → `/tmp/crf-c6-s4b2-post3-coverage-20261204`, run log `/tmp/crf-c6-s4b2-post3-coverage-run.log`; compares → `/tmp/crf-c6-s4b2-cov-compare3-vs-s4b1.log`, `/tmp/crf-c6-s4b2-cov-compare3-vs-post2.log` | Exit 0: 66 files, 1331 tests, 113 s; nothing decreased against either run. `DesignBaselineComparison.vue` 44/44 lines, 47/47 statements, 27/27 functions, 92/92 branches; `useDesignBaselineComparison.js` 163/163 lines, 197/199 statements, 42/42 functions, 128/131 branches. The 3 uncovered arms predate S4b-2: `comparisonGroups`' `if (!result) return []`, `value.result_hash \|\| ''`, `if (missingAfter)` |
| Full suite r3 | `npm test` → `/tmp/crf-c6-s4b2-npm-test-r3-20261204.log` | **Exit 0**: node 1172/1172 (3.1 s); vitest 1331/1331 (97 s) |
| Delta fix: RED | Mixed spec → `/tmp/crf-c6-s4b2-fix2-red-vitest.log` | 1 failed / 15 passed (16): the copy test at the run-button text (比较记录 instead of 比较所选记录) |
| Delta fix: GREEN / lint / build | 3 specs → `/tmp/crf-c6-s4b2-fix2-green-vitest.log`; `/tmp/crf-c6-s4b2-fix2-lint.log`; `/tmp/crf-c6-s4b2-fix2-build.log` | 128/128; 0 errors, 3185 (= baseline), nothing in the changed files; build exit 0, 6.62 s |
| Coverage (final) | `post4` → `/tmp/crf-c6-s4b2-post4-coverage-20261204`, run log `/tmp/crf-c6-s4b2-post4-coverage-run.log`; compares → `/tmp/crf-c6-s4b2-cov-compare4-vs-s4b1.log`, `/tmp/crf-c6-s4b2-cov-compare4-vs-post3.log` | Exit 0: 66 files, 1331 tests, 118 s; nothing decreased against S4b-1 final or `post3`. Per-file numbers equal `post3` (only two template strings changed) |
| Full suite r4 | `npm test` → `/tmp/crf-c6-s4b2-npm-test-r4-20261204.log` (ANSI-stripped copy `/tmp/crf-c6-s4b2-npm-test-r4-plain.log`) | **Exit 1**: node 1172/1172; vitest 1330/1331. One timeout: `DeferredResponseIdentityT5.spec.js` ("快捷新增单位：写入在途时切换表单 A→B→A…") exceeded the default 5000 ms; its stderr is only the existing `el-radio` deprecation notice |
| r4 analysis | `grep` of the spec; `git status`/`git log` of it; isolated run → `/tmp/crf-c6-s4b2-t5-isolated.log` | The spec references no comparison code and is unmodified (last commit `215a744`, an earlier editor fix). Alone it passes (file 3.08 s, tests 44% of that). It passed in r1–r3, `post1`–`post4` (15 s limit) and r5. Load-related timeout under the default limit, same class as S4b-1's r1/r2; not caused by S4b-2 |
| Full suite r5 | `npm test` → `/tmp/crf-c6-s4b2-npm-test-r5-20261204.log` | **Exit 0**: node 1172/1172 (2.6 s); vitest 1331/1331 (91 s); final code unchanged since r4 |

Final coverage (`post4`) against the S4b-1 final run (`post5`):

| Scope | Lines | Statements | Functions | Branches |
|---|---|---|---|---|
| Total, S4b-1 final | 7920/8502 (93.15%) | 9229/10305 (89.56%) | 2594/2848 (91.08%) | 7037/8495 (82.84%) |
| Total, S4b-2 final | 7931/8513 (93.16%) | 9245/10321 (89.57%) | 2603/2857 (91.11%) | 7052/8510 (82.87%) |
| `src`, S4b-1 final | 7643/8216 (93.03%) | 8890/9947 (89.37%) | 2494/2744 (90.89%) | 6841/8274 (82.68%) |
| `src`, S4b-2 final | 7654/8227 (93.04%) | 8906/9963 (89.39%) | 2503/2753 (90.92%) | 6856/8289 (82.71%) |

## Reviews

### Opus review (2026-12-04)

- **Setup:** read-only, scope S4b-2 implementation and docs. Introduced MEDIUM or higher: none.
- **No-write check:** the status before and after was identical (`/tmp/crf-c6-s4b2-prereview-status.txt` vs `/tmp/crf-c6-s4b2-postreview-status.txt`). `sha256sum -c` against `/tmp/crf-c6-s4b2-prereview-hashes.txt` differed only in the lead's two recorded edits made during the review (`/tmp/crf-c6-s4b2-lead-edit-after-prereview.txt`, verified by reversing them). The reviewer's text is kept in `/tmp/crf-c6-s4b2-review-extract.md` (sections 2–3).

Dispositions:

| Item | Disposition |
|---|---|
| L1 stale contract sentences (S4a-1 signatures and contracts, §19 rule 2) | Fixed; root `.claude/CLAUDE.md:49` updated too |
| L2 weak tests | Fixed: the disabled-report test is parametrized over quick → formal, formal → quick and protection → quick; the mock fails any request whose route does not match the kinds |
| L3 constant quick labels in the result | Fixed: `historyRecordName` / `resultNames` (decision 7) in the heading, notes and details headings; new test with two `自动快照` |
| P1 deleted selected record stays selected after a page-1 reload | Documented known limit (contract); backlog: host signals the deleted id or advances the comparison context |
| P2 auto-cleaned quick record → 404, host list not refreshed | Documented known limit; backlog with the S4c-2a refresh |
| Unrealistic quick fixture | Fixed (scheduled origin, data_only capabilities, `uncaptured` layout, constant label) |
| Copy 比较留档 / 改变留档或筛选后 | Fixed, plus the details summary (记录来源) |
| Terminology 数据快照 vs 快速记录 | Backlog to S5 (UI gloss); backend text out of scope |
| `aria-describedby` | Fixed |
| Tests Required list | Rewritten |
| Naming the spec in `frontend/.claude/CLAUDE.md` | Not adopted (S4b-1 precedent) |
| UTC label in the note | Fixed via the new wording |
| README `:321`, `:336` | Deferred to S5 |

### Opus delta check (2026-12-04)

- **Setup:** read-only. Scope: the fix-round delta (`/tmp/crf-c6-s4b2-fix-delta.diff`, checked against the seven backups) and the logs. The reviewer ran the permitted two-spec vitest command once (70/70). Introduced MEDIUM or higher: none.
- **Findings beyond the LOW items:**
  - The `resultNames` invariant was traced on every path that mutates `before`, `after`, `result` or `generation` (selection setter, rows watcher, `resetContext` via session/401/403/404/context/auth, disposal) and holds.
  - The tests have teeth per assertion (routing, naming, `aria-describedby`, copy); no vacuous assertion.
  - The docs match the code apart from the two slips below.
- **No-write check:**
  - Status identical: `/tmp/crf-c6-s4b2-delta-prereview-status.txt` vs `/tmp/crf-c6-s4b2-delta-postreview-status.txt`, 132 entries.
  - `sha256sum -c` against `/tmp/crf-c6-s4b2-delta-prereview.sha256`: all 132 match. The lead made no worktree edit during the check.
  - The only write was vitest's own result cache under the git-ignored `frontend/node_modules/.vite/vitest`.

Dispositions:

| Item | Disposition |
|---|---|
| LOW introduced: 比较记录 can read as "comparison history", 改变记录 as "edit the records" | Fixed: 比较所选记录 / 改选记录或筛选后; spec assertions and the contract copy line updated (RED first, below) |
| LOW introduced: contract P1 said "reachable for quick records with S4b-1"; §19 rule 2 pointed to the composed read API "below" | Fixed: "S4b-2 makes it reachable for quick records, which S4b-1 lets the admin delete"; "(§18 C6 S1b Read Extension; frontend rules in §18 C6 S4b-2)" |
| LOW pre-existing (C3): two formal archives with the same free-text label read identically in the heading and details headings | Recorded, not fixed: options differ by `created_at`, and the details show id and time. Backlog for S5 or a C3 follow-up |
| Optional: 留档 wording now also shown for quick records (按留档行键对应…, 留档元数据对应…, 留档列表已变化…) | Backlog to the S5 terminology pass (tests pin these strings) |

### Security review (self-review, not independent)

- S4b-2 adds no secret, token, storage, endpoint or server write.
- Record ids reach the server only through `URLSearchParams`. The path segment is one of two constants chosen by kind, and the project id is a validated safe integer.
- Server strings render through Vue text interpolation (no `v-html`). `aria-describedby` is a constant id.
- The report request and download are unchanged. The client refuses the report for quick sides, and the formal report route accepts only formal pairs (§19 rule 2).
- No Critical or other security issue found.

## Backlog

- P1: deleting a selected record from page ≥2 keeps it selected until a rerun gets 404. Fix candidates: the host signals the deleted id, or bumps the comparison context (S4c-2b already bumps it on restore success).
- P2: a quick record removed by automatic cleanup leads to a 404 reset, and the host list is not refreshed. Goes with the S4c-2a refresh.
- Terminology for S5: 数据快照 vs 快速记录, and the 留档 wording in the matching labels and in "留档列表已变化".
- Pre-existing (C3): two formal archives with the same label read identically in the heading. S5 or a C3 follow-up.
- README `:321`, `:336` (zh/en) → S5.
- Test environment (pre-existing): under full-suite load, single component tests occasionally exceed the default 5000 ms of `npm test`: `DeferredResponseIdentityT5.spec.js` in r4 here, and S4b-1's r1/r2. Changing timeouts or runner settings needs the human's confirmation, so it is reported, not changed.

## Not Run / Boundaries

- No real browser run: the component suites mount under happy-dom, so there is no live DOM, focus-order or screen-reader check. Browser acceptance stays with S4d (human-gated).
- No mutation run and no Prettier CLI (blocked earlier, not retried); lint covers Prettier through ESLint.
- No backend change, live server, 8888/systemd, real data, credential or runtime DB access; no commit, merge, push, deployment, Trellis archive or worktree removal.
- README zh/en wording is S5 work.

## Acceptance

Accepted 2026-12-04 by the lead.
- **Reviews:** an Opus review and an Opus delta check, neither finding MEDIUM or higher introduced. Every LOW and optional item is fixed or backlogged above.
- **Last fix round:** self-reviewed. It covered the delta check's two LOW items: two template strings, two spec assertions and three contract sentences.
- **Final evidence:**
  - coverage `post4`, nothing decreased;
  - `npm test` r5 green, with r4's unrelated timeout analysed above;
  - lint at baseline;
  - build clean.
- **Next:** S4c-1 (receipts and protection link, read-only).
