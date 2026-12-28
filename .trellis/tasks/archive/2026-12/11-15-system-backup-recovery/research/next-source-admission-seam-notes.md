# Next Source-Admission Seam — Read-Only Notes, Not a Dispatch Plan

Originally prepared during T1 acceptance. **Current update (2026-12-22): A3a/R1 accepted atomic full-set metadata admission and own-pin binding; Rg1/R1 accepted the cooperative reader and full-set final-guard cleanup at bounded scope (`Rg1-R1-main-gate.md`).** The unresolved notes concern the ORIGINAL remaining source/protection/D proof, request-owned consumption and root continuity. This is not a dispatch plan and grants no product writes, enum enablement, schema migration, new API exposure or acceptance bypass. Existing board and scoped human permissions prevail.

## Confirmed current facts

- `system_recovery_types.py:85`: TARGET_KINDS is still only `full_set`.
- `system_recovery_auth.py:517–546`: D's TargetProofSourceContext validates target kind against that same set, closed IDs/digest, exact current generation and actor; protection must not be enabled by enum alone.
- `system_recovery_control.py`: accepted A3a/R1 now validates full-set catalog/run/schema/tombstone/digest/flags inside the SAME BEGIN IMMEDIATE writer as review-pin creation or fresh request-pin transfer. Exact replay remains after current-generation validation and before fresh admission. This closes the earlier metadata-admission gap only; it is not package-content proof.
- The accepted source-pin read and guarded UPDATE explicitly bind `pin.set_id` to the reviewed target. A3a/R1 evidence and exact product hash live in `A3a-R1-main-gate.md`. Protection namespaces/eligibility and a request-owned content-reader/root/lease proof are still unresolved, not supplied by this SQL check.
- `system_recovery_control.py:1349` release_request_source_pin helper and terminal transition remain existing ownership seams; any source-kind extension must preserve exact release/idempotency behavior and C7 retention's pin semantics.
- Existing accepted retained-source policy in `A2b-retained-plan.md`: only independently verified ACTIVE retained protections may become selectable; incomplete/aborted evidence remains occupied/unselectable, no automatic deletion, cap4 unchanged. Historical statements in that file about pre-C1 source line numbers are not treated as current implementation proof.

## Read-only planner disposition and main resolved unknowns

Requested-native-Fable a532f87b returned a minimum SQL-admission/pin-key proposal, not an implementation plan or permission. Its uncertainty about T1 is now resolved: P3/T1 accepted by `B-S2b-P3-T1-main-gate.md` after1430/623/463+25/fullgate0/independent430PASS/evidenceGO. Main does NOT adopt speculative old-generation inequality or prefix representation before exact source review.

Main current-source followup:
- `system_recovery_control.py:166–206`: existing protection registry DOES persist canonical manifest_sha256 and enforces intent-null versus verified-nonnull shapes. New manifest storage schema is not justified by missing data.
- `system_backup_control.py:95–105,166–172,763–787`: pin.set_id is TEXT without hex-only constraint; helper inserts raw keys; runtime readers found by narrow `backend/src` search use exact set_id or pin_id/purpose, not a full join that requires every pin key in set_catalog. Thus a protection-prefixed key is technically plausible without C7 schema edits, but remains an internal namespace contract proposal requiring review; not yet written/adopted.
- `system_recovery_protection.py:740–806`: load_protection verifies immutable manifest/content, configured installation and current independent trusted snapshot/historical counter coherence. It does NOT read active retained pair/registry/source-pin eligibility. Therefore internal rollback loading and selectable source authority must stay distinct; do not harden this low-level loader in a way that breaks pre-active rollback capture.
- `system_recovery_verify.py:578–608` already has an internal protection branch; TARGET_KINDS/D source-context still reject protection authoring. Do not label this branch public protection enablement.
- `SystemRecoveryControl._connect` (`:669–702`) uses `storage.pinned_control_database(root,create=False)` per transaction; `ControlStore._connect` (`system_backup_control.py:327–354`) ALSO passes stored expected_root_identity/expected_file_identity. These are not identical long-lived binding contracts. Whether a source proof/admission needs explicit same-instance root/file identity remains a review question, not a reason to claim existing control lacks all pinning or to patch it during T1.
- `system_backup_control.py:698–738`: register_set stores durable descriptor independently of run transition; selected run-status/provenance binding must be settled against actual producer order and uncataloged recovery behavior, not guessed.
- Rg1/R1 accepted the original optional C7 reader callback and C8 forwarding/full-set final-guard cleanup after main1634/663/463+25/fullgate0 and fresh evidence GO. This closes only that prerequisite; blocking filesystem calls, manifest read/parse and per-directory listing remain cooperative blind intervals. Next source-consumption decisions are in `S1-source-consumption-decision-brief.md`, not yet a dispatch plan.

No protection source-kind enum, protection pin key, schema or public API has changed. The next exact plan must focus on unresolved protection eligibility, D proof and request-owned content consumption/root lifetime, without reimplementing accepted A3a metadata admission or relaxing its replay/atomicity gates. Original A/D consumer proofs and independent actual content verification must precede user-visible source selection.

## Questions for the later read-only design review

1. Current full-set catalog membership/tombstone/manifest/root evidence rechecked at review and final atomic admission, independent of C7 comparison UI authority.
2. Source-kind namespace for protection pins and full-set pins; avoid ID collisions and accidental C7 cleanup/policy interaction. Existing pin mechanics alone are not content/source eligibility.
3. Public internal source eligibility/lease proof handed to D and C with actual closed reader lifetime, bounded current roots, and immutable source identity; no caller-supplied manifests as authority.
4. Which existing control/API/DTO/test fixtures need explicit bounded contract amendments, without changing historical receipt/fence authority or producer behavior.
5. C7 reader cooperative guard remains later A2c prerequisite: do not call fixed-size hashing cancellable merely because callers check before/after.

No new tests or code were run for these read-only notes. No source/diff/private identifiers were transferred to agy; its prior privacy-safe invocation remains unavailable. Any choices in this future seam require the existing delegated-decision and fresh exact-plan review process and current write ownership before implementation.
