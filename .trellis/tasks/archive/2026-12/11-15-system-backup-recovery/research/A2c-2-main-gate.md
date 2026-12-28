# A2c-2 — automatic cleanup stops promptly: ACCEPTED (2026-12-24)

**Accepted for this slice only.** A2c as a whole is not complete: [A2c-3](A2c-3-main-gate.md) followed later. [A2c-1](A2c-1-main-gate.md) was accepted later the same day, after the user approved its test line. Restore stays disabled.

## Change

- `system_backup_retention.py`: a stop request now ends hashing early in the automatic cleanup. A started deletion still finishes. The administrator endpoints pass no check and behave as before.
- The automatic pass drops its internal preview right after building it. Before, a real deletion error left it stored.
- New `test_system_recovery_control_backup_retention_stop.py`: 23 cases (11 by the writer, 12 by main).
- sha256: product `44bfcf60`, test `fc73550f`.

## Evidence

A = `/tmp/crf-c8-exec-8J0sYD/A2c2-wt27IyJP/`.

| Check | Result |
| --- | --- |
| Writer's tests on the original product (writer report, `A/writer/red/run2/`) | 7 failed / 9 passed; the passes are 5 isolation cases and 4 regression checks |
| Stored-preview test before its fix (`A/r/n0.xml`) | 2 failed / 19 passed |
| Recovery / C7 / C6 (`A/gate/`) | 1838 / 663 / 463 passed + 25 opt-in skips, same cases as A2c-1 |
| Backup suite (`A/gate/final-worker2.xml`) | 340 -> 363 cases, 2 failures: the A2c-1 line awaiting approval, also failing on the A2c-1 base |
| Coverage | retention 547/554 -> 561/565; worker unchanged |
| Scope (`A/gate/accept2.py`) | 670 of 671 pending A2c-1 inputs unchanged |
| Ruff | format and F pass; the 3 configured findings are the same as before |
| Source and test review (requested Fable) | GO with amendments, then GO with two contract corrections; all required items adopted |
| Broken variants (`A/mut2/`) | 22 of 22 caught, before the last two tests were added |

**Coverage finding.** The first comparison failed: retention 547/554 -> 557/565. The new lines were covered. An existing test, `test_verify_exact_tree_refuses_missing_directory_extra_or_nonregular_member`, reaches two unchanged lines only for some directory orders, so they were counted in one run and not in another. Main added a test that always reaches them and one for a set that leaves the catalog. The existing test was not changed.

**Tests changed after the full gate.** Only those two tests were added; product bytes are identical. The backup suite was rerun on the final bytes; recovery, C7 and C6 do not contain this file. Freeze: `A/gate/verified-final.json` (672 inputs).

## Remaining limits

See "Limits" in the [plan](A2c-backup-drain-plan.md). In particular, one started deletion has no time limit, and a `cleanup-latest-good` pin whose release fails is never removed later, so that set can no longer be deleted. The second point is older than this slice; recommended for a fix before release.
