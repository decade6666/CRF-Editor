# A2c-1 — a running backup holds a maintenance ticket until its thread ends: ACCEPTED (2026-12-24)

**Accepted for this slice only.** [A2c-2](A2c-2-main-gate.md) and [A2c-3](A2c-3-main-gate.md) complete A2c. The drain adapter exists but is not registered, so a real drain is still refused. Restore stays disabled.

## Change

- `system_backup_worker.py`: each backup job takes a root ticket before the host lock and keeps it until the worker thread has ended, including the cleanup after the run. `busy()` and `join()` follow the thread, not the coroutine.
- A backup cancelled while still queued now ends its run and frees the slot. Main found this in review, reproduced it on the old and the new code, and fixed it.
- New `test_system_recovery_control_backup_tickets.py`: 22 cases.
- `test_system_recovery_lifecycle_stop_failure.py:529`: the expected value for a held backup changes from 0 to 1 remaining tickets; the idle host still expects 0. The user approved this line on 2026-12-24 ("批准"). Nothing else in the file changed.
- sha256: product `4bc035f1`, new test `bd7ffd64`, changed test `ea6e5ec4` (was `b7c76584`).

## Evidence

A = `/tmp/crf-c8-exec-8J0sYD/A2c1-g5i0yUlh/`.

| Check | Result |
| --- | --- |
| Recovery / C7 / C6 (`A/gate/`) | 1838 / 663 / 463 passed + 25 opt-in skips |
| New tests and isolation on final bytes (`A/gate/t1..t3`) | 27 passed, three times |
| Backup suite with the approved line (`A/approved/`, labels `ok1`, `ok2`) | 363 passed, twice; the two former failures pass |
| The changed test file alone (`one1..one3`) | 20 passed, three times |
| Ticket removed from the worker (`uncounted`) | exactly the two held cases fail, at line 529 |
| Broken variants (`A/mut/`) | 20 of 20 caught |
| Coverage | worker 245/252 -> 316/317; line 407 not covered |
| Ruff | format and check pass on the changed test file |

**Order of the runs.** The full gate ran before the new test file was made stable in two places (`A/gate/test-after-gate.diff`) and before the approved line. Product bytes did not change. The new file was rerun three times on its final bytes. The approved line was checked in a private copy equal to the A2c-2 freeze, because the A2c-3 writer was already editing the tree. The A2c-3 gate later ran it in the tree and it passed.

**Not run.** A variant that wrongly counts an idle host.

**Freeze.** `A/gate/verified-final.json` (672 inputs): the A2c-2 freeze plus the approved line. At writing time 669 inputs matched the tree; the other three are the A2c-3 write files, whose hashes come from the A2c-2 freeze.

## Remaining limits

See "Limits" in the [plan](A2c-backup-drain-plan.md). B-final must register the adapter. When recovery authentication is lost, a scheduled backup is interrupted and uses one of the day's attempts.
