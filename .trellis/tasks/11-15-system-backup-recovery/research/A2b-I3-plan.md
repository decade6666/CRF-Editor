# A2b-I3 — Coherent Bounded Control-Metadata Reader

## Scope / current authority

I1 and I2/R1 are ACCEPTED only as bounded inventory and pure supplied-metadata projection (`A2b-I2-R1-main-gate.md`:742/623/463+25/ten5984of6897/allratios/sourceGO/scope). This next original A/B prerequisite does NOT enable B, sources, startup, resume, cleanup or any user-facing route. Existing C8 execution/model policy covers in-scope implementation after this exact plan is reviewed and frozen; no new task/worktree/start/Git lifecycle.

ONE requested-Sonnet sole writer, EXACT THREE paths:
1. `backend/src/services/system_recovery_control.py`
2. `backend/src/services/system_recovery_types.py` — append EXACT ONE plain frozen DTO, old bytes/AST identical prefix.
3. NEW `backend/tests/test_system_recovery_control_metadata.py`.

All old tests/helpers, projection/I1, errors, generation/provider/inspection/TOTAL, B/bootstrap, service/auth/C7/callers/schema/PRAGMAs/config/settings/deps/runner/docs/task records are read-only. Main owns records/independent tests/full gate. No external transfer/Git/live/cleanup/install/build/credentials/real-data actions. Tool denial/block => STOP, no retry/rewrite/helper/provider/model/settings workaround; only main dispatches. No recursive helpers.

## Confirmed rationale / delegated choices

Existing public registry/pair/fence getters each own separate read transactions. I2 does not establish their coherence or inspect markers. Main rechecked source; source planner af86942d2375adc6b recommends a collector first. Notes-only local Fable a24de4823429e23b1 (no tools/source proof) recommends bundle/no projector coupling, refusal of all global pending state, and conservative history-page ceiling100 on this NEW reader only. Agy NOT RUN because prior privacy-safe invocation unavailable. Main source confirms existing `_history_unavailable` maps HISTORY_UNAVAILABLE500, so no error code is invented. Decisions/limitations below are main synthesis within the approved prerequisite, not user permission or model identity proof.

Important corrections: I1 has no snapshot/anchor field. Pair decoder only constructs DTO; registry's pair cap is skipped when protection table absent. `_validated_install_generation_in` lower-bounds active_counter but does not upper-bound it. Request journal fetchall is unbounded; allowed informational events may repeat indefinitely. Design's100000 limit is FILES, not journal events. Do not infer a finite journal maximum from64switchintents/2rollbackattempts.

## Exact appended DTO / API

Append to types, no existing edit/import/default/slot/method:

```python
@dataclass(frozen=True)
class RecoveryArtifactControlMetadata:
    snapshot: GenerationSnapshot
    registry_present: bool
    protections: ProtectionArtifactPage
    pairs: RetainedPairPage
    fences: tuple[FenceObservation, ...]
```

Add ONE public method:
`SystemRecoveryControl.read_artifact_metadata(self) -> RecoveryArtifactControlMetadata` (no options/defaults).

It returns ONLY control-derived metadata in one SQLite read snapshot. It neither takes inventory nor imports/calls I1/I2/provider or scans files. Registry-present false is not fresh/ready; snapshot is not marker authority. Existing `_connect(write=False)` performs pinned existing-control/WAL/transaction behavior; this is no new CRUD/schema/heal, NOT a pure/no-filesystem-side-effects promise.

## Preserve exact fence semantics through extraction

Extract ONLY the existing `get_request_fence` WITH-body into private `_request_fence_in(self, connection: sqlite3.Connection, request_id: str) -> RequestFenceEvidence | None`, with body AST identical (same validation/order/errors/queries/history checks/None semantics). Existing public method keeps `_validate_hex(request_id,32)` BEFORE same `_connect(write=False)` and returns helper result inside it. All external behavior, own-pending outcome_unknown, missing request not_found, malformed history and old >100-row accepted-history behavior remain unchanged. No nested `_connect` from helper or public getters called by collector. Do not modify shared `_journal_entries_in`, validators or their bounds.

Only allowed existing control changes: two type imports (FenceObservation/newDTO if not already imported) and this getter wrapper/extraction. ONE new collector method, optional at most TWO small private collector-only helpers for cohesion (no generic framework) if needed. Every unrelated existing function/class-method/module AST stays identical. No DDL/schema/index/transaction/PRAGMA/mutation/error changes.

## New collector protocol — ONE existing read transaction

1. In ONE `_connect(write=False)`, call `_validated_install_generation_in`. Extra collector-only check active_counter<=existing `_MAX_FENCE_COUNTER`; malformed/overbound => existing store_invalid. Build GenerationSnapshot from the same rows.
2. Refuse ANY validated nonempty prepared-generation tuple with existing `_outcome_unknown`, including prepared_request_id=None or unreferenced owner. Broken tuple remains store_invalid from existing validator. This is refusal, never a pending/ready bool; keep original helper's own-pending branch unchanged for public getter callers.
3. `_protection_registry_in` returns presence/artifacts (existing bounded cap/link decoder). Absent => false + ProtectionArtifactPage((),total0,limitMAX_PROJECTION_PAGE); present-empty => true. No schema creation.
4. Independently count retained pairs ALWAYS, even absent registry. >MAX_RETENTION_PAIRS => store_invalid; select existing ORDER BY created_at,pair_id with bounded cap+1, refuse truncation/count mismatch. Validate each row via existing `_retained_pair_binding_valid`, and linked request exists; corruption => store_invalid. Decode using existing pair DTO helper. No strict positive ownership assertion from an orphan pair.
5. Request IDs are UNION from BOTH protection and pair pages (<=8). Validate before sorting; missing linked request => store_invalid via an explicit existence check BEFORE helper, not caught/not_found mapped into None. Stable sorted request IDs produce one FenceObservation per ID; never omit/read-error=>None.
6. For EACH referenced request, COUNT journal rows in this SAME transaction BEFORE `_request_fence_in`. If >MAX_PROJECTION_PAGE(100), raise EXISTING `_history_unavailable`500; do not call unbounded getter/helper first. Exactly100 is allowed. Then invoke connection-scoped helper and preserve every error; None only means that actual successful validated pre-fence result. Existing old getter is NOT capped.
7. Page totals exact/no silent truncation; page limitMAX_PROJECTION_PAGE; existing stable metadata sort keys. Return one immutable bundle only after successful context-manager exit/commit; failure yields no partial bundle. No physical paths/payloads/credentials in DTO or errors.

### Explicit history-subset/availability boundary

100 is the existing metadata/journal page and current B audit visibility ceiling, not a claim that longer legitimate histories are corrupt. This NEW UNUSED reader conservatively refuses unsupported observability; original public getter still accepts its valid longer histories. No arbitrary1000 or file-count-derived bound, silent skipping of events/timestamps, bigger architecture/streaming-validator rewrite, auto cleanup or history truncation. Journal-row materialization is bounded (<=8requests×100rows, plus separately capped artifact/pair pages); this does not claim a new bound on existing schema-introspection helpers or other connection work, and COUNT/query/kernel duration is NOT claimed hard-bounded. Record longer valid histories as an observability/enablement limitation for later B/source design, not something to bypass or silently mark ready.

## TDD / worker tests

NEW tests first; missing API/DTO collection RED may be honest API-absence RED, not fabricated per-guard behavior. Use real synthetic public control/generation helpers; no imports/copies of massive old test modules or edits to old helper files. Raw SQL is permitted ONLY task-owned corruption/fault injection/inspection, never fabricate a positive historical fence/journal.

Required:
- one read `_connect(write=False)` and one BEGIN (spy/appropriate existing test patterns), same snapshot equals provider in ordinary synthetic fixture;
- empty/absent registry vs present-empty; plain frozen exact DTO shape;
- valid intent+pair+successfulNone incl0FS, historical committed own-fence interoperability; orphan pair request in fence UNION even registry absent, all rows/occupancy preserved;
- global prepared state refused even unreferenced/None owner, malformed tuple and overcounter store_invalid; counter==MAX accepted on no-ref metadata fixture, max+1 refuses;
- pair/artifact cap4 independently incl absent registry, dangling request/pair links, unsafe/malformed pair IDs/shapes/errors fail closed;
-100journal rows accepted,101=>history_unavailable and legacy get_request_fence still successful on those same valid101rows; helper error not changed toNone;
- REAL TWO-CONNECTION WAL concurrent writer commits BETWEEN snapshot/registry and later pair/fence reads; reader stays entirely old, next call sees entirely new state. No synthetic mock of the code under test, no sleep-based timing. Spy count is supplemental, not concurrency proof;
- closed/missing control refuses without create/heal/DDL, no new schema/tables from reader; repeated calls deterministic on unchanged input;
- existing public fence history suites pass unchanged; no production call sites/B/provider/TOTAL changes (source diff audit), no wire/schema/deps changes.

Worker targeted NEWsuite +control_artifacts/control_history/control/generation/projection/inventory, scoped control/types coverage preserving>=1339/1518 and356/356, no exclusions/newskip/noqa/threshold/timeout changes. Exact THREE-file format/configuredlint/F; rerun affected tests after final edits. Use approved `/tmp/crf-a1-pytest.sh`, venv, explicitcd/proxiesunset/backgroundjobs-off/no-cache/no-bytecode; unique `A2b-I3-worker-*` evidence with original exits/XML/coverage integers/missing lines. No full C7/C6/build/install, no private main probe access, no records/Git/cleanup. Stop quiescent handback with honest RED/intermediate failures/omissions; main owns acceptance.

## Main before/after gate

Before writer: real current source/oracle/HEAD/productstatus freeze, exact control/types preimages, new-test lstat absent, plan hash, independent API-absence probes preserved. After handback: main exact scope/import/getter-extraction AST equivalence/types byte-prefix+one frozenDTO proof, every nonowned source/oracle/status stable; independent probes, fresh actual-diff/security review and full recovery/C7/C6/tenmodule coverage gates with immediate floors (control1339/1518,types356/356,projection612/637,inventory230/230 and other accepted ratios). Zero exclusions/all>=80; globalbackend/frontend/F/browser/native/production still separate. No user-facing feature/command/test-runner entry added; full docs/spec sync remains F.

## Deferred dependencies

No marker/anchor-only inspection, content/manifest/receipt/scratch/stage/old provenance, genuine drain/unchanged live DB/files/auth proof, terminal audit/reopen/startup/coordinator/source catalog/pins/D proof/API/UI/cleanup. No count subtraction or is_ready/can_reopen flag. I3 acceptance cannot enable any of those. Future material acceptance/risk/live/Git/config/dependency/permission choices remain human-owned; source-plan advice grants none.

## Final plan-review clarifications (before freeze)

Fresh local requested-Fable af626803b6a139507 read ONLY this plan once, no commands/source/writes/tests, returned GO conditional on clarifications. Main resolves these from actual source, not invented APIs:

- History COUNT is EXACTLY `FROM recovery_journal WHERE request_id = ?` with the SAME request_id/connection as existing `_journal_entries_in` SELECT; inspect current source1314–1328 before extraction. Count bound applies to the journal fetch, not every schema/connection operation; no claimed hard time bound.
- A pass-through instrumentation wrapper on `_protection_registry_in` is explicitly allowed: call the real helper, preserve its result, commit a valid new intent+pair through a SECOND real public-control WAL connection, return the unchanged old result; later pair/fence reads must remain on the old snapshot, a next reader call sees the new state. No fake return or arbitrary historical rows; public `register_protection_intent` after public accept->quiescent is preferred. Compare the ENTIRE old bundle, all totals/limits/presence/snapshot/fences too; one-connect spy supplements it.
- No-create guarantee for missing root/file IS source-verified: `system_backup_storage.pinned_control_database:369/385` calls `_walk_pinned_root` through createFalse and `_open_control_inode(create=False)`, whose327–345 branch opens O_RDONLY and raises BEFORE SQLite if missing. Root walk287–294 also createFalse. Thus missing root/control file must remain absent; do not relax that test. This is NOT a promise that valid existing-control reads cannot create normal SQLite WAL/SHM sidecars. Closed reader refuses before pinning via `_assert_open`; no storage helper edits permitted.
- Type/import feasibility confirmed: all five DTO field types are already in `system_recovery_types` (GenerationSnapshot138,RetainedPairPage329,ProtectionArtifactPage355,FenceObservation497); these plain frozen classes have no constructor post-validation. Control already imports GenerationSnapshot/ProtectionArtifactPage/RetainedPairPage. Exactly FenceObservation and RecoveryArtifactControlMetadata are the two permitted new type import names; no elsewhere-module dependency needed. Page limit100 with itemcap4 matches existing list APIs/I2 types, no contradiction.
- Coverage means ratio nondecrease against each immediate module fraction, plus no increase in absolute missing statements for control (<=179) or types(0); every genuinely new collector/collector-helper executable line should be covered. The extracted fence body is OLD behavior, not permission to rewrite old tests. Target all new defensive/error branches, no exclusions/skips/noqa/timeout changes. Any unreachable new branch/evidence gap must be reported, not covered by a metric claim.
- The main independent probes have actual API-absence RED only (seven AttributeErrors), not pre-product evidence of all eventual guards. Source/runtime/getter-extraction audits remain mandatory after writer.

No human-owned scope, visible-contract or permission change was identified in this UNUSED internal-reader plan. Main accepts these clarifications within original authorized prerequisite; future B/user-facing use of the history subset still requires its own acceptance decision. Plan hash/preimages freeze occurs only AFTER these clarifications.
