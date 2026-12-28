# I2 — Deferred Pure-Projection Contract Questions (NOT Implementation Authority)

2026-12-19. Main notes while sole I1 writer is active. No product/source reads of in-flight I1 files, no second writer. The local Fable combined review recommended inventory first and supplied an I2 proposal, but I2 has NOT been authorized for dispatch/accepted as a final interface. These questions must be settled under the existing judgment/source-review process before any I2 writer. No new tables or lifecycle/source/B adoption inferred.

## Preserve known boundaries

- I1 exposes bounded structural observations only; digest does not identify unknown-reserved names, content, size/mtime, descendants or backup-root manifests/plans/receipts/scratch. It cannot establish full unchanged-state/zero-unknown-byte/readiness proof.
- Existing metadata DTO pages include total/limit/items. Complete protection/pair pages do not by themselves prove every relevant fence lookup occurred or the reads form one pinned coherent frame.
- Public request-fence getter distinguishes a genuine pre-fence None from missing post-fence history/invalid storage/unknown outcome. A caller must preserve those distinctions; omission from an arbitrary tuple is not automatically a confirmed absence.

## Open contract questions

1. **Fence read coverage:** the draft takes only `tuple[RequestFenceEvidence, ...]`. How does pure projection distinguish “getter confirmed None” from “not fetched/error/omitted”? Consider explicit per-request read observations/coverage supplied by a trusted caller, without adding control schema or letting the classifier open SQLite. Do not quietly mark an incomplete protection owned on unobserved negative evidence. Main is not selecting an API here.
2. **Pairs without registry rows:** listing one projection record per ProtectionArtifact omits retained-pair occupancy when a legacy/unbound incomplete pair has zero filesystem entries. Surface unresolved pair/coverage information or explicitly delegate that entire requirement to a separate audited lifecycle input; never interpret an empty projection as free slots/no pending work. Count remains independent authority.
3. **Historical incomplete metadata:** original conservative same-current-pre rule vs reviewer pre_counter<=current with generation equality only at equal counter, including VERIFIED+INCOMPLETE. These are policy choices, not established terminal/request-state facts. No request DTO means no terminal/aborted/resumable labels. Any chosen structural ownership label confers neither resume nor cleanup permission.
4. **Validation and digest consistency:** reviewer suggested malformed metadata fields classify rather than raise, yet also proposed digesting sorted asdict of every raw input. Arbitrary wrong field types can be unorderable/non-JSON-serializable. Define exact accepted primitive types, fixed safe invalid-input handling and deterministic safe normalization before hashing. Do not leak raw paths/exception messages or promise malformed-input tolerance the implementation cannot supply. This is a design inconsistency in the proposal, not a demonstrated product bug.
5. **Coherent caller frame:** pins/generation/lifecycle/exclusive/root scope must be explicit obligations of the future caller. Metadata page completeness alone is not coherent cross-reader/FS evidence; no SQLite constructor/read-healing inside the pure function. Existing sealed C stage/old plans/intents/bindings have not all been audited, so stage/old stay unknown in the first pure projection rather than inventing another provenance journal.

I2 may reuse I1 DTOs only after main accepts actual I1 behavior/bytes. Current task remains C8 IN_PROGRESS; no B/source selection/route/live/Git/private-transfer/permission changes authorized by this note.
