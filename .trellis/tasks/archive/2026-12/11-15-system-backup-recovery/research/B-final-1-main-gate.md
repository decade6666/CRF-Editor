# B-final slice 1 — recognised leftovers at startup and in the drain: ACCEPTED (2026-12-25)

**Accepted for slices 1a and 1b only.** Rules and details: [plan](B-final-plan.md). Restore stays unreachable: no route, no UI.

## Change

- New `system_recovery_retention.py`: decides whether the files a finished restore left behind are recognised. It reads only requests that own a protection.
- `system_recovery_generation.py`, `system_recovery_bootstrap.py`: startup, the check after a resume and the provider load use it (`inspect_startup`).
- `system_maintenance.py`: the real drain accepts recognised leftovers after the full candidate check. Reopening in the same process is refused after such a drain.
- New tests: `test_system_recovery_retention.py` (71 cases), `test_system_recovery_retention_drain.py` (19 cases). The second file contains the **B-final exit condition**, in both journal modes. No existing test changed.

## Evidence

B = `/tmp/crf-c8-exec-8J0sYD/L1b-twtSeJOK/`.

| Check | Result |
| --- | --- |
| Recovery / C7 / C6 / backup (`B/gate/`) | 1928 / 663 / 463 / 466 passed; 25 opt-in skips in C6 as before |
| Coverage | new module 97/97; no measured module lower, all at least 80% |
| Ruff format, `check --select F`, `git diff --check` | pass |
| Broken variants (`B/mut2`, `mut3`, `mut4`) | all caught, with one note |
| Source reviews | 1a: no wrong acceptance or refusal; 1b: one gap, fixed (below) |

**Note on variants.** Two checks for an incomplete request page cover each other: removing either one alone is not noticed, removing both is caught. Both stay.

**Found in review and fixed.** After a drain with leftovers, reopening succeeded once someone had removed the leftovers. A failing test confirmed it; `_DrainProof.reopen_allowed` closes it.

**Rewritten by main.** The writer's first version of the new module blocked startup with more than 100 requests and accepted missing `old` files. Main rewrote it.

**Freeze.** `B/gate/verified-final.json` (676 inputs).

## Limits

See "Limits" in the plan. Power loss and large databases are not tested.
