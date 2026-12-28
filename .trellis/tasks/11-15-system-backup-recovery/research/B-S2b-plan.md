# B-S2b — In-Process Audited Pre-Fence Abort Reopen (reviewed contract)

## Gate / scope

Prerequisite now satisfied: S2a/R1 ACCEPTED as unused baseline only (`B-S2a-R1-main-gate.md`): main25PASS/sourceGO/independent106PASS/full947+623+463PASS25skip,11ratios held. This plan still requires main input freeze before writer. Human Q3 = in-memory DB hash/identity + managed stat proof, in-process only; Q4 = staged abort blocked interim and provenance before C8 completion. Original B goal covers this integration; no new architecture/dependency/runner/public API. No startup/production/Git/cleanup/private transfer.

ONE requested-Sonnet sole writer, EXACT TWO paths:
1. `backend/src/services/system_maintenance.py` — exact existing edits below + new `_audit_*` private helpers/constants/types at EOF. All S2a baseline functions/DTOs/constants/imports, ticket machinery, admission, wait/adapters, exports and unrelated controller methods unchanged.
2. NEW `backend/tests/test_system_recovery_lifecycle_audited_reopen.py`.

Every existing test/helper, generation/I1/I2/I3/control/service/bootstrap/database/auth/schema/config/docs/task record read-only. Main owns independent tests/evidence/acceptance. No recursive agents. Tool denial/block => STOP, no retry/rewrite/helper/provider/settings bypass. No fixes justified by unrelated findings.

## Source-reviewed decisions

Read-only planner a32e1b26 resolved exact DTO/reason/count/receipt/Q4 semantics; main independently checked `count_retained_pairs_for_admission` (restoration owner check; own incomplete pair discounted), ProcessLockHandle/LOCK_NAME, Projection DTOs and inherited entry/pair reasons, receipt document/abort order and timestamp validator. Requested Fable advice, not permission/identity/runtime proof. Agy NOT RUN (prior privacy-safe invocation unavailable).

- No count subtraction or relaxed legacy TOTAL. Drain still requires TOTAL0.
- No post-fence reopen; every I3 fence evidence must be successful None.
- New route requires a real continuously-associated verified lifecycle handle from candidate drain, not lockless/verify-only substitute/later attachment.
- Old zero route retains behavior EXCEPT explicit Q4 staging refusal; no expensive audit dependencies on zero.
- Repeated observations provide bounded stability checks under serialized trusted-process/lifecycle assumptions, NOT an atomic cross-store or malicious-ABA proof.

## Exact allowed existing edits

1. Add separate additive import statements only; do not reorder/refactor existing imports. `TYPE_CHECKING` plus type-only `_LexicalPaths`, `ProcessLockHandle`, `RecoveryJournalEntry` imports permitted; runtime service/DTO imports remain local to new paths to avoid bootstrap cycles.
2. Append EXACT four default fields to existing frozen `_DrainProof`, after six existing required fields (all old fields/order unchanged):

```python
    config_paths: _LexicalPaths | None = None
    process_lock: ProcessLockHandle | None = None
    active_journal_prefixes: tuple[tuple[str, tuple[RecoveryJournalEntry, ...]], ...] = ()
    live_baseline: _LiveBaseline | None = None
```

3. In `drain_for_maintenance`, change only `_capture_drain_proof()` call to `_capture_drain_proof(deadline=deadline)` (same existing absolute monotonic deadline).
4. `_capture_drain_proof` gains `*, deadline: float | None = None`, saves immutable existing active journal pages as prefix fields for ALL active requests (including lockless). Existing status/phase/pages/totals/zero-TOTAL refusal remains. Candidate-only integration below; no error→None downgrade.
5. `_verify_reopen_authority_locked`: Q4 guard on recorded active phases/prefixes before dispatch; narrow dispatch to new private `_audit_verify_reopen_locked(proof, inspection)` ONLY for legacy `BLOCKED_ARTIFACTS` and positive artifact_count. Return on audit success; never catch and fall back to zero. In existing zero journal loop add Q4 check on entire current journal before existing suffix comparison. All other old zero statements/validation/order/messages unchanged.
6. Add private method `_audit_verify_reopen_locked` to controller (body may delegate private `_audit_*` helpers). NO change to `reopen_pre_fence` serving transitions, invalidation check, finally, epoch increment, proof consumption or engine call. New verifier performs final checks before returning to existing engine reopen. Distinguish later faults: existing engine reopen itself may raise EngineQuiescenceError after ONE attempted call; existing post-invalidation check runs AFTER that call. For those late faults require no admission/epoch advance, _reopening reset, no resurrected invalidated proof; do not change existing method to relabel those errors or require zero calls. Final-verifier-detected invalidation requires zero calls.

## Capture / candidate protocol

Keep initial PID/config/process-lock checks, `inspect_installation` INITIALIZED/no pending/TOTAL0/active DB/snapshot, complete bounded status/request pages and active-journal checks. Capture exact full active `journal.items` along with old totals. Capture runs outside `_cond`; sample the lock/controller/gates and run BOTH quiescence probes under `_cond` at each boundary, without holding it unnecessarily across unrelated waits. New audit itself runs under existing `_cond`. Prefix IDs/seq1..total must be coherent.

Sample actual process-lock object before observations. No lock, no active request, or any staged active phase/history => legacy-only proof (new fields None except captured prefixes; no baseline). An existing attached failing lock still raises by old verifier. A verify-only fake is not audited eligibility; no manufacturing lock.

For actual attached ProcessLockHandle with active unstaged owner, require all candidate conditions (errors refuse drain, not downgrade):
- one nonterminal request, unique full request IDs, proof status in-progress, installation pending active request; request generation=snapshot, no outcome/rollback attempts; valid exact prefix described below.
- lock path equals lexical DB parent / bootstrap.LOCK_NAME; type(lock) is EXACT ProcessLockHandle, same actual object, verify success, not closed/PID mismatch. Under bootstrap._lock_state_lock require bootstrap._held_locks.get(os.path.abspath(str(expected_lock_path))) is that handle, proving registered exclusive acquisition (constructor+verify alone do NOT prove it). Check at BOTH capture and BOTH audit boundaries, never hold registry mutex across scans/acquire/mutate bootstrap. An unregistered/mismatched concrete handle is candidate ERROR, not legacy downgrade. No-lock/verify-only substitute may remain legacy-only; current active controller identity is self, ordinary admission/engine gates closed/in-progress public state. No ordinary work, children or live workers including coordinator family (root coordinating ticket alone can remain).
- bind original I1 `_lexical_paths` and `_runtime_root_mismatch`, no config root drift; check deadline before candidate work.
- `count_retained_pairs_for_admission(owner_id)` confirms actual restore-owner slot on BOTH observations; compare returned count, do NOT call it total registry occupancy.

Sandwich `_capture_live_baseline(config,deadline=deadline)` synchronously between matching full installation/status/request/journal observations, same paths/lock/controller/quiescence/owner checks and final original deadline check. Compare transient full DTO observations, not only phase/count. Existing control reads happen through existing APIs/try-finally close; no nested writes/schema initialization. Do not store bulk request DTOs/bytes, only exact prefix and four new fields. If path binding begins after first observations, repeat initial observation under the binding before hashing AND require equality with the original initial observation; never silently rebase to a later state. No candidate failure silently produces legacy-only proof. Existing caller turns error into state_refused/no proof/closed gates.

## Shared Q4 guard

Before artifact dispatch reject `staged_verified` in ANY recorded formerly-active phase or captured prefix. In zero route's existing active-journal loop, after completeness and before existing new_events test, reject it anywhere in current journal (including seq<=recorded_total). No new control read on zero. Keep exact old `new_events == ['aborted_before_switch']` and prior identity/phase/terminal checks. Thus already-staged-at-drain → abort-only → no artifacts is refused. Nonzero full exact history below also refuses all staging, even with protection-only leftovers.

## Audited nonzero branch — ordered predicates

Keep outer `_cond`/PID/proof identity/gates/_reopening checks. Every AUDIT-VERIFIER observation error (including parsing/storage/unknown metadata) propagates as generic `MaintenanceStateError` with chained cause; no file/config/credential/payload leak, no repair. Do not reopen engine/admission or advance epoch on failure.

### 1. Eligibility / work

Proof has exactly one formerly nonterminal owner, status in-progress, live baseline/paths/actual lock present. Same config object AND original four lexical values/runtime equivalence; same registered concrete lock object/path verified (including registry identity check described above), active controller self, proof object still current, gates closed and in-progress public state, correct PID. Retain ordinary work probe; additionally `_quiescence_probe_locked(False,None)` children+workers zero (only coordinator roots may remain). No unexplained raw DB-family handles via existing `database._count_open_database_family_handles(bound_db_path)`; cannot dispose an unexpected new engine to make check pass. Check again at end after own descriptors close.

Legacy BLOCKED_ARTIFACTS has snapshot=None/active_db_present=False defaults; do not treat those as evidence.

### 2. S1 / I1

`inspect_anchor_binding` = AUDIT_ANCHORS_BOUND, positive count=supplied legacy count, marker/control/C8/active DB present, pending None/active request False, exact proof snapshot.

I1 complete/unknown_reserved_count0; scopes complete/absent only (normal shared upload roles and marker scope okay); entries only canonical protection kind with fixed RESOURCE_KINDS role, no companion/newline alias; unique roles. Reject stage/old/marker-temp/unknown/alias/link/untrusted/wrong-type via explicit shape + I2. Require count==len(I1.entries), NOT scopes count: both scans count each recognized reserved name once for accepted stable nonaliased inputs. No count subtraction. Intent may have fewer than four present roles.

### 3. I3 / exact ownership

One coherent read_artifact_metadata frame: snapshot equals proof/S1, registry present, protections and pairs each page limit100/total=len(items)=1; exact one FenceObservation(owner,None), never omitted/error-as-None. Sole protection.request_id and pair.request_id equal formerly nonterminal owner, IDs match; pair incomplete and protection_id/old_generation_id/activated_at None. Artifact installation_id/control_id/pre_counter/pre_generation EXACT proof. No older terminal owner, unrelated row, active pair or non-None fence. I3 refusals (>100 history/any prepared/corruption) propagate.

### 4. I2

Call pure projection over exact I1/I3 inputs. Require coverage complete, coverage_reasons empty, snapshot equal, totals/outputs 1protection/1pair; input inventory status/digest/unknown/scopes+entries same semantically (I2 normalizes order, so multisets/equality by identity, NOT positional zip). Projected entry multiset exactly I1 entries; each entry token and projection.protection_id equal artifact.protection_id.

For artifact.state intent use reason tuple ('intent_unfenced',); for verified use ('verified_incomplete',). Every ENTRY, PROTECTION and PAIR classification owned_incomplete and exact SAME singleton reason. Match all output IDs/request/pair/state/metadata_state to actual rows; nullable projected pair protection_id matches pair. Present roles exactly entries; missing roles exact four-role complement; invalid/unobserved empty. Verified requires allfour roles. No metadata_verified_retained/unknown anywhere. Explicit None fence remains required because I2 verified_incomplete alone can include a committed fence.

### 5. Status / request / history

Status normal; complete bounded unique request page, same total and ID set as proof; previously terminal phases unchanged. Sole former active owner now phase=outcome=aborted_before_switch, generation proof, attempts_used0. Full bounded journal of owner seq1..total/owner IDs; immutable captured prefix equals initial DTOs and its length matches recorded_total. Exact COMPLETE sequence:

`accepted, admission_closed, quiescent, protection_started, [protection_verified iff artifact verified], aborted_before_switch`.

Drain prefix cuts1/2/3/4/5 correspond to phase accepted/admission_closed/quiescent/quiescent/protection_verified, strictly before abort. No repeated informational/plan/fence/staging/trailing events or substituted old prefix. Previous terminal requests cannot supply artifacts.

### 6. Optional abort receipt (read only)

One `_audit_*` observer at original backup root `/recovery/receipts/<validated-owner>-aborted.json`; require trusted existing backup root. Reuse S2a `_baseline_open_chain`, `_baseline_stat_dict`, `_baseline_FILE_FLAGS` (NO changes to them). Missing component/leaf allowed ONLY explicit chain absence or initial no-follow stat ENOENT from trusted parent; no open/read error→absence. Existing receipts dir service-owned0700; leaf regular/service0600/nlink1/size1..MAX_RECEIPT_BYTES. Pin parent, fd-relative nofollow+nonblock open, pre/opened/post/named identities, bounded complete read, reliable closes and no retries; rewalk chain/absence or parent+leaf identity. Return comparable chain/missing-edge identity+leafmeta+SHA only, not payload. No creating sidecar dir/receipt, service instance, publisher or abort-authority getter.

JSON exact `_RECEIPT_FIELDS` and `_RECEIPT_FORMAT` imported locally from service, strict canonical_bytes equality (duplicate keys/noncanonical fail); match request/protection/manifest EXACT row (intent None cannot corroborate nonnull), proof generation, outcome aborted_before_switch/direction pre_fence_abort; binding_digest/plan_sha256/state_digest/rollback_attempt None. Timestamp `_valid_timestamp`, ASCII UTC Z (validator alone allows offsets); authority+phase authoritative/aborted_before_switch OR tentative/quiescent for intent, tentative/protection_verified for verified. protection_started is event not phase. Absent receipt valid; receipt_sha None not absence proof.

### 7. Stable observation sandwich / completion

Under existing condition lock and _reopening:
`eligibility/work/raw → S1 → I1 → I3 → I2 → status/page/journal → receipt → new baseline == proof → receipt → status/page/journal → I3 → I1 → S1 → final identity/lock/config/proof/work/raw/deadline`.

Repeated observations identical (whole immutable frames/pages/prefixes/inventory incl digest and identities, receipt proof, S1 DTO), no second projection for identical inputs. One overall `phase_guard('verify')` budget spans entire audited work and baseline receives `guard.deadline` (absolute timestamp, NOT numeric remaining() duration). S2a internally constructs its own capped guard; “one budget” does not mean exactly one constructor. Own handles/control closed before raw check; no engine lock held during scanning. Return only after full success to existing `reopen_engine_after_abort`; preserve post-invalidated-check/epoch+1/proof consumption. Jobs/restart/coordinator activation readiness is NOT closed by this low-level reopen method.

## Required tests / main acceptance (final review may tighten)

TDD before source changes, new module only; old tests unchanged. Public helpers from lifecycle/storage helpers, synthetic tempDB/files, real ProcessLockHandle/session for positive audited flow; no test-module import/real credentials/config/services.

Positive: intent-only public intent+canonical leftover+public abort transition; real seeded WAL-mode service protection without staging then abort (authoritative, tentative+SHA None via fault marking only, genuinely absent receipt). Verify exact epoch+1/lazy engine, no bootstrap/migrations/healing/production writes, source/protection/receipt bytes unchanged and durable control semantics unchanged (control read transactions may create/checkpoint trusted WAL/SHM; do NOT assert whole backup-root bytes/parent metadata invariant), re-drain still refused with leftovers.

Negatives cover every gate: no/attached-later/replaced/verify-only fake lock, an unregistered actual-class handle wrapping a real matching file descriptor/inode, config drift, coordinator children/workers/rawfamilyhandle, unknown/extra/name-alias/stage/old/temp/companion/missing verified roles, active/committed/prepared fence, snapshot/I1/I3 drift on first/second read, extra/oldterminal owner, malformed journals/>100/duplicate protection_started/plan_recorded/mutated prefix/staged with or without artifacts including pre-drain, receipt malformed/noncanonical/duplicate/oversize/link/mismatch/authority/time, live DB bytes/inode/managed changes/unsafe family, observation errors/deadlines/proof invalidation. Audit-observation refusals keep epoch/gates/proof safe, zero engine-reopen calls. Distinct late engine/post-invalidation faults follow the unchanged one-attempt/no-serving semantics above. Do not disable checks or mock required positive behavior; instrument true faults/milestones outside generic wrapper. Zero route no I1/I2/I3/S1/baseline/receipt dependencies and old tests remain green; Q4 regression explicitly stronger.

Main freeze current accepted S2a product/oracles/HEAD/status, ownership + AST scope audit; independent RED/probes; fresh testing-only run and exact-diff/security review; full11module recovery/C7/C6/format/F/diff, >=80%/no immediate ratio decrease, original4exclusions only, every new safety branch tested. Whole backend/frontend floors/browser/native/production stay F. No implicit acceptance on worker green.

## Fresh plan review / freeze disposition

Requested-Fable Plan a16563ba: GO-with-changes. Main source confirms acquire_process_lock registry key+assignment occurs only after flock success (bootstrap197–240), release removes object. Required acquisition-provenance fix and all timing/late-error/receipt/control-sidecar clarifications above applied. Real service fixture: seed DB/managed roots privately in WAL mode and close handles before drain; create real normal hermetic session BEFORE request acceptance, then admission_closed→drain→quiescent→service preprotection→abort without staging. Authoritative variant uses service abort; tentative faults marking only; absent verified receipt uses service preprotection + public control abort transition, not deleting an artifact. Assert no ordinary init/migration during REOPEN, not setup. Do not relax S2a if fixture fails.

Main actual process-lock provenance and type checks plus prefix/projection DTO reason semantics source-reconciled. Initial main8probes:3RED/5PASS (legitimate intent reopen, new proof fields, all-zero staged case); strengthened v2 adds a real matching-file/inode unregistered concrete handle and is4RED/5PASS, original exit1. Scope stays exactlytwofiles, no user-owned new goal/risk/permission choice. No grant to arbitrary constructor handles, startup, source selection or job readiness.
