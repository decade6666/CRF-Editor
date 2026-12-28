# B-S2b P1 R1 — User-Authorized Single Config-Binding Repair

## Authority and stop boundary

Human answered **授权一次限定修复（推荐）** to the formal question after P1 diagnosed-round NO-GO. This explicitly accepts retaining the historical full-matrix RED ordering gap (not retroactive TDD), permits ONE bounded repair+verification for M1/M2 in the SAME TWO files, preserves prior counts and forward TDD/checks, and does NOT authorize P2, other fixes, model/provider/settings/dependency/Git/live/cleanup changes. No automatic replacement or second repair if this round fails substantive acceptance. Main owns synthesis/acceptance. No active prior writer.

S1/S2a-R1 remain bounded accepted foundations. Previous two zero-edit delivery misses and consumed failed diagnosed P1 round remain recorded. Original P1 plan8316da45… historical. Current repair preimages: maintenance c74c6eaf…, test acdda554…; exact evidence `B-S2b-P1-main-gate.md`.

## EXACT write scope

One fresh requested-Sonnet writer:
1. `backend/src/services/system_maintenance.py`: ONLY `_audit_sample_candidate_boundary_locked` and `_audit_capture_drain_candidate` edited as below.
2. `backend/tests/test_system_recovery_lifecycle_audited_reopen.py`: ONLY `_baseline_mutation_drift`, `test_candidate_capture_should_refuse_before_or_after_observation_drift`, and mechanical argument additions in `test_audit_sample_boundary_should_check_lock_and_helpers`; append focused reference-identity regression tests. All other old test/import/helper AST unchanged; all old assertions retained/strengthened.

Everything else read-only. No new product files/helperframework/control/bootstrap/callers/DTO/othercontroller/S2a changes. No P2 receipt/nonzero verifier/dispatch or cleanup. Scratch only `/tmp/crf-c8-s2b-p1-r1-worker/` (create, no cleanup). Main evidence `/tmp/crf-c8-exec-8J0sYD` read-only. Tool denial/block => STOP no retry/rewrite/reroute/provider/settings bypass. No recursive agents. One execute+verify round only; genuine implementation failure => stop, not blind new cycle.

## M1 — config-reference binding at BOTH boundaries

At `_audit_sample_candidate_boundary_locked` add REQUIRED kwonly `config: Any` before existing args. Inside existing `with controller._cond`, FIRST require `controller._config is config`, fixed generic message `candidate controller config identity changed`, THEN retain all existing lock/gate/work/registry checks and order. No default/fallback/ducktyping/copy/path-only equality.

At BOTH call sites in `_audit_capture_drain_candidate` add only `config=config`. Keep current early identity check, lexical checks, both full control observations, original paths and same-lock semantics, deadlines and return unchanged. This binds the original object under condition lock at initial/final boundaries; does not claim atomic publication or malicious ABA protection.

## M2 — real drift with independent milestones

Correct `_baseline_mutation_drift` config case from `str(Path(config.upload_path) + '-drifted')` to `str(Path(config.upload_path)) + '-drifted'` (or equivalently safe fstring). No other drift behavior changed.

Strengthen the parametrized `test_candidate_capture_should_refuse_before_or_after_observation_drift` wrapper to record actual mutation completion AND baseline entry/success/exception milestones, then assert them OUTSIDE drain's broad Exception boundary. For after case require actual baseline completed before successful mutation; for before config case, intended path mutation occurs before capture (actual helper may validly refuse itself or be refused by final binding, but no TypeError accepted). Explicitly assert configured string actually changed, no TypeError cause, expected milestones for all drift cases. Do not blindly require helper success in before cases where real drift appropriately refuses during capture. All original state_refused/proof/gate assertions remain.

New integration regression(s): `copy.deepcopy(config)` distinct object, SAME four paths, real registered lifecycle lock and real `_capture_live_baseline`, replace `controller._config` immediately before or after real baseline execution, record actual replacement and actual baseline milestones externally. Drain must return state_refused/no proof/closed gates, not drainedTrue. No required positive behavior mocked. Include normal same-object candidate control, existing valid candidate test already supplies one. New unit boundary identity test may directly verify rejected replacement under `_cond`, retaining existing lock checks. Local test imports only if needed; no eager source import change.

Update two direct test calls to the changed helper signature with `config=config` mechanically; these are required call-site consistency, not unrelated test rewrites. Add identity unit assertion as a new appended test if convenient; don't rewrite unrelated unit test bodies.

## TDD / verification

Before ANY product edits:
1. Write new reference-replacement integration regression and correct/strengthen drift tests, then run FULL new module. Reference regression MUST fail for real drainedTrue (not collection/TypeError). Existing implementation remains original preimage. Preserve command/exit/logs and actual milestones.
2. Mechanical test signature call changes can be applied together with production signature only AFTER genuine reference RED; do not substitute missingkwarg TypeError for M1 RED.
3. Minimal product fix, GREEN once, targeted/coverage/quality. No further repair round on substantive failure without main/user (this is one authorized round). Invocation-only/setup errors faithfully classified, never weakened assertions.

Commands: explicit `cd /home/decade/crf-editor-c8-exec/backend && CRF_DISABLE_BACKGROUND_JOBS=1 PYTHONDONTWRITEBYTECODE=1 COVERAGE_FILE=/tmp/crf-c8-s2b-p1-r1-worker/<label>.coverage /tmp/crf-a1-pytest.sh <targets> -c pytest.ini -p no:cacheprovider -q --tb=short --basetemp=/tmp/crf-c8-s2b-p1-r1-worker/<label>-basetemp`.

Targets only modified new module + lifecycle_admission/auth_bridge/bootstrap/drain,route_drain,live_baseline. Prior group279PASS, maintenance1201/1267,66missing,4originalexclusions. Require >=80%/no immediate equivalent ratio decrease/no new executable missing/same4exclusions. Main's frozen9oracles remain unchanged: intended intermediate1RED(nonzero legitimatepositive)8PASS; do not skip/xfail/rewrite. Main configreference repro nowPASS; diagnostic tests preserving falseexpression remain diagnostic historicalcontrols (not actual production test implementation).

Quality format/F-only on2paths + diffcheck; compare configuredfullRuff to preimage (10oldissues). Do not opportunistically fix those. No added skips/xfail/sleep/exclusion/configchanges. Source-scope audit ensures original baseline/controller/admission/nonzero refusal AST unchanged except2functions.

Main runs independent repros, target gate and fresh actualdiff/securityreview, independent test-only check. Only after all passes may main accept bounded P1 repair. HistoricalREDgap remains acknowledged and recorded. Whether PASS orFAIL, STOP at this bounded repair's report; no P2 action.
