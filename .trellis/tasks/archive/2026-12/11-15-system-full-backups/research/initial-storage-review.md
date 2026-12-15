# C7 Initial Storage / Compatibility Review — 2026-12-12

## Evidence and Role

Read-only initial perspective requested `opus`, using the human-approved operational fallback because agy strict no-tools containment was not verifiable before launch. Session handle `a64fa7d6cb60bd3b3`. Actual model identity is **not exposed by the tool**; its self-report is not independent identity evidence. No writes/tests/install/backup/private-data access were reported. This is source analysis, not implementation acceptance. Concurrent Fable perspective owns admission/scheduling/UI and is recorded separately.

## Verified Current Interfaces

| Fact | Current anchors | Consequence |
| --- | --- | --- |
| Product exchange constructs a new product-only DB under a private-object DENY authorizer; it no longer copies then strips. | `backend/src/services/database_export_service.py:7–9,65–99`; main independently read these ranges. | Keep exchange untouched; implement faithful full DB capture independently, not a refactor of a nonexistent old backup/strip path. |
| Project and organization Logos are distinct DB-owned namespaces; formal originals/frozen Logo have a third owner registry. Quick/private payloads live in DB. | `backend/src/models/project.py:44`; `models/organization_preset.py:26`; `services/logo_storage_service.py:22–36,60–76`; `models/design_baseline.py:33–55,69–75`; `services/design_baseline_storage_service.py:23–26,92–107`. Main independently checked models/storage and config variable names. | Explicit project-Logo, organization-Logo and completed-history-object inventory; do not recursively copy upload/history directories or include orphan/staging files. |
| Primary DB and managed roots are configured through names, not fixed production paths. | `backend/src/config.py:30–35,105–120`; main independently read range. | Plan logical root mapping; do not inspect config values or silently package external template targets. |
| Frozen rendering accepts captured design and Logo; automatic layout is `{}`. Normalized formal-record factory rejects `column_widths=None`. | `services/frozen_render_service.py:148–168`; `services/design_history_reader.py:65–113`; main independently read exact methods. | Reuse pure freeze/render/normalize core with explicit `{}`, not live capture/publication adapters. |
| Live archive table permits only `storage_source='live_history'`; origin includes scheduled/manual; creator integer/name are immutable provenance, not authorization FKs. | `models/design_baseline.py:23–38`; main independently read model. | Generated recovery-image rows remain ordinary complete C2 rows; package adapter projects `full_set` without weakening live CHECKs or creating live package rows. Define scheduler/system actor explicitly. |
| C3 Protocol/factory/comparator are package-ready pure seams, but live routes depend on active live project. | `services/design_history_reader.py:35–38,116–163`; `services/design_baseline_access_service.py:44–52`; `routers/design_baselines.py:155–181`. Main independently read reader/comparator. | New current-admin set-scoped routes/read leases must not require a surviving live project; stable lower-hex record IDs remain separately bound to set/project identity. |
| Current render limits are per project, not per system set. | `services/design_snapshot_service.py:31–32` (50000 rows/32MiB); `services/frozen_render_service.py:41–46` (64MiB/original,128MiB/pair,300s); frozen Logo cap is 5MiB in the existing contract. Main verified constants by source search. | Preserve these limits and add explicit aggregate capture/file/run bounds; no production capacity claims from per-pair limits. |
| C6 H2 governs quick/protection compressed payloads, not full files, and YAML retention differs from DB-backed safety accounting. | C6 `research/h2-completion.md:5–10,54–74,85`; `research/post-s5-h2-contract.md:34–47`; contract §18 current H2 subsections. | Reuse host concepts, not claim a completed full-backup policy/retention engine; do not implement C6 H3/H4/fairness as a hidden dependency. |

## Material Corrections Required in C7 Plan

1. Closed file ownership/inclusion/exclusion and absent-versus-missing rules, actual restore-root mapping, schema provenance and aggregate limits.
2. Package-generated records must have a defined recovery-image representation. Recommended minimal design: canonical C2-compatible rows and object files inserted only into staged recovery image; independent manifest/normalized package projection for browsing. No duplicate live publication and no live business-table CHECK migration.
3. External catalog, schedule/retention policy, idempotency, active leases and future restore-control ownership must be outside restored data. Account/password hashes, Agent private state, online revision, five quick-private tables including H2 safety state remain faithfully in business DB; never emit values to status/logs.
4. Scheduled runs have an explicit system actor, not a stored browser token or arbitrary admin identity. Current-admin auth still protects each API/result/download.
5. Active captured projects mean `deleted_at IS NULL`, including nullable/unowned projects; no C6 owned-project pagination/eligibility shortcut. Recycled data and existing referenced files remain backed up without new Word rendering.
6. Retained package reads require pins and lineage-safe project identity; equal integer IDs alone do not prove same project across capture lifetimes/system installations. No compound strings forced into hex-only record IDs.

## Proposed Minimal Storage Design — Not Yet Approved

- Private self-contained versioned set directories, no links/deduplicated shared objects; an optional download transport is not another persisted source of truth.
- Closed manifest with logical namespaces, DB/owned-file hashes/sizes, app/schema/render provenance, origin/actor/capture vs completion time, captured project lifecycle, normalized-record references and canonical recovery targets. No absolute source paths or environment config values.
- Known referenced missing/invalid files fail full completion; unknown unowned files are excluded and do not become implicit owned data.
- Current C2 complete-path/ancestor pinning and no-follow safety must not be downgraded to check-then-open string containment. Reject links/nonregular files/path alias and cross-platform case collisions.
- Browse verified bounded normalized snapshots/manifest bytes, never run migrations/bootstrap/SQL from an arbitrary catalog/upload DB. C8 separately consumes the trusted sealed recovery image.
- External template DB inclusion and duplicate live auto-archive publication are NOT required by the approved minimal scope; default exclude/no duplicate, not questions that reopen settled D8 decisions.

## Five Compatibility Checks

Legacy faithful DB rows remain unchanged; active nonempty legacy `field` prevents the mandatory formal pair rather than silently dropping/migrating it (`design_snapshot_service.py:417–420`, `tests/test_design_snapshot.py:274`). Product exchange/import/clone still yields fresh private history (`tests/test_design_baseline_exchange.py:91–172`). Preserve IDs/sequences/collations/indexes/exact identifier case and mixed-case/null/empty free text (`database.py:260–276`, `tests/test_design_snapshot.py:169–179`). Test case-folded exclusion and destination collisions independently. Failed capture/render/stage/seal leaves live design and older completed sets unchanged; source rollback retains unknown-format external sets without sweeping them. C8 crash/auth switching remains outside C7 acceptance.

## Disposition

Adopt the verified corrections in final PRD/design. Package-native projection with C2-compatible staged rows is the proposed minimal approach, subject to human final-plan approval and the concurrent boundary review. No implementation, full security audit, real backup, browser, tests or coverage PASS is established by this report.
