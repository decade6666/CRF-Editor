# B-S2b P1 — Bound Drain Proof and Zero-Route Staging Refusal

## Authority / sequencing (exact writer contract)

S2a/R1 ACCEPTED, SHAmaintenance2d17d454… (`B-S2a-R1-main-gate.md`). Original S2b plan3498bd… remains immutable historical full contract; this successor refines sequencing/private annotations only. First writer mechanically ended during reads:0edits/tests/failures, main656sources/oracles/HEAD/status+newtestabsent unchanged, completion confirmed. Read-only Fable a8dc28f6 recommends three serial pieces: P1 capture/Q4, P2 private receipt, P3 complete audit+dispatch. Same two paths, Sonnet role, no overlapping writer, full S2b acceptance still after P3. No restart of counters/budgets.

EXACT TWO write paths, ONE requested-Sonnet writer:
1. `backend/src/services/system_maintenance.py`: only changes below, new `_audit_*` private helpers at EOF as needed.
2. NEW `backend/tests/test_system_recovery_lifecycle_audited_reopen.py` (later P2/P3 append to this file).

All other files read-only, including existing tests/helpers/S2a helpers/control/bootstrap/generation/DTOs/config/docs/taskrecords. No Git/live/realdata/config/settings/deps/install/runner/cleanup/external transfer, no recursive helpers. Tool denial/block => STOP, no retry/reroute/bypass. Main owns oracles/records/acceptance. NO nonzero audit verifier/placeholder/dispatch in P1; legacy nonzero rejection stays intact.

## Exact private annotation refinement

Coverage7.16.2 autoexcludes TYPE_CHECKING blocks (Context7 official changes7.10.1); original plan allowed these but also requires exactly4historical exclusions. Do NOT evade regex, change coverage settings, add exclusions, eager-import bootstrap/inventory or add dependency edges. Read-only advice ac146492 identified conflict; fresh a688095d recommends explicit opaque stored fields with exact runtime validation as a private implementation refinement.

Append after6existing `_DrainProof` fields:
```python
    config_paths: object | None = None
    process_lock: object | None = None
    active_journal_prefixes: tuple[tuple[str, tuple[RecoveryJournalEntry, ...]], ...] = ()
    live_baseline: _LiveBaseline | None = None
```
Ordinary additive import RecoveryJournalEntry from ALREADY imported pure system_recovery_types is permitted. No TYPE_CHECKING or new top-level runtime service imports. Keep single existing _LiveBaseline; future annotations already enabled. Lost static constructor-argument precision for2opaque fields is explicit, not lost runtime safety: validators bind each stored reference once, require exact `_LexicalPaths`/`ProcessLockHandle` locally before attribute access and preserve identity/registry/path/PID/verify checks. No Any substitution. At capture, values are actual frozen I1 path object and actual registered lock. Test exact classes and stale/lookalike/unregistered rejection. No user-visible/wire/persistence contract changed.

## Allowed existing edits (everything else AST identical)

1. Add separate pure type import above (existing import nodes unchanged).
2. Append exactly4fields to frozen `_DrainProof`.
3. In `drain_for_maintenance`, only change call to `_capture_drain_proof(deadline=deadline)`; existing absolute monotonic deadline retained.
4. `_capture_drain_proof(self, *, deadline: float | None = None)`: preserve existing initial guards, inspection INITIALIZED/TOTAL0/no pending/activeDB/snapshot, control status/request/page/journal bounds and final lock check. Save exact immutable full active journal pages with old totals for ALL active requests, even lockless. Add candidate capture below.
5. `_verify_reopen_authority_locked`: after existing proof/config/lock checks, BEFORE inspecting/dispatching any artifact state, refuse staged_verified in recorded active phase or captured prefix. In its existing current-journal loop after completeness and before old suffix comparison, refuse staged_verified anywhere (including seq<=oldtotal). Every other statement and exact single-abort suffix test unchanged. No I1/I2/I3/S1/receipt/baseline/newdependency calls on zero reopen. Nonzero continues existing failure. `reopen_pre_fence` completely unchanged.
6. New private `_audit_*` helpers/classes/constants at EOF ONLY for capture/lock/prefix/Q4; no unused receipt/projection/audit-dispatch code in P1.

## Eligible capture (same runtime predicates as full plan)

Sample actual attached lock under `_cond` at initial boundary; old failing attached verifier still fails before eligibility. No lock, verify-only/nonexact substitute, no active request or any staged active phase/history => legacy-only proof, no baseline/path/lock bindings; keep prefixes. These cases preserve old drain behavior, NOT audited eligibility. For actual exact-class attached lock + unstaged active request, ANY candidate failure => existing state_refused/closed gates/no proof, NEVER silent legacy downgrade.

Local imports only on candidate path. Candidate checks:
- one nonterminal owner, unique complete request IDs, status in-progress, inspection active_request_pending, owner generation==inspection.snapshot.generation, outcomeNone/rollback_attempts_used0.
- valid immutable prefix DTOs: seq1..total/request_id match. Permitted event prefix of accepted,admission_closed,quiescent,protection_started,protection_verified; exact cuts1/2/3/4/5 map to accepted/admission_closed/quiescent/quiescent/protection_verified. No duplicates/plan/fence/staging/aborted event. Actual total captured matches prefix count. Broader old legacy observations remain as before; stricter predicate only for actual candidate.
- original lexical I1 `_lexical_paths` object, `_runtime_root_mismatch`None. Bind once before candidate observations; compare later to ORIGINAL values/configobject, not freshly rebased pair. If original legacy observation predates binding repeat initial sample AND compare to original, never silently rebase.
- exact ProcessLockHandle; handle path == lexical DBparent/LOCK_NAME, pid current, notclosed, verify success. Under bootstrap._lock_state_lock require `_held_locks.get(os.path.abspath(str(expected_path))) is handle`. Same sampled object `is self._process_lock` both boundaries. Registry check read-only/short; no registry mutex across scans, no acquire/replace/manufacture/release.
- controller active registration is self, correct ownerPID, admission/engine closed/publiccode in-progress. Take checks and BOTH quiescence probes under `_cond`: ordinary active/children/workers0 and inclusive children/workers0; only coordinator roots may remain. Don't hold engine lock across scans.
- direct public read-only `count_retained_pairs_for_admission(owner_id)` on both observation sides validates durable restoreowner slot. Compare returned value, not totaloccupancy (own incomplete pair discounted). Errors propagate.
- existing absolute deadline before/after ALL candidate work/final observations, passed synchronously as deadline=deadline to unchanged `_capture_live_baseline`. No hashing thread or timeout-only cancellation claim.

Sandwich baseline between matching full inspection/status/request/journal+owner observations and paths/lock/controller/quiescence checks; compare whole immutable transient DTOs, not only phase/count. Own descriptors/control close reliably before final publishing. New proof fields hold original paths/lock/prefixes/baseline only; no bulk request DTOs/bytes persisted. Existing caller turns any candidate exception into state_refused/blocked/no proof. Never add fresh300s budget to drain; existing no-candidate cases get no new deadline dependency.

## P1 tests / handoff gate

TDD newfile RED first. Synthetic existing lifecyclehelpers, actual process lock/session, no test-module imports. Read only original controller ranges (~165,558,717-858) and referenced APIs as needed, NOT whole source trees/types/spec histories. State what exact missing range is needed instead of dumping everything.

Required:4defaults; lockless/verify-only/staged legacy-only proof with savedprefix and no baselinecall; failing attached verifier unchanged; real registeredcandidate proof actualobjects+baseline; unregistered concrete matchingfd/path handle refuses; owner/generation/pages/prefix duplicate/phase mismatch/no-downgrade; before/after config/lock/request/journal/snapshot drift; deadline expires synchronously; ordinary/coordinator-child/workers boundary checks; cold import orders and no eager new service edge (only safe pureDTO import), no new exclusions; normal zero accepted→abort still reopens once, progressed→abort still refuses, staged-before-drain and currentprefix staging refuse atzero.

Frozen main9oracles remain unchanged. After P1 the nonzero legitimate positive MUST still fail at existing gate; other relevant expectations should pass. Run all9 and record exact observed intermediate result (expected1RED8PASS, investigate rather than hardcode). Passing nonzero negatives through old blanket refusal is NOT evidence of their future audit gates. Do not skip/rewrite/xfail this positive or label whole S2b accepted. Final P3 must make ALL9+fullacceptance green.

Per-handoff run newfile + old6files (lifecycle_admission/auth_bridge/bootstrap/drain,route_drain,live_baseline), baseline225PASS; maintenance targeted1064/1130(66missing,4oldexcluded); full accepted1066/1130(64missing). Compare like scopes, >=80%/no ratio decrease/no new safety gaps/no addedexclusions, format/F/diff. Full original11module/C7/C6 acceptance retained for after completeP3; P1 is a reviewed bounded cumulative handoff, not final product acceptance.

Main scopeaudit: only fields/call/capture/twoQ4guards + newprivatecapturehelpers; ALL S2a AST and original unrelated nodes unchanged;656source freeze/nonowned/head/status/oracles stable. Main actualdiff/security review, independent targeted tests before subsequent writer. No partial readiness or fullS2b acceptance.

## Final read-only review

Fresh requested-Fable afc15403: GO for P1 only, named edit anchors verified in archived preimage; line558 is method start, not exact capture call line. Main retains acceptance; malformed/drifted concrete candidate never becomes legacy-only. No new user-owned decision, productfile, exclusion or runtimecontract relaxation. No source/test changes occurred before freeze.
