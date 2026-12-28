# Rg1 — Cooperative C7 Package Reading for C8 (Exact Draft, Review Pending)

## Authority / prerequisites

Original C8 includes the bounded C7 reader amendment before any newly enabled review-time full-set content proof. A3a/R1 is accepted per `A3a-R1-main-gate.md`; metadata admission is NOT content/root/readiness proof. Requested-Fable read-only planner a2cc9de8 conditionalGO and main source checks underpin this draft. No source writer until fresh exact-plan review and main freeze/RED. No new dependency/schema/HTTP API/runner/provider/settings or platform capability.

Scope is a cooperative callback through an established reader, not hard cancellation or new selection authority. Original C8 historical budgets/stops, no Git/live/private-transfer/cleanup boundaries persist. Agy NOT RUN priorprivacy-safeinvocationunavailable, native requested alias/exposed identity distinguished.

## Sole writer — EXACT FOUR existing paths

1. `backend/src/services/system_backup_reader.py`:
   - Add ONE additive stdlib `Callable` import (collections.abc), no reorder/refactor existing imports.
   - ONLY `_hash_member`, `_verify_sealed_members`, `open_package` function signature/body changes specified below; other class/helper/public alias bytes unchanged.
2. `backend/src/services/system_recovery_verify.py`: ONLY `_full_set_source` open_package call/comment forwarding AND `resolve_source` full_set branch's already-acquired-source finalguard failure cleanup described below. Other branches/signatures/imports/statements unchanged. This minimal same-file necessary resource fix is explicitly reviewed before dispatch, not an unsolicited loader/authority rewrite.
3. `backend/tests/test_system_backup_reader.py`: APPEND tests/helpers at EOF, old bytes/imports/tests unchanged.
4. `backend/tests/test_system_recovery_storage.py`: APPEND tests/helpers at EOF, old bytes/imports/tests unchanged.

All storage/manifest/protection/control/auth/bootstrap/maintenance/C7producer/retention/admin/default callers and testhelpers READONLY. Main owns records/oracles/acceptance; no recursive helpers or second writer. If a new prerequisite outside scope appears STOP/namedfinding; never weaken old tests or introduce fallback acceptance.

## Exact callback/default contract

Add keyword-only `check: Callable[[], None] | None = None` to open_package and private `_hash_member`/`_verify_sealed_members`. No import of C8 WorkGuard, no module-level authority flag. None means ZERO callback calls and existing default semantics/error ordering. Public `verify_sealed_members(directory,manifest)` alias unchanged, including signature and default invocation.

Main identified old reader tests monkeypatch `_verify_sealed_members` with TWO-arg wrappers (`test_should_acquire_lease_before_member_verification`, `test_should_release_lease_when_member_verification_fails`). Preserve them byte-unchanged: when check is None, open_package invokes the private verifier with the old two positional args; when provided, pass keyword check. Likewise avoid passing a new check=None keyword into old default _hash_member testhooks if they exist. No introspection-based arbitrary keyword compatibility hack.

Callback exceptions propagate from reader UNWRAPPED, including custom sentinel or OSError. Never invoke callback inside `_open_member`'s translating OSError catch. `_hash_member` callbacks occur inside descriptor-closing finally scope. open_package callbacks after lease acquisition occur inside existing release-on-BaseException try. Preserve original descriptor/lease ownership semantics; new callback must not leak fd/lease on any phase/error.

## Cooperative check placement

- open_package entry before Path/stat/lease work; after lease acquisition inside protectedtry; before/after manifest read and after parse; after member verification immediately before returning reader.
- `_verify_sealed_members`: callback before each manifest-entry/ancestor-path iteration, each yielded directory, each directory/file name processed, each expected member hash, and final observed/declaration checks. No skipped inner loops hidden behind a per-directory-only callback.
- `_hash_member`: callback immediately before member open (outside translatingcatch); after `_open_member` returns, the FIRST statement inside the existing descriptor-closing try must be the check (never between descriptor assignment and entering try); then before EVERY os.read (including inheritedEOFprobe), and after final verification before return. Keep existing≤1MiB chunks/size/hash/fstat/nlink/nofollow/inode/mtime checks unchanged. Postleasecheck is likewise inside existingtry after unchanged lease_context.__enter__/_LeaseTicket statements.

Do not invent a bounded time guarantee: between callbacks a blocking stat/open/read or up-to16MiB manifest read+parse can take arbitrarily long. Deadline uses existing absolute monotonic guard, not remainingseconds, no threadkill/fsyncinterrupt promise. Per-directory os.walk listing materialization remains a memory/interrupt blind interval.

## Bound aggregate name collection without a new file-count limit

Construct expected and declared directory ancestors BEFORE scan, checking each entry/path-segment loop. `actual` retains only names in expected or declared_dirs; store undeclared_seen Boolean for all others. Prune unrecognized directory names from dirnames so unknown subtrees are not traversed; callback for every name before classify/prune. Close the walker generator in finally on stop/error (`walker=os.walk(base)`, topdown default, try/for/finally walker.close()), without swallowing close failure; no resource retry or concurrent ownership takeover. Set undeclared_seen before pruning; keep directory names only when full relative name is in declared_dirs OR expected. Do not add onerror or silently change existing unreadable-directory behavior.

Keep current ordered expected loop: for each expected member in manifest order, if absent -> existing `备份成员缺失`, otherwise hash it; only AFTER all expected members checks reject undeclared_seen with existing `备份包含未声明的成员`. This preserves existing missing/hash/extra precedence, not a new blanket-precheck reorder. `manifest.json` root exception unchanged. Known directory/file aliases/symlinks/hardlinks/unsafe members still meet existing strict opener/identity rejection. No new MAX_FILES cap across C7record entries: manifest≤16MiB already bounds declared metadata; introducing C8non-record count limit would break valid C7 packages.

Default and callback paths both retain same missing/extra/corruption error codes/details/statuses. No DDL/filesource creation/repair/unlink/cleanup; no low-level integrity weakening. This aggregate bound is not a complete hostile filesystem/per-directory listing bound, or a new atomic concurrent-writer proof.

## C8 forwarding

`_full_set_source` calls `open_package(..., check=guard.check if guard is not None else None)` inside existing SystemBackupError mapping. The guard raises SystemRecoveryError, so cancellation/timeout should escape as the existing exact cancelled/timedout detail, not generic package-integrity failure. Do NOT catch broadException to emulate that. Existing content/source selectors/current pin checks/VerifiedSource.close binding unchanged; request-owned pin/root continuity remain later gates.

### Necessary final resolve ownership fix (same file, explicitly reviewed amendment)

Main realhermeticprobe `test_Rg1_main_late_resolve.py` reproduced RED1FAIL/exit1/0.81s: actual full source returns, wrapper setsstoptrue, resolve_source finalguardraises but source lease remainsbusy. Main verified stage_target receivesresolve_source OUTSIDE its ownsourceclosingtry, so no caller can compensate for a source it never receives. Prior main7guardAPIabsenceRED remains separate.

In resolve_source FULL_SET branch ONLY, leave `_full_set_source(...)` acquisition outside the newtry; wrap the existing finalguardcheck+return in `try / except BaseException: source.close(); raise`. No protectionbranch/signature/other changes. Normally same exact cancellation exception propagates after real idempotent close. If close itself fails, return NOsuccess; let closeerror propagate with original guardexception in __context__, no suppression/add_note/version-sensitiveAPI/newresource-manager. Test both normal exacterror+actualleasefree and simulatedcloseerror/no return/contextpreserved. Main sourceconfirmed VerifiedSource.close is bound to PackageReader.close, which is idempotent and delegates one-time _LeaseTicket.release; repeatedtest-finally closeofonlyownedretainedsource safe. Do not generalize a closefailure to provenleasecleanup or retryotherownership.

RequestedFablea312604b gives GO-B as bounded necessarysamefilefix ratherthan shipping knownleak. That helper failed to locate shorthand filename and did NOT sourceverify; record its advice as limitedto suppliedevidence, NOT independentcodeGO. Main used correct full paths and actualRED to verify every prerequisite. No materialgoal/permission/publiccontractchange, no writer dispatched beforeamendment.

## Required TDD / behavioral evidence

Before ANY productedit, append complete guarded behavior tests and run both modified modules RED against unchanged product. APIabsenceTypeError for NEWkeyword is valid when targeted, but fixture/unrelatedTypeError not proof. Save originalexit and distinguish positive existing tests. No productdraft/revert to manufacture sequence. Firsttestappend after plan + atmosttwo necessarynarrowreads; if unresolvedblocker report rather than lengthyreconnaissance.

C7 APPEND cases:
- Controlled real package with `_STREAM_CHUNK=4`; callback raises after actual first database-member read, identified via real `_open_member` wrapper+readmilestone not guessed totalcallbackcount. Assert sentinel exact/unwrapped, external milestone/callbackphase, no further memberchunks after refusal.
- Real lease release: removallease timeout0 succeeds AFTER every early/mid/late callback failure; beforefailure insideactivecheck removallease refuses as expected. No callbacks that assert/raise wrongerror before targetphase.
- Track real descriptor acquisition LIFETIMES/serials and actual successful close with outside-catch assertions, or Linux/proc identities as corroboration; no cumulative everclosed-number falseproof and no critical skip when proc unavailable. Preserve source-tree recursively read-only payload/identity/mode before/after (no atime).
- Stop during directory/name iteration before hashing starts; no unknown subtree descent (observed walker yield), callbackcases beforelease/afterlease/aftermanifest/afterparse/finalreturn; lease/fd cleanup for each. Guarded happy path matches unguarded public reader results; tie callback counts to measured entry/ancestor/name/read milestones (including EOFprobe), not an unexplained hardcoded total or a newcap. CallbackNone oldtests unedited.
- Bothguarded/default missing+extra priority; nestedundeclareddirectory exactextraerror; symlink/hardlink/FIFO/tamper/wrongmanifest reject under no-op callback. Reuse existing hermetic writer helpers, no newtestmoduleimports, no filedeletion of preexisting/foreignitems.

C8 APPEND cases: real sealed fullset resolve_source with stop flips AFTER an observed realmemberchunk; cancellation exact SystemRecoveryError detail/status and no genericwrap, zero leakedreaderlease/fd/scratch/payloadmutation. Fakeclock advances at realread milestone to cross passed absolute deadline; no mockedguard/proofsuccessfulbehavior. All setupvalidcatalog/pin fixtures existing; no neweligibilityclaim. Late reader check afterlast hash must releaselease. ALSO actualsource-returned-then-finalresolveguard regression from mainRED must pass without callercompensation; closefailurecase proves no successfulreturn and originalguarderrorcontext as specified.

Allcasefault milestones asserted OUTSIDEraises, causalchain excludes incidentalTypeError/AttributeError except explicit absent-newAPI RED. No blind sleeps, skips, xfail, no-opassertions/noqa/newexclusions. If newchecks expose realoutscopeproductdefect, stop/report; normal targetedrepair follows existing two-failure ladder.

## Fresh review disposition

RequestedFablea2650152 conditionalGO/sourceverified originalreader/callers/default2argtesthooks/lease behavior; mainappliescallbackfirstinsidefdtry/postleaseinsidetry/walkerpruneclose/dynamicmilestonecount/docstringcorrection/localtestimports. The report's statement that Ruffcommentdisablesrules is contradicted by actual priorchecks and NOTadopted; require configuredRuffdelta separatelyfromF/format. Its Python3.12os.walkclaim is notassumed for actualtestPython3.10.21; walkgeneratorclosure/resourceproof measuredbytests. Existing late-resolve finding is reproduced+explicitlyamendedabove, requestedFableGO-Badvice limitations sourcecheckedbymain. No unresolved review-owned scope choice or newuserpermission needed; finalfreeze includesbothmainREDsets and comparable readerbaseline320/327.

## Validation / ownership / limits

Worker targeted reader+storage+recoveryverifydependent tests/format/F/configuredRuffdelta only, not fullsuite/build/install/cleanup. Main exactthree-reader-functions plus `_full_set_source` call/comment and `resolve_source` full-set-finalguard cleanup diff/oldtestprefix/globalnonowned+oracles freeze, independent APIabsenceRED/functionalprobes, freshsecurity+testevidence review, fullrecovery/C7/C6 and comparableaffectedmodulecoverage≥80/noimmediatedecrease, all11 prior floors held/no newexcluded/missing safety lines. Newreader module needs immediate comparable prechange coverage measurement before writer; originaleleven recovery floor alone is not readercoverageproof. Globalbackend/frontend/browser/native/production staysF.

Stage does not close C7Principal/epoch/drain/retention ownership or finalC8sourcecatalog/protection/Dproof/guardedconsumption/bootstrap/coordinator/readiness/UI contracts. No commit/merge/push/archive/branchcleanup/realservices/data/credentials/secretaccess/provider/settings/timeout/dependencies/CI or private transfer. Tooldenial/block STOP/no retry/rewrite/reroute, no helper permission laundering.
