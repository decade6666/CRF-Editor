# C7-B Managed-File Guard — Progress

Status: implementation complete, own provisional checks green. Quiescent; awaiting main diff review before C consumes.

## Phases
- Loaded B artifacts, parent PRD/design, restart §B, frozen seams, stored-data/quality specs. Read-only consumption of A files; no A/C/D imports in guard.
- RED-first: real-thread gate tests, then Logo project/organization/clone collision + publication tests, then AST inventory + choke-point behavioral tests. Verified RED against HEAD source for publication (6 fail) and inventory/behavior (3 fail) by temporarily restoring HEAD and reverting to GREEN from /tmp backup.
- GREEN: minimal standalone `system_backup_guard`, exclusive no-overwrite Logo create/copy, clone reserved-target copy, gate at both managed-removal choke points.

## Seams (public)
- `system_backup_guard.capture_protection(*, timeout=DEFAULT_CAPTURE_TIMEOUT(600.0), stop: Callable[[], bool] | None = None) -> AbstractContextManager[None]`; raises `CaptureBlocked` on stop/timeout. Waits for admitted removers before body; excludes new removals; reentrant.
- `system_backup_guard.removal_slot(*, timeout=DEFAULT_REMOVAL_TIMEOUT(2.0)) -> AbstractContextManager[None]`; raises `RemovalBlocked` when bound expires or when re-entered from a capture-holding thread (no deadlock). Shared: multiple safe removers; never overlaps a capture.
- `logo_storage_service.delete_file(namespace, rel_name) -> bool` unchanged signature; now wraps unlink in `removal_slot`, returns existing False + warning on `RemovalBlocked`.
- `design_baseline_storage_service.cleanup_published(root, key) -> bool` unchanged; wraps `_cleanup` in `removal_slot`, returns False + warning on block. `cleanup_stage` unchanged (own uncommitted stage, no gate).
- `project_clone_service._copy_logo_file` unchanged signature; reserves target via `os.open(O_CREAT|O_EXCL|O_NOFOLLOW)`, bounded retry, removes only its own empty reservation on failure.
- `logo_storage_service.prepare_new_file/copy_file_for_project` unchanged signatures; exclusive create with bounded retry.

## Mutation inventory completeness
Closed AST classification of 41 sinks under `backend/src` in `test_system_backup_file_mutations.py::CLASSIFICATION` across 7 buckets (protected_removal, uncommitted_create, uncommitted_stage, publication, temp, stream_sink, owner_separate). Detector resolves a local flag variable (`flags = os.O_WRONLY | os.O_CREAT | ...`) so an exclusive create cannot hide behind a name; a dedicated test proves that. Test rejects unclassified new sinks, empty inventory, and string/replace/read-only false positives. Known limitation: detector covers AST call sinks (unlink/rmtree/rename/open-write/os.open-create/save/extractall); a mutation via an unseen third-party API would need adding. Slice-A `system_backup_storage` sinks classify as `owner_separate` (A-owned, not B's to gate).

## Compatibility
- 111 own+affected tests pass (guard 12, mutations 5, publication 7, logo 15, project_copy 4, baseline_storage, purge, org_presets); broader 98 (admin ops, recycle cleanup, baseline purge/baselines, quick purge) pass.
- Existing signatures/permissions/default cleanup semantics preserved; C2 ancestor-safe unlink/lease untouched; rollback clone test still green via reserved-then-copy.

## Evidence
- HEAD f96a75a; worktree backend/src+backend/tests show only the 7 owned paths. Ruff format+check exit0 on owned files; `git diff --check` exit0.
- RED/GREEN evidence and before-state under /tmp/c7-B-run (green-logo.py/green-baseline.py/green-clone.py backups, head-*.py).
- No full-suite/coverage, no Git, no production, no extra writer. Fresh task-wide T + final perspectives still pending all six slices.
