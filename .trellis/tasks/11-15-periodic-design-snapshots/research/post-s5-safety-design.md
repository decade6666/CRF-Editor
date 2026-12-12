# Post-S5 Safety Amendment — Concrete Planning Draft

## 1. Scope, Authority and Proposed Requirement Delta

Active task: `.trellis/tasks/11-15-periodic-design-snapshots`. H1 accounting is locally verified (`research/h1-progress.md`). On2026-12-07 the human separately adopted `research/post-s5-h2-contract.md` and selected **批准并实施 H2（推荐）** for budget/default/admission/UI and the explicitly included independent old-policy retention on configured quota/reserve pause; PRD/design/implement now record that approved target. H2 implementation/runtime acceptance is pending, not implied by this broad draft. H3 purge/pre-cleanup and H4 fairness remain unapproved planning, and H5 whole-C6 acceptance remains open. No standalone deployment permission.

Four formal human choices are recorded in `research/post-s5-risk-decision.md`:
1. Plan safety improvements before accepting residual risks.
2. Under pressure, stop new scheduled capture first and prioritize project repair with a separately accounted protection reserve.
3. Block oversized final purges; design separately confirmed pre-cleanup instead of a resumable project-deletion state machine.
4. Without configured budgets, preserve reads but pause new automatic history and new restore writes; do not invent production-capacity defaults.

Proposed amendments: R4/AC3 retain the 300-second grid, seven-day age and initially-off **per-project retention** rule, but automatic **admission** is paused until global safety budgets are explicitly configured. R8 keeps protected history, one-transaction repair and replay; adds protection-budget admission. R5/AC9 add bounded final-purge admission and explicit pre-cleanup. R6 adds cooperative manual-operation priority at project boundaries. No five-second gate, codec limit, retention exclusion, auth boundary or Agent wire/fingerprint concession.

Planning choices alone granted no implementation/measurement authority. Finite H0/profile-12 permissions have been used. Subsequent formal H1 and H2 approvals cover only their exact contracts; H2's explicit default/independent-retention amendment does not authorize H3/H4 or rollout. No further calibration, real-data access, deployment or Git lifecycle. Until H2 is actually implemented/verified, do not restart/upgrade assuming pause/admission exists.

## 2. Accounting and Atomic State

### Accounting choice — H1 approved and locally verified

H1 implements one online-only singleton `design_quick_safety_state` with private usage and nullable budget storage. H2's configuration/admission behavior remains proposed; no H1 budget setter or API exists. The existing `design_history.quick` YAML age/size policy and its closed PUT remain unchanged.

The singleton has fixed id/version, nullable `scheduled_limit_bytes` / `protection_limit_bytes` (both NULL on migration), exact nonnegative scheduled/protection stored-byte and snapshot-count totals. Four per-origin stored-byte/count projections were added to project quick-status rows; H3 may later use them for O(1) payload/count preflight, but no new purge gate exists yet. This is private operational bookkeeping, not project design. The executable H1 contract and verification limits are in `research/post-s5-h1-contract.md` / `research/h1-progress.md`.

- Count every scheduled/protection row, including recycled, unowned, latest and pinned rows. Eligibility exclusions are not accounting exemptions.
- Bound compressed stored payload, not expanded JSON or physical SQLite/WAL size. Formal originals, product data, reviews/receipts and filesystem overhead are not falsely included in this byte promise; they retain separate validation/row-count/physical-space boundaries.
- Reject detected missing/inconsistent/overflowing accounting rather than treating it as zero or unconfigured permission. H1 audits metadata at startup, not full-history reconciliation under every write; arbitrary concurrent out-of-band file/catalogue tampering is not a supported mutation path.
- Versioned online initialization backfills immutable metadata and publishes H1 data/guards under one physical IMMEDIATE writer. Do not decode every old payload or claim full historical integrity was checked. Failure rolls back H1's transaction, not earlier canonical startup/create_all changes; budgets stay unconfigured and history is not evicted.
- Snapshot INSERT/DELETE guards update global and per-project projections in the same transaction, including explicit deletion, retention and project cascades. Immutable snapshots cannot change origin/size. Global cascade accounting does not depend on the project-status child surviving.
- H1 validates exact installed accounting guard definitions rather than trusting only `CREATE TRIGGER IF NOT EXISTS`. It adds no suspension of design-revision guards and never disables FKs; the older canonical startup mechanism is a separate pre-existing boundary.
- The singleton is in `HISTORY_PRIVATE_TABLES`; product exchange excludes it, faithful images retain it. No new FK into design entities; global state survives an individual project's purge. Full C7 acceptance remains separate.
- Guard bootstrap/version and counter mutations; test metadata reconciliation. No unbounded full-history SUM per project per round or under every restore writer. Detected installed drift fails startup without implicit repair.

The extra singleton/four projections were formally confirmed only for H1. Rejected alternatives remain a fake `key='global'` status row (violates the existing key/project CHECK), repeated payload scans and a YAML-only quota whose acknowledged update can race an already-admitted DB write. H2's strict wire DTO and atomic budget-setting behavior below are not implemented.

## 3. Admission / Physical-Space Contract

Let S/P be counted scheduled/protection stored bytes; A/R their configured limits; p the new compressed payload; F filesystem free bytes on the DB volume; M the existing 1 GiB floor.

- Unconfigured **with valid accounting**: allow protected reads, committed receipt lookup/replay and explicitly authorized deletion; refuse new capture/restore. Automatic quick cleanup is paused until configuration, so upgrade does not silently remove retained history.
- Accounting missing/inconsistent/overflowing: do not classify this as merely unconfigured. Fail closed for every accounting-related write, including capture, new restore, retention, explicit/pre-cleanup deletion, budget updates and project-purge cascades. Only independently verifiable protected reads and committed receipt lookup/replay remain available; expose usage as unknown, never trusted zero/headroom. No trigger bypass or implicit reconciliation; ledger repair requires a separate reviewed and authorized path.
- Configured budget values are positive strict integers in the existing exact-browser integer range. NULL is the migration/unconfigured state; zero is rejected, never unlimited. Saving a limit below **current in-transaction usage**, including an initial limit or a concurrent increase since the UI read, requires literal `confirm_over_usage_pause=true` in that exact limits request. Otherwise refuse before mutation with proposed `409 QUICK_SAFETY_CONFIRMATION_REQUIRED`; it deletes nothing. This confirms a pause at the submitted limits, not permission to overspend or bypass accounting/disk checks.
- New scheduled admission requires S+p≤A and a conservative physical check F≥M+2p+2·max(R−P,0). This leaves a planning reserve for unused protection capacity; it is not a reserved disk partition or a promise against unrelated disk use. Large configured reserves can deliberately stop capture even while logical scheduled quota remains.
- New protection admission requires P+p≤R and the existing F≥M+2p check. It may consume the protection reserve. If exhausted, refuse a **new** restore; do not evict protection/history or bypass disk checks.
- Configured capacity is not enforced by global eviction. Preserve latest/pins/protection and failed-capture history; never prune to fit p or retry immediately. The separate H2 approval explicitly requires bounded existing-policy retention for valid configured quota/reserve pauses when the ordinary physical floor passes and a rule is enabled, with fresh guards and no checked-revision advance. NULL/broken accounting or ordinary physical-floor/capture failures receive no new pass. Exact contract: H2§3; this exception is not authority for broader cleanup.
- Enforce logical admission and budget changes in the same physical IMMEDIATE transaction as relevant counters/insertion. A concurrent budget reduction or another project's capture/restore must not overspend. Public errors are fixed coded refusals, not raw trigger text.
- Resolve committed receipt replay before new-write admission. A paused/reduced budget never makes a previously committed request look unexecuted or creates another protection snapshot. Current owner/auth/review/proposal/schema/hash checks remain unchanged.
- Preview may refuse new review creation when unconfigured; configured preview displays advisory remaining capacity only. Apply always checks current actual pre-state protection size and current budgets; another project can consume capacity after preview, causing a safe refusal without a force path.
- Keep 507 `RESTORE_STORAGE_FULL` conservative/unknown at the UI boundary; existing lookup/no-auto-resubmit rules remain. Logical-budget refusals should be definite coded 409s added to the closed frontend refusal table.

No automatic online VACUUM. Deletion recovers logical quota but does not imply free filesystem space, so SEC-L1 remains an operational limit on old/small/full databases. Maintenance/expansion remains separately authorized. Ordinary design edits cannot be guaranteed after physical disk exhaustion.

## 4. Proposed Administrator Surface / Signatures

Exact DTO/code names are draft contract choices, not existing endpoints.

- `GET /api/admin/quick-history/safety`: current-admin, metadata only; configured/accounting state, both limits/usage/counts, logical headroom and capture/restore admission reasons. No paths, keys, design data or credential values; no-store.
- `PUT /api/admin/quick-history/safety`: complete closed `{scheduled_limit_bytes, protection_limit_bytes, confirm_over_usage_pause}`, positive strict integer limits and a required strict boolean confirmation; numeric/string truthy values are rejected. No query/force/retry/interval/path parameters, 64 KiB. Under one fresh IMMEDIATE writer, reauthorize current admin, validate ledger and compare both submitted limits against current usage; if either is below use and confirmation is not literal true, return the confirmation-required refusal without changing budgets. One acknowledged save is atomic with admission/counters; it captures/deletes nothing and starts no job.
- UI opens with `confirm_over_usage_pause=false`. Show the exact proposed limits and the pause consequences before the user explicitly confirms a request with true. If usage rose after a clean UI read (for example 90→110 with proposed limit 100), the false request is refused, then re-read and ask again; never auto-set true or auto-retry the PUT. Confirmation is bound to the submitted limits; changing either limit resets it. After any 5xx/transport uncertainty, re-read once, never silently re-PUT. No automatic cleanup is invented to satisfy a saved budget.
- Existing `/policy` remains file-only age/size settings and unchanged DTO. Explain the separate sources: retention policy in YAML; safety limits/accounting in the runtime DB, included only in faithful state backup.
- Display “未配置安全预算，自动采集与新恢复已暂停”, “采集容量已满，已暂停采集”, “为恢复保护预留空间，已暂停采集”, and explicit protection-budget refusal. Do not relabel an active-but-paused loop as disabled, failed, or successful capture. Preserve the global disable switch (all background jobs).
- Current-admin only, including other-owned/unowned project management through dedicated routes; no new ordinary-editor/Agent access. Role loss, auth-version changes and late result suppression remain tested.

## 5. Large Final Purge and Explicit Pre-Cleanup

Both current callers use `purge_project` and commit once before deleting formal files/Logo (`project_purge_service.py:48–59`, `admin.py:188–198`, `recycle_bin_cleanup_service.py:200–225`). Preserve that final atomic transaction.

- Freshly recheck recycled lifecycle and C6 metadata budgets after exclusive history admission, before deleting anything. Apply the same gate to manual and scheduled purge. Include quick payload **and bounded counts** of snapshot/review/receipt rows; a payload-only test misses accumulated receipts/reviews.
- Oversized/unknown: manual action returns a coded 409 with “需先显式清理快速历史”; automatic cleanup skips it with a visible blocked reason. Retain project/history/files, and do not count it as purged or imply recycle-bin policy converged. C11's old size estimate remains an estimate excluding C6; add a separate safety result rather than changing its meaning.
- Existing quick DELETE rejects recycled projects; do not force un-recycling or silently bypass it. Propose dedicated current-admin recycled-history preview + exact-batch cleanup routes under the existing removal lease. Do not grant normal editing access to recycled data.
- Preview returns a bounded, reviewable set of exact immutable snapshot IDs and loss categories (scheduled/protection), totals and blocked pins; no hidden “delete until done”. One explicit confirmation submits that exact set with literal `confirm_history_loss=true`, bounded by existing 500 rows/64 MiB and a further calibrated work cap if needed. Server rechecks recycled state, membership, ids and active pins under one fresh IMMEDIATE transaction. Missing/changed set refuses; never substitute new candidates.
- Each confirmed batch commits independently; no auto-loop or auto-resubmit. A 5xx/connection loss is unknown: re-read history, do not infer failure. UI makes irreversible pre-cleanup distinct from later final deletion. The project remains recycled; no Word/Logo/formal-original deletion, no receipt/highwater reset, no active-pin bypass. Deleting protection requires explicit visible loss confirmation.
- Durable restore receipts survive payload deletion until final project purge, as before. Logging carries actor/project/count/origin/bytes only, no payload/token.
- After pre-cleanup, re-evaluate the gate; final purge remains a new explicit action. If the gate still fails (for example excessive receipts), refuse and report the blocker; do not delete receipt identity separately merely to force admission.

Purge admission thresholds are **not** the old ~2.9 GB extrapolation. Start calibration from existing 500-row/64 MiB batch envelopes as candidates, including new accounting-trigger cost and both callers; release no numeric “safe” guarantee without measurements. If receipt-only histories cannot fit a proven bounded path, return that supported-scale blocker to the human rather than silently relax atomicity or five-second stops.

## 6. Background / Manual Fairness Proposal

Preserve one process, one heavy slot, immediate manual 409 and no request-command queue. Never skip latest codec validation to optimize an unchanged round.

Propose a bounded manual-interest signal: a manual preview/apply that finds the slot occupied records interest (not credentials, review tokens or a queued command). After finishing/releasing the current project unit, the automatic worker honors one stop-aware quiet window before admitting its next project. The requester still confirms/retries explicitly; restore POSTs are never automatically replayed.

- No lease/session/writer lock is held during the quiet window. Stop/cancel wakes it; existing worker drain semantics remain.
- Coalesce requests, bound interest lifetime and window duration, prevent stale leaked interest on departure/errors, and define manual-success clearing. No busy polling/unbounded condition queue or wall-clock dependency.
- This only prioritizes admission at the next safe project boundary, not interruption of an in-flight transaction or a hard wait-time guarantee. Many-project rounds may miss slots under the existing skip-not-catch-up rule.
- Calibrate window/overhead with synthetic small and near-max projects, repeated manual arrivals and clock-independent controls. If the minimal mechanism is not sufficient or harms automatic progress, report the trade-off before widening scheduler scope.

## 7. Validation / Cases / Error Matrix

### Required RED-first evidence

- Migration: empty/populated/over-budget old DB, missing global status, idempotency, interrupted backfill/guard installation, accounting drift and overflow; budgets stay NULL/unconfigured without history deletion.
- All paths: insert/retention/explicit delete/pre-cleanup/cascade/rollback update global and per-project counters exactly. Two projects/owners/lifecycles/origins compete for one global budget; bypass attempts fail closed.
- Admission: equality, one byte over, insufficient free-space reserve, protection exhausts while scheduled remains, legacy usage exceeds limits, shrink concurrently with capture/apply, no pruning on rejected capture, no design-revision/fingerprint change. Prove UI90→server110/proposed100 with false is refused atomically, true is accepted only after explicit confirmation of those limits, and changing limits clears confirmation. Reject missing/numeric/string confirmation. With unavailable accounting, every ledger-affecting write (including all deletion/cascade paths and budget PUT) is write-free refused; only independently verifiable reads/committed replay proceed.
- Restore: actual protection size, proposal retirement and all existing rollback steps; committed replay remains exact when safety becomes unconfigured/exhausted. Add the missing proposal retirement + A→B→A combined regression; strengthen no-file spies across capture/cleanup, not just the DB directory.
- Pre-cleanup/purge: active vs recycled/foreign/missing, other-owner admin, literal confirmation/closed bodies, stale/missing ID, pins, protection loss, commit failure, no file work, unknown outcome/no retry, visible automatic skip, both final callers, receipt-heavy blockers.
- Fairness: manual arrival before/during/after unit, several admins, failed/cancelled attempts, stop during window, no sessions/locks during waiting, no re-POST, automatic progress and missed-slot reporting.
- API/frontend: current-role loss, bounds, no-store, result parsing, paused vs disabled vs failure, both settings sources, shrink confirmation, partial-state resets, draft retention, stale late results and root/subpath handling. Mounted tests and isolated browser acceptance remain distinct.
- Full suites, affected exchange/purge/C2/C3/RWG/Agent regressions, actual-diff security review; comparable raw coverage ≥80% and nondecreasing. Every previously open/missing-evidence gate still needs closure; no waiver through “only affected measurements”.

| State | Proposed safe outcome |
| --- | --- |
| Budgets unconfigured, ledger valid | Safe reads/committed replay and explicit authorized deletion allowed; new capture/repair and automatic cleanup paused |
| Ledger unavailable/inconsistent | All accounting-related writes refused, including deletion, cascades and budget PUT; safe reads/committed replay only, usage unknown; no implicit repair |
| Submitted limit below in-transaction usage without literal pause confirmation | Coded write-free 409; re-read and explicitly confirm the same proposed limits, no automatic PUT retry |
| Scheduled quota / restore reserve floor hit | Visible capture pause; protection may proceed within its own budget and actual disk check |
| Protection quota hit | Definite new-restore refusal, no protection/history/graph change |
| Actual disk insufficient | Existing conservative storage failure; never infer physical recovery from logical deletion |
| Large/unknown purge work | Both callers refuse/skip before mutation; explicit pre-cleanup offered only where it can safely reduce work |
| Any precommit step fails | Full transaction rollback, including accounting |
| Commit outcome unknown | Lookup/re-read only; never reissue automatically |

### Good / Base / Bad

- Good: an administrator configures finite budgets, capture uses only scheduled allowance and leaves unused protection headroom; a restore consumes protection capacity atomically, retaining replay.
- Base: after upgrade, history remains readable and no new quick-history payload is admitted until explicit configuration.
- Bad: startup chooses arbitrary limits, excludes recycled/protected data from totals, assumes deletes shrink the DB, evicts protected history, bypasses pins, auto-loops cleanup, or queues/reposts a restore. Refuse each.

### Wrong vs Correct

Wrong: per-project retention limit is called a global disk guarantee; budget reduction deletes rows; a purge reads only payload bytes; a “priority” flag retries the original POST.

Correct: origin-based global accounting plus separate actual disk checks; limits govern admission, not forced eviction; purge checks bounded work across private rows; manual interest yields the worker but never stores/replays an operation.

## 8. Ordered Implementation Proposal / Remaining Approval Gate

1. **H0 planning/calibration design**: separately authorized baseline runs produced33 valid purge samples and3 valid profile-12 samples; the original failed run remains failed. Evidence/limits: `research/post-s5-calibration-continuation.md`. H1's accounting schema was subsequently approved; H2 API/admission and H3/H4 threshold/window decisions remain open. No further measurement is automatically authorized, and old samples do not measure H1 overhead.
2. **H1 ledger/migration — locally verified, not deployable**: human formally selected **批准并实施H1（推荐）** under `research/post-s5-h1-contract.md`. RED-first private accounting/backfill/exchange/rollback implementation and ordinary isolated verification completed;139 focused cases and4207 backend cases passed,32 skipped. Exact coverage, independent review/correction and cleanup are in `research/h1-progress.md`. Default capture/restore admission remains unchanged; passing H1 does not authorize H2 or rollout.
3. **H2 safety controls/admission — human-approved2026-12-07, implementation pending**: exact contract `research/post-s5-h2-contract.md` and implement.md's approved relay own NULL-budget pause, strict budget API, atomic protection/reserve admission/replay, schema-compatible visible pause and truthful cleanup-preview. Explicitly approved independent existing-policy retention on valid configured quota/reserve pause prevents starvation without p-based pruning or same-unit retry. Ordinary isolated test-auth/browser/cleanup scope is included; no H3–H5 or rollout.
4. **H3 purge guard/pre-cleanup — proposed**: both callers, explicit batch UI, lifecycle/pin/loss/error contracts and measured bounded work. A receipt-heavy unresolved path stops this slice for a human decision.
5. **H4 fairness — proposed**: bounded stop-aware manual-interest yield with the full lifecycle and measurement gate.
6. **H5 final — open**: missing C6 test evidence, full comparable checks/security review, docs/spec/index sync and C5 handoff; actual browser/measurement permissions separately respected.

All work remains in the existing isolated task worktree. Under the approved H2 relay, A owns planning/acceptance/task records, Sonnet B is the sole source/test/doc writer, Sonnet T is fresh/testing-only and Fable plus an inherited-main peer review read-only; actual identities are reported only as exposed. H1 is locally verified and H2 is specifically authorized, not completed. No commit/merge/push/deploy/task archival/removal. H3/H4/H5, new capacity values and any further calibration require separate authority; neither static review nor H2 success grants it.
