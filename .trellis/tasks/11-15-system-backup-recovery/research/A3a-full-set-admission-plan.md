# A3a — Atomic Full-Set Metadata Admission (Reviewed Contract)

## Goal / approved scope

Continue original catalog/pin source-admission work after accepted B/S2 P3/T1. Integrate full-set metadata admission directly into existing publish/accept writers; do not add another unused reader. No protection source enum/prefix, schema/DTO/public route/error-code change, content hashing or new dependencies. Protection eligibility/ACTIVE historical fence/D-proof/source-pin-root binding and C7 cooperative reading remain later combined gates.

Read-only requested-Fable a4ab7eba recommends this split; a2808269 approves explicit fixture adaptation without new human contract decision. Main verified all open checks: NOT_FOUND404 exists; zero-run/zero-catalog protection test does NOT publish/accept; I3 WAL probe seeds before its snapshot and asserts no raw control/WAL byte equality. Producer and reconcile both catalog BEFORE a separate complete transition, so publishing sources must refuse. Origin equality has been proposed and requires this final review. All aliases/exposed identities distinguished; agy NOT RUN prior privacy-safe invocation unavailable.

Original remaining-C8 execution authority applies within this internal catalog/pin contract. Exact final review/freeze/mainRED precede writer. Historical attempt/repair/tool/privacy/Git/live/cleanup stops remain; no automatic product repair beyond approved slice or budget reset.

## ONE sole writer — exact product function boundaries

Only product file `backend/src/services/system_recovery_control.py`:
1. APPEND one module-private `_full_set_admission_in(connection, target_id, expected_manifest_sha256, *, unavailable: Callable[[], SystemRecoveryError]) -> None` at EOF. Existing imports already supply sqlite3/Callable/errors/is_hex_id; NO import/schema/other-function changes.
2. `publish_review`: one call immediately after initialized-generation check, BEFORE sweep/old-review deletion. Pass fixed safe NOT_FOUND404 factory; pin key still raw target_id. Everything remains on SAME existing BEGIN IMMEDIATE connection.
3. `accept_request`: retain generation → exact replay → review existence/expiry/token/actor/target-match order; call admission after target match and before pin/retained/owner checks. Use safe REVIEW_MISMATCH409 factory. Strengthen existing pin check and pin-purpose UPDATE with `set_id == review.target_id`. No change to replay digest, cap4, owner/pin/request/review atomicity or commit/unknown handling.

All other product/C7/auth/loaders/maintenance/bootstrap/types/errors/schema READONLY. No test bypass, feature flag or fallback accepting legacy missing catalog. Metadata admission proves only current catalog/run identity on one opened control transaction, NOT content, readiness, cross-call source/root continuity or deadline-covered C7 hashing.

## Exact metadata predicate / errors

SELECT catalog with LEFT JOIN to run plus tombstone probe using caller's connection. A missing run with a valid catalog run_id is unavailable404/409, but a malformed catalog run_id must remain observable and give STORAGE_INVALID500; an inner join must not hide corrupt catalog fields as mere absence. Validate catalog shape first, then missing/valid run shape. Require:
- exactly one catalog/run binding; c.set_id==target_id and r.run_id==c.run_id;
- usable/cleanup_complete stored integers in {0,1}, both1 to admit;
- canonical lowercase64hex c.manifest_sha256 equal expected;
- canonical lowercase32hex run/catalog IDs, valid origin in manual|scheduled, catalog origin==run origin;
- recognized run status; only complete admits; run.set_id canonical and target-matching when populated, complete requires target binding; legitimate earlier-run NULL set_id is unavailable, not malformed storage;
- no tombstone row for target.

Missing catalog/run, known noncomplete run, unusable/cleanup-incomplete, digest mismatch, legitimate run/set/origin mismatch or tombstone => raise the supplied fixed unavailable error (404 publish /409 fresh accept). Malformed stored SQLite types, malformed digest/IDs, invalid flag values/unknown states, duplicate matching rows or missing/wrong table schema => STORAGE_INVALID500 (existing _connect also wraps sqlite errors). Do not coerce bool/text/float into valid state. Detect duplicate result via bounded query (at most2 rows), never silently first-match. Select only required fields, no unbounded projection or second reader/writer. Use constant safe details, no SQL/payload/path echoes. Existing key constraints make duplicates impossible normally; malformed shared schema must not fabricate eligibility.

Run/catalog origin equality is a binding predicate, not a new provenance claim; actual full-set writer and reconcile preserve it. No need to compare unrelated descriptor counters/timestamps here. Future full-set content open still needs exact request-owned pin/root/lease and cooperative reader; current any-pin low-level reader remains explicitly unclosed.

## Sole writer — exact test files / fixture-only old-node changes

All existing assertion statements, decorators, parameter IDs and test semantics stay intact; only named fixture helpers/setup statements may change. Local test imports preferred; no global autouse seeding or monkeypatching production admission.

- `backend/tests/recovery_lifecycle_helpers.py`: append explicit shared helpers `seed_full_set_review_metadata` and `admit_registered_full_set`; in create_accepted_request add positive metadata seed before publish.
- `backend/tests/test_system_recovery_control.py`: _publish positive fixture seed (existing callers use valid full-set targets/digests); no expected error/result/assertion changes.
- `backend/tests/test_system_recovery_control_artifacts.py`, `...control_history.py`, `...control_metadata.py`: only _publish fixture setup seed.
- `backend/tests/test_system_recovery_generation.py`: _accepted_request and fixture setup in test_should_refuse_request_bound_fence_for_old_generation_and_terminal_request.
- `backend/tests/test_system_recovery_generation_audit.py`, `...lifecycle_bootstrap.py`: only _accepted_request fixture setup.
- `backend/tests/test_system_recovery_artifact_projection.py`: only pre-publish positive metadata setup in test_should_project_real_inventory_from_synthetic_canonical_roots / test_should_project_public_control_intent_with_successful_none_and_zero_files.
- `backend/tests/test_system_recovery_switch.py`: ONLY _accept_request adds admit_registered_full_set on its config/target before publish; no assertion or other test-body changes. Main checked test_pre_fence_abort_has_no_transform_and_refuses_after_fence uses config2 with a DIFFERENT control DB: its default run_id needs no change.
- `backend/tests/test_system_recovery_switch_control_adoption.py`: _two_request_case second sealed-set setup gets explicit unique run_id because BOTH sets share this SAME control DB, no assertion changes. It reaches shared _accept_request for metadata prep; its manifest digest is computed dynamically after writing, not hardcoded.
- NEW `backend/tests/test_system_recovery_full_set_admission.py` for new behavior/fault/concurrency tests; no test-module imports.

`recovery_storage_helpers.write_sealed_full_set` and its manifest defaults remain READONLY (do not globally change manifest bytes). No change to zero-catalog capture-protection test or other old tests/helpers.

### Fixture semantics (metadata only)

`seed_full_set_review_metadata(config,set_id,*,manifest_sha256='d'*64,run_id=None,origin='manual')`: default synthetic run ID sha256(b'synthetic-review-run:'+set_id.encode())[:32]. It explicitly creates complete run metadata and registers a matching SetDescriptor via ControlStore; no pin or owner, no file payload/no claim of real backup provenance. Direct test-only run insertion uses existing direct_control_connect, status complete, request_id NULL and coherent constant synthetic times/input hash/set_id. Need initialized control, no schema creation/healing. Existing identical catalog+run => idempotent; any contradictory rows => AssertionError, NEVER overwrite/repair. New negative tests call actual public writers, not this helper again after corrupting metadata.

`admit_registered_full_set(config,set_id)`: require an already registered sealed catalog, use its exact manifest/run/origin fields, add the matching complete synthetic run ONLY if missing. Existing compatible run no-op; conflicting run bound to another set => fail rather than rebind. Only the same-control two-request fixture needs an explicit unique second run_id; the other suspected collision is in a distinct config/control DB and stays unchanged. Preserve the old sealed manifest/default/provenance writer and old assertions.

Test-only helper may READ `control._config` where existing _publish/_accept_request receives only the real SystemRecoveryControl object. This avoids dozens of unrelated signature/callsite edits; it does not modify/control/mock production state or add a public seam. New functional tests receive config explicitly. Final reviewer must reconcile this narrow private fixture-context access against prior suggestion to thread config through test signatures.

## Main-owned fixed oracle versioning

Original SIX C and26 main oracle bytes/hashes immutable. TWO old positive helper setups publish missing-catalog sources directly:
- test_A2b_I3_main_postreview.py::_accept
- test_B_S1_main_probes.py::_accept_request

Main creates VERSIONED COPIES with only local import+explicit metadata seed before their publish, original test-body/decorator/assertion AST identical. I3 _accept can read its synthetic control._config for fixture setup to preserve every original test body/callsite, rather than adding a new argument. This read-only private context is test data, not authority fabrication. Preserve original hashes and add new v2 hashes; driver executes v2 instead of those two old incidental-missing-source fixtures, all other probes unchanged. New source-admission probes explicitly test missing-source rejection. Original unseeded helpers should demonstrate the newly invalid precondition through 404 once new code exists; do not relabel those failures product regressions or weaken assertions. This exact versioning requires fresh final review before freeze.

## Final read-only review disposition — GO / amendments applied

Fresh requested-native-Fable a4b8597d returned GO with three pre-freeze checks. Main read actual target ranges and resolves all: control_metadata trace callback starts AFTER quiescent-request/intent setup and traces ONLY read_artifact_metadata; control_artifacts _capture_connect is entered AFTER request setup and traces ONLY later read APIs, not publish/accept. No assertion/count/order rewrite needed. Worker run list now includes unchanged shared lifecycle dependents. Scheduled origin is literally inserted in both claim_due and retry (`system_backup_control.py:643/666`), manual is the other producer origin; accepted set exactly manual|scheduled. Production origin equality source-confirmed in normal/reconcile paths. Existing NOT_FOUND404 checked directly.

Main also corrects overbroad fixture advice: switch's config2 is a separate control DB and keeps its run_id/default bytes; only same-control switch_control_adoption._two_request_case adds an explicit unique second run_id, all dependent digests computed from new fixture bytes. Main independent20probes are actualRED18FAIL2PASS/exit1/2.34s on unchanged product; both oracle fixture-v2 copies reverse exactly to original bytes and preserve all test body ASTs. LEFT JOIN requirement merely preserves the already-reviewed malformed-stored-data error distinction when a corrupt catalog ID would otherwise disappear in inner join. No new architecture/schema/public contract, user-owned scope change or safety waiver.

## TDD / scope / acceptance

Before product edits: append new test module and explicit positive fixture prep, run new module RED against unchanged product. RED must show missing/mismatched source/pin currently accepted, not setup errors. Then minimal helper+two writer changes GREEN. Old assertions remain unchanged; any unexpected old test needs additional fixture ownership or different expected semantics => STOP/named finding, not ad-hoc repair.

New tests cover valid publish/accept, absent catalog/run, unusable/cleanup-incomplete, digest mismatch, tombstone, publishing/other statuses, wrong set/origin, corrupt types/schema/duplicate metadata, fresh accept source/pin drift with zero owner/request writes, prior-review rollback on publish refusal, exact replay before fresh revalidation but after generation, review pin preventing real C7 tombstone, physical two-connection serialization and admission/insert/commit faults. Externally prove injection milestones/cause/status and state before/after; no skipped account tests or fake concurrency. Distinguish original unknown-commit semantics from deterministic failure, do not rewrite transaction layer.

Worker runs new module + changed test files PLUS unchanged lifecycle_auth_bridge/lifecycle_drain/lifecycle_audited_reopen (they share the idempotent seed), format/F/configured-Ruff delta; no full suite/build/install/cleanup. Main owns preimages/oracles/records, exact old-function AST delta and old-assertion inventory, fixed probe version audit, fresh independent test/security review, full recovery+C7+C6/eleven-module coverage/format/F/diff. Every module≥80% and immediate ratio nondecreased (current total7685/8645, control current baseline from T1 result); old four maintenance exclusions only, no new safety-code missing lines/exclusions. New test/module/helper entrypoints documented in F, no public source capability claim.

No Git commits/merge/push/archive/worktree changes, real data/config/credentials/services, settings/providers/deps/CI/build-runner change or deletion. Stop on actual tool denial/block with no retry/rewrite/reroute. No parallel writers. A new hypothesis/stage does not reset historical attempt counters. Confirm final plan+new test/probe freezes before sole requested-Sonnet dispatch; requested-Fable review is advice, not permission or exposed identity proof.
