# B-S2 Source Planning — NOT a Frozen Writer Plan

## Current

B-S1 is ACCEPTED only as unused anchor-binding inspection (`B-S1-main-gate.md`). S2 has NO implementation dispatch yet. Detailed read-only Fable planner `ab3be604c86f4d706` returned recommendations; main is reconciling exact scope and technical choices. Agy NOT RUN because the prior privacy-safe invocation is unavailable. Reports are advice, not consent or runtime proof. Planner disclosed one read-only Git-status invocation outside its assigned no-Git boundary; it supplies no implementation evidence and grants no permission.

## Human-owned decisions already settled (2026-12-20)

- Q3: in-memory baseline, DB identity + SHA-256 content hash and managed-file stat-inventory digest. In-process reopen only; startup stays blocked. Files with the same size and restored mtime are an explicitly disclosed limitation of metadata-only evidence, not strong content proof.
- Q4: staged-then-aborted remains blocked as an interim limitation; staged-file provenance is mandatory before C8 may be complete. No long-term waiver.

## Source facts / proposed integration

- Main verified `register_protection_intent` writes `protection_started` (control ~2104–2165); protection completion appends `protection_verified`. These legitimately follow a clean drain, so legacy `new_events == ['aborted_before_switch']` cannot simply be copied to a nonzero-artifact branch. Do not loosen the legacy branch.
- Keep the drain-time zero-artifact gate. At audited reopen, require no committed/prepared fence, exact drain snapshot and active owner binding, coherent I3 metadata, complete I1 inventory → I2 projection with zero UNKNOWN/verified-retained, exact approved abort-history sequence and immutable prefix, optional canonical matching receipt, unchanged live baseline, repeated observations and quiescence. No deletion, healing, receipt publication or fall-through to the legacy branch on audit refusal.
- Audit must distinguish root coordinator from its children/workers: `_quiescence_probe_locked(True,None)` hides the whole coordinator family. The new path must also reject live coordinator children/workers and raw DB-family handles.
- Terminal phase does not prove the request never staged; Q4 requires history scrutiny in the audited path even if stage files are absent.
- Service `abort_before_switch` needs a discoverable protection manifest. Intent-only tests must use public control transition rather than pretending service abort can find a missing manifest. Failure making an abort receipt authoritative normally leaves a tentative file, not an absent file.

## Technical choices being reviewed

1. WAL: refuse rollback journal/nonempty WAL; consider only absent vs trusted empty-WAL/cache-only-SHM normalization, never mutable DB content or nonempty-WAL ignorance. Need a real synthetic WAL-mode verified-protection/abort positive, not placeholders alone.
2. Require an attached verified lifecycle lock for the NEW audited nonzero branch; preserve the legacy no-lock test seam.
3. Preserve zero-artifact path for this slice; record any already-staged-at-drain/all-zero edge as unresolved Q4 completion work, never a waived completion criterion.
4. Prefer S2a unused read-only live-baseline primitive inside existing maintenance.py + NEW tests, then S2b integration only after S2a acceptance. This is sequencing of the approved S2 goal, no new product architecture/module/dependency/runner. Reviewer to settle exact helper/DTO shape and limits before freezing.

## Remaining scope

Startup/durable baselines, new drain with retained artifacts, stage/old/temp provenance, backup-root scratch horizon, source selectability, coordinator/API/UI, job restart/readiness integration, global coverage and browser/native/production evidence remain open. No Git/live/config/settings/deps/cleanup/private transfer authority.
