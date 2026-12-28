# A2b-A R1 — Two Confirmed Metadata Defects / Bounded Correction

## CURRENT — R1 delivered / worker GREEN / remaining verification BLOCKED

Worker a88a9772f971a2bfa returned/quiescent; reports two planned guards and nine appended tests. Main directly inspected logs: RED4FAIL46PASS, workerGREEN50/focus247PASS0/immutablemainprobes+isolation10PASS0. Main spot-read two guards at expected locations, not fullscopeaudit/independentreview/acceptance. PostGREENformat/F and freezeinspectiontoolsBLOCKED, no retry/rewrite. NewFORMALhuman“允许原验证调用各重试一次（推荐）”allows sameoriginalimplementer eachoriginalcallONCE; AUTHORIZEDBUTUNUSED because SendMessage schema tool returnsstub/no callableparameters. No replacementworker/maincommandreplay. SeparatelyrequiredlocalFablesourcereviewAgentBLOCKEDbeforelaunch/notretried. Noactivewriter/reviewer/command; R1-main-gate.md owns evidence/NOTRUN/limits. MainfullAST/hash/testcoverage/format/F/independentsourcereviewstillNOTRUN/BLOCKED. Source/oldtests preservation not certified by construction, priorfailedgate not independentlyclosed.

### Successful original writer launch history

Human FORMAL answer to the blocked-dispatch retry question: “允许一次原调用重试（推荐）”. Main retried EXACTsameAgentarguments once; actual launch requestedSonnet a88a9772f971a2bfa. This retry allowance is CONSUMED, not a standing bypass. Worker owns EXACTTWOpaths below, no other writer. No RED/GREEN/newcoverage/acceptance yet. Both plans actualcomplete/mainreconciled; sourcefreeze647/SIXC/FOURmainoracles/TWOpreimages retained. First blockedlaunch remains history/no productrepairfailure. Human previous assisted-plan method/cumulative9/prior8preserved; no model/provider/permissions/settings changes. Worker mustSTOPonanynewblockedtool, no retry/rewrite/delegation. Main owns actual independentgate afterhandback, prior2FAIL8PASSnotresolvedbylaunch.

### Previous dispatch blocker (superseded only by this formal one-retry authority)

Both planning results below are actualcomplete/mainreconciled. Main first implementation Agent call (requestedSonnet) was BLOCKED beforelaunch by auto mode: no usable claude-sonnet-5 evaluator answer. That attempt launched noagent/no productwriter/no productedits/RED/GREEN/newcoverage. Main stopped and obtained formal one-retry authority before the actual unchanged successful call above. No source upload, alternate writer or permission bypass occurred.

## Authority / current dispatch prerequisites

2026-12-18 FORMAL human answer to the exhausted-budget question: “agy+fable并行辅助设计计划然后交给sonnet执行，后面碰到类似的阻塞都采用相同的方式”. Current two-defect correction is authorized, cumulative9 with prior8 preserved. Later similar technical blockers use this assisted-plan/Sonnet process without per-stage process confirmation; material scope, two-failure diagnosis, denied permission, private transfer, live data/services, deployment, deletion and Git remain independently gated. No model grants permissions or waives failures.

Main original A2b-A gate remains FAILED:8PASS+2FAIL/original1/0errors; source and private oracles preserved. This is the FIRST corrective attempt for these issues, not two failures because two test cases failed. A failed corrective verification must be counted honestly; a second stable-criterion failure triggers main-only diagnosis, not blind repair.

## Actual parallel plan results / privacy

- agy bp710y5qd: actual119.409s under initial300sCLI/320scaller,1511UTF8bytes generic fictional interface only, original0/one proper result dictionary/full nonempty response/stderr0/malformed0/recognizedtools0. Strict session-only deny/slashdisabled/nonproject/tmp/singleJSONstdin/defaultclient/noresume. No code/diff/log/private project identifiers transferred. Its role is generic design only, not source/runtime PASS or executing-model identity proof.
- Requested local Fable a639902fd46bdf70f: read-only source plan,6lookups/about560lines/no writes/tests. Exact implementation predicates below. It proposed prior1073/1238 coverage as a floor; main deliberately retains the STRONGER immediate delivered1331/1514 ratio for the corrective gate (original accepted1073/1238 also remains exceeded). Types unchanged289/289. Source alias not executing identity proof.
- Both plans agree: new fresh-only pre-DDL refusal, centralized active-ID contradiction validation, preserve exact retries/matching active identity and old interfaces. No pending plan reviewer or agy command after their actual handbacks.

## Exclusive TWO writer paths

1. `backend/src/services/system_recovery_control.py`
2. `backend/tests/test_system_recovery_control_artifacts.py`

No types/errors/helper/other old test edits, no old public pair/activate/transition/append/fence-helper changes, no C/B/D/C7/main/frontend/routes/source/capture/readiness integration. Main owns records/log/evidence/acceptance. No parallel product writer, commit, dependencies/settings/runner/CI, real data/config/accounts/services/8888/systemd, deletion/cleanup or private-source upload.

## Exact fix 1 — Fresh registration only

In register_protection_intent, keep context, exact existing-artifact retry, phase, existing-pair conflict checks unchanged and in that order. AFTER existing-pair refusal but BEFORE identity derivation/capacity/CREATE/insert/journal mutation:

```python
if any(code == "protection_started" for code, _ in self._journal_entries_in(connection, request_id)):
    raise errors.SystemRecoveryError(
        errors.SYSTEM_RECOVERY_REQUEST_CONFLICT,
        "恢复请求已存在未登记的保护集启动记录，拒绝重新登记保护集",
        409,
    )
```

Old C legitimately starts before pair insertion, so this is a legacy conflict, not fabricated corruption. Existing exact intent/verified retries return through the earlier existing-artifact path and must NOT be rejected just because they necessarily have a start event. No other new journal event restriction: plan_recorded remains allowed; illegal advanced phases and committed fence histories already refuse. Keep lazy-only schema/read behavior and unknown-commit atomicity unchanged.

## Exact fix 2 — Unified decode only

After the existing pair ID/request ID/pair-shape check in _protection_artifact_from_rows:

```python
if pair_row["state"] == "active" and pair_row["protection_id"] != protection_id:
    raise _store_invalid()
```

Do not tighten matching-ID INTENT+ACTIVE, verified+incomplete, old_generation_id or old activate API. The artifact has no independently comparable old-generation field; inventing one is out of scope. A contradictory registry row invalidates every registry-consuming read/mutation, including other requests; that conservative operational effect matches existing malformed-row semantics and is reported, not hidden.

## TDD / preservation

Before product edits, append new behavioral tests in the owned test module and run RED (actual failures, no setup/import failure); preserve all34oldtestfunctions and their assertions. Then apply only the two guards and run GREEN. Any new hardening after GREEN requires its own RED; no edits to immutable main probes.

New cases:
- legacy public protection_started/no pair/no registry ->REQUEST_CONFLICT409; schema, pair count, journal rows (exactly one start), phase unchanged; SELECT-only get/list remain absent/empty;
- same refusal with registry already present, with valid public owner/request setup and other artifact preserved; no unsafe fixture authority shortcuts;
- ordering: existingpair conflict unchanged; wrongphase unchanged; priorstart refusal before capacity/DDL; plan_recorded-only still accepted;
- exact intent/verified retries and lost-ack outcomes preserve behavior/events;
- foreign active protection ID: get/list/admissioncount/complete/registerretry all STORAGE_INVALID, state unchanged; old raw count/list continue to work;
- matching active protection ID remains accepted by registry get/list/admission under old behavior.

If a valid fixture cannot be expressed within the two files, stop with the exact issue; do not modify helpers/phase/callers or seed fake proof authority. Existing immutable two-case main reproduction must become GREEN unedited, SHA256629164bee9a39cd4266c1c6ed4c3742facc4712c99504d0638613864192cc50c.

## Evidence / verification

Before writer dispatch main actual0 freeze `A2b-A-R1-main-before.json`:647sourceinputs/SIXprivateC/FOURmainoracles, exactTWOpreimages (`A2b-A-R1-preimage-*`), initial productstatus/head/branch. Only those TWO frozen paths may change. Main read-only judgment may run alongside tests, never a second product writer.

Worker uses existing `/tmp/crf-a1-pytest.sh`, explicit executionbackendcwd/venv/proxiesunset/backgroundjobsdisabled, fresh `A2b-A-R1-worker-*` outside-tree evidence names, no install/cleanup. Run targeted artifact/control/history/generation/switch/auth-proof tests and unchanged main probes+isolation. Record original RED/GREEN exits, counts, failures, hashes, zero exclusions, format/F, oldfunction AST preservation. Do not run global build/full suite, and stop on a denied tool invocation without retrying/rewriting/delegating it.

Main independently verifies exactscope/preimages/unchangedAST+oracles, both main security repros+threeatomicity+fiveisolation (10PASS), then ALLrecovery/auth/privateprobes, ALLC7, C6affectedcallers, scopedformat/F/diff and focusedcoverage. Temporary prepared driver `A2b-A-R1-main-verify.py` (not a project runner) needs a fresh post-handoff acceptancefreeze and retains immediatecontrol1331/1514 ratio, each affectedmodule>=80 and zeroexclusions. New test/critical guard paths must be exercised. Wholeproject immediate-pre-C8 floors remain later F, never replaced by focused scores. No threshold/timeout/exclusion/negative-control changes.

Main source/security review follows actual diff before acceptance. Report PASS/FAIL/NOTRUN/BLOCKED precisely; no acceptance/fullC8/runtimeenablement/modelidentity claim from worker GREEN. Stop for unowned paths, changed old APIs/oracles, any unresolved reproduced defect, denied permission or material ambiguity; main owns synthesis and further dispatch. Retain all prior failure and tool/TDD deviations.
