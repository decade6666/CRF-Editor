# B Consolidated Safety Repair — ROUND2/2 (last approved concentrated round)

## Authority / ownership / gate

Existing formal human C8 implementation+isolated synthetic testing approval covers bounded in-scope repair, at most2concentrated rounds/earlier per-issue two-failure stop. A1R1 used/verified1round. This B successor is the SECOND/LAST approved concentrated round, not new initial work, extra allowance, C7 repair or model switch. Original B writer and fresh reviewer host-completed/quiescent. NO other product writer/main product edits. C/D/E/F remain undispatched; B NOT ACCEPTED.

Execution `/home/decade/crf-editor-c8-exec`, task same11-15-system-backup-recovery, branch task/system-backup-recovery-exec, HEAD e32c466. Read current authority/relevant approved design/activation safety and B/A contracts; historical plan-only text is not current. No actual restore/switch/target-auth implementation or recovery activation.

SAME12B product/test files only: new services/system_maintenance.py/system_recovery_bootstrap.py; existing backend/main.py,src/database.py,src/background_jobs.py,services/await_drain.py,services/docx_screenshot_service.py,tests/conftest.py; tests/recovery_lifecycle_helpers.py,test_system_recovery_lifecycle_{admission,bootstrap,drain}.py. No new product file or new test glob path in this repair. Own research/B-contract.md/B-entry-matrix.md and NEW research/progress-B-R2.md. Preserve task-root progress-B.md, initial reports/logs/A1/R1 evidence. Main owns every other task/spec/decision record. No routes/A files/C7/auth/Agent/storage/UI/deps/locks/config/runners/otherworktrees writes. Main private test_B_main_safety_repros.py and test_B_main_context_repros.py READONLY: don't change assertions/fixtures/skips/xfailed/cancellation/timeout/coverage scope to manufacture PASS. Report any legitimate fixture/API mismatch to main before weakening implementation. No helpers/agy/modelproviderpermissions/Git lifecycle/real data/config/accounts/services/8888/systemd/cleanup.

## Verified pre-repair evidence / source

Main verified exact12Bpath scope/624predecessors only6Bexisting+C7owneddelta and A1all8unchanged. New before/after freeze B-main-before/after.json stable through tests. Main38B+390regression original0 and2corrected cross-contextPASS; focused821/963(85.2544%),4excludedProtocol declaration/ellipsis lines under unchangedcoverage config. Format/diff0; F lint1onlyexistingHEADunusedOptional and fieldshadow (do not claimcleanPASS or fix unrelated baseline). Global floor total20032/21441,src19847/21222 remains final.

Fresh source review requestednativeFable (identityunverified) reported issues. Host appended unavailable safety-classifier warning; main treats report as untrusted leads, directly READ critical source and created own synthetic probes, not automatic fix authority.

Main original command:
`/tmp/crf-a1-pytest.sh /tmp/crf-c8-exec-8J0sYD/test_B_main_safety_repros.py tests/test_test_environment_isolation.py -c pytest.ini -p no:cacheprovider -q --tb=short --junitxml=/tmp/crf-c8-exec-8J0sYD/B-main-safety-repros.xml`
Original1:7actual missing-guard/assertion failures+5environmentPASS,0fixture/importerrors. Tests use real owned SQLite/control/marker, registered real thread, real lock, real A fence, retained Engine. Main's test for ordinary bootstrap stubs ONLY ordinary init_db/jobs/cleanup to observe forbidden call, not core recovery state clearing. These are INITIAL security REDs, not failed repairs; do not reset prior budgets or conflate with earlier context-probe setup correction.

## Required consolidated fixes, RED → minimal GREEN

### R2-A audit-only recovery boot and startup fence (reproduced cases1,4)

- Current bootstrap returns same normal mode for clean/resumed; main unconditionally calls init_db. Distinguish CLEAN normal startup from verified recovery-resumed boot with explicit stable session flag/mode/interface.
- Recovery resume/pre-fence reopen/immediate activation must NOT run create_all/migrations/reserved-admin healing/ordinary init_db or report readiness from mutating repair. Preserve later unrelated clean restart/upgrade semantics. C+D seam still mandatory and callbacks require post-state proof; no actual C/D work or fake success.
- Install a blocked engine/admission bootstrap controller BEFORE inspection/provider construction/C+D callbacks, under real OS lifecycle ownership; all early failure/cancel paths preserve blocked safety and release resources only when safe. Callbacks use narrow raw/owned C/D handles later, never ordinary cached get_engine. Replace/release provisional controller only after verified normal/audit decision, no transient open gap. Respect global controller ownership across sibling ASGI tasks/native threads/fork and overlapping lifespans.
- Tests: callback ordinary ensure_engine_allowed must raise; valid real pre-fence-abort callback clears accepted request, main must start only the audited existing runtime WITHOUT calling ordinary init_db. Main counterexample tests `starts_business` true for verified usable audited state, so don't simply reject all legitimate callbacks to turn it green.

### R2-B lock until actual owned work ends (reproduced case2)

- ApplicationBootstrapSession.shutdown currently unconditionally releases lock/provider/controller while real registered threads may be alive. Skipping unsafe purge/init in blocked state is correct; dropping ownership is NOT.
- Prove all tickets/children/coordinator/realworkers (not just ordinary excludes) are ended before releasing lifecycle lock or removing controller. On unknown/timeout/cancelled shutdown, retain lock fd and fenced controller until real work ends or kernel process termination; no force-kill, blind close, leak falsely labeledclosed or new competingprocess. Fork child must discard inheritedfd WITHOUT LOCK_UN. No unbounded blocking shutdown or default-executor waiting falsely calleddrained. Define bounded synchronous shutdown return/session-retained state and safe later finalization clearly.
- Normal shutdown must not suppress host.shutdown failure then drop lock; stop ownership conservatively. Keep ordinary screenshot cache purge skipped when not proven safe, but signal/drain owned work where supported without DB restart/purge. Missing C7 adapter remains a refusal; B does not edit C7.
- Test real blocked worker plus session.shutdown then second acquire is busy until worker ends; also meaningful subprocess/failed-shutdown/cancellation case. Main fixture explicitly releases only its captured synthetic lock AFTER joining fixture thread, safe approvedinternalcleanup; do not use that as productionescape.

### R2-C cached-engine fence / real quiescence (reproduced cases3,6)

- get_engine gate alone is insufficient: retained Engine after dispose may reconnect/recreatepool, updateorphanstats, or use pre-switch identity. Enforce current process/lifecycle gate and current engine generation at connect/checkout (including stale engine after reopening), before PRAGMA/mutation; do not make old handles authoritative again. Checked-out connection close/checkin during drain must still work; all checked-out/rawhandles close BEFORE proof/dispose. Actual in-flight work keeps own ticket; no arbitrary forced close of foreignhandles.
- Unknown DB path or unobservable descriptor scan is refusal, not zero-handle success. Supported real per-namespace path proof, no globally same-device assumption or scopechange. If in-memory testing needs distinct explicit non-file mode, document without productionbypass and keep semantic unknown case refused.
- Main cached engine probe uses real file-backedSQLite: quiesce then retained engine.connect must raise closed-gate/stale-engine error; add after-reopen/fork/event accounting tests, not just helperget_engine.

### R2-D durable pre-fence reopen authority (reproduced case5)

- Current reopen checks only memory _last_drain_proven and allows reopening AFTER provider.fence(). Bind drain/reopen proof to exact initialized installation/control/generation/counter and request identity/phase under the lifecycle lock. Re-inspect/currentAcontrol using public A APIs; refuse prepared fence, marker-advanced/committed fence, changedgeneration, active postfence request, loss/unknownstate. Never reopen just because lastdrain had0handles or timer expired.
- Fenced/no-first-rename stays rollback class. No A file edits/newstatusbearer/tokenreset. Caller checks alone aren't sufficient public reopenprimitive protection.
- Preserve legitimate proven clean PRE-FENCE reopen without init_db; stopped loops/host restarting remains explicit B-final/A2dependency, not false normal-servicecompleteness.

### R2-E unknown worker observations (reproduced case7)

- Unknown unsupported handle type currently counts notalive. Reject registration of unsupported type, or conservatively block until a trusted actual-stop adapter exists; don't trust arbitrary done/poll exceptions as stopped. Child ownership BEFORE launch/queue, real threadstart/join state and cancelled Future vs underlying thread distinction remain. Main fixture expects explicit registration rejection for object(), not silently ignored entry.

## Remaining source findings: validate narrowly and consolidate in SAME round

Do not blindly accept reviewer suggestions or add unrelated features. RED first for actual changed behavior; keep existing finitecaps and safety maps.

- Mountinfo equal-length overmount selection currently firstwins; strict filesystemallowlist cannot classify a hiddenlowerext4 over networkfs. Cross-check mount major:minor against actual st_dev and choose actualmostspecific/latest matching mount identity. Preserve pernamespace devices and defaultlayout. Test with synthetic mountrecords; no actualmount/systemchange or hostpowercutclaim.
- Unsupported nonLinux heuristic considers any C7controlfile an initializedC8anchor, unlike A's FRESH rule. Confirm existing requirement: ordinary non-recovery support unchanged, only initialized/uncertainC8 loss blocks; C7-only control WITHOUT C8tables is not evidence of C8initialization. Align sharedpredicate using safe bounded publicinspection where supported, preserve any marker/C8table/partial/corrupt/unknownanchorrefusal. Do not invent unsafe platformfallback or silently enable recovery. If platform primitives make that impossible within B, REPORT exactblock, no unsafeguess/new dependency. Native Windows/macOS acceptance NOTRUN.
- Directory creation beforetrustedinspection and lock file unlink/replacement identity: preserve original no DB/control/ordinarymkdir/healing before decision. Minimal private lock bootstrap prerequisites must be explicitly separated from ordinary app writes and must not make lost initialized state lookfresh. Detect replaced lifecycle lock inode/fd before authoritative actions; no sameUID/root/wholemachine guarantee beyond approvedboundary. Avoid scopeexpansion to hardwaresecurity or treating advisorylock as magicalanti-root.
- Ensure all constructor/inspect/cancellation error branches own/close or retain resources coherently; no orphanedheldlock causing permanentlockbusy after safe failedstartup. Schedulingfailure beforethreadstart closes only its own newticket; no unknownworkerfailopen. Overlappingcontrollerinstall unwind must not resurrect a controller from endedlifespan; preserve processglobal admission and forkrejection.
- Explicit capabilityavailable gate for any future recoveryaccept/resume/coordinator (production+singleworker+noreload+supportedfilesystems+lock), not just a computedbadge. Ordinary clean development startup may remain available; do not disable initializedC8fence or forceauthmock just because devmode. Main synthetic callbacks tested indevelopment via testconfig: if a legitimate strengthenedcapabilityprecondition requires fixtureadjustment, tellmain EXACTly and propose isolatedproductiontestconfig; don't exemptproductionguard/pretendno-opresume. Core callbacks must remain testable using approved synthetic config, no realenvconfigvalues.

## Explicit non-goals / gates retained

Unowned direct route threadpool offloads are not approved edit scope; reviewer cautioned AnyIO4.15.1 default cancellation may already drain. Do NOT blindly wrap or amend routers here: main will verify actual cancellation semantics before any separate owner/scope decision. Likewise A2 alone owns C7adapter/epochs, C/D actualstorage/auth, EAPI/UI. No actualrestoreenablement or fake adapter/drain. B-final needs BOTH C&D callbacks and A2 tails plus stoppedlooprestart. Final docs/index/specs main/F.

## Verification and stop

Use existing verified /tmp/crf-a1-pytest.sh/venv/proxy isolation and new private B-R2 names under /tmp/crf-c8-exec-8J0sYD. No overwrite/delete oldevidence. Preserve private main7safety+2context+13A1counterexamples as readonly; report iffixturestrictAPI legitimatelyneedsmaincorrection. Run source-scoped tests/affectedregressions/format/F/focusedcoverage (allcommands+originalexits, meaningful criticalfault coverage) after finaledits. Wholeprojectfloors unchanged; no skips/xfails/timeoutinflation/exclusions/newconfig/dependencies/runners/fullsuite/build/install/clean. Existing2Fbaselinefindings stayreportedFAIL/preexisting, not scopecreepfix or claimcleanPASS.

This is2/2concentratedrepairs. If unresolved sameissue misses originalcriterion for secondtargetedrepair+verification, STOP/reportdiagnosisneed; no helpers/model/agy/provider/mapping/permissionchange. On thisroundreturn main verifies and acceptsorSTOPSatbudget, no autonomousRound3/reassignment/countreset. InitialREDs/callerfixtureerrors/block/invocationonly don'tincrement butmustrecordhonestly. NativeSonnetrequested identityunverifiedunlesshostexposes. Return exactchangedpaths, RED/GREENcommands/exits, coverage/sourcefreeze, unresolvedscopeorplatformdecisions/callercontracts, explicitquiescence; no commit.
