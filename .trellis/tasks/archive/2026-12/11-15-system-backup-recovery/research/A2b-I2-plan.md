# A2b-I2 — Pure Supplied-Metadata Ownership Projection

## Authority / prerequisites

2026-12-19. Original next A-only stage after ACCEPTED I1/R1 (`A2b-I1-R1-main-gate.md`:main609/623/463+25,quality0,nine5330/6218/0excluded/allratios/651inputs+19oraclesstable,scope0/main14/sourceGO). Existing C8 execution/standing delegated design continuation applies; this is not new public functionality/schema/B adoption or another I1 repair. Main owns records/synthesis/acceptance; one requested-Sonnet writer. No agy run claimed: authorized safe prior context unavailable, approved local Fable fallbacks acb911ce9fd5b4c13 and adec985ea46f1bee3 supplied untrusted design advice; main verified/corrected source facts in A2b-I2-source-plan-notes.md. Neither report is human approval/model identity proof. Refined report invented placeholder I1 name/scope/artifact_id/status fields: DO NOT use them. Exact accepted fields below win.

## Exact THREE write paths

1. `backend/src/services/system_recovery_types.py`: append ONLY five frozen dataclasses below, no slots/new constants/helpers/old text/AST changes.
2. NEW `backend/src/services/system_recovery_artifact_projection.py`: one public pure function + cohesive private bounded validation/classification/canonical helpers and closed reason vocabulary. No I/O/SQLite/config/control/provider imports or constructors.
3. NEW `backend/tests/test_system_recovery_artifact_projection.py`: behavior/unit + two synthetic interoperability cases, no old tests/helpers edited.

No I1module/generation/control/errors/config/C/C7/B/D/main/frontend/schema/deps/settings/CI/build/caller edits. No re-export/caller wiring. Two new paths must be lstat-absent at freeze. Existing types prefix BYTE/AST preserved. ~800line quality threshold is a responsibility review, not permission to split into extra files/framework; report genuine outside-scope prerequisite instead.

## Exact DTOs / public API

All `@dataclass(frozen=True)`, no behavior/defaults. Existing types imports already provide dataclass; do not modify old imports/text.

```python
class FenceObservation:
    request_id: str
    evidence: RequestFenceEvidence | None

class ProjectedArtifactEntry:
    entry: RecoveryArtifactEntry
    protection_id: str | None
    classification: str
    reasons: tuple[str, ...]

class ArtifactProtectionProjection:
    protection_id: str
    request_id: str
    pair_id: str
    metadata_state: str
    classification: str
    reasons: tuple[str, ...]
    present_roles: tuple[str, ...]
    missing_roles: tuple[str, ...]
    unobserved_roles: tuple[str, ...]
    invalid_roles: tuple[str, ...]

class ArtifactPairProjection:
    pair_id: str
    request_id: str
    state: str
    protection_id: str | None
    classification: str
    reasons: tuple[str, ...]

class RecoveryArtifactMetadataProjection:
    snapshot: GenerationSnapshot
    inventory: RecoveryArtifactInventory
    protection_total: int
    pair_total: int
    coverage: str
    coverage_reasons: tuple[str, ...]
    entries: tuple[ProjectedArtifactEntry, ...]
    protections: tuple[ArtifactProtectionProjection, ...]
    pairs: tuple[ArtifactPairProjection, ...]
    digest: str
```

`project_recovery_artifact_metadata(*, snapshot: GenerationSnapshot, inventory: RecoveryArtifactInventory, protections: ProtectionArtifactPage, pairs: RetainedPairPage, fences: tuple[FenceObservation, ...]) -> RecoveryArtifactMetadataProjection`

Classification strings EXACT `metadata_verified_retained`, `owned_incomplete`, `unknown`; coverage `complete|partial` refers only supplied observation coverage. Reasons are sorted unique tuples from ONE finite public `PROJECTION_REASONS` tuple in new module. No ready/drained/selectable/free_slots/resume/cleanup/terminal fields. One output per observed input entry/protection row/pair row, duplicates retained not dropped. Output counts derived by callers from this exact partition only, never redefine old artifact_count/TOTAL. Per-protection four role tuples are disjoint and partition RESOURCE_KINDS; invalid existing members are not also counted missing. Orphan pairs and zero-filesystem protections remain explicit.

Caller obligation: supply actual independently trusted snapshot+pages+successful fence getter returns from one coherent pinned control frame, inventory from same generation/exclusive/lifecycle scope. Build FenceObservation ONLY after getter SUCCESS; successful None confirms pre-fence, omitted request/error never does. No error observations pretending successful None. This pure function cannot prove coherence/caller authority and must NOT read/repair state itself.

## Pure dependencies / safe validation before indexing

Allowed stdlib: future annotations, hashlib, dataclasses, datetime, re, collections/typing as needed; existing `system_recovery_types` and import-pure `system_recovery_errors.invalid_input`. NO config/os/pathlib/sqlite3/control/storage/inventory/providers/CLI/network. Established canonical_bytes/SHA use only, no cryptanalytic work. Reuse RESOURCE_KINDS, PAIR_STATES, PROTECTION_ARTIFACT_STATES, MAX_DB_BYTES/MAX_FILES/MAX_SET_BYTES/MAX_MANIFEST_BYTES/PARENT_SCAN_LIMIT/MAX_PROJECTION_PAGE/MAX_RETENTION_PAIRS/is_hex_id/derive_protection_id from actual types, not invented constants module. Counter max local `(1<<63)-2` matches control; tests may import private source constant to assert equality (product may not).

Tier1 structural failures raise existing `invalid_input()` with fixed safe default detail/status400, from None, before dict/set/sort/canonical JSON. No raw repr/path/exception interpolation. Validate exact DTO class and tuple types recursively through explicitly known shapes (not arbitrary-object generic reflection), exact primitive types (bool not int), required/optional values. Strings exact str,ASCII printable/path-free `[A-Za-z0-9_.:+-]{0,256}` (timestamps<=64, IDs/hash<=64); unknown safe nonhex values within bound are semantic Tier2, not JSON hazards. Closed I1 role/kind/filetype/status vocabulary and bools must match actual DTO protocol; unknown vocabulary is fixed INVALID_INPUT. All ints exact and bounded before arithmetic: counters/page totals/metrics0..2**63-1; stat dev/inode/nlink0..2**64-1; pre-counter0..<((1<<63)-2), snapshot counter<=max. Invalid field type/size/control/slash/subclass/mutable container =>Tier1.

Bounds: <=3scopes, <=5roles/scope (actual role tuple IDs, no parent strings), <=3*PARENT_SCAN_LIMIT=30000entries; <=MAX_PROJECTION_PAGE=100rows per page, page.limit1..100, fences<=2*MAX_PROJECTION_PAGE=200. Row count exceeding declared limit is Tier2 inconsistent, but never over100items. Totals preserved even inconsistent. No unbounded history, truncation or hidden skip. Snapshot invalid 32hex install/control or64hexgeneration =>Tier1 INVALID_INPUT (trusted anchor can't be interpreted); semantic safe bad row IDs/timestamps/state-shape =>Tier2 unknown.

I1 vocab: roles database/logos/organization_logos/history_objects/marker_temp; kinds stage/old/protection (None onlymarker_temp); DBcompanions -wal/-shm/-journal elseNone; filetypes regular/directory/symlink/other; scope complete/absent/unsafe/error/overflow/aliased; inventory complete/incomplete/path_overlap/unsupported. Entry fields EXACT role/kind/token/companion/newline_alias/file_type/nlink/device/inode/service_owned (no name/scope/artifact_id/status). Group role tuples vary with merged parents; do NOT demand exactly three scopes or fixed parent names. Expected four RESOURCE_KINDS must each have exactly one covering scope; marker_temp shares database scope if present. A missing logical-role scope is unobserved; duplicate covering roles structural conflict. No imports of config-bearing I1 module to discover constants.

## Global conservative coverage and conflicts

Compute all safe row/member diagnostics even if globally blocked, then force all positive labels to unknown when any coverage/global conflict reason exists. Preserve rows/pairs/totals/role accounting.

Coverage complete iff I1 inventory.status complete, all supplied covering scopes complete OR absent, every resource role covered exactlyonce, both page totals==len(items)<=limit, no duplicate/conflicting metadata, and exactlyONE valid successful FenceObservation per request referenced by ANY protection OR pair. Unknown entries/unknown_reserved_count alone are known observations, not coverage gaps. Absent is known absence, not unobserved. Partial/inconsistent pages force allunknown because unseen rows may conflict, not optimistic known-positive classification.

Conflict axes force globalunknown: repeated protection protection_id/request_id/pair_id; repeated pair pair_id/request_id; repeated observation.request_id; distinctACTIVEpairs claiming same nonNone protection_id; evidence.request_id != observation.request_id; duplicate resource scope coverage; impossible entry under absent/uncovered/noncomplete scope; repeated exact structural entry identity or same(device,inode)across entries. Do not let a good duplicate win. Page.total>len partial;total<len orlen>limit inconsistent. Additional observed>4pairs or protections =>metadata_inconsistent, still preserve allrows and totals (no quota rewriting).

Finite reasons (may choose subsets per row but no ad hoc/raw strings):
`inventory_incomplete, scope_unobserved, inventory_inconsistent, page_partial, page_inconsistent, metadata_conflict, metadata_inconsistent, fence_unobserved, fence_conflict, global_blocked, row_shape, metrics_invalid, anchor_mismatch, counter_ahead, generation_mismatch, pair_missing, pair_shape, pair_binding, protection_missing, state_mismatch, role_missing, role_unobserved, role_invalid, companion_present, alias_present, inode_conflict, kind_unclassified, member_invalid, retained_metadata, intent_unfenced, verified_incomplete`.

## Per-row / historical binding

Use actual DTO field names. Validate semantic row shape using pure comparisons:
- Protection IDs/request/pair/install/control32lowerhex, pre_generation64hex; created timestamp valid source-shaped timezone-aware ISO timestamp. Use source timestamp pattern (control226) plus datetime.fromisoformat with terminal Z normalized to+00:00 for Python3.10, catch onlyValueError/OverflowError into row_shape. No I/O/control import. Row state in intent|verified.
- Deterministic protection_id==derive_protection_id(request_id,installation_id,control_id,generation=pre_generation,counter=pre_counter). Foreign anchor =>unknown. pre>snapshot.counter unknown; at equal counter require samegeneration; historical pre<snapshot may legitimately differ.
- INTENT verified fields manifest_sha256/database_bytes/file_count/total_bytes/stored_bytes/verified_at ALL None. VERIFIED64hex manifest/valid verifiedtimestamp and0<DB<=MAX_DB_BYTES,0<=files<=MAX_FILES,DB<=total<=MAX_SET_BYTES,0<stored_bytes-total<=MAX_MANIFEST_BYTES, files0=>total==DB. No shortened stored-total ambiguity.
- Matching EXACTpair_id/request_id one-to-one. INCOMPLETE optional protection_id/old_generation_id/activated_at ALL None REQUIRED. ACTIVE32hex protection/oldgeneration andvalidactivatedtimestamp, ownprotectionID matches; old_generation_id==ownfence.pre_generation[:32]. INTENT+ACTIVE invalid.
- SuccessfulNone: INTENT+INCOMPLETE or VERIFIED+INCOMPLETE may be metadata-owned incomplete. ACTIVE requires actual ownfence;Noneconflict.
- Presentfence: request/install/control/precounter/pregen match artifact+snapshot; validcommittedtimestamp;post=pre+1,postgen64hex!=pregen,post<=snapshot.counter,equalpostcounter=>postgen==snapshot.gen. VERIFIED+ACTIVE validcandidate; VERIFIED+INCOMPLETE validcandidate; INTENTwithfenceunknown. Never reconstruct fromcurrentcounter/hash/manifest. Omitted/duplicate/mismatched observation unknown/globalpartial, notNone.

## Member accounting / labels

For each protection collect only kindprotection entries whose token equalsprotection_id. Eachresource has exactlyone canonical no-companion/nonalias entry or it is missing/unobserved/invalid. Canonical valid DB regular/nlink1/service_owned; dirs directory/nlink>=1/service_owned; entry.device must match its COMPLETEcoveringscope.device. Different namespaces may sit on differentdevices. Duplicate roles/inodes, alias/companion, wrongshape/type/owner/device/link =>candidateUNKNOWN across allfourroles, badentryunknown. No content/manifest/hash verification claim.

- VERIFIED+ACTIVE needs allfour validpresentroles, validbinding/fence andno reasons =>metadata_verified_retained (`retained_metadata`). Missing/damaged/unobserved set staysUNKNOWN, NOT owned_incomplete.
- INTENT+INCOMPLETE+confirmedNone with validbinding may have missingmembers (explicit) and its observed validcanonicalmembers ->owned_incomplete (`intent_unfenced`). Missingmembers known; unobserved/globalcoveragefailurestillunknown.
- VERIFIED+INCOMPLETE validconfirmedNone ORownfence, allfourrolespresent and otherwisevalid ->owned_incomplete (`verified_incomplete`); missing previouslyverifiedmembers unknown (conservative firststage).
- Anyother stateunknown. Pair rowinheritsunique bound protectionlabel ifconsistent, elseunknown/protection_missing. Allpairrowsout even0entries; no freestorage/resume inference.
- Stage/old/marker_temp entriesalwaysunknown/kind_unclassified; unboundprotectiontokensunknown/protection_missing. Alias/companionalwaysunknown. Validindividualmembers cannot rescue a globallydamagedactivecandidate.

## Determinism / horizon

Sort outputs by canonical_bytes(explicit safe primitive record) (not object repr/insertionorder), input collections normalized similarly. Normalize inventory scope.roles tuples sorted, scopes and entries sorted, preserve actual metadata/status/count/claimed digest. Digest overversion1+actualvalidated snapshot/inventorySTRUCTURE+pages(total,limit,rows)+fenceobservations(includingNonevsomitted)+results(excludingresultdigest), canonical_bytes/SHA256. No trusting/recomputing I1selfhash alone, configimport or copiedbigdigestframework. Allinputvalues are safeprimitives beforeJSON. Reordering inputs gives same normalizedoutput/digest; changed entryinode changes digest evenclaimedI1digestunchanged. Counts of three entrylabels sumexactlytoobservedentries (not unknownreserved/excludedbytes).

Projection recognizes metadata/structuralownership ONLY. Manifest/content/descendants/backup-root plans/receipts/scratch and lifecycle/readiness/drain/provenanceforstage/old remain outside. Everyoutputlabel+coverage is NOT authorization/selectability/cleanup/resume/globalTOTAL. Existing B failclosed until separatelyauditedadoption.

## Final review clarifications (main choices before freeze)

Fresh fallback aa2ba83f63b54ac2b read this plan once/no source/commands/writes and returned GO with ambiguities. Main settles them explicitly:
- Duplicate role coverage/repeated role within a tuple, empty role tuple, marker_temp scope without database, same nonNone(device,inode)in distinct scopes =>Tier2 inventory_inconsistent/globalunknown, NOT Tier1 exceptions. Complete scope requires nonNone device/inode; otherwise same Tier2 failure. Entry device/inode are REQUIRED int, neverNone; absent scope legitimatelyNone. None nevermatches validcompleteidentity.
- ACTIVEpair with successfulNone fence =>globalfence_conflict+rowunknown (incoherent frame). Presentown-observation/evidence reqIDs matching but other fencefields contradict artifact =>row-level fence_conflict, not automaticallyglobal; missing/duplicate/requestID-conflicting successful observations remain globalcoveragefailure. Unreferenced successfulobservations are retained/digested but no coverageeffect; duplicate requestIDs stillglobal regardless ofreference.
- Per-role precedence: unobserved if no covering scope or notcomplete/absent; else missing if absent or zero candidate-role entries; else present iff exactlyonevalidcanonical without alias/companion; else invalid. A canonical entry plus same-role alias/companion makes that roleinvalid. Globalblock changeslabels only, not rolemembership.
- Use MAX_RETENTION_PAIRS for BOTHprotection/pair maximum. Main actual source control.py1919–1926+2099–2165 proves capacity checked BEFORE same-transaction pair+intent insert; in-flight intent alreadyoccupies onepair, no fifthexception. >cap observed is inconsistent, preserved/unresolved.
- ClaimedI1digest safe type/lengthTier1, non64hex=>Tier2inventory_inconsistent; normalize structure and preserve claim unchanged/commentnotrecomputed. DeriveID/timestamp parsing only AFTER safe semanticshape checks, never let malformed safe strings cause derivation exceptions. No bad duplicate wins.
- Fixedinvalid_input400 detail fromexistingerror helper `from None` forTier1. Positivelabelsforcedunknowncarryglobal_blocked onrowsandentries; preserveown reasons too. Allrows includingorphansretained.

## TDD / interoperability / acceptance

New tests beforeimplementation: unit matrix genuine/historicalretained,confirmedNoneintentwithzero/partialmembers,verifiedincompleteNone/fence,allfencefields/equal-current-bounds,strictpairfields/oldgenerationbinding/deriveID/metrics,partial/inconsistentpages/allconflictaxes,pairwithoutregistry0FS,complete/absentvsunsafe/unobserved/mergedscopes,device/inode/role/type/nlink/owner/alias/companions,stageoldunknown,strictprimitivebounds/fixedsafeerrors,digestpermutation+actualstructure/Nonevsomitted,partition+immutability/importpurity. Preservealloldtests/helpers, no newskips/exclusions/timeouts.

Integration1 REAL I1inventory synthetic tmp withcanonicalroots+alias/symlink variant, then pureprojection. Integration2 publiccontrol requestaccept->quiescent->registerintent->successfulget_request_fenceNone/publicpages/snapshot, zeroFSentries ->explicitownedincompleteprotection/pair/allmissingroles. Reuse publicAPIs and existing helper patterns READONLY, no rawSQLfakehistory/newprivateadapter/completedfullrestore required. Minimal fixture can adapt exact oldcontroltest59–113 locally, no editingorimportingmassiveoldtestmodules solelyforsetup. Standard pytest/tmp synthetic only.

Worker targeted newtests +affectedAcontrol/generation/I1/C1tests, scopednewmodule/typescoverage, exact3fileformat/F/configuredlint; no fullC7/C6/build/install. Typescurrent314/314muststay100%, newmodule>=80%minimum, aim allbehaviorpaths+reportactualmissing; no unmeasured100%criticalclaims. Main actualdiff/preimageappend-onlyoldAST/nonowned/oracle/statusaudit+independentnegativeprobes andfreshsource/securityreview, thenALLrecovery/C7/C6/tenmodulecoverage/oldninefloors/nondecrease/zeroexclusions. Globalbackend/frontendfloorsstillF, no pureunitcoverage substitution.

Beforewriter: verifytwoNEWpathslstatabsent,fresh651source/SIX C/THIRTEENmainoraclehashes/currentbranch/head/productdirtysnapshot, existingtypesexactpreimage andplanSHA. OneSonnetsolewriter,mainrecords. ExpectedmissingAPImoduleREDmaybecollectiononly, recordhonestly; no fabricatedperguardRED. Stabletwofailedrepairrounds=>main-onlyrequiredindependentdiagnosis,notresetbyphase/model.

STOPimmediatelyonanytoolblock/denial/unexpectedprerequisite; no retry/rewrite/helper/delegation/provider/model/settings/permissionworkaround. NoGit/liveconfig/data/accounts/services/8888/systemd/deploy/taskarchive/worktreeorbranchremoval/retaineddeletion/cleanup/deps/settings/CI/privateupload. Temporaryevidenceretainedoutsideproject. Nootherwriter/calleradoptionauthorizedbythisplan.
