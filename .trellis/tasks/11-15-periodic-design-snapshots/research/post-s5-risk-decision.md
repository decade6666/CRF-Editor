# Post-S5 Risk Decision — Existing C6 Task

## Scope / Current Authority

- Human continuation after the S5 report resumes this existing C6 task, not a new task. The human then formally selected **先规划安全补强（推荐）** through AskUserQuestion: safety-amendment planning and review are authorized, with necessary requirement adjustments proposed only. Concrete boundaries must be confirmed before implementation. Risk acceptance, deployment and Git lifecycle remain unauthorized.
- C6 remains `in_progress` in `/home/decade/crf-editor-c6-s1a`, branch `task/periodic-design-snapshots`, HEAD/main `ef40884`.
- S5 is a completed evidence boundary (`research/s5-progress.md`). Changes in this safety-amendment phase do not retroactively extend S5's frozen-file scan or authorize rollout. Subsequent H1 approval/local verification is at `research/post-s5-h1-contract.md` / `research/h1-progress.md`; formal H2-only implementation approval on2026-12-07 is at `research/post-s5-h2-contract.md` and relay-state.md. Earlier planning-only statements below retain their dated context, not current permission limits for the explicitly adopted H2 slice.

## Progress

- [x] Verify task state and current risk records.
- [x] Inspect governing PRD/design and capture/retention admission points.
- [x] Prepare the decision below without editing product behavior or authoritative requirements.
- [x] Bounded Opus advisory review; main disposition below.
- [x] Human selects safety-amendment planning, not evidence-only or risk acceptance.
- [x] Human chooses low-space priority: **优先恢复，暂停自动采集（推荐）**.
- [x] Inspect final-purge boundaries; human selects **超量阻断，另行预清理（推荐）**.
- [x] Human confirms **未配置预算先暂停（推荐）** as the proposed upgrade default.
- [x] Concrete draft created at `research/post-s5-safety-design.md` (accounting, admission, purge, fairness, tests and H0–H5 stages).
- [x] Bounded independent Opus review of that draft; two necessary constraints adopted below.
- [x] Correction-only recheck: two Read calls, zero remaining findings on D-R1/D-R2; main accepts those design fixes, not implementation.
- [x] Human authorizes the bounded baseline-calibration envelope (`research/post-s5-calibration-scope.md`); the single frozen run ended failed, not a full pass.
- [x] Record 33 completed purge samples, the unfinished final profile, script failure and recoverable DB cleanup in `research/post-s5-calibration-results.md`; no repair or retry of that original run.
- [x] On 2026-12-06 human separately authorizes only profile 12 in a new finite entry (≤3 samples, ≤256 MiB new artifacts; old failed evidence unchanged). That single continuation completed3 samples, with prior failed evidence unchanged; outcome/review/cleanup and limits are in `research/post-s5-calibration-continuation.md`. This closes the missing finite profile, not final H0 schema/API/threshold decisions or C6 safety acceptance.
- [x] Human formally adopted `research/post-s5-h1-contract.md` and selected **批准并实施H1（推荐）** on2026-12-06. H1 accounting implementation, ordinary isolated tests and necessary docs/spec sync completed locally; evidence/review/cleanup/limits at `research/h1-progress.md`. H1 cannot deploy independently. H2 API/admission/UI, H3 purge thresholds and H4 fairness remain separate.
- [x] On2026-12-07 the human formally selected **批准并实施 H2（推荐）**, adopting `research/post-s5-h2-contract.md` and implement.md, including the explicit independent old-policy retention amendment on valid configured quota/reserve pause, isolated test-auth/browser/cleanup and the Sonnet B/fresh T/Fable-review relay. Owning requirement/design targets are synchronized before B; implementation/runtime acceptance is pending.
- [ ] H3 purge/pre-cleanup limits, H4 fairness and H5 whole-C6 acceptance remain separately gated; no production capacity value or new calibration is selected by H2.

## Verified Boundaries

| Fact | Governing requirement / implementation evidence |
| --- | --- |
| Default-on 300-second capture, seven-day age and initially disabled per-project byte rule are deliberate requirements | `prd.md:18,33`; `design.md:36,38`; `config.py:230–243` and the already reviewed background-loop contract |
| Retention protects restore-protection/latest/pinned history; failed capture must not prune old data | `prd.md:18,22`; `design.md:26,40`; `design_quick_retention.py:48–60,83–99` selects scheduled rows only and excludes anchor/pins |
| Per-project retention is not a global shared-disk budget | `design.md:36`; `design_quick_retention.py:74–99` takes one project's metadata. Enabling the existing size rule cannot by itself cap all projects or protection records |
| Low-space refusal protects the transaction but not future restore availability | `research/s5-progress.md` SEC-M1/L1; capture checks shared filesystem space (`design_quick_capture_service.py:149–154,426`), restore checks it at `design_restore_apply_service.py:703` |
| A new size cap cannot by itself reclaim existing filesystem space | `research/s5-progress.md` SEC-L1; engine has no auto-vacuum (`database.py:66–78`). No live/tick VACUUM is permitted by `prd.md:46` / `design.md:40` |
| Latest-payload verification is part of the corrupt-history safety boundary | `design.md:38,40`; `_read` calls `_observe` before choosing capture/unchanged (`design_quick_capture_service.py:320–339`); `_observe` verifies the latest payload (`:200–226`) |
| Job units hold the non-waiting heavy slot for the entire unit, released between projects | `design.md:42`; `design_quick_capture_service.py:536–564`. A fairness change must not weaken verification, lifetime/drain behavior, or transactional checks |
| Large final purge still needs an explicit decision; no new purge timing is established | `research/s5-progress.md` M4 and `research/c6-evidence-matrix.md` R5d. Prior observed/extrapolated data are not a new production measurement |
| Manual and scheduled recycle-bin purge share atomic DB deletion, with file cleanup only after commit | `project_purge_service.py:35–59`; `routers/admin.py:171–198`; `recycle_bin_cleanup_service.py:175–225`; `test_design_quick_purge.py:48–79` verifies both callers and rollback of all private history |
| Current quick DELETE is not already a recycled-project pre-cleanup flow | `README.md:337` / cross-stack §18 C6 S1b-4 requires un-recycling first; a pre-purge cleanup path would need an explicit admin-only contract rather than silently repurposing it |

## Recommended Decision

**Do not accept the residual risks or deploy by implication. Prefer planning a separately reviewed safety amendment within this C6 task before non-test upgrade.**

This selects a direction, not quota values or an implementation:

1. Define the intended storage-availability promise: what is counted across projects and origins; whether to stop admitting new captures/restore operations rather than delete protected history; and what remains possible after admission stops. Existing per-project retention remains a distinct mechanism.
2. Decide how to handle restore protection, pins, recycled/unowned retention and receipts when a proposed total budget is reached. Never silently evict them or pretend logical bytes equal physical disk availability. A reserve alone cannot guarantee recovery against unrelated disk use.
3. Decide whether to preserve the current purge behavior with an explicit operational limit, or design a separate bounded purge/maintenance path. Either a scale concession or a changed purge lifecycle needs human approval. The existing five-second measurement stops do not change.
4. Investigate the smallest fairness change only after its required user-visible behavior is chosen. Do not skip codec/integrity validation to shorten rounds, add an unbounded queue, or claim a measured latency guarantee.
5. Scope RED-first tests, failure statuses, API/UI/docs compatibility and repeat the measurements affected by the chosen amendment. All previously unsatisfied or missing-evidence acceptance gates must still close; this does not waive them or alter the five-second stops. Do not allocate large synthetic databases, retrieve deleted evidence from trash, create credentials or run live browser writes in this planning step.

## Alternatives Requiring a Human Choice

- **Safety amendment first (recommended):** authorize planning/review of the additional boundaries; no implementation or requirement rewrite until those boundaries are approved. More work, but does not label the existing availability risks accepted.
- **Evidence-only next:** preserve the confirmed product rules and fill the existing proposal-cycle/file-boundary test gaps, leaving all non-test upgrade/enablement blocked. This does not repair storage or availability risks.
- **Accept current behavior for a bounded deployment:** only a specific, explicit risk acceptance can select this route. Deployment details and rollout remain separately authorized; documentation and passing tests do not establish safe capacity. Not recommended for an unbounded multi-user installation.

## Review and Human Decision Record

- Opus's bounded advisory check (3 reads) found no violation of C6-R4/R8, no confusion between per-project retention/global disk or logical/physical bytes, and no expanded authority. Main accepted the clarification to retain all unclosed gates, not just repeat newly affected measurements. No code or measurement was run by the reviewer.
- Formal human route selection: **先规划安全补强（推荐）**. This authorizes proposing/reviewing safety changes within C6, not implementing them, rewriting current PRD/AC, accepting current risks or deploying.
- Formal low-space principle selection: **优先恢复，暂停自动采集（推荐）**. The plan will suspend new scheduled captures first, preserve existing history and account separately for pre-restore protection. A visible capture gap is accepted as the chosen planning trade-off, not proof of guaranteed editing/recovery under physical disk exhaustion. Exact budgets and on-disk accounting remain unchosen.
- Safe exhaustion default in the proposal: if the protection reserve is also exhausted, refuse a new restore with an explicit reason; do not evict protection/pinned/latest history automatically, bypass physical-space checks, or invalidate committed receipt replay. This remains a proposed rule for final amendment review, not implemented behavior.
- Final-purge evidence confirms both manual/automatic callers execute the same one-project DB transaction. Recommended candidate for the human: refuse oversized final purges in both callers, retain their existing final atomic semantics, and design a separately confirmed bounded admin pre-cleanup for recycled quick history. It must not revive the project, delete files/formal originals, evade active review pins, or pretend pre-cleanup commits roll back if the later final delete is cancelled/fails. Existing quick DELETE currently requires an active project, so this is new explicitly scoped behavior, not a free reuse.
- Alternative (not selected): a persistent resumable multi-transaction project-deletion lifecycle, which changes intermediate availability and atomic deletion semantics.
- Formal purge direction selected: **超量阻断，另行预清理（推荐）**. Plan a bounded safety check on both manual and automatic purge; refuse oversized work before mutation. Admin may separately confirm pre-cleanup of recycled quick history. The existing final delete stays atomic; already committed pre-cleanup cannot roll back with a later cancellation/failure. No actual deletion or specific threshold is authorized by this selection.
- Formal initial-state choice selected: **未配置预算先暂停（推荐）**. In the safety amendment, upgrades preserve history/receipt reads while new automatic capture and new restore writes remain paused until the administrator explicitly configures both global budgets. This explicitly approves proposing a change to C6's old default-on behavior; it does not implement it or authorize deployment. No built-in production-capacity values are selected; NULL/unconfigured means paused, and zero is rejected rather than interpreted as unlimited.
- Current implementation still defaults on. The pause-on-unconfigured behavior is not present until separately authorized implementation and verification; do not restart/upgrade a non-test installation on the assumption it already exists.

## Concrete-Draft Review Dispositions

- Opus advisory review checked the draft and six allowed implementation excerpts, read-only (7 tool calls), with no tests/measurements. It found the four human principles and H0/calibration/implementation authority separation intact; two necessary design fixes were adopted by main after reading the exact draft conflicts.
- **D-R1 — transactional pause confirmation.** A UI usage read is not authoritative: 90 can become 110 before a proposed limit 100 is saved. The closed budget PUT now includes required strict boolean `confirm_over_usage_pause`, false until explicit user confirmation of the exact submitted limits. The writer compares current usage; below-use without literal true returns a write-free coded 409. Re-read/reconfirm, never auto-set true or re-PUT. The test matrix includes the race and boolean-validation cases.
- **D-R2 — broken ledger is not unconfigured.** Unconfigured but valid accounting permits authorized deletion; missing/inconsistent accounting refuses all ledger-affecting writes, including retention, explicit/pre-cleanup delete, purge cascades and budget PUT. Only independently verifiable protected reads and committed-receipt lookup/replay remain; report usage unknown. No guard bypass or implicit reconciliation; any repair is separately reviewed/authorized.
- Main also aligned this record's zero wording with the strict positive budget DTO: NULL/unconfigured pauses; zero is invalid, never unlimited. No architecture replacement, code, normative PRD/AC, capacity values or thresholds changed.
- Correction-only independent recheck completed (two Read calls): zero findings, both fixes consistent across admission, API and test/error matrix. Main accepts the corrections as planning closure, not implementation acceptance.
- `research/post-s5-calibration-scope.md` records the human-authorized baseline-only finite envelope: synthetic new `/tmp` files, ≤2 GiB newly allocated artifacts, ≥5 GiB initial/large-case free space, at most 12 profiles × 3 samples, existing code unchanged, no servers/credentials/cache eviction/production operations, unchanged ≥5 s STOP. The single run ended with exit 1 after 33 completed purge samples: the temporary runner omitted `policy` at the final profile's capture-unit call, so no valid near-limit/fairness result was recorded. No repair or retry occurred; this is not a product failure or a five-second threshold STOP. Recoverable cleanup retained only the newest diagnostic DB. See `research/post-s5-calibration-results.md` for raw evidence, limitations and cleanup. This is not an independent calibration review, completed H0, a selected threshold or implementation permission. Future-guard cost and final thresholds still require post-implementation evidence.

## Still Unchanged / Not Authorized

H1 accounting is locally verified; the exact H2 budget/default/API/UI/independent-retention target was separately human-approved on2026-12-07 but is not yet implementation/runtime acceptance. H2's contract limits its code/tests/docs, disposable test-auth, isolated browser and recoverable cleanup permissions; it is non-deployable alone. H3–H5, production quota/purge/window values and new calibration remain unauthorized. No protected-history eviction, online VACUUM, priority scheduler or removal-loop expansion; no new task/C5/C7, real data/config/credentials/service/8888/systemd, dependency/framework expansion, commit/merge/push/deploy/task archival/branch/worktree removal. Static review, H1 tests and eventual H2 success grant none of those operations.
