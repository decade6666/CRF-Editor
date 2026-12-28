# A2b P3b — a retained protection as a restore source: ACCEPTED (2026-12-24). A2b complete.

**Accepted for the internal service only.** Restore stays unreachable: no route or product caller constructs the service. Contract: [P3 contract](A2b-P3-review-contract.md). Builds on [P3a](A2b-P3a-main-gate.md). Next: [A2c](A2c-backup-drain-plan.md).

## Change

- `system_recovery_types.py`: `TARGET_KINDS` is now `full_set` and `protection`. No other product change.
- New `test_system_recovery_protection_source_restore.py`: 5 cases. Restores a full set, then the protection made by that restore; rolls back a failed second restore; two refusals; the exact default.
- Two existing tests changed exactly as the contract names, both confirmed by the reviewer.
- sha256: types `0d5c663a`, new test `bd14de26`, `test_system_recovery_protection_source_control.py` `9e0c7ceb`, `test_system_recovery_review_creation.py` `4bfa3a0b`.

## Evidence

N = `/tmp/crf-c8-exec-8J0sYD/P3b-Xnb3NQem/`.

| Check | Result |
| --- | --- |
| Writer's tests before the enum change (`N/writer/run2/red.xml`) | 3 failed / 7 passed; both end-to-end tests stop at the second `create_review` with INVALID_INPUT 400 |
| Recovery tests in a private copy with the kind enabled (`N/probe/p1.xml`) | 1831 passed, 2 failed: only the two tests named in the contract |
| Recovery suite (`N/gate/`) | 1831 -> 1838 passed, no skips, all old cases kept (two under new names) |
| C7 / C6 | 663 passed / 463 passed + 25 opt-in skips, same cases as P3a |
| Coverage | service 1709 -> 1711 of 2070; no module lower, no new gaps |
| Scope (`N/gate/accept.py`) | 666 of 669 frozen inputs unchanged; the three files above changed |
| Ruff | format and F pass; the new test file has no configured findings |
| Source and test review (requested Fable) | GO with two test amendments, both adopted; no product defect |
| Broken variants (`N/mut/`) | 8 of 8 caught |

**Tests changed after the full gate.** The 1838 / 663 / 463 runs used new-test bytes `64dcabda`. Main then changed only that file: different passwords for the protection and the sealed set, with the wrong one refused; the restored protection is intact and its pin released after completion and rollback; form, field, visit and dictionary rows that differ between the states; trigger SQL read from the database; proof that the generation really changed. Product bytes are identical. Only this file was rerun with the isolation cases: 10 passed, three times. Freeze: `N/gate/verified-final.json` (670 inputs).

**Correction to the writer's handback.** It reported the new file clean under configured Ruff. Main found one import-order finding there and fixed it.

## Remaining limits

- After one completed restore, retained files block the next application start and also the real drain. See the B-final exit condition in the contract. Do not expose restore before it passes.
- The tests set `admission_closed` and `quiescent` directly and use a synthetic readiness hook. No real drain, restart or crash was run.
- In the rollback test the failure comes at the logo step, so organization logos and history files are never switched there.
- Ten design and quick-history tables are still empty in the test data.
- At four retained pairs every new restore is refused and nothing frees a slot. User decision before release.
- Real services, frontend and whole-project coverage: NOT RUN.
