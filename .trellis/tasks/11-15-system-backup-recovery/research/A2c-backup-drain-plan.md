# A2c — stopping backup work provably, and binding it to the recovery generation

**Complete 2026-12-24: [A2c-1](A2c-1-main-gate.md), [A2c-2](A2c-2-main-gate.md) and [A2c-3](A2c-3-main-gate.md) accepted.** Planning and review by two separate requested Fable agents, no tests run: GO with amendments. The first draft had seven slices; the review cut it to three. Main read the source facts under "Problem" and "Why this is enough". Two points there rest on reading only and must be shown by the tests: that no ordinary caller cancels a backup coroutine, and that no existing fixture has to change. Restore stays disabled throughout.

## Problem

- A running backup holds no maintenance ticket (`system_backup_worker.py` `_submit`, `_run`). A drain is refused today because the required `system_backup` adapter is missing, not because the worker was noticed.
- The owner row is deleted when a run completes, but automatic cleanup of old sets then continues in the same worker. A restore can be accepted while that cleanup still deletes files.
- If a backup coroutine is cancelled after admission closes, `await_with_drain` cannot open its child ticket. `_run` logs and drops that error, so `busy()` becomes false and `join()` returns while the thread still runs. No ordinary caller does this today; event-loop teardown would.
- The drain closes admission before the host's stop flag is set. In that gap `_submit` can still start a backup.
- `claim_manual` compares only username, request id and input. After a restore, an old request id could replay a run from before it. Cleanup, delete and policy previews live in memory for 10 minutes and carry no generation.

## Why this is enough

- A full run that has not ended holds the owner slot, so a restore cannot be accepted during capture or publication. Only the cleanup after completion can overlap. Scheduled claims, capture, publication and reconciliation therefore need no generation check.
- A scheduler step is counted by the scheduler's ticket until its thread ends. Manual claims, policy saves and confirmed cleanups run inside the request ticket.
- The generation is read from the control database itself, so `Principal`, the router and the test fixtures do not change.

This narrows the A2c row in `A2-plan.md` ("initialized old/unbound context refuses"): binding starts with the first completed fence, because before it only one generation has ever existed.

## Slices, one writer at a time, RED first

### A2c-1 completion

Files: `system_backup_worker.py`; new `tests/test_system_recovery_control_backup_tickets.py`; one line of an existing test after sign-off (below).

- `_submit` takes `acquire_root("system_backup_run")` before the host lock, while the caller's request or scheduler ticket is still open. Not a child ticket: a child may start after admission closes, which the design forbids for new work.
- `AdmissionClosed` counts as stopped and keeps the stop-before-BUSY order. Manual: 409 `SYSTEM_BACKUP_UNAVAILABLE`. Scheduled: run becomes `interrupted` with `SYSTEM_BACKUP_INTERRUPTED`. Every path that starts no job closes the ticket, including a failing `run_coroutine_threadsafe`. Without a controller, behaviour is unchanged.
- `_Job` carries a lock-protected state (pending, running, abandoned), like `_await_owned_thread` in `background_jobs.py`. The thread marks running and closes the ticket in `finally`, after cleanup. `_settle` closes it if still pending. Use `await_with_drain(future, track_child=False)`.
- `BackupDrainAdapter(host)`, `name = "system_backup"`: `stop_host()`, bounded `join()`, then `drained = not host.busy()`, otherwise `detail_code="timeout"`. No owner check: the accepted restore holds that slot itself. **Not registered.**

RED: held engine still counted after its request ends; held cleanup counted although the run is `complete`; closed admission with stop not set starts nothing and settles both origins; cancelled before the first step releases the ticket; cancelled while running keeps `busy()` true and `join()` waiting; BUSY, submission failure and engine failure leave no ticket; adapter on a test controller refuses while cleanup is held and drains after release.

### A2c-2 cleanup stop

Files: `system_backup_retention.py`; new `tests/test_system_recovery_control_backup_retention_stop.py`.

- Optional `check` on `_verify_usable`, `build_verified_candidates`, `_hold_last_good` and `build_preview`, passed to `reader.open_package`, which already accepts it. `run_scheduled_retention` builds it from `stop`.
- `check` raises a private exception that is not a `SystemBackupError` or `OSError`; otherwise a good set is classified as corrupt.
- On stop: `applied=True`, `cleanup_complete=False`, the sets already removed, no invented warning. A started deletion finishes and records its result.

Details fixed before dispatch (main, 2026-12-24):

- The exception is caught only in `run_scheduled_retention`, after `_hold_last_good` has released its reader and pin. It never reaches the caller.
- Any stop while hashing: `removed_ids=()`, because hashing ends before the first deletion. The automatic pass drops its stored preview right after building it, so none remains on any exit, including errors (amended after review; before, an error left it stored). Warnings already established by a finished pass are kept. Corrupt ids that only `_hold_last_good`'s own first pass saw produce no warning if a stop comes before the next pass finishes.
- `_remove_set` gets no `check`: once called, it finishes and records its result, including its own manifest verification. The existing check between sets stays.
- The check in `_hold_last_good`'s second `open_package` is included. `cleanup`, `protect_latest` and the preview endpoints pass no `check` and behave as today.
- With `stop=None` no check is passed at all.

RED: stop during hashing ends early; no set reported corrupt; pin and lease released; stop during a deletion completes that set.

### A2c-3 binding

Files: `system_backup_control.py`, `system_backup_retention.py`, `system_backup_admin.py`; new `tests/test_system_recovery_control_backup_binding.py`.

- `ControlStore._recovery_epoch_in(connection)`: `None` without the recovery tables, or with a valid row whose fence counter is 0; otherwise the active generation. Table present but row missing: `_store_invalid()`. Public read `recovery_epoch()`.
- `claim_manual`, in its transaction: with an epoch, store and compare a SHA-256 over the input digest and the generation. Mismatch: existing 409 `SYSTEM_BACKUP_REQUEST_CONFLICT`.
- Stored cleanup and policy previews gain `recovery_epoch: str | None = None`, compared at confirmation. Mismatch: 409 `SYSTEM_BACKUP_PREVIEW_MISMATCH`.
- Unchanged: `Principal`, the router, `find_by_request`, scheduled claims.

Details fixed before dispatch (main, 2026-12-24):

- The epoch reader looks for the `recovery_generation` table by exact name in `sqlite_master`. A generation that is not 64 lowercase hex characters, or a counter that is not a non-negative integer, is `_store_invalid()`. It does not import the recovery control module and never creates or repairs anything.
- `claim_manual` reads the epoch inside its own write transaction, before looking up the existing run. The stored value is SHA-256 over a fixed label, the generation and the input digest. A run stored before the first fence therefore no longer matches after it.
- The preview builders read the epoch first, before validating the policy, candidates or hashing. Their callers read the policy earlier; that is harmless, because a fence does not change it. A fence during the build then makes the preview unusable instead of valid.
- At confirmation the epoch is compared after expiry, actor, operation and hash, and before the policy generation and any pin, tombstone or policy write. A refused preview stays stored until it expires, as for other mismatches.
- Preview hashes and API responses do not change. Epochs are never returned or logged.
- `run_scheduled_retention` needs no comparison of its own: it runs inside the counted worker.

RED, with a real `provider.fence()`: an old request id gives 409 and no new run; replay within the new generation works; lookup still finds the old run; old cleanup, delete and policy previews are refused without any change; at counter 0 and without recovery tables the stored values equal today's. Run the recovery suites with this slice.

## Stored data

No schema change and no backfill. While the fence counter is 0, `run.input_hash` keeps today's value. Afterwards it holds another 64-character digest. Nothing parses the column, and an older program version simply refuses a mismatch with 409.

## Existing test that conflicts

Only `test_system_recovery_lifecycle_stop_failure.py:529` (J5), from `assert result.remaining_tickets == 0` to `assert result.remaining_tickets == (0 if mode == "idle_host" else 1)`. J5 recorded the uncounted worker as a gap that this stage closes. The reviewer calls the change legitimate, but it alters an expected value, so it needed the user's approval, given on 2026-12-24. All other existing tests stay byte-identical.

No product decision is left for the user: after a restore, an old backup request id returns 409, looking it up still returns the old run, and nothing changes at upgrade.

## Left to B-final

- Register the adapter; signal all workers before waiting; do not hide stop or loop failures.
- A2c-3 compares the generation before a cleanup, delete or policy save, not in the same transaction. Only the drain stops a fence from falling between the comparison and the change, which can take as long as the hashing. Drained work must therefore include request threads whose client has gone.
- Any owner check must look for `kind = 'full'` only.
- Cancellation during the drain must mark maintenance blocked, and the engine shutdown thread must be tracked until it ends.
- After an aborted drain, start a fresh host and loops and verify them before accepting requests. A failed drain never reopens automatically.
- Review disconnects: request threads after a native task cancel, streamed downloads that release their lease late, renderer child processes.

## Limits

- A2c-2, cannot be interrupted: catalog scans, one manifest up to 16 MiB, SQLite writes (up to 10 s each if another writer holds the control database), the wait for a removal lease (up to 2 s), and one started deletion, which has no time limit and may cover many files.
- Already so before A2c-2: if releasing the `cleanup-latest-good` pin fails, nothing removes it later, and the set can then not be deleted, not even by an administrator. A `SystemBackupError` is ignored; a raw `OSError` escapes and is logged as a failed cleanup.
- Already so before A2c-2: a set that an administrator is deleting at that moment can be reported as unverifiable for that pass.
- A2c-1: a job settled before its worker is handed to the executor leaves the run `accepted`, holding the owner slot until restart, when startup sets it to `interrupted`. This covers cancelling `job.future` that early (which also stops the host), cancelling the task before its first step (which does not), and `run_in_executor` raising. The first two were already so; in the third, another pool thread could sometimes still run the job. No product code cancels it. No engine runs without a ticket.
- A2c-3: a damaged generation row also stops automatic cleanup, with a logged warning. The backup itself still completes.
- A2c-1: when recovery authentication is lost, admission closes but the scheduler continues. Each scheduled claim is then interrupted and uses one of the day's attempts.

One shared 180-second budget. A blocked system call cannot be interrupted; the drain is then refused, the lock is kept and nothing is switched. Word rendering for a full backup cannot overlap a restore drain, because the run still owns the slot.
