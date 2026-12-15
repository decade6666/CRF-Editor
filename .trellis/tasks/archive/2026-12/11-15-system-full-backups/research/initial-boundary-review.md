# C7 Initial Admission / Scheduler Review — 2026-12-12

## Role / Evidence Limits

Concurrent read-only perspective requested `fable`, handle `a6fb6d0630a442b77`; actual model identity is not exposed. Report used source/docs and a Python/SQLite version probe only, no writes/tests/private files/services/install/peers. Main has independently inspected key storage helpers, publication ordering, drain implementation and safety calculation; remaining report anchors are source-analysis leads, not runtime proof. No model-diversity, performance, coverage or browser PASS claim.

## Main Finding and Human Disposition

The reviewer recommended replacing the planned global relevant-write/drain barrier with a narrow managed-file-removal exclusion. Human subsequently selected it on2026-12-12; current final-plan details/ceilings are in `design.md`, not the initial numeric suggestions below. The consistency proof relies on one application process, WAL snapshot semantics, fresh immutable file names published before DB commit, all referenced-file deletion passing known guarded helpers, and a gate acquired BEFORE creating/pinning the source DB snapshot. Files referenced by the snapshot remain protected through their bounded copy. New database-only writes and newly published files after that snapshot do not alter its captured references.

This differs from the older C7-R6 / parent design's broad pause, now explicitly superseded **for C7** by the human approach choice. It is not final implementation approval. Real WAL/file/worker races and a complete mutation inventory remain mandatory RED-first acceptance. A process-local gate is not a multi-process/OS-admin protection mechanism. Current C7-R6 is the authoritative requirement; C8's maintenance pause is unchanged.

### Verified choke points and ordering

- `logo_storage_service.py:1–5,60–86`: new immutable-named file prepared before commit; post-commit deletion helper returns observable bool. Main read complete relevant source.
- `project_profile_service.py:110–127,147–174`: uncertain commit preserves bound/unknown new Logo, old Logo removal follows commit. Main read exact methods.
- `design_baseline_service.py:151–161,172–201`: complete files published before completed row commit; incarnation/current-admin recheck remains live-only and is not a C7 adapter. Main verified publication and insert ranges.
- `design_baseline_storage_service.py:279–300`: `cleanup_published` is post-successful-DB-deletion and uses existing file leases/safe cleanup. Main read exact helper.
- `project_clone_service.py:351–383`: new Logo copy is registered for rollback-only cleanup; after-commit clears list. Main verified separate uncommitted-file path, not shared managed-file cleanup.
- Main qualification of immutable naming: `logo_storage_service.py:60–76` uses fresh UUID names with `write_bytes`, and `project_clone_service.py:353–355` uses `copy2`; these do not themselves enforce no overwrite. Final implementation includes RED collision tests and minimum exclusive-create hardening, rather than treating UUID freshness as an unconditional proof. No production collision or runtime failure was observed.
- Report inventory: profile/organization replacement, admin hard-delete, recycle purge, baseline compensation/delete and project purge call the managed helpers. Excluded temp/import/export/screenshot/staging and uncommitted clone files still require explicit AST classification rather than assumption.

### Documentation verification by main

Context7 `/websites/sqlite_docs`, official `https://www.sqlite.org/c3ref/backup_finish.html` and `https://www.sqlite.org/backup.html`: each backup step obtains a source shared lock; negative page count copies all remaining pages; external concurrent modifications may restart a multi-step backup; a completed backup is consistent, but repeated restarts can prevent completion. Therefore **do not infer a bounded completion time or a known capture instant from consistency alone**. Final implementation must explicitly define snapshot anchoring, cooperative step/copy deadlines and failure/cancellation handling and prove them with synthetic WAL races. A single large blocking step is not a verified timeout mechanism.

## Reusable Primitives / Required Integration

| Area | Source interface | C7 consequence |
| --- | --- | --- |
| Jobs | `background_jobs.py:35,110–151,160–189`; `await_drain.await_with_drain` | Worker-owned sessions; signal stop before cancel; await actual executor/subprocess completion. Cancelling an async task does not stop its thread. Main read drain/start/stop methods. |
| History admission | `design_baseline_state_service.py:35,52,65`; storage `_lease/history_access/history_removal` at149/177/184 | Existing project leases are not a global system-capture barrier. Consider verified generic artifact leases for set readers/cleanup; never hold C6 heavy slot for a full run. |
| Rendering | `frozen_render_service.py:380,483`; `design_snapshot_service.py:366,417` | One render slot per pair; release before next project. Staged-root Logo reads must not use globally configured live `safe_resolve`. |
| HTTP | `dependencies.require_admin:37`; `routers/design_baselines.py:89,155,444`; `AdminArchiveScope.authorize/begin_snapshot` | Current admin on every API/result/download. Reuse scoped transaction patterns, but don't inherit quick-specific 422 text. New job/API host must be truthful when disabled. |
| Policy | `config.py:258,387` | C6 quick-only YAML policy is not a full scheduler/retention implementation; add independent validated full policy. External catalog/due/control never rewound by C8. |
| Space | `design_quick_safety_service.py:79,97–137`; storage `MIN_FREE_BYTES:23` | Same-volume backup must not consume C6 unused protection headroom. Main verified safety state and existing 1GiB+2×payload+2×reserve calculation. Recheck free space per copy/pair; no old-backup deletion to fit. |
| UI | `App.vue:115,778–790`; `DesignBaselinesView.vue:129` | Prefer separate global SystemBackupsPanel/useSystemBackups within existing admin backup/archive page; do not grow project-scoped C6 controls. Active/auth-lifetime scoped polling, no automatic replay after unknown outcome. |

## Proposed Schedule / Bounds — Not Yet Approved

- Unique scheduled due identity by server-local calendar date, with configured time/actual zone abbreviation/UTC offset stored as provenance, not extra duplicate-producing identity keys.
- Suggested tick60s, startup grace300s, latest-missed-only catch-up (actual capture timestamp; no backfilled fake rows).
- Suggested maximum3 attempts for a due date with30/120-minute backoff; stop retrying when superseded by the next due. Waiting for an active manual run is not an attempt; manual run does not satisfy a scheduled due.
- Persist interrupted/failed phases externally and reconcile before new work. Same-request manual replay returns existing run; distinct manual while busy409/no unbounded queue. Manual submission202 requires an available owned worker host; disabled global jobs means visible unavailable, not a detached job.
- Clock high-water prevents duplicate/older claims but a far-forward clock error can leave scheduling held after correction; warn and preserve manual operation. Exact policy needs final approval.
- Reviewer suggested capture/copy deadline600s, total run21600s, per-pair slot wait330s/poll1s. These are candidate safety ceilings, not measured throughput or hard real-time guarantees. Removal-helper blocking needs its own short bound and honest cleanup-incomplete result, not a ten-minute HTTP wait.
- Timezone information can be displayed using OS-local abbreviation/offset without a dependency. Parent expects timezone-change handling: final adapter must test changes/recompute or explicitly disclose platform restart requirements; don't silently downgrade to a fixed cached zone.
- Stop is checked between phases/projects; at most an already-admitted C2 pair may drain up to its existing300s deadline plus bounded copy work. Early renderer termination requires separately reviewed existing C2 containment semantics, not a new uncontained process path.

## Main Dispositions of Reviewer Suggestions

1. **Keep settled strict completeness:** failed/missing pair is incomplete and not an eligible recovery/latest-good point. Do NOT ask whether it may count as a warning-success; parent R15/C7-R2 already decides this.
2. **Keep settled retention:** scheduled age30days, optional size off, manual/protection/latest-good/active pins protected. No question re-opening those defaults; no claimed30× production sizing from illustrative arithmetic.
3. **Preserve C6 reserve:** add source-safe same-device free-space checks; don't repurpose H2 ledger or implement H3/H4/fairness. Concurrent writers can still consume space, so preflight is not a capacity guarantee; ENOSPC remains a tested truthful failure.
4. **Choose UI integration and per-run slot ownership technically:** separate global panel; avoid hours of C6 heavy-slot ownership. Cancellation state is required for shutdown/interruption; an optional admin cancel button is not needed for initial scope.
5. **One C7 task, sequential nondeployable slices:** storage/control/capture; paired recovery image/readers; job/API; scheduling+retention together; UI/docs; then full frozen independent tests and final two-perspective review under the approved route. File count/duration are not the reason for Full; consistency/security boundaries are.
6. **External policy store rather than new YAML history branch:** main verified `config.py:258–261` is strict quick-only. Final design places full policy in the already-required external control DB, preserving C8 non-rewound policy and avoiding old-source rollback rejection; no C6 YAML store rewrite.

## Required Verification / Known Environment Limits

RED-first real file-backed WAL + Event/thread races around Logo replacement, hard-delete, recycle purge, baseline publication/deletion, source snapshot and every gate release/failure. AST classification covers unlink/remove/rmtree/rename/replace destinations; it is not a substitute for concurrency tests. Full private DB versus unchanged exchange; uncheckpointed WAL; zero/unowned/recycled/multiple projects; every pair from captured bytes; response loss/idempotency; seal/catalog crash gaps; free-space/pair/hash faults; actual safe-link/unlink rejection; timezone/DST/clock/retry/manual overlap; lease-aware retention; current-admin/no-store/auth revocation; component lifecycle and provenance.

Reported environment: backend venv `/home/decade/.venvs/crf-editor/bin/python` available with pytest-cov; C7 worktree lacks frontend node_modules; Bandit absent; WSL cannot establish native Windows filesystem/renderer acceptance; no measured large-data timing. Main must verify relevant availability at execution. Lockfile-only dependency installation, disposable runtime/auth material and real browser launches follow final approved scope/separate gates. Existing C6 test F violations remain historical baseline failures, not C7 repairs. Obtain fresh baseline/full coverage; historical C6 ratios are not current measurements. Test suites that enable jobs must stub/inject the new runner; new config root/env keys must remain hermetic and be guarded by `test_test_environment_isolation.py`.
