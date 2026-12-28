# A2c-3 — backup requests and previews are bound to the recovery generation: ACCEPTED (2026-12-24)

**A2c is complete** with [A2c-1](A2c-1-main-gate.md) and [A2c-2](A2c-2-main-gate.md). The drain adapter is still not registered, and restore stays disabled.

## Change

- After a completed fence, a backup request id from before it gives 409 instead of replaying the old run. Looking the old run up still works.
- Cleanup, delete and policy previews from before a fence are refused with 409 and change nothing.
- Without recovery tables, or before the first fence, stored values, preview hashes and responses are the same as before. No schema change.
- sha256: control `5f26071f`, retention `f52e4aad`, admin `1a07ebc7`, new test `f9e37138` (25 cases).
- `test_system_recovery_control_backup_tickets.py` (from A2c-1) gains one case, now `aefa2637`. No existing line or expected value changed.

## Evidence

A = `/tmp/crf-c8-exec-8J0sYD/A2c3-gntalFfX/`.

| Check | Result |
| --- | --- |
| Writer's tests on the original product (`A/writer/R1-red3`) | 17 failed / 8 passed; the passes are 5 isolation cases and 3 regression checks |
| Recovery / C7 / C6 (`A/gate/`) | 1838 / 663 / 463 passed + 25 opt-in skips, same cases as A2c-2 |
| Backup suite in the tree, including the line the user approved for A2c-1 | 440 -> 466 cases, all passed |
| Coverage | control 410/419 -> 437/446, retention 561/565 -> 565/569, admin 321/397 -> 330/401, worker 316/317 unchanged |
| Scope (`A/gate/accept3.py`) | 4 changed and 1 new file, nothing else |
| Ruff | format and F pass; the 8 configured findings are the same as before |
| Source and test review (requested Fable) | GO with amendments (tests only), then GO; all required items added |
| Broken variants (`A/mut/v3.json`) | 42 of 42 caught, on the final test bytes |

**Findings.**
- The writer's tests missed 6 of the first 34 variants, for example reading the generation outside the write transaction. The review found more by reading. Main added five cases.
- The writer's report counts 20 failed / 5 passed for the RED run; the stored report shows 17 / 8.
- Two worker lines were reached only in some runs (missing in 3 of 4 repeats), which made the coverage comparison unstable. The added tickets case reaches them every time.

**Not covered.** A policy preview that reads the generation after the current policy but before the projection. The reviewer judged it harmless.

**Freeze.** `A/gate/verified-final.json` (673 inputs).

## Remaining limits

See "Limits" and "Left to B-final" in the [plan](A2c-backup-drain-plan.md). New there: only the drain stops a fence from falling between the comparison and the change, and a damaged generation row also stops automatic cleanup.
