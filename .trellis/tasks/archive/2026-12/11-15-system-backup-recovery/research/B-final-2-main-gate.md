# B-final slices K1 and 2 — crash-safe files and startup recovery: ACCEPTED (2026-12-25)

**Accepted for K1 and slice 2 only.** Rules and details: [plan](B-final-plan.md). Restore stays unreachable: no route, no UI. K2 is not included, so an interrupted rollback activation can still block a request.

## Change

- **K1.** Sidecar files are written and synced in scratch, then renamed. The staged database is transformed with an in-memory journal. An incomplete database bundle is not opened after the fence. A source in WAL mode is refused at preview.
- **Slice 2.** New `system_recovery_startup.py`: the next normal start finishes an abort or a rollback by itself, also when the live database is parked. After that the session is audit-only; one more start is normal. The restore code loads only when something must be resumed.
- `fcntl` is optional, so the application can start on Windows again. Only simulated here.
- New tests: `test_system_recovery_crash_files.py`, `test_system_recovery_startup.py`. No existing test changed.

## Evidence

J = `/tmp/crf-c8-exec-8J0sYD/J2-NatWkdpP/`.

| Check | Result |
| --- | --- |
| Recovery / C7 / C6 / backup (`J/gate/`) | 2016 / 663 / 463 / 466 passed; 25 opt-in skips in C6 as before |
| Coverage | no measured module lower, all at least 80%; startup module 120/128 |
| Ruff format, `check --select F`, `git diff --check` | pass |
| Broken variants (`K1-DaZia70A/mut`, `J/mut`) | K1: 28, nine missed at first; slice 2: 24, four missed at first. All thirteen are caught by added cases |

**First acceptance refused.** `accept.py` stopped twice. The decision-log archive was a new file it did not know; it is now listed there and is no product or test input. Coverage of `system_recovery_verify.py` had fallen (521/603 to 526/610), because a read failure had no test. A case was added; it is now 528/610. Format, F, diff and the recovery suite were run again as `final2`. C7, C6 and backup were not repeated: no product file changed, and they do not use the changed test file.

**Freeze.** `J/gate/verified-final.json` (679 inputs).

## Limits

Process death only; power loss, a real Windows start and databases near 8 GiB are not tested. More in "Limits" in the plan.
