# J0 — cancelled waiters do not own a backup job

Named prerequisite to C8-R4 / AC4, not an adapter, E, activation, or a new attempt at suspended work. The user explicitly requested execution of blockers. The global workflow permits a reviewer-confirmed minimal pre-existing acceptance-blocking fix in a named owned file. A owns `system_backup_worker.py` and new `test_system_recovery_control*.py` per the original execution table, line 164. Plan reviewer a81107aff60d62acb (requested fable, exposed Plan) confirmed this specific blocker after new runtime evidence. Main adopts J0 as a standalone prerequisite before integration; no change in the remaining relative order. No unrelated C7 fixes. The prior decision not to move the adapter forward stands. No S1 work or dependency on it.

## Scope and evidence

In `/home/decade/crf-editor-c8-exec`, HEAD `e32c466`, one requested Sonnet owns only:

- `backend/src/services/system_backup_worker.py`: body of `BackupHost.join` only. No other method/signature/import changes.
- NEW `backend/tests/test_system_recovery_control_backup_join.py`: self-contained regression cases. No changes to existing tests or helpers.

Original baseline `1c822d0d…` worker, `0cd148be…` existing jobs test and 657 more inputs preserved under `/tmp/crf-c8-exec-8J0sYD/C8-proof-main-mjhVVZJT/before.json`. New file absent. Independent characterization `jobs-sonnet-4VOxMIJL/` demonstrated timeout, cancelled future, busy false with real thread unfinished, and normal completion control. Its tests observe rather than require correctness and are NOT TDD RED. This is an ordinary host defect, not a production incident. No real configuration, data, network, backup, services, cleanup, Git changes beyond the two authorized files, or metadata/settings/dependencies/runner changes.

## TDD and implementation

Write the complete new test first. Use the real host, synthetic temporary control store and event-held synthetic engine. Bounded waits, finally release, await real completion before closing resources, no real credentials. No timing sleeps as evidence; scheduling checkpoints are fine. Capture original RED exit before editing product; no fixture errors or setup errors count. Preserve old tests. Tests:

1. Bare `wait_for(join())` expires; still busy, stop unset, still available, manual submission refuses BUSY, next join waits until release.
2. Explicit waiter cancellation propagates CancelledError, does not cancel a concurrent second waiter or job.
3. Timed-out shutdown has set stop but still busy; next shutdown waits for actual completion.
4. An abandoned waiter followed by worker failure retains ownership until failure. Existing worker failure warning remains observable. After dropping references, event loop turns and garbage collection, no unhandled loop error (capture a loop handler and restore it). No extra join on that abandoned wrapper to mask a missing observer. Main will test a temporary callback-removed negative control.
5. Ordinary completion plus idle/repeated join preserve behavior. Report already-green controls honestly.

Minimal solution in `join`: retain the wrapper `waiter = asyncio.wrap_future(job.future)` and register `waiter.add_done_callback(lambda done: done.cancelled() or done.exception())` to retrieve late failures after caller cancellation; existing `_run` logs them. `await asyncio.shield(waiter)` under existing `contextlib.suppress(Exception)` transfers cancellation to the waiting caller only, not the underlying job. Never suppress BaseException. Preserve `shutdown()` explicit stop. Previously bare cancelled join spuriously requested stop; it must no longer do so. A later explicit shutdown may have to keep waiting for a held worker; no false promise of bounded actual completion. No stop/submit race changes, coordinator, registration, direct worker-cancellation or authorization changes.

Only targeted new tests for writer using `/tmp/crf-a1-pytest.sh` from the absolute backend cwd, `CRF_DISABLE_BACKGROUND_JOBS=1 PYTHONDONTWRITEBYTECODE=1`, `-c pytest.ini -p no:cacheprovider -q --tb=short` unique fresh basetemp/logs per run under its own `/tmp/crf-c8-exec-8J0sYD/` scratch; use configured Ruff and format checks, no suppression or obsolete import cleanup. Type hints for all functions, integration marker, no cross-test imports. Stop on denial, failed existing test or required scope expansion. Never bypass. Historical budgets stand.

Main gates: actual diff/AST and 658 nonowned hashes plus HEAD/status; matched existing isolation/backup jobs/scheduler/API/concurrency/integration/lifecycle drain/route drain on both sides, then with new tests; worker ≥80% and ratio nondecreasing with no exclusions; quality delta no additions (5 pre-existing worker diagnostics, initial Ruff exit 1); fresh independent tests and read-only source and evidence reviews. Main tests late failure negative control only in fresh isolated copy. No protocol changes or claim of full coverage, A2c or C8 acceptance.
