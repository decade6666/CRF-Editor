# C7-C Capture/Reader — Progress

Status: round6 consolidated safety repair implemented; own provisional checks green. Quiescent for main diff/contract review before D consumes. Local green is provisional, not independent T/final acceptance.

## Round6 (one authorized consolidated repair; no automatic round7)

Repairs against the closed acceptance in `research/redo-C-round6-brief.md`:
- C-R6-1: `reconcile_publication` now runs `_verify_published_set` (canonical manifest bytes, strict set/run/origin/actor/schema bindings, exact member presence/size/hash/unexpected/case via `reader.verify_sealed_members`); refuses corrupt/missing/extra sets, fails the run with the verifier's fixed error, idempotent on terminal history; catalog lookup pages the whole catalog (`_catalog_contains`), not the first 100. Initial staged image still receives integrity/FK before seal; reconcile compares bytes/hash to that sealed provenance, never executes package SQL.
- C-R6-2: `_protection_headroom` reads `accounting_version` + paired columns read-only; missing table/row/column, query failure, version!=1, broken paired budget or out-of-range counter raise `SYSTEM_BACKUP_INTERNAL` (no zero fallback). Only explicit `(NULL,NULL)` ledger returns 0. Device identity via `_device_id`; an unconfirmable stat is a 500, not "not same device".
- C-R6-3: `_fsync_dir` no longer swallows errors; `_sync_failure` maps EIO/other→500, ENOSPC/EDQUOT→507, ENOSYS/ENOTSUP/EOPNOTSUPP→422 UNSUPPORTED (never success). `_fsync_directories` syncs each file's directory chain bottom-up only to the private root (member/manifest/sidecar/generated files, staging chain pre-move, staging+sets post-move) before catalog; never above the root.
- C-R6-4: `_capture_database` now uses `source.backup(pages=128, progress=check, sleep=0.01)` with 50ms connection busy timeout; the progress callback raises stop/deadline inside the real backup loop, both handles close, protection exits after the operation drains. Production 600s/6h unchanged.
- C-R6-5/6: `open_package` acquires the shared read lease BEFORE manifest/member verification and releases on every failure; member verification uses `_open_member` (no-follow directory walk) + `_hash_member` (<=1MiB fd reads, never returns DB bytes). Manifest cap enforced on descriptor size before JSON (absolute MAX_MANIFEST_BYTES, caller cannot raise it); sidecars capped at MAX_SNAPSHOT_BYTES+MAX_LAYOUT_BYTES+64KiB before read. New bounded paging `record_page(project_id, page, limit)`/`RecordPage`; `list_records` refuses >MAX_LISTED_RECORDS with SYSTEM_BACKUP_PREVIEW_LIMIT rather than accumulating.
- Secondary (reproduced then fixed): inventory `_open_source` rejects FIFO/nonregular before a blocking open (`O_NONBLOCK`) and walks each ancestor no-follow under the upload/history root; `_history_entries` opens the object dir no-follow and rejects linked/non-regular members. Captured-at now uses the run's real `capture_started_at` after the `capturing` transition (was a stale accepted-RunView fallback at seal). Duplicate `_project_logo_paths` removed; no broad refactor.

## Seams (public)
- `run_full_backup(config, run_id, *, stop, control, authorize_manual=None, limits=None)`; `reconcile_publication(config, control, run_id)` (now raises the fixed SystemBackupError on an unverifiable set after failing the run).
- `open_package(...)` unchanged signature; adds `PackageReader.record_page`, `RecordPage`, `MAX_LISTED_RECORDS`, module `verify_sealed_members`. `OriginalDescriptor.open` fstat-checks the actually-opened descriptor.
- `capture_inventory` unchanged signature; `InventoryFile.source` is the absolute owned path.

## Verification (own, provisional; evidence /tmp/c7-C-r6-1797149344)
- RED (pre-change modules from read-only `/tmp/c7-round6-C-before-7s3piwe7`): 19 new tests fail.
- Owned six modules after repair: 88 passed.
- Affected regressions (frozen_render/baselines/storage/exchange/purge/guard): 214 passed. A/B neighbor suites (storage_safety/guard/control/manifest): 145 passed.
- Sink inventory keys unchanged by my edits (0 added/removed).
- F-check/format on own modified files: exit 0.

## Compatibility / omissions
- Generated C2 rows remain staged-only; reader projects full_set; legacy field rows block completion without repair.
- New sink keys: none added/removed by round6 edits (main still reconciles inventory).
- No integrated full suite/coverage/frontend/browser/native-Windows/power-cut acceptance; main/fresh-T duties. Genuinely incompatible seam: none identified.
