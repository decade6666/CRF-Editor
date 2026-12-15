# C Round7 Main Correction — Targeted PASS; D Project-Name Seam BLOCKED

## Authority / Ownership / State

Human “按照建议执行” approved the main-session recommendation to correct the3verified remaining C omissions within original11paths. Previous Sonnet C host-completed/quiescent, no overlapping writer. One additional consolidated round7, historical failures/counters/E process incident retained, no automatic round8. Snapshot `/tmp/c7-round7-main-0uipdpze`, pre-mapc6a790e915a3ef101be778da45f9589ead0442efc22ef8d4c83e35e205be37f5. HEADf96a75ad1f7ee6506177b4713e69f9380cc9f090, dirty/untracked candidate.

Actual5changed files: Cservice/reader and capture/reader/publication tests; other6Cfiles unchanged. CurrentC11-map SHA256 `7d83bdd52a6dc6819190b7565325b9caa9b0d1aa0d34ccdf8e4769475a91c6de`; before/after hashes preserved. Main owns only these targeted corrections, no API/config/control/manifest/durability/role-policy changes. No Git/production operations.

## Minimal Corrections and Main Verification

1. `reconcile_publication` holds the SAME root/key shared read lease from BEFORE member verification through register_set and complete transition, releases on error/success. Regression probes verification, registration, complete and both outcomes; nothing is deleted.
2. Validate all4accounting fields (scheduled/protection stored bytes and counts) BEFORE explicit NULL-budget early return. Corrupt counters refuse whether budgets are configured or explicitly unconfigured. No change to valid unconfigured semantics/C6 ledger.
3. `_open_member` rejects a static nonregular/multilink entry with nonfollowing dirfd stat BEFORE open and uses nonblocking open; actual fd fstat checks remain. FIFO cannot wait for another endpoint. No claim of inode-binding/race-proof protection against excluded same-UID tampering.

TDD:
- New targeted subset before production changes: original1, **6failed/1passed/51deselected/10.91s**. One valid already-covered configured protection-counter case passed; the other cases reproduced missing enforcement. FIFO child5s timeout killed/reaped by subprocess.run only.
- Full C6modules+inventory test: original0, **101passed/1warning/115.96s**. This includes the real frozen Word pair test, no renderer-mock replacement. Exact command: backend venv `python -m pytest tests/test_system_backup_capture.py tests/test_system_backup_concurrency.py tests/test_system_backup_inventory.py tests/test_system_backup_pairs.py tests/test_system_backup_reader.py tests/test_system_backup_publication.py tests/test_system_backup_file_mutations.py -q --tb=short -p no:cacheprovider --basetemp=/tmp/c7-round7-main-0uipdpze/green`; test-only proxies unset/pycache isolated.
- Neighbor regression: `tests/test_frozen_render.py test_design_baseline_exchange.py test_design_baseline_storage.py test_design_baseline_purge.py test_system_backup_guard.py test_system_backup_control.py test_system_backup_storage_safety.py` (all under tests/): original0, **224passed/12warnings/9.92s**, own basetemp/cache. Existing test JWT-key-length warnings not production diagnostics.
- Ruff F-check own5files0; format applied own5(one test file reformatted), final format--check0,5alreadyformatted; actual before/after5file diff and security constraints self-reviewed; git diff--check0. No new mutation sink keys.

Local repaired boundary gate PASS. This is MAIN verification/self-review, not fresh whole-task Sonnet T or final independent audit. Full coverage/no-decrease measurement, frontend/browser/native-platform/power-cut checks NOT RUN this phase.

## Separate Downstream Contract Gap — Not a Failure of the3Corrections

Before dispatching D, main compared frozen HTTP project page schema (`multi-task-contracts.md` line39: each captured project requires `name`) against C's actual `PackageReader.list_projects` and closed A `ProjectProvenance` (id/deleted/incarnation/records_count only). Source evidence: service._provenance constructs no names; record sidecars exist only for completed formal records, not every recycled project; pure reader cannot read live DB or execute captured/package SQL.

Main synthetic public-engine/public-reader probe (no real data) creates one recycled captured project with zero formal records. Output in `/tmp/c7-round7-main-0uipdpze/project-seam-report.json`, original0:
- captured_projects1 / active_projects0;
- list_projects fields exactly deleted/incarnation/project_id/records_count, name unavailable;
- records_for_project0.

Thus D cannot truthfully provide the promised captured name for this valid retained set via current frozen pure-reader seam after live purge. Do NOT invent an empty/generated name, query live state, execute package SQL, or silently change the HTTP schema. This is an upstream metadata/reader seam gap requiring separately approved C work, not reason to rewrite successful round7 tests or launch D against an incompatible prerequisite.

Recommended proposed minimal amendment: store a bounded, versioned, manifest-hash-covered captured-project metadata index for ALL captured projects (including recycled/no-record), expose names via pure reader, retain legacy/free-text/case bytes and reject oversize rather than truncate. Implement only original Cscope; no A control/manifest-schema rewrite, no new dependencies, unchanged HTTP shape, private member counts/bytes included. Require RED/realengine->reader tests for recycled/zero-record/live-purge/name preservation/tamper and bounds. Any format/compatibility caveats must be explicit before implementation. Main can perform this single tightly scoped follow-up if the human approves an additional allowance; no automatic round8. D/F/T/final audit still unlaunched, not claimed complete.