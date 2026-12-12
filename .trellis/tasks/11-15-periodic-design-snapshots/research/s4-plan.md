# C6 S4 Plan — Administrator History Host: Controls, Restore and Outcomes

Status: **reviewed 2026-12-04; lead decision: S4a-2 GO with the review's changes.** Later slices start only after the previous acceptance and their own preconditions below. The lead (main session) stays the sole writer and acceptance owner in `/home/decade/crf-editor-c6-s1a` on `task/periodic-design-snapshots`. No new task, no backend change, no Git lifecycle, no deployment, no real data or 8888. S4a-1 (read host) was accepted earlier (`s4a1-read-host-progress.md`); this plan covers the rest of S4.

## Inputs (anchors verified by the lead, 2026-12-04)

- **Slice rows.** `implement.md:31` (S4) and `:32` (S5: README zh/en, module docs, index, §16 pointer exception, §§17–19 sync).
- **Design.**
  - `design.md:36`: integer bytes with decimal MB labels.
  - `:42`: every 5xx or transport loss is unknown and leads to a lookup/list refresh, never an automatic reapply; only definite refusals mean "not applied".
  - `:50`: extend `DesignBaselinesView`/useApi; guard project/context/auth/active/disposal generations; clear sensitive review and pending state on deactivation, auth loss or context loss.
  - `:52`: the F9 receipt host is in S4.
  - `:58`: the second confirmation's statements, and 413 operator text.
  - `:80`: ten Project fields are replaced; id, order, owner, created/deleted and Logo path are kept.
  - `:91`: only a confirmed commit refreshes the host.
  - `:98`: the S4 verification list.
- **PRD.** C6-R7, R8, R10, AC5, AC6, AC12.
- **Contract §18** (`.trellis/spec/guides/cross-stack-contracts.md`):
  - "C6 S1b Read Extension" `:1610–1677`;
  - "C6 S3a Restore Plan and Preview" `:1731–1798`;
  - "C6 S3b-1 Expired-Proposal Retirement" `:1799–1903` (2 h margin, 5000 per call; matrix `:1853–1866`);
  - the S3b-2b apply matrix `:2074–2094`;
  - "C6 S3b-3" `:2161–2258`;
  - "C6 S4a-1 Read Host" `:2259–2295`.
- **Backend routes** (`backend/src/routers/design_baselines.py:328–494`). All are accepted and unchanged:
  - `/design-history` list, detail (`restore_receipt`) and composed comparison;
  - global GET `/api/admin/quick-history/status?limit&offset` (it carries `policy`), GET and PUT `/api/admin/quick-history/policy`;
  - per project: GET `.../quick-history/cleanup-preview`; DELETE `.../quick-history/{snapshot_id}` with `{confirm_history_loss: true}`; POST `.../{snapshot_id}/restore-preview` `{}`; POST `.../proposal-retirement` `{}`; POST `.../{snapshot_id}/restore` `{review_id, token, request_id}`; GET `.../restores?limit&before` and `.../restores/{request_id}`.
- **Server behaviour relied on.**
  - Apply checks replay before the review gate (`design_restore_apply_service.py:331/335`, `:695/699`). A new request id for a consumed review therefore gets 409 `RESTORE_REVIEW_UNUSABLE` (`:102`), even when the first request committed.
  - The quick loop starts with the background jobs unless `CRF_DISABLE_BACKGROUND_JOBS` is set (`background_jobs.py:160–171`).
- **Frontend.**
  - `DesignBaselinesView.vue` 417 lines; `useDesignBaselines.js` 365; `DesignBaselineComparison.vue` 448.
  - `useDesignBaselineComparison.js` 303: `recordOptions` drops `data_only` at `:83`; 401/403 go to `onAccessLost` at `:153–157`; formal comparison at `:206`, report at `:230`; `comparisonGroups` is exported.
  - `useApi.js`: errors carry `status`/`code` (`:99–114`); only 401 dispatches `crf:auth-expired`; transport failures carry no status; `api.clearAllCache` is at `:290`.
  - `byteSize.js` `formatBytes` is 1024-based and labelled KB/MB.
  - Admin sessions get only the admin shell (`App.vue:756`).
- **Tests.**
  - `DesignBaselinesView.spec.js`: 848 lines. It throws on unrouted GETs (`:134`), counts GETs exactly (`:640`), asserts the old copy (`:843`) and asserts no `恢复|删除快速|清理快速|保存策略` buttons (`:844`).
  - `DesignBaselineComparison.spec.js`: 721 lines; it mounts the real host at about `:697`.
- **Baseline before S4a-2** (unchanged source):
  - component suite: 62 files, 1191 passed, 91.45 s;
  - coverage: total lines 7503/8082, statements 8753/9808, functions 2490/2741, branches 6646/8072; `src` lines 7226/7796, statements 8414/9450, functions 2390/2637, branches 6450/7851 (`/tmp/crf-c6-s4a2-baseline-coverage-20261204`);
  - node:test: 1152 passed, 26 suites (`/tmp/crf-c6-s4a2-baseline-node-20261204.log`).

## Findings Before Planning

- **F-1 (pre-existing since S2; fixed first).**
  - The host alert at `DesignBaselinesView.vue:84` says "当前不会自动生成快速记录，也不提供恢复". The first half has been false since S2 started the loop by default.
  - S4a-1 had already recorded that S2/S3 must revise this copy and its test (`s4a1-read-host-progress.md:62`). S2 missed that obligation.
  - The 2026-12-02 NO-GO for policy/status/cleanup/delete UI (`post-s1b-continuation.md:43`) came before S2/S3 and is superseded by this plan.
- **F-2.** The quick-detail line `:289` ("不表示本页可执行恢复") and the F-1 replacement's "暂不提供恢复" both become false at S4c-2b.
- **F-3 (README split).** The contract defers README/operator text past S4, and `implement.md:32` writes it in S5. Accepted contract sections are not reworded for this. Task records that say "S4 (UI and README)" are corrected at S4a-2 acceptance.
- **F-4 (stale docs, review L-3).**
  - "快速记录仅供只读查看设计" (`:84`) and the S4a-1 contract's "Quick rows offer view only" (`:2271`) change at S4b-1.
  - `frontend/.claude/CLAUDE.md:70` ("comparison selection stays formal-only") changes at S4b-2.
  - `:72` ("C6/C7 producers and restore controls remain absent") is false for the C6 producer now and changes at S4a-2.

## Review Dispositions (Opus advisory approach review, 2026-12-04)

The review found no CRITICAL, 1 HIGH, 5 MEDIUM and 12 LOW findings, and recommended GO with changes for S4a-2. The lead verified each finding against the code. Verified anchors include:
- apply replay before the review gate;
- the host spec's GET throw, call counts, copy and button regex;
- `App.vue:756`, `:548`;
- `byteSize.js`, `useApi.js:106–114`, `useDesignBaselineComparison.js:153–157`;
- `design.md:80`;
- `f2-retest-progress.md:8`.

All findings are adopted where they apply:

- **H-1 (adopted; S4c-2b precondition).**
  - One request id per review, minted at the first confirm. Every attempt for that review reuses the identical body and path.
  - A new id comes only with a new review.
  - While a request is pending or unknown, the normal confirm and "预览恢复" are disabled for that project.
  - A refusal received after an earlier unknown attempt never reads as "not applied".
  - A mutation probe that regenerates the id must fail a test.
- **M-1 (adopted for S4a-2: loading model (a)).**
  - The F-1 replacement is a static, truthful sentence.
  - The global card fetches only when the admin expands it, and its content is not rendered while collapsed.
  - The cleanup preview loads only through an explicit "读取清理预估" button. This also avoids decoding the latest payload on every project switch (contract `:1637`).
  - Existing host tests change only at the `:843` copy assertion. `:844`'s regex and the GET counts stay valid, because nothing new is fetched or rendered until it is requested.
- **M-2 (adopted; S4c-2b precondition).** A closed outcome table:
  - **Success:** a 200 whose `request_id`, `target.id` and `detail.review_id` all match.
  - **Not applied** (exactly these):
    - codeless 401, 403, project 404 and 422 control refusal;
    - 413 `BASELINE_LIMIT_EXCEEDED`;
    - `RESTORE_REVIEW_NOT_FOUND`, `RESTORE_REVIEW_STALE`, `RESTORE_PROPOSAL_LIMIT_EXCEEDED`, `RESTORE_PLAN_INVALID`;
    - `RESTORE_REVIEW_UNUSABLE` and `BASELINE_BUSY`, only on the first attempt of a review.
  - **Unknown:** everything else. That includes:
    - a mismatched 200;
    - `RESTORE_REQUEST_CONFLICT`, which also refreshes the receipts;
    - any 5xx (507 included), transport loss or an unreadable response;
    - any unlisted code.
  - A lookup 404 counts as "not committed" only with code `RESTORE_REQUEST_NOT_FOUND`.
- **M-3 (adopted; S4c-2b precondition).** The unknown state is sticky:
  - only a lookup 200 or a coded `RESTORE_REQUEST_NOT_FOUND` resolves it;
  - new previews for that project stay blocked until then, or until the lifetime clears the state;
  - the server's 404 text is shown as is.
- **M-4 (adopted).**
  - (a) is required before S4b-1 (deletion assertion points, listed below).
  - (b)–(d) are required before S4c: late or automatic retirement, cleared-memory discovery, review cancel.
- **M-5 (adopted; S4d precondition).**
  - Disposable credentials for one admin and one ordinary owner are requested together.
  - The journey also checks that the old page's input stays intact, and that a reload carrying `resulting_revision` saves normally.
- **L-1 to L-12 (adopted).** Folded into the slices below.
  - L-1: collapsed preview groups with per-instance anchors.
  - L-2: existing test edits listed per slice.
  - L-3: F-4.
  - L-4: F-1.
  - L-5: exact bytes plus decimal MB.
  - L-6: complete status and cleanup fields.
  - L-7: policy unknown handling.
  - L-8: refusal lists.
  - L-9: confirmation wording and success reloads.
  - L-10: neutral busy text.
  - L-11: an access-lost path.
  - L-12: token hygiene.
- **Optional items.**
  - Adopted:
    - split S4c-2 into 2a and 2b;
    - keep token code out of the receipt code;
    - an app-level ordinary-user negative for `/api/admin/quick-history`;
    - `status.policy` as the single display source;
    - no host reads while an apply is in flight;
    - "返回审阅" as the default focus, with no Enter-to-confirm.
  - Contract sections are not reworded for F-3.
- **Decisions after review.**
  - **D-1:** the order holds; S4c-2 is split.
  - **D-2:** agreed; the card is labelled as global.
  - **D-3:** holds, together with H-1, M-2 and M-3.
  - **D-4:** holds. Corrected rationale: in the admin shell only editor tabs use `cachedGet`, so this is a defensive, harmless clear. IMPLEMENT:5's "global-cache clearing" refers to host OS caches (`f2-retest-progress.md:8`).
  - **D-5: dropped.** After a coded lookup 404 the only path is a new preview. A new preview supersedes the old review on the server, so a late original request fails at the review gate. This is simpler, and the token is held for less time.
  - **D-6:** holds. If S4d is not authorized, C6-AC12's browser half is recorded as unproven.
  - **D-7, D-8:** hold. D-8 groups are collapsed on purpose.

## Slices

Each slice needs:
- the previous slice's acceptance;
- RED-first test records;
- the verification under "Shared Rules";
- a main diff and security review;
- an Opus delta review (advisory);
- its own contract subsection under §18;
- frontend module docs and `.claude/index.json` updated for new files.

### S4a-2 — Truthful copy, global status and policy, cleanup preview (GO 2026-12-04)

- **Files.**
  - New `frontend/src/composables/quickHistoryLabels.js`: pure, frozen code labels with fallbacks, exact-byte and decimal-MB formatting, and the policy body builder.
  - New `frontend/src/composables/useQuickHistoryControls.js`:
    - `useQuickHistoryStatus(active, onAccessLost)`: status pages, policy edit/save/re-read;
    - `useQuickCleanupPreview(active, projectId, onAccessLost)`.
  - New `frontend/src/components/QuickHistoryControls.vue` (global card) and `frontend/src/components/QuickCleanupPreview.vue` (per project).
  - `DesignBaselinesView.vue`: the F-1 copy; mounting both components; their access-lost events clear the project.
- **F-1 copy** (static, needs no fetch). It says:
  - quick records are produced by the server's background automatic-snapshot task, about every 5 minutes when background tasks are enabled;
  - they hold design data only;
  - this page shows them read-only and does not yet offer restore;
  - the live state is in the global card.

  The formal-pair, exchange-file and manual-archive sentences stay.
- **Global card.**
  - It is collapsed by default, with no request and no content rendered. Expanding it requests one GET status (`limit=20&offset=0`).
  - It shows:
    - the live-loop line (`automatic_capture_available`: running or not running, and that a stopped loop captures nothing);
    - the round line: "尚无轮次记录" for an unrecorded round, otherwise the label and UTC time, noting that a recorded row is not proof of success;
    - the policy summary taken from `status.policy`.
  - **Per-project table**, 20 per page:
    - name and lifecycle;
    - `recorded`;
    - capture label with `checked_at` and `last_captured_at`;
    - `last_capture_seq`;
    - cleanup label and reason (fixed labels, with an "其他（代码）" fallback);
    - `active_pins`;
    - per-origin count, stored and expanded bytes, and past-age count ("不适用" when null).
    - Null fields read "无记录", never success.
  - **Policy edit** opens from `status.policy`:
    - age: switch plus days (1..2^53−1);
    - size: switch plus integer bytes (1..2^53−1), with exact bytes and a decimal MB label;
    - the interval is read-only at 300 s;
    - enabled size requires bytes.
  - **Saving.**
    - Saving PUTs the complete body, with one PUT in flight.
    - 200: replace the displayed policy with the response and close the form.
    - 422: keep the input and show the server's text.
    - Any 5xx or transport loss:
      - keep the input;
      - read "结果未确认";
      - run one automatic GET policy, shown separately as "服务器当前读取到的策略" without overwriting the form;
      - never send a second PUT.
    - The copy also says:
      - a running loop applies the policy from its next round;
      - a stopped loop applies nothing;
      - with concurrent saves the last writer wins.
  - **Errors.** 401/403 reset the card and emit `access-lost`. Late results are discarded after collapse, deactivation, a session change or disposal.
- **Cleanup preview.**
  - Visible with a selected project. "读取清理预估" sends one GET; "重新读取" repeats it explicitly.
  - It shows:
    - `evaluated_at`, `lifecycle`;
    - `automatic_cleanup_available`;
    - `exclusion_reason`: disabled means the policy is off and there are no candidates; unowned means automatic cleanup is excluded;
    - `latest_scheduled` with its verification;
    - the projected status and reason;
    - `limits_unmet` ("不适用" for a null rule, otherwise met or unmet);
    - origins;
    - `full_plan` and `next_batch` (count, bytes, sequence range, partial);
    - `scheduled_bytes_after_plan` and `scheduled_bytes_after_batch`.
  - The copy says it is a hypothetical projection that executes nothing.
  - Refusals:
    - 404 reads that the project is missing or recycled;
    - 409 `BASELINE_BUSY` is neutral: project history is busy, read again later;
    - other coded errors show their text;
    - 401/403 reset and emit `access-lost`;
    - project A→B→A, deactivation or a session change discards late results.
- **Tests (RED first).**
  - New `frontend/tests/quickHistoryLabels.test.js` (node):
    - frozen labels and their fallbacks;
    - exact-byte and decimal-MB formatting;
    - "不适用" and "无记录";
    - the complete policy body.
  - New `frontend/tests/component/QuickHistoryControls.spec.js`:
    - collapsed means no GET and no buttons;
    - expanding loads and renders the nullable and unrecorded status;
    - paging;
    - policy edit, and save success / 422 / 5xx / transport (exactly one PUT, one re-GET with the form kept);
    - double click;
    - 401/403;
    - late results after collapse, deactivation and session change;
    - cleanup projection and exclusions;
    - cleanup busy and 404;
    - cleanup across project A→B→A;
    - no storage writes;
    - a host mount showing the new copy, both components and no extra GET.
  - `DesignBaselinesView.spec.js`: only the `:843` copy assertion changes.
  - `AppDesignBaselines.spec.js`: an ordinary user never requests `/api/admin/quick-history`.
- **Docs.**
  - A contract subsection "C6 S4a-2 Status, Policy and Cleanup-Preview Host", plus one pointer line on the S4a-1 producer caveat.
  - `frontend/.claude/CLAUDE.md:72`.
  - `.claude/index.json`.

### S4b-1 — Explicit quick deletion

- **Action and request.**
  - Quick rows of either origin get "删除记录" with an `ElMessageBox` confirmation. Its text says:
    - the payload is removed permanently and can no longer be viewed, compared or restored;
    - a protection's receipt remains;
    - sequence numbers are never reused;
    - a record under an active review cannot be deleted.
  - The URL is bound before the confirmation, and the scope is rechecked after it, as in the formal delete.
  - The body is `{confirm_history_loss: true}`.
- **Outcomes.**
  - 200: identity checked against the row, the record's open detail closed, and one refresh.
  - 409, 404, any 5xx or transport loss: exactly one refresh, and the DELETE is never repeated.
- **Tests (M-4 a).**
  - cancel sends nothing;
  - the exact URL and body;
  - a confirmation resolving after a project switch, deactivation or auth change sends no DELETE;
  - a 200 with mismatched identity;
  - 409, 404, 5xx and transport loss each give one refresh and one DELETE;
  - 401/403;
  - the open detail closes;
  - a double click.
- **Edits.**
  - `DesignBaselinesView.spec.js:610` (title), `:630–631` (quick-row buttons) and `:844` (regex intent).
  - The F-1 copy's "仅供只读查看" (F-4).

### S4b-2 — Mixed comparison

- `recordOptions` admits `data_only` rows.
- A pair with a quick side queries `/design-history/comparison`. The Word report is disabled for such pairs, with the reason given. Quick sides disclose automatic-only layout and no originals, Logo or attachments (C6-AC5).
- Formal–formal pairs keep `/design-baselines/comparison` and the report unchanged.
- **Edits.**
  - The `DesignBaselineComparison.spec.js:324–330` assertion is inverted.
  - The host spec `:639` (formal-only choices).
  - `DesignBaselineComparison.vue:90` copy ("仅可选择当前正式留档").
  - `frontend/.claude/CLAUDE.md:70`.
- **Tests.** New `tests/component/DesignBaselineMixedComparison.spec.js`.

### S4c-1 — Receipts and protection link (read-only)

- **Files.** New `useQuickRestoreReceipts.js` and `QuickRestoreReceipts.vue`. This code never holds a review token.
- **List.** Keyset paging through `next_before`, with `total`. Items show `committed_at`, actor, target origin and short hash (linked to its row when present), protection retained or deleted, retired proposals, and the short `resulting_revision`.
- **Protection link.** A protection detail's `restore_receipt` links to its receipt.
- **Busy.** 409 reads that project history is busy (an apply or a deletion); refresh later.
- **Errors.** 401/403 go through access-lost.
- **Tests.** Paging, `retained` false, the link, busy, 401/403, late results.

### S4c-2a — Restore preview and expired-proposal retirement (no apply)

- **Files.** New `useQuickRestoreReview.js` and `QuickRestoreReviewDialog.vue`.
- **Preview.**
  - "预览恢复" on quick rows of either origin sends POST `{}`. `project_id` and `target.id` are checked before display.
  - The token is stripped from the stored preview object and kept in a non-reactive closure. It never appears in the DOM, logs, URLs or storage. A test serializes the exposed state and checks that the token is absent.
- **The dialog** (collapsed form groups with per-instance anchors, through `comparisonGroups`) shows:
  - the target;
  - nine table counts;
  - the rebound keys;
  - the retirement count;
  - five exclusions;
  - the duplicate-name advisory;
  - "约 10 分钟内有效，以服务器为准".
- **Clearing.** Cancel, project change, deactivation, auth/session change and disposal clear the review. A new preview replaces it.
- **Preview refusals.**
  - 413 `RESTORE_PROPOSAL_LIMIT_EXCEEDED` opens the retirement step.
  - 413 `COMPARISON_LIMIT_EXCEEDED`: cannot be confirmed; there is no force path.
  - 404 `QUICK_SNAPSHOT_NOT_FOUND` refreshes the list, because the record may have been cleaned up.
  - The codeless project 404 shows a project message.
  - Cannot restore: 413 `SNAPSHOT_LIMIT_EXCEEDED`, 422 `RESTORE_PLAN_INVALID`, 422 `SNAPSHOT_INVALID`, 409 `SNAPSHOT_SCHEMA_UNSUPPORTED`, 500 `RESTORE_SCHEMA_UNSUPPORTED` and 500 `BASELINE_INTEGRITY_FAILED`.
  - Preview again later, explicitly: 409 `RESTORE_REVIEW_STALE`, `BASELINE_BUSY` and `RESTORE_REVIEW_LIMIT_EXCEEDED`.
  - 500 `RESTORE_REVIEW_FAILED`, the generic 500 and transport loss: no token was issued; preview again explicitly.
- **Retirement step.**
  - The confirmation says rejection is terminal, audited, limited to proposals expired more than 2 h, and at most 5000 per run.
  - The result shows `{retired, remaining, proposal_count}`, with 5001 reading "超过 5000".
  - When `remaining` is 0 and `proposal_count` is over 5000, it says restore stays blocked, because the rest are unexpired or expired less than 2 h ago.
  - 409, 404, `PROPOSAL_RETIREMENT_FAILED` and transport loss show their meaning. Running it again is explicit, and it never runs automatically.
- **Tests (M-4 b, d).**
  - token hygiene;
  - review cancel sends no request;
  - retirement cancel and a late confirmation send nothing;
  - retirement never runs automatically;
  - each refusal class;
  - lifetime races.

### S4c-2b — Second confirmation, apply and outcomes

- **The confirmation dialog** ("返回审阅" has default focus; Enter does not confirm) states:
  - the whole design is replaced by the reviewed target, including the ten Project fields (name, protocol, sponsor and others);
  - a protection snapshot of the current design is stored first and is excluded from automatic cleanup;
  - id, list position, Logo, files, owner and lifecycle are kept;
  - browser-local layout and drafts are neither captured nor restored;
  - exactly N proposals are retired;
  - other browsers keep their input but must reload before saving;
  - no retention cleanup runs.
- **H-1.**
  - One request id per review, from `crypto.getRandomValues`, minted at the first confirm.
  - A repeat uses the identical body and path.
  - While a request is pending or unknown, confirm and "预览恢复" are disabled.
  - No host reads run while an apply is in flight.
- **M-2 outcome table** as above.
  - Success:
    - clear the review and pending state;
    - `api.clearAllCache()`;
    - reload history page 1, the receipts, the project selector (the name may change) and the status card if it is open;
    - bump the comparison context.
  - Not applied: a stale, unusable or not-found review needs a new preview; first-attempt busy keeps the review for an explicit re-confirmation with the same id.
- **M-3 unknown state.**
  - One automatic lookup and a receipt refresh (reads only).
  - A lookup 200 means success.
  - A coded `RESTORE_REQUEST_NOT_FOUND` shows the server's text and offers only "重新预览".
  - Busy, an uncoded 404, a 5xx or transport loss leave it unknown, with "查询恢复结果".
  - There is never an automatic POST.
- **Lifetime.** Deactivation, auth loss, a project change and disposal clear the state. S4c-1's list rediscovers the outcome.
- F-2 is fixed here.
- **Tests (M-4 c).**
  - every outcome class;
  - a mismatched 200;
  - `RESTORE_REQUEST_CONFLICT`;
  - an unknown outcome, then deactivate/reactivate or project A→B→A, after which the receipt list shows the receipt with a POST count of 1;
  - A→B→A through a protection (re-repair);
  - a double click;
  - a mutation probe that regenerates the id must fail a test.
- **Targeted mutation probes.**
  - a 5xx treated as "not applied";
  - an automatic POST after a 404;
  - the token rendered;
  - no cache clear on success;
  - a reset on failure;
  - the id regenerated.

### S4d — Live-browser acceptance (human-gated)

- **Setup.** An isolated throwaway backend database, the Vite dev server and headless Chrome. Disposable credentials for one admin and one ordinary owner need the human's formal AskUserQuestion confirmation first. No 8888, systemd or real data.
- **Journey.**
  - policy save, cleanup preview and a deletion;
  - restore A→B→A through a protection, and the receipts;
  - an old owner page: its save is refused after the restore, its input stays intact, and a reload carrying `resulting_revision` saves normally.
- **If not authorized,** this is recorded as not run, and C6-AC12's browser half as unproven.

## Shared Rules

- **Backend.** No backend, API or schema change. A gap stops the slice and returns to this plan.
- **Requests and storage.**
  - All requests go through `api`.
  - No C6 state goes into localStorage or sessionStorage.
  - Review tokens stay in non-reactive closures only.
- **Scope guards.**
  - As in `useDesignBaselines`: `active`, a per-project lifetime, the session generation and per-stream tickets.
  - Late results are discarded.
  - 401/403 clear sensitive state and reach the host through `access-lost`, because a 403 does not fire `crf:auth-expired`.
- **Truthful copy.** Null reads "无记录"; a 5xx is never read as success or rollback; quick records never claim originals, widths or Logo. Quota-related numbers show exact bytes with a decimal MB label; the existing row sizes keep `formatBytes`.
- **File organization.** Files stay under about 800 lines, and new behaviour goes into new spec files. Existing helpers are reused.
- **Out of scope.** No new dependency or runner, and no Git lifecycle.
- **Verification per slice.**
  - RED counts.
  - Focused specs.
  - `npm test`.
  - Full component coverage with the S4a-1 flags, against the baseline above: comparable, nondecreasing, at least 80%.
  - `npm run lint`, with 0 errors on changed files.
  - `npm run build`.
  - Backend suites are not rerun, because no backend file changes.

## Board

- [x] Opus advisory approach review (2026-12-04): no CRITICAL, 1 HIGH, 5 MEDIUM, 12 LOW; all verified and dispositioned above; D-5 dropped. Lead decision: S4a-2 GO.
- [x] S4a-2 (truthful copy, status, policy, cleanup preview; F-1). Accepted 2026-12-04 after four Opus checks (the last found no MEDIUM+ introduced); evidence, dispositions and backlog in `research/s4a2-progress.md`.
- [x] S4b-1 (explicit quick deletion; M-4 a). Accepted 2026-12-04 after an Opus review and an Opus delta check (neither found MEDIUM+ introduced; the last fix round is self-reviewed); evidence, dispositions and backlog in `research/s4b1-progress.md`.
- [x] S4b-2 (mixed comparison). Accepted 2026-12-04 after an Opus review and an Opus delta check (neither found MEDIUM+ introduced; the last fix round is self-reviewed); evidence, dispositions and backlog in `research/s4b2-progress.md`.
- [x] S4c-1 (receipts and protection link). Accepted 2026-12-05 after an Opus review (1 MEDIUM wording defect and 3 LOW introduced, all fixed) and an Opus delta check (no MEDIUM+ introduced; its 2 LOW and 2 optional items fixed or adopted; the last fix round is self-reviewed); evidence, dispositions and backlog in `research/s4c1-progress.md`.
- [x] S4c-2a (preview and retirement; M-4 b, d; L-8, L-12). Accepted 2026-12-05 after an Opus review (1 MEDIUM and 3 LOW introduced, all fixed) and an Opus delta check (no MEDIUM+ introduced; its 3 doc and bookkeeping LOW points fixed, 1 pre-existing LOW scroll-lock race recorded as a known limit, 2 optional items adopted; the last fix round is self-reviewed); evidence, dispositions and backlog in `research/s4c2a-progress.md`.
- [x] S4c-2b (confirmation, apply, outcomes; H-1, M-2, M-3, M-4 c; F-2). Accepted 2026-12-05 after an Opus review (no MEDIUM+; 3 LOW introduced, all fixed; the optional result-handling hardening implemented) and an Opus delta check (no MEDIUM+ introduced; its 3 LOW and 1 earlier LOW fixed; the optional points fixed, documented or backlogged; the post-delta round is self-reviewed); evidence, dispositions and backlog in `research/s4c2b-progress.md`.
- [x] S4d (live browser; admin + owner credentials). Accepted 2026-12-05 after a human-authorized walk on a /tmp throwaway backend (serving the built `dist`, not the Vite dev server) and an Opus evidence check (no CRITICAL or HIGH; its 2 MEDIUM and 6 LOW were wording and evidence-basis fixes, all applied; the revision is self-reviewed). C6-AC12's browser half is proven for the walked paths: the pre-restore designer save and undo, the identity-gated profile save, and a reload carrying `resulting_revision`. The old-ID, queued or in-flight, additive-exemption and other management-writer paths rest on the automated suites. Evidence, dispositions and cleanup in `research/s4d-progress.md`.
- [ ] Task records synchronized at each acceptance (F-3 wording at S4a-2). S4a-2: board, `task.json` description (F-3 wording: S4 is UI only, README in S5) and session log done 2026-12-04.
