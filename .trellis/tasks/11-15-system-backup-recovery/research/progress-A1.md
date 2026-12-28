# A1 Progress — External recovery control and generation foundation

- Source root: `/home/decade/crf-editor-c8-exec`
- Branch: `task/system-backup-recovery-exec`
- HEAD: `e32c4663fa4a67aa47ffec4a5641d6b1f20d679d`
- Scope: A1 only; no commit, merge, push, install, full suite or build.

## Files

- `backend/src/services/system_recovery_types.py` (new): closed bounds/vocabularies, inspection/maintenance/phase/plan/resource/action/result constants, immutable dataclasses and canonical JSON/digest helpers (`acceptance_input_digest`, `plan_descriptor_digest`, `is_hex_id`).
- `backend/src/services/system_recovery_errors.py` (new): closed `SYSTEM_RECOVERY_*` codes and `SystemRecoveryError(code, detail, status)` with fixed safe detail strings.
- `backend/src/services/system_recovery_control.py` (new): C8 schema in the existing `control.sqlite3`; read-only `probe_control`; `SystemRecoveryControl` for proof-failure window gate, reviews/tokens/pins, atomic exactly-once acceptance+owner+pin transfer, request phase transitions, immutable activation plans, journal, switch intents, rollback attempts, retained pair cap, install/generation fence primitives and coarse maintenance status.
- `backend/src/services/system_recovery_generation.py` (new): trusted external `.crf-recovery-installation.json` marker read/write/atomic replace/fsync, bounded reserved-artifact scans, `inspect_installation` anchor/artifact-first state machine, `SystemRecoveryGenerationProvider` with locked verified cache, fresh-only initialization, crash resolution and non-rewound prepare→marker→active fence.
- `backend/src/services/system_backup_control.py` (modified): extracted shared transactional `claim_owner_row` and `insert_pin_row` helpers; C7 `ControlStore._claim_owner`/`pin_set` behavior unchanged; schema/provenance untouched.
- `backend/tests/recovery_control_helpers.py` (new): synthetic temp roots/configs, fake UTC clock, sentinel DB, tree snapshot and direct SQLite helper.
- `backend/tests/test_system_recovery_control.py` (new): control/acceptance/review/proof/plan/journal/switch/rollback/retained/status tests.
- `backend/tests/test_system_recovery_generation.py` (new): initialization, anchor/artifact refusal, crash/fence, tamper and cache tests.

## Targeted RED → GREEN evidence

Environment: `/home/decade/.venvs/crf-editor/bin/python` through task-owned `/tmp/crf-a1-pytest.sh` (unsets local-test proxy variables, explicit backend cwd). Synthetic temporary roots only; existing hermetic conftest unchanged.

- RED:
  `/tmp/crf-a1-pytest.sh tests/test_system_recovery_control.py tests/test_system_recovery_generation.py -q`
  - Original exit: `2`
  - Result: collection failed because `system_recovery_control` / `system_recovery_generation` modules did not yet exist (`ImportError`).
- GREEN targeted new suites:
  `/tmp/crf-a1-pytest.sh tests/test_system_recovery_control.py tests/test_system_recovery_generation.py -q`
  - Original exit: `0`
  - Result: `54 passed, 1 warning` (~4.07s; warning is pre-existing Starlette TestClient DeprecationWarning).
- GREEN combined regression check:
  `/tmp/crf-a1-pytest.sh tests/test_system_recovery_control.py tests/test_system_recovery_generation.py tests/test_system_backup_control.py -q`
  - Original exit: `0`
  - Result: `120 passed, 1 warning` (54 new + 66 existing C7 control tests).
- Lint/format (new files):
  `ruff check` and `ruff format --check` on all new recovery service/test/helper files: all checks passed, 7 files already formatted.
  Note: existing `system_backup_control.py` retains two pre-existing ruff findings (`UP035`/`UP037`) unrelated to this slice; not auto-fixed to avoid unrelated churn.

One test-side expectation was corrected during GREEN: the busy-owner acceptance test initially counted `owner` rows as zero although it had deliberately installed a C7 `full` owner beforehand; it now asserts the owner remains the C7 full run (`(kind, run_id) == ("full", "f"*32)`) and no recovery request/pin/journal/restore owner was created.

## Coverage / acceptance boundary

- All 10 A1 brief acceptance points exercised by targeted tests including real file-backed `control.sqlite3`, trigger faults at each acceptance write, monkeypatched commit failure, concurrent single/multi-request controls, fsync/marker failure/crash resolution, tamper/stale copies and exact no-change assertions.
- Not run (by slice/scope): full backend suite, coverage measurement, frontend, build, live app/restore/Word/switch worker, real credentials/config/DB/uploads, production acceptance.
- No commit/merge/push; no deletion/cleanup of retained artifacts. No background processes or services were started; pytest processes exited normally.
