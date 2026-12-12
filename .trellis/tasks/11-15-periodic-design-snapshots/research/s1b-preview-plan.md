# C6 S1b-2 — Pure Cleanup Preview / Approach Review

## Authority / Current State

Existing task `11-15-periodic-design-snapshots` remains in_progress in `/home/decade/crf-editor-c6-s1a`, branch `task/periodic-design-snapshots`, base/main `ef40884`. Main is the only writer. The human's existing review-gated C6 continuation covers bounded S1b work after Fable review; a peer cannot add permission. Do not create/start another task or worktree. [s1b-read-progress.md](./s1b-read-progress.md) records accepted S1b-1: original actual-code review18a819e5, delta reviewda1b1927 closing L1, full3325/1default-skip plus final focused101/131warnings/36.06s and nondecreasing appended coverage. Fable's review was static; its stale no-post-format-test observation was corrected by main's actual final log/source bindings.

**Current phase is RED-first S1b-2 implementation under main's accepted bounded approach below.** Fable's actual source-plan review supports narrow GO after A1–A4 are recorded; main accepts them within the existing human review-gated S1b scope. No preview implementation/test result is implied by this entry. S1b-3 real policy save still needs separate entry review.

The single WSL diagnostic is still STOP at +5.120219s. No rerun, clock/threshold/storage/export rewrite, qualifying pre-S2 evidence or S2 start permission. No producer/job, actual cleanup/deletion/VACUUM, pin creation/consumption, restore, frontend, real config/DB/credentials/service/8888 access, large-evidence operations, dependencies/runners/CI, Git lifecycle or deployment. A readonly preview is not a deletion authorization or a reusable execution token.

## 1. Scope / Trigger

Add a current-admin project-scoped GET that explains retention statistics, exclusions, the complete proposed automatic plan and its bounded next batch. It never executes that plan or writes progress. Reuse accepted file-only policy/defaults and immutable quick storage; do not modify the seven S1a production files/four measurement tools, old C2/C3 handlers, RWG inventory or C11 estimates.

Source checked for this plan: `design.md:24–42`, `implement.md:27–28`, accepted D4 in `s1b-plan.md:59–68`; reader `age_cutoff`/decode/status; existing `archive_scope`/closed query; `AdminArchiveScope.authorize`; S1a `take_deletion_batch` and `snapshot_pin` predicate. These are source observations, not runtime proof of the new preview.

## 2. Proposed Signatures / Exclusive Ownership

- Append GET `/api/admin/projects/{project_id}/quick-history/cleanup-preview` to existing `routers/design_baselines.py`, using `archive_scope` first and `_history_query(request, set())`. No body/query overrides or policy writes; no new router module/registration. All handled responses use existing no-store/error translation.
- Add `design_quick_reader.cleanup_preview(scope)`: under the already-authorized physical read snapshot, read lifecycle/owner existence, project-scoped metadata and active pin IDs. Only load the maximum-sequence scheduled payload when verification is required. One naive UTC evaluation time/cutoff per request.
- New pure `services/design_quick_retention.py`: small frozen metadata values and `plan_quick_retention(...)`. It accepts trusted metadata with a SQL-derived past_age boolean, policy, lifecycle, pinned IDs and the latest-anchor verification result; no Session/files/clock/config reads or mutation. This avoids a circular import: the reader calls existing `age_cutoff` and `_decode`, while the pure planner does not import the reader.
- Reuse `QuickDeletionCandidate` plus `take_deletion_batch`; never call/import `delete_quick_snapshots` or insert helpers from the preview path. The reuse preserves frozen500-row/64MiB stored-byte, oldest-prefix/no-skip behavior.
- Extend `schemas/design_quick_history.py` with closed preview DTOs; no persistent schema/config/worker changes. New tests: `test_design_quick_retention.py` (unit) and `test_design_quick_cleanup_preview_api.py` (integration). Existing synthetic fixtures may be imported by name; old tests remain unchanged.
- Main owns these files and necessary docs/task/spec updates. Fable remains read-only; no worker dispatch, commit or concurrent writer.

## 3. Proposed Response / Planner Contract

Response fields (accepted minimal B1–B4 shape):

- `project_id`, `evaluated_at` (microsecond UTC Z), `lifecycle` (`active|unowned`), `policy` (existing readonly policy view), `automatic_cleanup_available=false`.
- `origins`: reuse `QuickOriginTotals`, including all scheduled/protection count/stored/expanded/past-age statistics. Disabled age is null; enabled underflow cutoff gives0. These statistics are not deletion eligibility. Statistics and planner both use the same metadata SQL past_age boolean with one typed cutoff, not competing Python time comparisons.
- `latest_scheduled`: null if no scheduled row; otherwise `{id,capture_seq,verification: not_checked|valid|unusable}`. No verified claim when disabled/lifecycle-excluded work skips decode. A newer protection row never becomes the anchor.
- `exclusion_reason`: null, `disabled` or `unowned` (disabled wins when both). `projected_cleanup_status`: null or existing `cleanup_complete|cleanup_partial|cleanup_suspended|limits_unmet`; `projected_cleanup_reason` is null or latest_unusable. This predicts the status after one successfully executed next batch with no changes since evaluated_at, not current/persisted N2 state.
- `limits_unmet: {age: bool|null,size: bool|null}` evaluated against the full proposed plan. Each disabled rule gives null. Verified newest scheduled is exempt from age-unmet, but still fully charged to size. `scheduled_bytes_after_plan` and `scheduled_bytes_after_batch` distinguish full compliance from bounded progress; current size is already origins.scheduled.stored_bytes.
- `full_plan: {count,stored_bytes}`; `next_batch: {count,stored_bytes,first_capture_seq,last_capture_seq,partial}`. No returned execution IDs/token, redundant current-size field, remaining-* fields or preview_only flag. Internal candidate identities remain pure calculation inputs, never an execution capability.

Four distinct pools:

1. Statistics = all quick rows by origin; protection is retained overhead.
2. Quota = all scheduled stored bytes, including verified newest and active pins.
3. Age = scheduled rows strictly before cutoff, irrespective of sequence. Future/equal/backward clocks never determine newest/oldest.
4. Automatic candidates = scheduled minus verified max-sequence scheduled anchor and active pin targets; no candidates when unowned, disabled or latest unusable. Recycled/missing project is404 at existing admission, while global status continues exposing retained capacity.

Compute the full plan without mutating inputs: choose aged candidates, subtract their bytes from scheduled quota, then choose additional candidates in capture_seq ASC until the enabled quota is met or candidates are exhausted. Take the union once and sort by seq. Full-plan age unmet means expired scheduled rows remain due to pin/lifecycle/unusable-anchor exclusions, except that a verified maximum-sequence scheduled anchor is always age-exempt (A1); size unmet means retained scheduled bytes still exceed the enabled quota. Do not let batch truncation set full-plan unmet. Derive the next batch with `take_deletion_batch`; stop at the first over-budget row, never skip it for a later smaller one. Equality at either budget is allowed.

Status precedence: latest unusable → suspended; else incomplete next batch → partial; else any full-plan unmet flag → limits_unmet; else complete. Both rules disabled or lifecycle unowned → projected status null (not a false cleanup success); still show retained statistics and rule-specific unmet flags where enabled. Enabled/no scheduled rows → complete with an empty plan. Protection-only history is not a scheduled latest or quota.

## 4. Integrity / Authorization / Error Boundaries

Fresh admin/project snapshot and shared lease follow S1b-1. Anonymous/Agent401, ordinary owner403 before busy/disclosure; current admin may preview other-owned or NULL-owner projects without owner-helper broadening. Missing/recycled404. Unknown/duplicate query422, >4096-byte query413. Never echo values, payload, paths, token/credential/config secrets or decoded design in the DTO.

Only the max-sequence scheduled row is decoded using existing `_decode` (codec plus payload/row/request project agreement): exactly once when active, any rule enabled and at least one scheduled row exists, even with no deletion candidates (A2); otherwise zero decodes. Load that row before the narrowly scoped SnapshotError handler. Catch only `_decode`'s `SnapshotError` → `latest_scheduled.verification=unusable`, empty plan/batch and cleanup_suspended/latest_unusable, retaining everything; do not walk back to an older valid row. Unexpected faults propagate as real failures through existing handling, never fake a safe/success result. Older payloads are never decoded merely to decide age/size eligibility. Disabled/unowned cases skip payload reads.

Active pins reuse the existing guarded deletion predicate exactly: project-scoped target IDs with consumed_at IS NULL and expires_at>CURRENT_TIMESTAMP. Accepted A4: typed DateTime writes use26-character microsecond text, CURRENT_TIMESTAMP uses19-character seconds; comparison conservatively retains pins through the expiry second (under one extra second), never releasing early. Preserve the S1a guard. Deterministic tests use typed ±1day/consumed pins, length26, and one SQL statement comparing same-step strftime(now) plus .000000/.999999 against CURRENT_TIMESTAMP; capture the actual predicate shape. Do not rely on inter-statement same-second timing, sleep or a new production clock seam. This is small synthetic functional verification, not a clock/performance/F2 experiment.

The new GET must issue zero DML (including status/pin/sequence writes), no file calls and no producer/cleanup calls. Metadata projections do not select BLOB; enabled owned preview decodes at most one scheduled payload. No heavy slot/session/transaction redesign is in this slice; any need for one returns to approach review. This plan makes no runtime/scale latency claim.

## 5. Good / Base / Bad Cases

- Good: age and quota select an oldest-sequence union; latest/pins remain in quota but never candidates; the first batch is500 rows or64MiB and full-plan versus partial flags remain distinct.
- Base: both rules off returns retained metadata, null projected status and no payload load; protection-only returns enabled complete with empty scheduled plan. Unowned retains everything without denying current-admin metadata access.
- Bad: use wall time as newest, use protection as dedup/latest, skip a large eligible row, walk back after corrupt latest, count only eligible bytes for quota, label batch truncation as limits_unmet, return a saved cleanup outcome, start a job or call a delete helper from GET.

## 6. RED / Validation / Acceptance Gates

1. Before code, main accepts the bounded Fable plan verdict, reconciles writer/worktree/main/source hashes, reuses the verified S1b closure backup and logs the approach. No duplicate Trellis start.
2. Write unit/API tests first and run RED before the new route/module exists. Use small metadata-only500/501 and32MiB byte-number cases, not large DBs or performance profiles. Verify every pool, default/disabled/age/size/combined/equality/underflow case, overlapping exclusions, quota unmet due latest/pins, protection origin, backward/equal/future clocks, max-scheduled-no-fallback, prefix budgets and status precedence.
3. Integration uses hermetic fixtures/temporary WAL only: all negative/current-admin/lifecycle cases, physical snapshot/reauthorization, exact payload-query counts, bad-latest SnapshotError versus unexpected failure, active/expired/consumed/second-boundary pins, closed safe queries, no DML/file/helper calls, unchanged revision/fingerprint and no persisted status changes. No real runtime credentials/data/config.
4. GREEN narrow suites then affected S1a/C2/C3/config/isolation/RWG-inventory regressions and a fresh full backend coverage run; no F2 opt-in. Compare against accepted all13016/14232=91.455874% and src12833/14015=91.566179%, >=80% and nondecreasing. Report full and focused runs separately, with warnings/skips/environment blockers.
5. Actual main diff/security review plus Fable actual-code review; format/compile, PRD23-row preservation, task contexts/path/index/docs/G0 checks and a new small immutable evidence capture. Bandit remains absent/not run unless availability changes; do not install it.
6. Feature docs update README zh/en, module pointers/index and the existing normative cross-stack §18 owner, not a duplicated body. G0's current complete read ranges are in current-handoff.md and the execution board; the extended C18 is split into mandatory C18a/C18b reads, never a truncated whole-file injection. Split only required Read ranges in G0 when needed, never patch limits or copy contracts.
7. Accept only this preview slice. No C6 completion, policy-save/job/restore/frontend, S2 or Git/production/removal authority is implied.

## Accepted Source Review / Main Entry (2026-12-01)

Fable's bounded source-plan review supports narrow GO after A1–A4. Main accepts all four before RED: verified anchor is age-exempt but charged to size (A1); exact one/zero decode rules (A2); disabled-before-unowned reason (A3); unchanged conservative pin predicate plus deterministic same-step tests (A4). Adopt B1–B8: hypothetical post-next-batch naming, minimal full_plan/next_batch DTO without IDs, one SQL age truth source, decode-only SnapshotError handling, shared lifecycle helper and synthetic unique/composite pin fixture constraints. This is the existing user's review-gated S1b execution, not new permission from a peer.

Recycled projects remain404 under existing admission; global status, not the project preview, supplies recycled retained/exclusion metadata. Update design.md and §18 explicitly. Cleanup-preview is a single-payload read analogous to S1b-1 detail, not restore-preview compute; no heavy slot is added. The model/storage/guard and old C2/C3 endpoints stay frozen. No true high-impact choice remains within this bounded design; any expansion returns to the human.

Entry checks: current branch/base ef40884, clean main, no staged changes, six accepted S1b source/test hashes unchanged and no pre-existing retention/preview test files. Main remains sole writer; one existing Fable reviewer is read-only. Reuse the verified36-payload closure source backup; no DB/config/credentials/prior large evidence opened or copied. Next write failing tests, run RED, then only the declared implementation. Actual code/security/independent review and fresh full coverage remain mandatory.

## 7. Wrong vs Correct / Review Checklist

Wrong: `GET` passes displayed IDs to a delete helper, assumes a metadata list proves payload integrity, or returns cleanup_complete after a codec/DB fault. Correct: immutable metadata + one verified scheduled anchor + the existing pin predicate feed a pure full-plan calculation and a bounded informational batch; all mutations remain absent.

- [x] S1b-1 accepted after actual independent delta verdict and verified post-format101 evidence.
- [x] Read existing D4/source admission, storage budgets, pin guard and synthetic fixtures; preserve current STOP/noS2.
- [x] Fable bounded concrete route/DTO/pool/active-pin compatibility review; main accepts A1–A4/B1–B8 and records unchanged writer/source boundaries before RED.
- [ ] RED → implementation/GREEN → affected/fresh-full coverage, actual diff/security/independent review.
- [ ] Contract/docs/G0/source/main/evidence checks and preview-only acceptance.

Execution/test evidence now lives in [s1b-preview-progress.md](./s1b-preview-progress.md); this approach record is not itself a claim of test execution or final acceptance. S1b-2 code exists but remains independently reviewed/evidence gated; S2 stays closed.
