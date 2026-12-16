# Verification Evidence — C7 Follow-up

Status: **technical acceptance BLOCKED; current state accepted by user for C8 handoff and administrative closeout**. The user subsequently requested commit/local merge/closeout after the two limits below were disclosed. See c8-handoff.md; no new source repair, erased failure or C8 implementation approval. Product initial delivery and sole repair used; final actual-diff review reproduced an old comparison reply publishing under a new set/project. No further fix attempted. Final frontend gates/narrow isolated browser PASS; main full backend tests PASS but immediate pre-product no-decrease FAIL. Fresh independent T/two final audits NOT RUN because of the stop boundary. All started work finished and owned runtimePIDs absent; historical results below remain historical.

## Final Main Backend Return / Additional Coverage Blocker

Original `python -m pytest -p no:cacheprovider --basetemp=<task-temp> --cov=src --cov=main --cov-report=term-missing:skip-covered --cov-report=json:<task-evidence> -q --tb=short` exit0,4938PASS/32skip/3933warnings,1019.73s pytest/1071.85s wrapper. Evidence backend-product-final.result.json/log/coverage.json and product-stop-evidence.json. Tests PASS is not coverage acceptance.

| Scope | Immediate pre-product reference | Current product | Gate |
| --- | --- | --- | --- |
| Total src+main |19971/21358 =93.505946% |20032/21441 =93.428478% |FAIL nondecrease |
| Src |19786/21139 =93.599508% |19847/21222 =93.520875% |FAIL nondecrease |

Both current ratios exceed80% and original pre-C7/fresh prechange fractions, but fall below the same-change immediate pre-product reference. Report each baseline separately, never silently substitute the older lower floor. No coverage exclusion/threshold/test-collection edits or post-stop tests were added. Product freeze635+5still matches; all4app+4browserPIDs checked absent. Fresh T/final audits remain NOT RUN due confirmed defect/budget stop, not an unreported process wait.

## Confirmed Remaining Failure / Stop

Read-only temporary reproduction uses the REAL Vue scope/useSystemBackups with only the external API mocked. Scenario: installed setA/project1, start compare and hold its response, install setB/project2, release Aresult. Actual stale_comparison_installed_under_new_context=true, expected old-comparison discard assertion FAIL originalexit1. Script/log: evidence reproduce-stale-comparison.mjs and stale-comparison-reproduction.log. No repository writes, real backend/data or new dependencies. Source: useSystemBackups.js:805–828checks only current session/panel lifetime after await; set/project changes do not advance that lifetime or bind comparison publication to selected context. clearSelection/openSet invalidate project/record list tickets but do not invalidate this callback. Visible hash/report action can belong to the departed comparison under the new project's panel. This is an unresolved C7 lifecycle defect, not a frontend timeout or scanner finding.

Stop with product budget2/2used. Do not weaken the expected discard or contract, call it environmental, or run another automatic repair. Next proposal: selection-bound compare/read epoch and delayed set/project/A→B→A/delete tests, renewed main/freshT/twoaudit gates. No new execution/repair/Git authority follows this proposal.

## Current Product Evidence (2026-12-16)

- Approved6groups implemented in4backend+2frontend source files and existing tests; shared storage guard covers reader without separate reader edit. Main5supplemental expected REDs then sole approved repair GREEN: backend347PASS/165warnings; frontend92PASS/2files. No further functional repair authority.
- Frozen product-final-freeze.json635tested inputs +5docs, map77710d11a133a4eaacb5433046d3460098d06c1e631a15288b77197d15411ca7, sameHEAD/worktree/lockfile below. A formatting-only Vue warning was removed before freeze; prior first-product commands retained, final full commands use distinct frontend-product-final-* evidence.
- Final frontend original exits0each: npmtest1284node+1750componentPASS/75files; same default87imported-file coverage lines9732/10329,statements11402/12573,functions3059/3323,branches8902/10472. Exact integer comparisons meet80% and original/fresh/round3floors; not all-source coverage. Lint0errors3184existingwarnings; isolated tempbuildPASS.17changed Pythonfiles RuffF/formatPASS, diff whitespacePASS. Index JSONvalid/inventory unchanged except timestamp, root context39601bytes;5absent optional/generated paths were pre-existing, not missing new entries.
- New Bandit originalexit1WITH FINDINGS,48MEDIUM30LOW/noHIGH/0scanerrors. Current report bandit-product-final.json/result.json; no clean-scan claim or suppression.
- Isolated browser runtime isolated-runtime-mk44vcu2: originaldriverexit0/appshutdownexit0,13checksPASS; actual UIlogin/navigation/status/manual0-projectbackup,2real sealed synthetic sets, selected-row/pending/visibleguidance, real BZIPnetworkstream with synthetic writable sink and true useractivation, no-opcleanup notsuccess, protecteddelete definite refusal, confirmed deletion clears removed context/preserveslastgood,0uncaught/consoleerror events. Main inspected screenshot. NativepickerNOT RUN; sink/onebrowser/zeroactiveprojects do not complete C5/native/scale/C8. Prior3attempts retained (2click invocation blocks;1wrong all-unselected assertion versus existing autofirstselection), not product repairs or erased failures.
- All4task-owned apps/browsers stopped; temporary config/DB/uploads/history/backups/Wordtemp/profile isolated, randomtestcredentials carried privately/no app-log/stdout secret bytes; no real8888/systemd/data/config used. Runtime directories retained pending separate cleanup permission.
- Main backend-product-final COMPLETED as recorded above: testsPASS/coverage-nondecreaseFAIL; freshT/twoauditsNOT RUN due stop, not pending processes. Old results below are historical only.

## Historical Pre-product Status

Automated main and independent gates PASS under the explicitly accepted T5 single-case15s execution budget; both final audits returned6main-confirmed product-defect groups, so pre-product final technical acceptance was BLOCKED. Product remediation was subsequently explicitly approved; do not read this historical hold as current lack of authority.

## Input / Command Provenance

- Worktree `/home/decade/crf-editor-c7-followups`, branch `task/c7-followups`, HEAD `36621701e22bed091abe78b2025d3cf44d3fb523`.
- Evidence `/tmp/crf-c7-followups-we1Nez`; round3-freeze.json635tracked backend/frontend/adapter inputs; hashes unchanged pre/post main and fresh independent verification. Task metadata is mutable outside tested inputs. Original70C7tested inputs matched old T freeze before this task's test edits.
- Existing Python3.10.21venv; Node24.14.1/npm11.11.0, lockfileSHA428003f079dec186b26babcc54ac54edbdfb53c8e8ba80993f41c325335ddf6f. Lockfile-only npm ci separately approved/completed exit0; no dependency/config/lockfile edits. Test config/data isolated by existing conftest, background jobs off, test-only proxy unsetting and task-owned coverage/temp/pycache.
- Originals preserved: `/tmp/crf-c7-redo-baseline-DdkSyz` pre-C7 and `/tmp/c7-independent-T-3a88qbci` failed original T. No erased failure, no threshold/exclusion/collection/worker/global-timeout changes.

## Results

| Check | Original exit / result | Evidence |
| --- | --- | --- |
| Fresh prechange backend |0;4793PASS/32skip; total19629/21358,src19444/21139; old no-decrease FAIL |backend-pre.* |
| Fresh prechange frontend |npm test0 (1284node+1681component); coverage0 but all4old-fraction gates FAIL |frontend-pre-test.*,frontend-pre-coverage/ |
| New backend targeted |0;551PASS/159warnings/126.61s; focused coverage not full proof |b-round1/final-c7.log,final-c7-cov.json |
| New frontend targeted first |1;7FAIL/75PASS, wrong spy scaffolding |frontend-targeted.* |
| Corrected frontend targeted |0;82PASS/2files |frontend-targeted-r2.* |
| Round2 original full coverage |1;T5 timed out5000ms(test5242ms); no coverageJSON |frontend-main-coverage.* |
| Approved diagnostics |3non-invasive+2temporary phase runs exit0; original T5 restored after each temporary run; no root-cause performance fix |diagnosis-*,phase-*;consultation-diagnosis.md |
| Round3 main frontend |npm test0(1284node+1740component); coverage0(1740PASS) |frontend-round3-test.*,frontend-round3-coverage/ |
| Main lint/build |0each;lint0errors3184existingwarnings,tempbuildPASS |frontend-main-lint.*,frontend-main-build.* |
| Round3 main backend |0;4923PASS/32skip/3927warnings/1016.41s pytest;1058.70s wrapper |backend-round3.* |
| Fresh independent backend |0;4923PASS/32skip/3927warnings/1029.30s pytest;1071.19s wrapper |backend-independent-r3.* |
| Independent frontend pair |0/0;1284node+1740component,71.64s test/83.46s coverage |frontend-independent-r3-* |
| Repeat frontend pair |0/0;1284node+1740component,79.60s test/94.25s coverage |frontend-repeat-r3-* |
| Python formatting/F lint + diff |0;13modified Python files formatted/F clean,whole patch whitespace clean |main commands + B report |
| Bandit1.9.4 |1 FINDINGS;48MEDIUM30LOW/noHIGH,0scanerrors; no suppressions; NOT scanner cleanPASS |bandit.json,bandit-result.json,bandit-diff-attribution.json |
| Final native reviews |Both completed;6logical source-confirmed product defects, technical acceptanceBLOCKED |final-audit-triage.md,product-remediation-plan.md |

Main+independent+repeat are3consecutive original frontend npm-test/coverage pairs at the same round3freeze. All three coverage reports identical87imported source files; not all-source or browser evidence.

## Exact Coverage Gates

| Scope/metric | Original pre-C7 | Fresh prechange | Main final | Independent final |
| --- | --- | --- | --- | --- |
| Backend total |15718/16913 |19629/21358 |19971/21358(93.505946%) |19973/21358(93.515310%) |
| Backend src |15535/16696 |19444/21139 |19786/21139(93.599508%) |19788/21139(93.608969%) |
| Frontend lines |8823/9419 |9377/10251 |9658/10251(94.21%) |same |
| Frontend statements |10299/11422 |10902/12474 |11310/12474(90.66%) |same |
| Frontend functions |2871/3135 |3007/3306 |3042/3306(92.01%) |same |
| Frontend branches |7867/9378 |8429/10379 |8818/10379(84.96%) |same |

Each main/independent final fraction >=80% and >=both corresponding original/fresh ratios by exact integer cross-products. Main/independent differ by2covered retention lines at identical inputs; retain both and use lower main value conservatively rather than select only higher result. No exclusions/rounding waiver.

## Identity / Limits

Implementers/fresh tester requested native Sonnet; plan/diagnostic/final protocol review requested Fable; final storage review session-default. Actual resolved identities independently unexposed: no verified diversity claim. agy generic fictional-method call exited0/SUCCESS but caller did not retain permission-denial reason, so containment proofPARTIAL/BLOCKED; not a source/code review and no private source/log/path/data transfer. See consultation-diagnosis.md.

Bandit candidates main triage: C7twoB608construct only fixed SQL fragments/bound values; threeB101assert initialized config, not authorization. Final reviewers must independently check relevant safety before any closure; other73candidates lie outside C7added lines, not automatically harmless. Scanner execution with findings is never relabeled cleanPASS.

C5 real browser/file picker, C8 whole-system restore, native Word/WPS/macOS, production scale/powercut/real backup/restore remain NOT RUN/out of scope. No production/data/config/credential access, service/systemd/8888 changes, commits/merge/push/archive/worktree/branch removal/deployment. The explicit T5 timeout change is a measured execution-budget decision, not a fixed rendering-performance defect. No automatic round4.
