# C Correction Main Gate — Runtime Baselines PASS / Corrective Acceptance FAIL

## CURRENT post-review independent failures / stop

Storage source reviewer a46123bf9625d4ad6 host-completed (identityunverified), flagged two remaining defects in explicitlyapproved historical-trust and phaseguardpropagation targets. Main independently READ load_protection741–756/_current_install_identity202–216, preview637–643 and serviceverify_protection_manifest2448–2475; then wrote ONLY private `test_C_correction_postreview_repros.py`, ran it with5environmentguards: original1,2protectiveFAIL+5PASS/0fixture-importerrors,1.09s. JUnit C-correction-postreview-repros.xml retained. No product repair after the positive main tests.

1. RealCprotectioncapture/control/install → fixture-createdmanifestONLY modified withfuturecounter+newgeneration andcanonicalmatchingdigest → FRESH service.verify_protection_manifest reads snapshotsfromthatmanifest andreturnsTrue. Publicload bindscurrentinstallation/controlbutcomparescounter/genonlytocallersnapshotwhichthispathderivesfromthesamebytes. This proves contractself-comparison, NOTanexternalattack/catalog-hashbypass/sameUIDsecurityguarantee orrealcontrolrollback incident. Expectedfutureprovenancerefusalmissing.
2. Realprotectionpreview +stop becomesTrueonsecondcheck; wrapperrecords AFTERactualreal DBhashcompletion. PreviewcreatesguardbutdoesNOTpassguard.deadline/stop/clockinto resolve_source, so fullsyntheticDBhashcompletesunderfreshunguardedcontextbeforeoutercancel. Callback/OSreadsarenotmocked, onlyhashobservationwrapped. This proves publicguardpropagationgap, NOTan8GiBtiming/DoS/kernelinterruptibilityclaim.

**C remains NOT ACCEPTED / corrective gate FAIL.** These were explicitoriginalC-correctiongroups2and3successcriteria; count this completedcorrectiveROUND as ONE unresolved failed repair verification for those stabletargets (notresetbyold7GREEN/newprobehypothesis). Initialearlier7REDhistorynotcounted, unrelatedgroupspassedstillpositiveevidence. No secondfailedrepairforanyissueestablishedhere, so two-failuremandatorydiagnosischeckpointNOTtriggered; globalapprovedfive-roundboundaryalreadyexhausted, noauto6th ornewwriter.

Service/retry/receipt reviewer afb4e4d9edb257a3d has also host-completed (requested Fable, executing identity unverified). Main read the relevant service paths and independently reproduced THREE further failures using ONLY private `test_C_correction_receipt_companion_repros.py` and the same five environment guards: original exit1, 3 protective FAIL +5 PASS, zero fixture/import errors/skips; pytest console3.01s, JUnit suite2.933s. Evidence: `C-correction-receipt-companion-repros.xml`.

3. Previous main DB has no WAL; after switching, fixture adds a synthetic unknown TARGET WAL path. `_restore_previous_resources` restores the previous main but leaves this active companion because no matching old companion exists. It neither parks it nor refuses. The probe stops WITHOUT opening SQLite against the dummy WAL: proves unsafe bundle acceptance/presence, NOT actual WAL replay, corruption, OOM or a production incident.
4. Inject failure ONLY when writing the authoritative completed receipt AFTER the external control transition committed completed. Apply truthfully preserves/returns completed (no erroneous rollback), but after removing the fault a FRESH service reader rejects the remaining tentative receipt. Terminal requests are not resumed to repair publication. Proves terminal receipt lookup gap, not a failed target activation or observed UI response.
5. Complete a real synthetic recovery, then change ONLY its fixture-owned canonical receipt `plan_sha256`. A FRESH reader accepts it instead of checking against the independently persisted activation plan. `_authoritative_terminal` hashes the same receipt bytes that the reader compares, so file self-consistency is not independent plan binding. No claim of defending hostile root/same-UID rewrites or an external catalog-hash bypass.

All FIVE protective failures are on the SAME product inputs as the positive baselines below. Main rechecked every source hash in `C-correction-acceptance-after.json` and exact backend/frontend/adapter dirty status; unchanged at HEAD e32c4663fa4a67aa47ffec4a5641d6b1f20d679d. Evidence `C-correction-postreview-source-state.json` records the recheck and private probe hashes. The two runs repeat the same five isolation guards; do NOT report ten unique isolation tests. No product edits/new corrective attempt occurred between these commands.

Count this ONE completed C corrective round as one unsuccessful repair verification for each unresolved stable trust/guard/bundle/receipt criterion (original correction groups2/3/5/6). Multiple probes, commands and reviewer reports do NOT constitute a second repair round. Earlier initial REDs do not count as repairs; original seven turning GREEN does not reset the broader original criteria. No second failed corrective round for one stable issue is established here; the separate total FIVE-round authorization is exhausted, and already requires STOP. C acceptance FAIL; no automatic sixth, new implementer, A2/D2 repair workaround or actual restore enablement.

Both reviewers are finished; no review or product writer remains active. Other service leads (rollback sharing exhausted overall/stop guard and attempt consumption; pending-intent identity reconciliation; `_attempt_no` error fallback; contract wording) remain read-only leads, NOT main runtime-proven failures or permission to fix. Storage leads include C7 sealed full-set hashing outside the C deadline/stop context, row-fetch-before-cap and metadata/mount nuances. The C7 bounded-reader seam requires explicit owner/interface planning before enablement; it is not silently repaired or waived under C-only authority. All positive evidence, coverage limitations and TDD deviation below are preserved. Preserve work/evidence and await new scoped human authority; do not keep probing/fixing indefinitely.

## Authority / exact actual scope

Human formally approved ONE C-only correction (fifth total corrective round), no automatic sixth or count reset. Writer acbaed1f9f4c82c7c host-completed/quiescent, no productwriter. Main read returned progress-C-correction and C-contract. Exactly seven approved Python files changed against C-correction-main-before.json: four C service modules and three C tests; design_revision_service.py and recovery_storage_helpers.py unchanged. All other45inputhashes (including A/B/auth/control/C7/legacycode) and productstatus stable, two originalprivateprobe hashes unchanged. No A/B schema/API/private-control writes or mainproductfix. No actual app restore/coordinator/centralJWTcutover enabled.

Main verifier temporary stdlib `C-correction-acceptance-verify.py` used NEW private evidence names (no oldoverwrite); existingvenv/explicitexecutionbackendcwd/hermeticconftest/disabledjobs/localproxyunset. Exactargv/originalexits/timings/JUnit/counts in `/tmp/crf-c8-exec-8J0sYD/C-correction-acceptance-result.json`.

## Actual main independent results

All commands ran against frozen source/status and exited original0:

| Scope | Counts | command duration including startup |
|---|---:|---:|
| Originalmain7protectiveprobes +5environmentguards |12PASS/0skip/fail/error|4.732s|
| OwnedC55 +same7probes +5guards |67PASS/0skip/fail/error|46.003s|
| Bridge/D1/auth/startup regressions |412PASS/0skip/fail/error|37.291s|
| ExistingC6/designrevision fourfiles |154PASS/0skip/fail/error|22.114s|
| ExtraC6/control/generation fivefiles |139PASS/0skip/fail/error|18.031s|
| Scoped9fileformat |PASS/original0|0.114s|
| Scoped9fileFlint |PASS/original0|0.032s|
| gitdiffcheck |PASS/original0|0.016s|

Separate runs overlap (e.g. main7 inside67), so do not sum asunique globaltestcount. Mainsevenprobes retain originalsnapshot/fixtureboot/IOboundary/statinjection limitations, not hostreboot/mount/OOM/powercut evidence. No relaxingassertions/privateoraclealignment/xfail/skip/timeouts/config/exclusionchange.

### Focused coverage (NOT global non-decrease)

Main coverage matchesworker finalnumbers; aggregate 2739/3320=82.50%,581missing,0excluded in five-module measurement. Four NEWCmodules2441/2965≈82.33%:

- storage549/655=83.8168%
- protection436/505=86.3366%
- verify361/448=80.5804%
- service1095/1357=80.6927%
- unchangeddesignrevision298/355=83.9437%

All five individually>=80 inthisfocusedcommand, but no critical100%/wholeproject/globalbaseline claim. OriginalpreC8total20032/21441/src19847/21222 floors remain finalintegration gate. OtherpreviousunrelatedFlintfindings outside scoped9files remain existing debt, not silentyfixed/PASS.

## TDD evidence deviation

Originalsevenmainprotectivecounterexamples were observedRED BEFORE sourcefix and nowGREEN onunchangedfiles. Worker explicitly reported25additionalownedtests were authored alongsideimplementation, with NO independentprefixRED run. Record as **TDD process deviation for those25**, NOT25testsprovedRED/waived erasedhistory. They are validpostfixregressionevidence only until anyfault-specificnegativecontrol/source verification. No fabricatedoriginalexit/testsequence; initial7REDs are not failedrepairs, and thiscompletedcorrection doesnotgrantanotherround.

## Contracts / bounded evidence / current source gate

Receipt privateJSON gained control_phase/rollback_attempt/authority plusnewCread_authoritative_receipt; this is within specificallyapprovedreceipt-consistencypurpose and onlyinternalunreleasedCsidecar(noEconsumer/APIwire yet), sameformatname/noAcontrolschema change. Main has NOT yet accepted safety/compatibility of this approach: source reviewer checks terminalphase/hash/commitunknown/crashsemantics, notmerefieldexistence or testPASS. If this requires unownedAcontract/schema/materialformat change, hold/seekdirection asbriefrequires, never silentlyaccept.

Two disjoint fresh read-only requested-Fable reviewers have BOTH returned (executing identities unverified):
- a46123bf9625d4ad6: C storage/verify/protection bounded I/O/H2/history/device trust.
- afb4e4d9edb257a3d: C service retry/companion/finalization/authoritative receipts.

They ran NO tests/writes/helpers/apps/external transfers and grant NO fix authority. Main's independent runtime evidence is recorded above, not attributed to reviewers. Source/contract review and FIVE main protective counterexamples leave C NOT ACCEPTED / corrective gate FAIL. No reviewers or product writers remain active; D2/A2/final restore held, no automatic sixth repair.

Cooperative timebounds/SQLiteprogress/chunking are notinterruptiblekernel/fsync guarantees. No8GiB/scale/actualOOM/OSboot/powercut/nativeWord/productionacceptance. DeclaredA2sourcekind/catalog/epoch/drain/proofprojection/retainedartifactrecognition, BstartupauthadapterandDreadinessfullcontext/C7tailadapter remainunimplemented, notfixedbythisround. No liveconfig/data/services/8888/systemd/Git/dependency/runner/cleanupoperations.
