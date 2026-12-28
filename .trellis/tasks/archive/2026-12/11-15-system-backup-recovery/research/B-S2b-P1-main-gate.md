# B-S2b P1 Original Main Handoff — Historical NO-GO

## Current continuation pointer

Human subsequently selected **授权一次限定修复（推荐）**, permitting ONE bounded M1/M2 repair+verification with historical RED gap explicitly retained, no P2 or count reset. `B-S2b-P1-R1-plan.md` owns exact two-file repair scope. The failed original diagnosed round and evidence below remain historical; it is not accepted or silently erased. Repair is ACTIVE, not yet accepted.

## Historical original disposition

P1 NOT accepted. The single diagnosed execute-and-verify round is consumed and failed its handoff criterion. No automatic repair/replacement/P2 dispatch. Previous two execution-delivery misses remain recorded; they were0productedits/tests and do not become failed code repairs. Current first actual implementation delivered code but has a verified capture invariant defect, false test evidence and a required preimplementation full-matrix RED ordering omission. Main stopped after read-only validation and temporary synthetic repros; no fix applied.

S1/S2a-R1 bounded acceptance remains valid. S2b/C8 not complete, startup/source/jobs/readiness not enabled. Nonzero reopen is still the old refusal, not a demonstrated unauthorized reopening.

## Worktree / frozen input / actual files

Worktree `/home/decade/crf-editor-c8-exec`, branch `task/system-backup-recovery-exec`, HEAD `e32c4663fa4a67aa47ffec4a5641d6b1f20d679d`, existing dirty C8 state retained. P1planSHA`8316da4595c7853748428d2024902a1e5c34d6b55d9fd84c9ad31dfc07d7eca1`.

Two allowed paths changed:
- maintenanceSHA`c74c6eafc8440abaa098e6c1620b3c5d5c279025766678b32493deac3b95cb89`
- new testSHA`acdda554278f17ab2239412de312bb4df5a44239e749a5185d6ea1d24b26643e`

Main AST audit0:655nonowned/SIX C/TWENTYoracles/HEAD/status stable; exact4defaultfields, onlydeadlinekwarg in draincall, pre-S2a+S2a/reopen-serving code unchanged, private capturehelpers only. Actualdiff reviewed by main and independent reviewer; no nonzero auditdispatch.

## Runtime / quality evidence — not enough for acceptance

`/tmp/crf-c8-exec-8J0sYD/B-S2b-P1-main-prepare-gate.py` then `B-S2b-P1-main-verify.py`, original bounded aggregate0:
- targeted7files279PASS, childexit0,0skip/failure/error.
- all9frozenfinaloracles childexit1:1FAIL8PASS; ONLY intended intermediate legitimate nonzero positive fails at original gate. This is preserved expected incomplete behavior untilP3, not whole-S2b PASS.
- maintenance1201/1267=94.7908%,66missing,4originalexclusions; targetedratio held, no addednewlogicmissing, source/status stable.
- format/F/diff children0. ConfiguredfullRuff not rerun in mainP1gate; old10debt not claimed fixed.
- fresh independent testing-only worker54PASS/1knownBlockingPortaldeprecationwarning/5.67s, originalexit0; no coverageclaim.
- fulloriginal11module/C7/C6 gate deferred to completeP3 by reviewedsequence, NOT waived.

## Verified must-fix findings

### M1 — stale controller-config object can produce a drained proof (MEDIUM)

`system_maintenance.py:1846` verifies controller._config identity only before baseline. `_audit_sample_candidate_boundary_locked:1807-1817` does not receive/check config. Final checks at1895-1900 validate the old local config's paths, not that controller still references that object. Replace controller._config with a distinct deepcopy using identical paths during actual baseline completion: final observations use old config and drain returns True/publishes old proof, contrary to original-object binding/refuse-on-drift contract. Existing later reopen check rejects an unchanged stale reference; no public reconfiguration API or reopen bypass demonstrated.

Main independent `test_B_S2b_P1_main_final_review.py` reproduces with real registered lock, real unchanged baseline and outside-wrapper mutation milestones: expected refusal FAILS, actual `drained=True`. Originalexit1,1FAIL2PASS/0.63s. Temporary test only; no product/test fix.

Recommended minimal repair (NOT authorized yet): pass original config to both controller boundary checks, require `controller._config is config` under `_cond` at each, preserve other lock/work/observation/deadline logic. Add separate distinct-reference replacement regression, not only in-place path mutation.

### M2 — two required config-drift tests pass via wrong exception (MEDIUM)

`test_system_recovery_lifecycle_audited_reopen.py:783-785` uses `str(Path(config.upload_path) + '-drifted')`. Path+str raises TypeError BEFORE assignment. Both before/after cases at803-822 therefore receive generic state_refused without real path mutation (before variant never reaches actual baseline). Main repro independently records TypeError, no mutation, before/after actual-baseline milestones:2diagnosticPASS confirm false evidence. A direct lexicalhelper test does not prove capture integration.

Recommended repair (NOT authorized yet): correct string construction, track successful mutation/baseline milestones and cause externally so broad Exception→refusal cannot hide setup bugs; retain original intended contract/assertions. Separately test stale config object above.

## Independent review / TDD deviation

Fresh requested-Fable reviewer a0f42401 **NO-GO**, found M1/M2; otherwise lock acquisition provenance, prefix cuts, before/after DTO observations, Q4 existing zero guard and lazy imports appear aligned. Remaining nonblocking evidence limitations recorded in report: failing-verifier reopen case also has unaborted request, recordedstage cases also currentstage, one tautological naming assertion. Main AST is independent scope evidence. Do not silently edit any of these after gate.

First real write toolcall3, initial actual defaults RED call4 (AttributeError), source first editcall50 verified from completed transcript. Worker candidly reports FULL new-file matrix was not written/run RED before product edits; temporarily restoring source without running that matrix does not provide missing historicalRED evidence. Main cannot labelTDDcomplete or backdate RED. This is a separate diagnosed-round acceptance miss even if a later fix passes.

## Required human decision / exact next plan recommendation

Retain all current changes/evidence; no rollback/deletion/Git operation. Recommend specific authorization for ONE bounded Sonnet repair+verification round in same2paths, addressing M1/M2 only: new regressionRED FIRST; minimal identity checks+testfixturecorrection; all279+newregressions, main9expectedintermediate, new main reviewreproPASS, fresh changed-source review, samecoverage/exclusions/scope. Explicitly accept the disclosed historical full-matrixRED-order gap (unrepairable retrospectively), without weakening forward tests/checks. No other scope/model/provider/permission changes. Do not auto-start this or P2 until user decides. Budgets/history remain, no reset.

Agy NOT RUN (prior privacy-safe invocation unavailable); requestedaliases/selfreport not identity/diversity proof; Fable-only executiondiagnosis partial. No Git/liveconfig/data/services/deps/settings/cleanup/private transfer.
