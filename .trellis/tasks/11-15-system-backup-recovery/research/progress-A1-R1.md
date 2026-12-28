# A1 Consolidated Repair Round 1 Progress

Date: 2026-12-17. Sole A1 writer: native Sonnet successor. Main acceptance and integration remain pending.

## Scope / changed paths

R1 modified only approved files:

- `backend/src/services/system_recovery_types.py` — `ProofReservation` DTO; `MAX_SWITCH_INTENTS_PER_REQUEST=64`; `SWITCH_INTENT_PHASES`; `CALLER_JOURNAL_EVENTS`; optional `SwitchIntent.step_id`; `ReviewPublication.token` excluded from `repr`.
- `backend/src/services/system_recovery_control.py` — atomic fence/request binding, rollback durability/boot/deadline guards, generation-before-replay validation, proof reservation/admission API, bounded/phased switch intents and informational journal guard, retained-pair idempotency/uniqueness, owned terminal pin release, `mode=ro` live probe (no `immutable=1`).
- `backend/src/services/system_recovery_generation.py` — initialised missing business DB fail-closed; switched-subtree/backup-root containment; marker verify+fsync before advanced-marker control commit; re-exported process identity.
- `backend/tests/test_system_recovery_control.py` — fixture updates and regression tests for control repairs.
- `backend/tests/test_system_recovery_generation.py` — fixture updates and regression tests for generation/fence/path/marker durability repairs.
- `.trellis/tasks/11-15-system-backup-recovery/research/A-contract.md` — updated B/C/D interface contract.
- `.trellis/tasks/11-15-system-backup-recovery/research/progress-A1-R1.md` — this progress record.

Unchanged in R1 (approved but not needed): `backend/src/services/system_recovery_errors.py`, `backend/src/services/system_backup_control.py` (pre-existing A1 helper edits left intact), `backend/tests/recovery_control_helpers.py`. Previous `research/progress-A1.md` and evidence files were preserved unchanged.

## RED (before R1 source edits)

Command:

```bash
/tmp/crf-a1-pytest.sh tests/test_system_recovery_control.py tests/test_system_recovery_generation.py -q
```

Original exit: `1` — `27 failed, 48 passed, 1 warning in 5.85s`.

## GREEN (after R1 source/tests and formatting)

Commands and original exits:

1. `/tmp/crf-a1-pytest.sh tests/test_system_recovery_control.py tests/test_system_recovery_generation.py -q`
   - exit `0` — `75 passed, 1 warning in 6.39s`.
2. `/tmp/crf-a1-pytest.sh /tmp/crf-c8-exec-8J0sYD/test_A1_gate_repros.py -q` (main-owned immutable 13 counterexamples, not edited)
   - exit `0` — `13 passed, 1 warning in 1.39s` (initial log recorded 13 failed / 5 env-pass).
3. `/tmp/crf-a1-pytest.sh tests/test_system_recovery_control.py tests/test_system_recovery_generation.py tests/test_system_backup_control.py tests/test_system_backup_storage_safety.py -q`
   - exit `0` — `201 passed, 1 warning in 9.85s`.
4. Focused coverage:
   `/tmp/crf-a1-pytest.sh tests/test_system_recovery_control.py tests/test_system_recovery_generation.py -q --cov=src.services.system_recovery_control --cov=src.services.system_recovery_generation --cov=src.services.system_recovery_types --cov=src.services.system_recovery_errors --cov-report=term-missing`
   - exit `0` — `75 passed`; total `88%` (control 917 stmts / 114 miss 88%, errors 53/2 96%, generation 452/87 81%, types 253/0 100%). Measured before `ruff format` (formatting changed layout only; tests rerun after).
5. Format/F scoped:
   `cd /home/decade/crf-editor-c8-exec/backend && python -m ruff format <8 scoped code/test paths> && python -m ruff format --check <same> && python -m ruff check --select F <same>`
   - exit `0` — `3 files reformatted, 5 files left unchanged`; then `8 files already formatted` and `All checks passed!`.

Not run here: full backend/frontend suites, full-repo coverage/floors (`total 20032 / 21441 / src 19847 / 21222` preserved for main integration verification), build/install/browser/real environment, security review, performance/scale. No whole-C8 or production/runtime PASS is claimed.

## Contract changes / caller obligations

See `research/A-contract.md` for the authoritative updated signatures. Key changes for B/C/D:

- `append_journal` caller vocabulary is informational only (`protection_started`), non-terminal; dedicated control methods own fence/phase/rollback/terminal facts.
- D proof admission must use atomic `reserve_proof_attempt` → `release_proof_reservation` (success) / `complete_proof_failure` (failure); legacy `record_proof_failure` is advisory only and no security gate.
- Request-bound fence requires `staged_verified` + restore owner + current request generation + both plans; complete atomically commits generation + `auth_fenced`; manual `auth_fenced` and unresolved abort are refused.
- Rollback `begin_rollback_attempt` persists phase before work and durable blocked state before raising exhaustion. Optional explicit `process_instance_id` on begin remains supported for fixture simulation; complete/fail require the actual current process identity (an explicitly supplied value must equal it). Production callers should omit the argument.
- `probe_control` uses normal `mode=ro` WAL locking and can create trusted `0600` `-wal`/`-shm` sidecars; B lifecycle probe lock must coordinate with writers.
- `record_retained_pair` is idempotent per request; retained-pair cap remains 4; terminal transitions release only request-owned source pins; `ReviewPublication.token` is hidden from `repr`.

## Omissions / residual risks

- Real power-loss/filesystem ordering after marker fsync is not exercised; ordering/failure injection is unit-tested.
- D real password verification and atomic gating call site, B/C/D adapters/routes/startup, destructive switch/rollback worker, Word generation and C7 adaptations remain out of A1 scope.
- Probe sidecar creation is a trusted local SQLite side effect documented in the contract; B owns ensuring exclusive lifecycle coordination.
- No Git commit/merge/push/cleanup performed.

## Quiescence

All A1 test processes finished; no helper agents, servers, background jobs, or temp-file cleanup started. Worktree is idle except for the scoped file edits above. Main owns acceptance/integration.
