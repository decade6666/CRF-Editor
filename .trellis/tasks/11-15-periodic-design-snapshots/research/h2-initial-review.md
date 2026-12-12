# H2 Initial Analysis — Findings and Main Dispositions

## State / Method / Provenance

Planning only; no H2 implementation approval or B/T dispatch. Two fresh non-forked native reviewers were concurrently launched on the same candidate. Requested primary=Fable, second=inherited-main default; actual models/diversity/usage/cost not exposed. Static Read/rg inspection, no tests/imports/runtime/browser/data access/writes/delegation; no test process exit or measured coverage exists for this stage.

Original worktree `/home/decade/crf-editor-c6-s1a`, HEAD `ef40884`, dirty/untracked identity in `/tmp/crf-c6-h2-plan-wpwtnoow/git-status.txt`; hashes/copies at `initial-review-snapshot.json` and `snapshot/` under that root. Main independently checked all169 frozen files before/after both returns: unchanged. Primary additionally verified its16 inspected files. Both reviewers were idle before planning edits. Real native handles are retained in A's `relay-state.md`, not inferred from model aliases.

## Original Verdicts — Preserved FAIL

- Primary: **FAIL**, two blocking contract gaps B1/B2, four non-blocking clarifications N1–N4. Replay-first apply sequencing and a common physical writer were confirmed sound within static scope.
- Second: **FAIL**, one MEDIUM blocking preview gap V1 (same root cause as primary N4), no other supported blocking fixture/permission/runner/model-reporting issue. Historical H1 backend and S5 frontend overall raw baselines matched; no new coverage/src ratios were measured.
- These are planning defects, not new bugs in already accepted H1. Reviewer recommendations grant no implementation or retention-policy authority. No original FAIL is retroactively a pass.

## Main-Verified Dispositions / Planning Revision P1

| Finding | Verified trigger/source | Contract correction, pending recheck/approval |
| --- | --- | --- |
| B1: unrecordable/invisible quota pause | Model capture CHECK contains12 values (`backend/src/models/design_quick.py:23–36,211`), DTO114–130; publishing new codes would fail on legacy DBs. Zero-payload headroom misses S<A<S+p | No schema migration/new capture CHECK values. Existing capture=NULL/cleanup status plus finite pause/cleanup reason encoding; accounting/real cleanup failures use existing failed_internal for round tally (`design_quick_round_service.py:37–39,75`). Project labels and timestamped global observed-pause counts make actual refusals visible without promising current p admission. Legacy CHECK test required |
| B2: dirty projects starve retention | Uncaptured revision stays decision=capture (`capture_service.py:100–114`); cleanup only after insert/standalone435–470 | Explicitly propose a separate bounded old-policy retention writer for valid configured quota/reserve pauses. No p-sized selection, same-unit retry, checked-revision advance, protected/latest/pin/lifecycle bypass or extra loop. NULL/broken/ordinary physical-floor/capture failures get no new pass. This is a deliberate proposed refinement requiring explicit human final approval, not a silent exception to prior no-prune wording |
| V1/N4: paused cleanup-preview lies | Reader407–431 computes candidates independently; DTO182–192 and `QuickCleanupPreview.vue:64–88` can show running/no exclusion/expected deletion during NULL pause | Define suspended exclusion/reason, zero CURRENT allowed plans, null unevaluated limits/ranges, unchanged fresh project byte totals, no decode/DML, live-loop flag unchanged. Configured requests retain normal policy projection. Add actual preview API/mounted-consumer cases and `QuickCleanupPreview.spec.js` to test scope |
| N1: preview exhaustion/DTO ambiguity | Preview contract should remain advisory for configured budgets, exact protection p enforced at apply | Preview rejects only NULL/invalid accounting. No added preview DTO/headroom field; headroom stays in global safety response |
| N2: inverted headroom wording | “clamp below-limit usage to0” was inverted | Exact headroom=max(limit-usage,0) |
| N3: normative approval handoff missing | Current PRD R4/R8/AC3/AC4 still describe old defaults | After final human approval, A amends owning R4/R8/AC3/AC4/AC7/AC8 and R7/AC5 coverage plus design BEFORE B launch. Proposed pointers do not mutate normative rows now |

## Correction-Only Results / Final Precision Notes

- Secondary V1: **PASS**, native return2026-12-06T14:19:18.148Z. Paused preview wire/counts/test paths closed; no remaining concrete concern in that bounded dimension. No runtime/test acceptance.
- Primary B1/B2/N1–N4: **PASS**, all original findings statically closed; B2 explicitly remains human-approval-gated. Its16 inspected files matched P1; main independently verified all170 P1 files after both results. Real handles/lifecycle/model request-vs-exposure remain in relay-state.md.
- Primary's three non-blocking precision notes were adopted by main: routine persisted/no-delete/no-fault pauses log DEBUG without hiding errors; S>=A/P>=R (including equality) immediately displays a limit since p>=1; configured quota/reserve maintenance evaluates enabled old-policy rules subject to stop/fresh gates, not an optional pass. Main checked model stored-byte CHECK and _log_result source, and changed planning text only. Reviewer stated no re-review was needed; these final clarifications did not receive another independent pass. Final main checks are separate below.
- Original FAILs/snapshots remain unchanged. Initial two-perspective analysis plus bounded correction checks are complete; final IMPLEMENTATION testing/audit are still NOT RUN. No verified model diversity or exposed cost is claimed.

## Gates

- [x] Main verified source evidence, deduplicated V1/N4, preserved snapshot and applied only planning corrections.
- [x] Correction-only recheck by both original independent perspectives on one new frozen candidate; both PASS, limited as recorded above.
- [x] Main doc/scope/JSON/path/size checks passed; final freeze/scan gate and actual external results are referenced by relay-state.md, not inferred from command text.
- [x] On2026-12-07 the human formally selected **批准并实施 H2（推荐）**, including the highlighted independent-retention amendment, disposable test-auth, isolated browser and recoverable cleanup scope.

At the planning boundary no B/T/runtime/coverage/browser test was run. Formal H2 approval now authorizes the bounded cycle in the adopted contract, with implementation repair rounds0/2; this record remains static planning evidence, not code/runtime acceptance. H3–H5/new measurement/real resources/Git/deployment/removal remain excluded.
