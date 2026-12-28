# B-S2b P2 R1 — NUL Preflight and Test Evidence Repair

## Scope / authority

Renewed explicit human **继续 C8 剩余阶段** authorizes this first reviewed bounded repair within P2's frozen goal, not a new product feature or a reset of historical rounds. Original P2 code UNUSED, append-only scope/main30+435gatePASS, fresh source/securityGO no unsafe acceptance; P2 NOT ACCEPTED due independently verified evidence gaps + malformed-input preflight contract deviation. Main15evidenceprobes before repair:2FAIL(NUL opens /; reusedFDtrackermissesleak),13PASS(actualtimestampinvalidations and realdescriptorclose/EIO). Original RED and all worker intermediate failures retained. No P3 before accepted handoff.

ONE requested-Sonnet sole writer EXACT TWO existing paths:
1. `backend/src/services/system_maintenance.py`: ONLY `_audit_receipt_validate_inputs`, add NUL-string rejection before path processing/filesystem; every other AST/bytes unchanged.
2. `backend/tests/test_system_recovery_lifecycle_audited_reopen.py`: ONLY `_P2Opens`, `test_p2_present_document_field_and_timestamp_binding_should_refuse`, `test_p2_permission_error_faults_should_refuse_and_close_all_acquired_fds`; APPEND focused regression(s)/fixture-selfchecks at EOF. Existing pre-P2 first43875bytes IDENTICAL PREFIX; no imports/other tests/helpers/P1/S2a/observerlogic changes.

No extra product file, authority/canonical/intent support expansion, serving/proof/capture/caller/dispatch, cleanup or producer edits. Main owns records/oracles/acceptance. No recursivehelpers/Git/liveconfig/data/services/network/install/settings/deps/provider/hook changes. Tool block/denial=>STOP no retry/rewrite/reroute/bypass. Scratch task scoped only; no cleanup. Existing two-failure checkpoint/budgets retained; no unbounded repair cycling.

## Verified findings / exact repair

### N1 — malformed NUL path must not open ancestors

`_audit_receipt_validate_inputs` (~1953–1964) accepts lexical NUL until os.stat fails; main malformedroot `/not-inspected\x00/receipts` records os.open('/') before generic refusal. No unsafe acceptance, but violates promised prefilesystem validation.

Add ONE `_audit_require('\x00' not in root,bad)` immediately after exactstr/rootlength validation and BEFORE startswith/normpath/Path/fsencode. Do not resolve/normalize following links or change any other acceptance predicate. New regression uses real typedpaths via dataclasses.replace, valid bound row/snapshot, os.open pass-through spy, MUST genericrefuse+outside opens==[], no syscallstubfakingpositivebehavior.

### T1 — created_at negative fixture currently adds wrong extra field

10 `created_*` variants in `test_p2_present_document_field_and_timestamp_binding_should_refuse` set document[case], leaving created_at valid. Fix only targetkey mapping: for case.startswith('created_') use created_at, otherwise case. Preserve everyexistingvalue/param/assertion, missing/extra cases unchanged. Record originalkeyset/expectedtarget/value and assert OUTSIDE observer genericcatch; for timestampvariants exactkeysunchanged, actualdocumentcreated_atbadvalue, not merely unknownfield. No helpermock bypassing validator. Main correct10 timestampprobesalreadyPASS; this repair restores repo evidence.

### T2 — cumulative fd-number tracker cannot prove no leak on reuse

`_P2Opens.leaked` uses everclosednumbermembership. Main synthetic exactclass test:open7→close7→open7→notclosed yields[], expected[7]. Existing faulttest acquiredlist/reallyclosedset similarly hidesacquisitionlifetimes. Fix both LIVE ownership tracking:
- each successful trackedopen gets monotonic acquisitionserial, live[fd]=serial; no duplicate livefd ownership allowed (record violation externally, don't create false refusal via assertion in genericcatch);
- on close attempt identify owningserial, record exactlyoneattempt peracquisition, actualclose releases fd, remove corresponding liveentry AFTER successful realclose; released-then-EIO injection recordsrelease/removeslive BEFOREraising exactlyonce, neverretry;
- report nooutstanding acquisitions BEFORE any testcleanup; do not reduce to accumulated numericset/procfscount or retain stale role membership after closing fd;
- stable existing `acquisitions`/`closes` attributes may remain as historicaltrace forcallers, but `.leaked` returns actualcurrentlivefdlist. Existing callers' leaked==[] must remainmeaningful.
- existing faulttest retains all12faultnames and explicittrigger/leafclosehits/dirclosehits checks; targetroles classified at open and cleared at actualclose so reusedfdnotmisclassified. Add acquisition/milestone assertions OUTSIDE `_p2_expect_refusal`; success/errorboth resource assertions execute, no blanketexceptskips.
- append tracker-selftest proving reuse detection (prefer exact real descriptor reuse via dup2 if harmless, or fake boundeddescriptor provider for trackerunitONLY); a simulated secondlive7 MUSTappear leaked untilactuallyclosed. No productleakmockcountsasimplementationproof. Existing realobservation+closefault cases required.

## Fresh plan-review amendments (binding)

Fable a1338781 GO with A1–A5 required, main adopts before freeze:
- NUL regression logs ATTEMPTS before calling real os.open/stat/lstat, not only successfulopens, uses existing `_p2_paths_with`, genericrefusal+outsideattempts==[]. Spies localtest only, not addedto `_P2Opens`.
- Both trackers record duplicate-live acquisition AND unowned/double-close violations, pass real close through, per-serial attempts; release only after successful realclose, keep live on genuine closeerror. Only injected realrelease-then-EIO removeslive BEFORE raising once. All final checks OUTSIDE observer catch.
- Preserve existing tracker `.acquisitions`, `.closes`, `.opened_names` appendbehavior/attributes for every existingcaller. No broad caller rewrites. Existing `.leaked` checks happen after observation; its property may assert recorded violations==[] and per-serial attempts<=1 BEFORE returning actuallivefdlist, so older outside `.leaked==[]` assertions also prove protocol checks. Do not raise these checks from inside trackedopen/close (would falselymake productrefuse). Selftests with deliberate violations inspect `.violations` directly rather than treating contaminated tracker as clean.
- Selftest uses fake bounded os provider via monkeypatch.context BEFORE constructingtracker; never dup2/fixed7 in realprocess. Fake open7→close7→open7 giveslive[7], nextclose clears; duplicate-live/unowned-close each recordsviolation. No actual productcode runs, not implementationleakproof.
- For timestampvariants assert exactkeysunchanged, actualcreated_at badvalue AND canonicalbytesdifferentfromvalidbaseline before writing; originalmissing/extra behavior unchanged. Existing invalid `created_at` case maps tosamekey correctly.
- Faulttest keeps straightline afterrefusal external live/attempts/violation/trigger/hitassertions; rolesclear onactualrelease. If strengthenedtracker/timestampfixtures fail onunchangedproduct (otherthanexpectedNUL), report/stop testfixturedefect rather than productrepair toaccommodateit.

## TDD / execute / verification

Read exactplan + onlysourcefunctionand3testsymbolranges. Before ANYproductedit: strengthentracker, timestampfixtures and APPEND NUL/tracker-selftest; run FULLmodifiedmodule on unchangedproduct. NULtest MUSTfailopens!=[], selftestshouldPASSonfixedtracker; old210tests+newothersPASS exceptmissingNULguard, no fixture/TypeError-asRED. Save originalexit with reliable capture; no pipeline masking. Then ONEminimalproductguard→GREEN→target gate. Fullplan nofirstwriteexplorationloops; firsttesteditwithin5necessarycalls or reportspecificblocker. No fullsourcehistory/type sweeps.

Target existingmodule+ lifecycle_admission/auth_bridge/bootstrap/drain,route_drain,live_baseline. Prior435PASS, maintenance1436/1502/66missing4oldexclusions; hold immediatelike-for-like ratio>=80%, no addedmissing/newgaps/exclusions. Main30receipt+15evidence+6P1repairPASS afterfix, ninefull-S2b expected1RED8PASSuntilP3. Do not edit/skip/xfail frozenmainoracles.

Quality format/F/diff0, configuredRuffDELTA PASS vsoriginalP2handoffmaintenance16/test3baseline, absolutepreexistingdebt retained/noautofix. No newnoqa/exclusions/skips/sleep/accountprivilegeskip. Read/writeonlysyntheticfixturefiles in tests; no productionwrites inobserver.

Main exactscopeaudit originalproductexceptoneguard identical, testonly3nodes+appendedregressions,655nonownedsources/alloracles/HEAD/statusstable; oldpreP2bytesprefix untouched; independentlyrun repairedoracles+targetcoverage/fresh actualdiff/security/test-qualityreview. AcceptP2onlyaftergates, then originalremainingauthority permits P3; no selfadvance byworker.

## Preserved limits / deferred nits

Presentintent+nonnullmanifest refusal is deliberate unprovablebinding, no autoapproval or producerchange. Staged/startup receipt compatibility remains outsideinprocessscope/Q4, nottamperclaim. Craftedinprocesscustom__eq__ fields/root siblingmtimefalse-refusals/chainedparsecausepayload limits from staticsourceGO recorded, no unsolicitfixedscope expansion. Originalworkerfixturefailures/coverage0500basetempresidue retained asreported; no proof of producttwofailedrounds fromfinalGREENalone. This R1 is first mainreviewedrepair ofN1/T1/T2; all earlierhistory remains.
