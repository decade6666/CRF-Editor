# A2b — Retained Protection Evidence / Source Map (planning only)

## CURRENT — agy policy complete, private-source map returned; no A2b writer

2026-12-18. User goal continues original C8 child with agy300s/failureFable judgments. This is source-grounded planning while R1/inventory gates finish, NOT a workaround or code-enable permission. A2b implementation must wait for their accepted gate and exact shared-file ownership/schema/interface assignment. No change to full_set enum, protection-source admission/D gate, C7 epoch/drain/reader, final coordinator or API/UI yet.

Policy judgment `bk4l863s6`: ONE generic1913-byte JSONstdin from existingnonprojectcontext/strictdenies/slashdisabled/noresume/defaultprovider/model; actual131.897s under initial300sCLI/320scaller, child0/dictSUCCESS/fullmeaningfulresponse/malformed0/recognizedtools0/stderr0. agy chooses the existing finite reserved+incomplete+active slot policy reserved DURABLY BEFORE first copied byte, durable ownership intent before artifact creation, independently verified completion, no automatic deletion/reclamation; initial selectable protection sources only verified ACTIVE retained pairs. Failed/uncertain artifacts retain their occupied slots and remain unselectable. This design choice is not runtime or private-source proof and grants no permissions. No invented numeric cap/new cleanup rule.

Local requested-Fable `a3ac2d2d8498a71db` mapped actual private interfaces read-only, no tests/writes. Its report treated the policy as pending and another Sonnet as still editing control; these are stale timing notes: policy has now returned, R1writer is quiescent, inventory writer alone is active. All aliases/executing identities unverified; source report is not independent runtime acceptance.

## Source facts / integration seams

- Existing control `recovery_retained_pair` has unique request_id and state incomplete|active; all counts include both; MAX_RETENTION_PAIRS=4. Accepted-request count check happens before exclusive restore-owner claim. No pair deletion API.
- `record_retained_pair` is idempotent per request but currently requires only request existence, not phase/owner. `activate_retained_pair` currently does not bind a registered protection descriptor. These accepted A1 interfaces need an explicit A2b amendment before tightening; no silent caller break.
- C creates protection in quiescent. Deterministic ID comes from trusted request/install/control/pre-generation/pre-counter, currently only C memory/manifest knows it. Informational protection_started journal precedes `capture_protection`, immutable manifest is written last, then phase moves to protection_verified. Pair row currently reserved only after fence/later rollback. Thus pre-fence failure evidence can escape retained-pair counting.
- Moving pair reservation early uses the SAME existing4slot policy, but C's current space admission checks reject rawcount>=4 at protection/stage/apply. A public request-bound admission-count accessor must exclude ONLY the calling request's exact owned reservation, not caller arithmetic subtract1. Fourth slot must remain usable; fifth refuses before bytes.
- A2a accessors are delivered but C still uses private proof SQL at service506–528 and current-anchor generation arithmetic at2644–2649. Tiny separate C adoption is needed after A2a gate; do not fake historical authority.
- C receipt validation service2679–2691 currently filters ALL active retained pairs, requires exactlyone globally, then checks request. Main directly confirmed this excerpt. This prevents multi-request/multi-pair terminal reads once independent historical A2 proof is adopted. It is an original multi-pair integration seam to test explicitly, NOT permission for unrelated C repairs or a fabricated failure count.
- Stage/old artifact IDs use request_id; protection artifacts use deterministic protection_id. Current rollback/resume may scan protection manifests; incomplete no-manifest bytes need external intent ownership, not manifest self-attestation.
- `artifact_count` currently means TOTAL recognized-name artifacts, including marker temp. Unknown reserved names separately refuse. Initialized+artifacts+no active request blocks. B consumes exact zero total at maintenance721/774 and bootstrap843/1026, so A must not silently redefine the field.

## Additional agy inspection-policy decision — metadata coherence is NOT readiness

ONE generic judgment `bt1qvsvy3` completed actual62.957s under initial300sCLI/320scaller,2004-byteJSONstdin/child0/dictSUCCESS/fullresponse/malformed0/recognizedtools0/stderr0, strictdenies/nonprojectcontext/noresume/defaultprovider. agy chooses a SEPARATELY NAMED ownership/count projection with coherent installation metadata for known-owned incomplete artifacts, not permanent automatic blocking or redefining legacy TOTAL. Existing B zero-total consumers remain fail-closed until explicitly updated.

Later audited resumption for a known pre-activation abort is allowed ONLY if all are independently established: trusted terminal pre-activation abort/no activation/no unresolved fence; unchanged valid live DB/files/auth; genuine worker drain; matching durable bounded ownership snapshot accounting for every artifact with zero unknown name/type/collision. Missing/ambiguous proof stays blocked. Ownership recognition is neither content verification nor source selectability. This permits a future safe-resume path without deleting evidence or inventing offline repair, not count-only startup.

Implementations must not hide this distinction behind `is_ready`/`can_reopen` count booleans. Preserve `artifact_count` TOTAL; an appended immutable artifact projection may expose verified-retained, owned-incomplete and unknown categories plus exact bounded ownership snapshot binding. A metadata INITIALIZED anchor state may coexist with mandatory audit, but never ordinary serving from that metadata alone. A2b-A alone must not update B's zero-total gate; later B/C/D audited readiness is explicitly co-owned and tested.

## Candidate minimal A control contract — PROPOSAL, not implemented

ONE additive private `recovery_protection_artifact` table, no ALTER/rebuild of C7 tables or existing retained pair table: protection_id PK, request_id UNIQUE, pair_id UNIQUE, intent|verified, install/control/pre-counter/pre-generation, verified manifest digest and bounded size/file counts, created/verified timestamps. Strict schema/type/identity/shape checks and no reads that create/heal tables. Exact naming/fields still need final interface review.

- `register_protection_intent(request_id)` in one authoritative write transaction: requires quiescent, exact restore owner, no pending fence, actor/request generation matches active install; derive protection ID from control facts, reserve incomplete pair within existing cap and persist intent BEFORE any copy. Identical retry returns same tuple; unknown preexisting filesystem bytes must not be newly self-attested.
- `complete_protection(...)` same-transaction verified descriptor +phase/journal transition to protection_verified; conflict refuses, exact completed retry idempotent, no nested writer connection. C independently verifies/cross-checks immutable manifest before/after this step.
- Admission-count accessor validates request/owner and excludes only its own valid reservation. Do not waive cap or hide unrelated pairs.
- Pair activation must eventually require its own request's verified protection record, with C adoption and positive fixture updates explicitly co-owned; no mid-slice legacy bypass just to keep old tests GREEN.

## Artifact scan / B protocol proposal — retain total meaning

Preserve `InstallationInspection.artifact_count` as TOTAL. Propose explicit additional counts for independently recognized retained artifacts, owned-but-incomplete intent artifacts and unrecognized artifacts; sum equals total. All marker temp/unknown id/type/symlink/collision/overflow states remain blocked. Bound evidence row projection by existing pair cap plus1, not an unbounded history walk.

Recognition must come from control request/pair/protection facts in a coherent read snapshot, plus exact phase-compatible namespace/role/id mapping and no-follow type checks. Never trust merely a manifest's own hash or create fresh intent to adopt unknown bytes. A completed request can retain old+verified protection; rolled-back request can retain staged target+verified protection; pre-fence aborted/partial intent needs explicit conservative handling and cannot become selectable. Exact phase/path matrix and empty-intent behavior remain to be reviewed before implementation.

B's four consumers must adopt explicit clean-known-retention/audited-incomplete protocols only after A's projection exists. Retained-only must NOT imply ready: nonterminal intent, unknown bytes, pending fence, stale binding, active DB/files/auth/drain failures still block. Under the completed agy decision, known-owned incomplete artifacts may remain observable with coherent anchors; existing B consumers still block, and ONLY the later independently verified pre-activation-abort audit described above can authorize resumption. Do not strand every otherwise healthy pre-activation failure by equating ownership incompleteness with irreversible corruption, and do not compensate by silently deleting evidence or loosening readiness. No offline repair/reset added.

## Proposed sequential owners / test scope to finalize

1. A: control/types/generation plus original owned control/generation tests/helper as needed; public protection intent/complete/admission/probe evidence.
2. C: service/protection plus protection/switch tests and narrowly necessary storage helper; consume APIs before capture, cross-check protection row, request-filter retained-pair receipt validation. Public A2a proof/fence consumer adoption can be its own small prior step, not mixed implicitly.
3. B: maintenance/bootstrap and lifecycle/bootstrap/route-drain tests; explicit recognized-retention protocol and safe resume. Actual C+D startup/readiness/coordinator remains later B-final.

One writer per file, no simultaneous control ownership. New schema/internal protocol must be named and reviewed before dispatch under original C8+goal scope; no model can grant source upload/live/Git/deletion authority. If original frozen tests require new prerequisites outside the assigned files, stop and name them, never weaken safety assertions.

## Required RED/fault/positive gates — NOT RUN

- Reserve/idempotent intent before firstbyte; wrongphase/owner/currentgeneration/pendingfence/terminal refuse; fourth slot works and fifth fails before bytes; crashes before/mid copy leave durable occupied intent.
- Complete verified evidence and phase/journal atomically, insert/journal/commit uncertainty faults; no manifest-only trust or retroactive ownership.
- Scan retains total semantics; known retained-only can project separately; unknown valid-looking ID/symlink/wrongtype/marker-temp/overflow refuses; partial intent remains explicit/unselectable; excess evidence rows fail closed.
- C fourth-slot stage/apply admission succeeds with own reservation excluded, TWO recovery requests with TWO active pairs retain independent receipts, historical proof comes from actual A2a evidence and legacy missing-history refuses.
- B clean-known-retention vs unknown/partial/nonterminal/pending-fence/readiness/drain failures, no automatic post-fence reopening, no empty-business bootstrap or evidence deletion.
- Preserve C7 format/provenance/full_set enum, D2/JWT/Agent wire, H2 limits, source catalog/pins and all independent C oracles. Focused>=80/critical-fault coverage plus original full nondecrease floors, no exclusions/dependency/config/timeout inflation. No runtime/code tests run by this planning map.

Remaining after this slice: protection catalog/source pins and proof/D gate; C7 Principal/replay/policy/epoch/root/real drain; bounded reader guard; actual C+D readiness/coordinator/rebind/startup/route registration; E API/UI; F global tests/coverage/docs/read-only blocked runbook/browser/native disclosure. No actual restore/real services/8888/systemd/Git lifecycle/cleanup or further corrective allowance is inferred.
