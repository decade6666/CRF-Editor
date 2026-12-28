# C Progress — Original Implementation

## Completed

- Implemented C-owned core in `/home/decade/crf-editor-c8-exec/backend/src/services/`:
  - `system_recovery_storage.py`: fixed namespace layout/artifact names, verified no-follow I/O, fsync/immutable/atomic sidecars, H2 reserve and per-device space admission, 1 GiB floor, retained-pair cap, bounded trees/evidence.
  - `system_recovery_verify.py`: closed full-set/protection source resolution, restrictive read-only SQLite candidate verification, schema/app/installation compatibility, dependency-free preview cleanup, reference/H2/FK/project-state checks.
  - `system_recovery_protection.py`: canonical immutable `system-recovery-protection-v1` capture/load/scan with exact inventories, hashes, provenance, and no C7 catalog/run mutation.
  - `system_recovery_service.py`: typed service primitives for protection, staging, both fixed activation plans, fence/switch/intent/receipt flow, fixed rollback, pre-fence abort, startup resume, and startup storage adapter.
- Added only the approved C8 fixed-plan section and imports to `backend/src/services/design_revision_service.py`; preserved C6 identity/trigger/initialization APIs unchanged.
- Added owned hermetic tests:
  - `backend/tests/recovery_storage_helpers.py`: synthetic AppConfig/DB/files and sealed C7-compatible source helper.
  - `backend/tests/test_system_recovery_storage.py` (11 tests).
  - `backend/tests/test_system_recovery_protection.py` (7 tests).
  - `backend/tests/test_system_recovery_switch.py` (12 tests).
- Wrote `research/C-contract.md` with public API, formats, hashes, crash/resume policy, D/A2/B seams, evidence, and limits.

## Implementation checks

- Fixed switch test synthetic WAL/SHM mutation by deriving runtime schema fingerprint/H2/pre-states from the immutable protection DB artifact rather than opening active DB sidecars read-only.
- Added protection allocation preflight before journal/capture; stage/apply use protection-derived H2/current reports and max current/target reserve.
- Resume uses persisted switch sidecar to restore the entire previous namespace set after partial switch; no snapshot of already-modified active state.
- Attempt persistence precedes physical rollback work; process-instance ID is optional test support only, production omits it, enforcement remains A-owned.
- Added manifest/storage/verify validation cases and removed an unused activation helper; all tests remain green.

## Verification (original exits)

- RED: `/tmp/crf-c8-exec-8J0sYD/C-red-01.txt` exit 2 (missing modules before implementation).
- Final targeted tests + focused coverage: `/tmp/crf-c8-exec-8J0sYD/C-test-final-03.txt`, original exit 0; `30 passed, 1 warning in 19.99s`.
- Coverage JSON `/tmp/crf-c8-exec-8J0sYD/C-cov-final-03.json`: four new C modules 1910/2382 = 80.18% (verify 424/77/81.84%, storage 503/74/85.29%, protection 438/63/85.62%, service 1017/258/74.63%); appended C8 design-revision section 248 stmts/31 miss/87.50%; full design-revision file 355/57/83.94%. Thresholds/exclusions unchanged.
- Scoped `ruff check --select F` on all 9 owned files: exit 0, `All checks passed!` (`/tmp/crf-c8-exec-8J0sYD/C-lint-final.txt`).
- Scoped `ruff format --check` on all 9 owned files: exit 0, `9 files already formatted` (`/tmp/crf-c8-exec-8J0sYD/C-format-final.txt`).
- `git diff --check` on modified owned source/test: exit 0.

## Not run / limitations

- No full backend suite, build, install, cleanup, live service, 8888/systemd, real config/data/credentials, Git commit/merge/cleanup, helpers, agy, or external transfer.
- No real app coordinator/restore enablement. A2 protected-source/catalog/artifact-retention/C7 epoch-drain integration, D readiness adapter/real security hook wiring, and B-final callback wiring remain unowned dependencies; see `C-contract.md`. No whole-C8, security, or production PASS is claimed.

## Quiescence

- Session-owned commands completed; no background processes or servers started. Only owned source/tests and the two allowed research docs were written; no commit or destructive cleanup performed.
