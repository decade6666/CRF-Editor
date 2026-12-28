# C8 Dependency Update — C7 Accepted-Limits Handoff

## 1. Current Authority / Source Snapshot — 2026-12-17

The human supplied the archived C7 follow-up `c8-handoff.md` and `verification.md`, then requested continuation after main proposed updating C8 dependency/regression planning before implementation approval. This authorizes the present task-document update, not product implementation, C7 repair, live operations, Git merge/commit/push or cleanup. Existing controlled-rollback first-release scope remains settled; do not re-ask or add offline disaster recovery.

Main checked both complete records, archived task metadata, latest Git history and source differences. Canonical sources in the MAIN checkout at `e32c466`:

- `.trellis/tasks/archive/2026-12/12-16-c7-followups/c8-handoff.md`
- `.trellis/tasks/archive/2026-12/12-16-c7-followups/verification.md`
- archived task `task.json#meta.closure`
- `.trellis/spec/guides/cross-stack-contracts.md` §20 handoff-limit addition.

C7 product commit `6d733ba` is integrated in main; current main `e32c466`. Planning worktree `/home/decade/crf-editor-c8`, branch `task/system-backup-recovery`, still has HEAD `3662170` plus only this session's uncommitted task/parent planning artifacts. Main's unrelated Trellis migration remains untouched. No branch synchronization/merge has occurred. The new archived paths are not yet present in the old planning branch; do not insert nonexistent paths into its context manifests or pretend its source is current. This local note is the curated context until a current-source execution worktree is explicitly approved.

Recommended future execution preparation: create a NEW dedicated worktree/branch from approved main `e32c466` (recheck main/ownership first), carry ONLY enumerated C8 planning artifacts, reconcile parent metadata semantically with the new main parent (never overwrite its C7 closeout entries), and retain the old planning tree. Proposed paths: `/home/decade/crf-editor-c8-exec`, `task/system-backup-recovery-exec`. No commit/merge/stash/reset/cleanup is needed or implied. Creating/preparing it is part of future explicit implementation approval, not done now.

## 2. Dependency Decision, Not a Technical PASS

The archived handoff records explicit human acceptance of the current C7 state for C8 with disclosed limits. Preserve that dependency acceptance; do not continue demanding another unapproved C7 repair or repeat the already settled first-release choice. C7's actual technical status remains BLOCKED, not PASS:

- Final backend tests exit0: 4938 passed /32 skipped. Total 20032/21441=93.428478%; src19847/21222=93.520875%.
- These exceed original pre-C7/fresh prechange floors and80%, but immediate pre-product references were19971/21358=93.505946% and19786/21139=93.599508%: C7 nondecrease remains FAIL. Do not substitute the older lower floor.
- Final frontend npm test exit0:1284node+1750components. Coverage exit0 on87imported files only: lines9732/10329, statements11402/12573, functions3059/3323, branches8902/10472; not all-source evidence. The T5 single-case15000ms budget was explicitly accepted in C7, not a global timeout or root-cause/performance fix; C8 neither reverts nor enlarges it silently.
- Bandit1.9.4 exit1WITH FINDINGS:48MEDIUM30LOW/noHIGH/0scanerrors;78fingerprints unchanged. No clean-scan or every-finding acceptance claim.
- Final changed-source fresh independent T/two final audits NOT RUN after the repair-budget stop. Older independent passes do not accept later changes.
- Narrow real browser13PASS on zero-active-project sets and synthetic writable sink; native picker/C5-wide/Word/WPS/macOS/scale/power-cut/C8 recovery still unaccepted.
- Confirmed stale comparison response still publishes under departed set/project context. C7 repair budgets remain exhausted; this task must isolate C8, not silently fix that C7 defect.

C8's gates now separate (a) ACCEPTED limited dependency handoff, (b) current-source preparation and independent restore-source verification, and (c) explicit C8 implementation/test approvals. No inherited coverage waiver: measure the exact immediate pre-C8 source baseline on the approved execution revision and require C8 >=80% and no decrease against that baseline, retaining C7's older failure as debt. The above values are handoff evidence, not new tests run by this session.

## 3. Source Delta Checked by Main

No new business schema, wire DTO, manifest/member version or sealed member hash format in the follow-up. Compatible C8 contracts remain usable without a format migration.

- `system_backup_storage.py`: regular/no-follow/multilink precheck, nonblocking safe open, new bounded read helper with size/identity recheck. Preserve the stronger checks; this helper alone is NOT selected-source manifest/member/hash verification. Use bounded bytes only for bounded metadata, streaming for multi-GiB DB/files.
- `system_backup_service.py`: published manifest uses bounded safe read; reconciliation hashes/counts canonical verified manifest bytes rather than reopening unsafe paths. C8 startup must still intercept BEFORE this ordinary C7 reconciliation/bootstrap.
- `system_backup_control.py`: positive_tombstone_residuals read added; no schema change.
- `system_backup_admin.py`: status accepts uncataloged active/failed/interrupted run set IDs without fabricating a usable descriptor; positive/pending residuals counted separately and once; unmeasurable remnants flagged as a known lower bound. ZIP64 streaming wrapper changes transport headers only, not sealed members.
- `SystemBackupsPanel.vue`/`useSystemBackups.js`: row/pending target guards, explicit warning/outcome/refusal/no-op handling, matching removal cancellation/context clearing, picker-before-await remain. The compare callback still has only panel/session post-await protection, as the archived real-Vue repro demonstrated. No C8 authorization may derive from that comparison state.

These were narrow dependency-delta reads, not a new whole-source security review or runtime reproduction. No code was written or executed by this update.

## 4. Mandatory C8 Isolation / Regression Additions

A/C (control and source verification):

1. Restore preview accepts only its closed local selector; resolve an actual usable complete catalog descriptor and expected sealed manifest hash under the C8 source pin/lease. Uncataloged run set_id, active/publishing/failed/interrupted status or a UI label is not a source. Recheck catalog/source/hash at publication, confirmation/admission and staging.
2. Keep pure reader + independent isolated candidate DB integrity/FK/schema/reference/compatibility checks. A C7 comparison result/hash, cleanup/policy preview, ZIP wrapper hash or displayed status is never restore authority.
3. Preserve FIFO/symlink/multilink/oversize/refusal and canonical manifest semantics in source/protection reads. Do not whole-read an8GiB DB through the metadata helper.
4. Space admission uses actual free bytes per device plus the approved current/target H2 reserve/peak formula. Unknown residual measurement is not measured0 or reclaimable space; do not subtract tombstones or auto-delete to fit. Keep independent recovery/protection accounting without double counting pins.
5. C8 consumes local sealed directories, not downloaded/uploaded ZIP archives. No new ZIP recovery/import feature or native picker requirement is introduced by ZIP64 transport changes.

E (dedicated recovery UI/API):

6. Own a recovery-source selection generation independent of C7 comparison/panel lifetime. Freeze kind/set_id/expected_manifest identity plus uninterrupted selection/auth/activation/lifetime at request start. Source A→B→A invalidates A's old preview/error/busy completion, even if batching or equal IDs collapse ordinary watchers. Every await rechecks ownership before installing a review or sending confirmation.
7. A source set change, deletion, deactivation/logout/disposal or new review invalidates old review/one-time token; display an explicitly bound full-system source identity. Project comparison changes must never relabel the whole-system target or supply its review hash. Do not import/call `compare` or consume `comparison.value.result_hash` as C8 authority.
8. Handler checks protect keyboard/programmatic/pending actions, not only disabled buttons. Confirmation payload/source must match the independently issued C8 review and current source context. A stale C7 comparison callback cannot enable restore, replace a review or revive a token.
9. Only literal closed C8 code/status pairs mean definite refusal. Unknown/malformed/5xx/lost response remains unknown; one confirm POST, authorized durable GET outcome, no retry or automatic second restore. C7 deletion/no-op success classification is not restoration classification.

F/main verification:

10. Delayed preview/confirm/lookup tests: sourceA→B, A→B→A, source deletion, project-comparison changes, new review, deactivation, session rotation and old errors/finally after newer work. Assert no stale review/authority and no duplicate POST; verify independently bound real API responses, not permanently mocked hashes.
11. Keep C7 new regression surfaces for nonregular manifests, failed/uncataloged status, residual unknown/lower-bound, ZIP64 streamed wrapper/member integrity, row/pending/picker-before-await, removal/outcome warnings. Any acceptance test that intentionally observes the accepted old C7 comparison defect is a separately labeled diagnostic, not weakened to pass or silently repaired here.
12. Record fresh pre-C8 exact backend/frontend baseline/current ratios and source scope on the new execution revision; no replacement with pre-C7 floors. Final full suites, frozen-source independent T, local actual-diff/security review and isolated C8 crash/browser evidence remain required, not inherited from C7's partial checks.

## 5. Planned Authorization / Stop

Present the unchanged controlled-rollback scope and this delta as one bounded implementation-approval request. Proposed native implementers Sonnet, <=2 disjoint writers only when dependency-ready, main-owned integration, fresh independent tests, agy-first safe abstraction review where strict permission/privacy permits and local Fable fallback for private-source review. Initial implementation plus maximum2consolidated repair rounds; the global per-issue two-failure checkpoint stops earlier. Never reset C7 counters.

Formally confirm disposable credentials/services/crash-recovery fixture operations before generating any. Only task-owned isolated new resources; no real config/DB/credentials/8888/systemd. Explicit implementation may cover its internal fixture stage/switch/cleanup lifecycle, NOT unknown historical evidence/runtime/worktree deletion. Commit/local merge/push/archive/deployment/branch or worktree removal remain separate.

Current update: task/parent documents only. No product tests, coverage/build, service/credential creation, restore, Git merge/commit or cleanup. Task remains planning until an actual implementation approval.

Planning validation: final7document-delta assertions and both current context pointers PASS; official C8 context validation (implement7/check7entries) and parent task validation PASS; tracked git diff --check PASS, original final command exit0. Source-spec injection-size warnings remain, not patched. The first document checker exited1because its exact English phrase did not match an equivalent existing no-PASS sentence; corrected only the caller predicate, no product/test/threshold change, final rerun passed. All code tests/coverage/build remain NOT RUN. Main and planning HEADs remain e32c466/3662170 respectively.
