# B-S2b P3 — Full Nonzero In-Process Abort Reopen

## Authority and prerequisites

Original remaining-C8 human execution authority is active. P1 and P2/R1 are accepted only in their bounded scopes; this slice closes the nonzero integration of the reviewed `B-S2b-plan.md`, not startup/source/jobs/whole-C8 readiness. Q3 in-memory live baseline and Q4 staged-abort refusal remain binding. Historical failure/dispatch/repair counts and tool-stop/privacy/live/Git boundaries are not reset.

Requested-Fable read-only planner `ae4d04cdcb8a6485b` returned GO-with-plan. Agy NOT RUN because the prior privacy-safe invocation is unavailable; native requested alias/exposed identity are not interchangeable. Main verified the abort owner release and owner-requiring count in control. Consequently the count helper is capture-only; do not call `_audit_observe_candidate_control` after abort.

Planner prerequisite conditions C1/C2 are satisfied by main's synthetic M0 probes: **5 PASS / original exit 0 / 2.38 s**. Three real WAL service protection+abort variants (authoritative, tentative marking failure, genuinely absent receipt) preserve the captured live baseline, and existing/missing private recovery-directory cases produce genuine receipt absence. Evidence: `/tmp/crf-c8-exec-8J0sYD/test_B_S2b_P3_M0_main.py` and `B-S2b-P3-M0-main.*`. No product edit, relaxed baseline or dropped variant was needed.

## Sole-writer scope

ONE requested-Sonnet implementer, EXACT TWO existing paths:

1. `backend/src/services/system_maintenance.py`:
   - ONLY edit existing `_verify_reopen_authority_locked` by the local import and dispatch below.
   - Add ONE private controller method `_audit_verify_reopen_locked` immediately after `reopen_pre_fence` and before `_active_lock`.
   - Append new private `_audit_*` helpers/constants/frozen DTOs at EOF. Local imports only.
2. `backend/tests/test_system_recovery_lifecycle_audited_reopen.py`: APPEND ONLY after all accepted bytes; no import/helper/old-test edits. Current 214 cases remain unchanged. New local imports may be inside appended tests/helpers.

No top-level imports, P1 proof/capture, P2 observer, S2a baseline, serving transitions, other controller methods, producer, registry, schema, public API, config, bootstrap, database, auth, existing tests/helpers, docs/task records or other paths are writable by the implementer. Main owns records, temporary independent oracles, scope audit and integration acceptance. No recursive helpers, full suite/install/build/cleanup, Git or live services/data/config/network/settings/dependency/provider/hook changes. Tool block/denial: STOP the affected action without retry, rewrite or rerouting.

Accepted preimages: maintenance SHA256 `748c1b5e12b3ecedf4c8d3c9a39f4b448521f73bbc525201b8896dc7615a7519`; test SHA256 `05db70b1754c21ed80f140bc81e56f5fb910d7cf3910aceb858a13ed5452e51c`. Candidate manifest `/tmp/crf-c8-exec-8J0sYD/B-S2b-P3-main-source-before.json`: 657 sources/six C/24 main oracles, original HEAD/status and two preimages. Main freezes this final plan and M0 oracle before dispatch.

## Exact existing-function delta

Inside `_verify_reopen_authority_locked`, alongside existing local imports add:

```python
from src.services.system_recovery_types import BLOCKED_ARTIFACTS
```

After the existing `inspect_installation` try/except, BEFORE the existing combined zero-route rejection:

```python
if inspection.state == BLOCKED_ARTIFACTS and inspection.artifact_count > 0:
    self._audit_verify_reopen_locked(proof, inspection)
    return
```

Existing pre-dispatch config/process lock and Q4 checks and all old zero-route statements remain byte-identical. There is no exception-to-zero fallback. Zero route must not call S1/I1/I2/I3/baseline/receipt helpers.

The new controller method invokes `_audit_verify_nonzero_reopen(self, proof, inspection)` and translates audit errors to constant-message chained `MaintenanceStateError("nonzero reopen audit is unprovable")`. Do not leak dynamic paths/payloads or invoke repair. Do not add unused `noqa`, exclusions, skips or test weakenings.

## Verifier contract

Use reviewed full plan §§1–7, tightened below. Full immutable observations are compared, not count-only summaries. Exact DTO fields/APIs must be read at their definitions; do not invent fields or duplicate producers.

### Eligibility at BOTH ends

- Under existing held `_cond` and `_reopening`, same current proof object, PID, config object, active controller, closed engine/admission, in-progress public state and valid concrete bound fields/baseline.
- Proof status in-progress, exactly one formerly nonterminal owner, legitimate unstaged recorded phase; all IDs unique and bounded.
- Reuse `_audit_sample_candidate_boundary_locked` with original config/actual lock/expected lexical DB-parent lifecycle-lock path; verify exact registered acquired lock identity, both quiescence probes and lexical binding. No fake/constructor-only/replaced/later-attached lock.
- No ordinary tickets, children or live workers, including coordinator family; coordinator root alone may remain.
- Existing raw DB-family handle counter must equal zero after all own descriptors/control readers close. Never dispose a new unexpected engine or hide a handle.

### S1 and I1

- S1 `AUDIT_ANCHORS_BOUND`, count positive and exactly legacy count, bound snapshot, marker/control/C8/active DB true, no pending fence or active request. Legacy BLOCKED_ARTIFACTS defaults are not anchor evidence.
- I1 complete; no unknown reserved names; scopes only complete/absent; canonical protection entries only, unique fixed RESOURCE_KINDS roles, no companion/newline alias/link/untrusted/wrong kind. DB is regular and managed namespace artifacts are directories according to each role's existing I1/I2 contract; **do not blindly require every role to be a regular file**. Each safe role uses its actual DTO shape and I2 classification. `len(entries) == count`.

### I3 and I2

- One coherent `read_artifact_metadata()` per observation with guaranteed close; snapshot exact, registry present, protections/pairs each exact complete page of one at MAX_PROJECTION_PAGE, one successful explicit `(owner, None)` fence. No prepared/committed/missing/unproven fence, foreign/older owner or extra row.
- Pair/artifact/request/protection IDs consistent; pair incomplete with its nullable protection/old-generation/activated fields None; artifact installation/control/pre-counter/pre-generation exact proof snapshot.
- Pure projection once. Complete/no coverage reasons, identical supplied inventory semantics, one protection/one pair, exact complete entry multiset (Counter or equivalent, never positional zip). All entry/protection/pair outputs `owned_incomplete` with EXACT singleton `intent_unfenced` or `verified_incomplete` matching the artifact state. Every ID/state/metadata-state/nullable projected field agrees with actual rows. Missing/present role sets are exact complements; verified requires all four roles; invalid/unobserved empty. No metadata_verified_retained/unknown.

### Control history

NEW read-only post-abort observer returns complete `(status, page, journal)` with try/finally close and deadline checks. It must NOT call owner-requiring retained-pair admission count or candidate observer: transition to terminal removes the restore owner.

- Status normal; request page unique/complete/bounded; same total and ID set as proof, formerly terminal phases unchanged.
- Sole former active owner phase=outcome=aborted_before_switch, generation exact proof, rollback attempts zero.
- Captured immutable prefix exists uniquely and matches recorded owner/phase/total via `_audit_validate_prefix`; entire current journal has contiguous seq/owner IDs and begins with that exact prefix. Select owner and recorded phase from the sole formerly nonterminal `proof.requests` entry; select its unique `recorded_total` from `proof.active_journals` and its exact entries from `proof.active_journal_prefixes`. Join these by owner ID, not position; prefix DTOs do not themselves contain a phase.
- Compare `artifact.pre_counter` to `proof.snapshot.counter` and `artifact.pre_generation` to `proof.snapshot.generation`; do not invent `pre_*` snapshot fields.
- Full events EXACT `accepted, admission_closed, quiescent, protection_started, [protection_verified iff verified], aborted_before_switch`.
- Prefix is strictly before abort, cut at most four for intent/five for verified. No repeated info/plan/fence/stage/trailing event or substituted prefix. Staging remains forbidden even without artifacts.

### Receipt, baseline and observation order

P2 observer reused unchanged with actual lexical paths/owner/snapshot/artifact/absolute deadline. Present-intent receipt ALWAYS refuses; genuinely absent receipt allowed. This supersedes the older full-plan tentative-intent wording.

ONE overall `phase_guard('verify')` deadline bounds all observations (existing nested helper guards may construct capped budgets); pass `guard.deadline`, never remaining seconds, into baseline/receipt. Check budget at every boundary and immediately before return.

Ordered sandwich under `_cond`:

`eligibility/work/raw → S1₁ → I1₁ → I3₁ → projection → control₁/history → receipt₁ → baseline == proof.live_baseline → receipt₂ == receipt₁ → control₂ == control₁ → I3₂ == I3₁ → I1₂ == I1₁ → S1₂ == S1₁ → final eligibility/identity/config/proof/lock/work/raw → deadline`.

Compare whole immutable frames/pages/journal/inventory (including digest/identities)/S1/receipt observations. No second projection needed for identical inputs. No own open descriptor may survive into final raw check. No readiness bool, file mutation or state repair.

`reopen_pre_fence`, engine call/post-invalidation check/epoch+1/proof consume remain UNCHANGED. Audit refusals mean ZERO engine calls and no serving/epoch advance. Distinct late engine/post-invalidation faults retain exactly ONE attempted engine call, no serving/epoch advance, `_reopening` reset and no resurrected invalidated proof.

## TDD, milestones and acceptance

M0 prerequisites PASS above. Next append G1–G5 behavioral tests and run the FULL modified module RED before any product edit. Save original exit correctly, not piped/masked. API-absence/old refusal is valid RED; fixture/TypeError errors are not. Initial test write within five necessary reads/calls or report the specific blocker; avoid history/whole-source exploration loops.

- G1 dispatch and legacy refusal (no lock/fake/later attach); zero route no expensive observer dependencies; retain Q4.
- G2 real-lock intent-only positive, unchanged leftover bytes/inode/control semantics, lazy engine, epoch+1 once/proof consumed; re-drain refuses with retained artifacts. Frozen nine main oracles must all become PASS, never edited/skipped/xfail.
- G3 real seeded WAL service variants per M0: normal session BEFORE acceptance, admission_closed→drain→quiescent→real protection; authoritative service abort, tentative marking fault only, genuine absence via public control abort. No test-module imports or mocked positive verifier behavior. Assert no initialization/migration/healing during REOPEN, not setup; unchanged source/protection/receipt payloads. Control SQLite reader side effects are not falsely counted as arbitrary backup-root byte invariance.
- G4 every predicate/observation both-pass drift: lock/config/PID/active-controller/work/raw handle; role/entry/count/companion/alias/unknown/stage/old/temp; row/pair/fence/snapshot; page/history/prefix/outcome/generation/extra owners; receipt/baseline DB-byte/inode/managed/family drift. External milestones must prove hooks actually fired, and assertions must remain outside generic catches.
- G5 observation errors, deadlines, in-audit proof invalidation zero engine calls; late engine/post-check faults one attempt/no serving. No silent skipped/account-conditioned evidence.
- G6 cover all NEW executable safety lines/branches, no exclusions; minimal implementation/refactor only in owned new helpers; preserve all old test bytes and product methods outside narrow scope.

Worker runs targeted audited/lifecycle/auth/bootstrap/drain/route/baseline suites and format/F/configured-Ruff delta only. Main performs exact AST/byte/nonowned/oracle/status audits, independent probes, fresh actual-diff security review and testing, and FULL eleven-module recovery/C7/C6 integration using `B-S2b-P3-main-verify.py`. Every module ≥80% and no immediate ratio decrease; maintenance floor 1437/1503, at most 66 missing/four historical excluded lines, no new missing lines/exclusions. Other ten immediate floors from `B-S2a-R1-main-check-result.json`. Configured lint existing maintenance16/test3 baseline is debt, not absolute clean; require no new diagnostics. Full global backend/frontend/browser/native/production remains F, not waived.

## Fresh exact-plan review disposition

Requested-Fable read-only reviewer `a67aca98ee8a68d24`: GO with two text/check amendments, both completed before freeze. Main AST-scanned the frozen 214-case module and nine main oracles: neither old installation/generation refusal text nor new nonzero-audit text is asserted, so no error-message contract conflict was found. Exact owner/phase/total/prefix sources and snapshot counter/generation field names are clarified above (phase comes from proof.requests, not prefix entries). Directory role correction was independently source-confirmed; no scope/acceptance change. Requested versus exposed identity remains unverified; agy NOT RUN. Existing full eleven-module floor and independent review requirements remain binding.

## Delegated judgment / residual availability limit

Planner recommends keeping the already-reviewed under-`_cond` audit rather than modifying serving protocol to scan outside the lock. Main adopts within the approved design: stronger continuous authority/gate binding and exact existing serving transitions outweigh an unsolicited concurrency refactor here. A large bounded hash can hold this lock up to the verify budget and block competing admission calls; if invoked on an event-loop thread it can stall that loop. This availability/performance limit is recorded for coordinator/API integration before user-facing completion, not claimed solved. No new risk waiver or scope expansion is granted. Repeated observations remain bounded trusted-process checks, not atomic/malicious-ABA proof.
