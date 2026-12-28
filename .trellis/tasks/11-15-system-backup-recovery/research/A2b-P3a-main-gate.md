# A2b P3a — creating a restore review from an opened source: ACCEPTED (2026-12-24)

**Accepted as an internal method only.** Nothing calls it, there is no route, and `TARGET_KINDS` is unchanged. Contract: [P3 contract](A2b-P3-review-contract.md). Builds on [P2](A2b-P2-main-gate.md). Next: P3b in the same contract.

## Change

- `system_recovery_service.py`: `create_review`, `ReviewCreation`, `_require_current_admin`, `_require_proof_input`, one non-waiting lock.
- `system_recovery_control.py`: `_validate_actor` accepts only the exact actor and string types.
- New `test_system_recovery_review_creation.py`: 58 cases (29 by the writer, 29 by main).
- Fixed by main after review, each reproduced by a failing test first: a username that cannot be encoded was refused only after opening the source and counting an attempt; a database path containing `#`, `?` or `%` could select another file.
- sha256: service `6e6932c5`, control `d500ef98`, test `5bb5246a`.

## Evidence

B = `/tmp/crf-c8-exec-8J0sYD/P3a-ZwcBtK0V/`.

| Check | Result |
| --- | --- |
| Writer's tests on the original product (writer report, `B/red.xml`) | 28 failed / 6 passed; the passes are 5 isolation cases and one fact that was already true |
| Main's tests before the two fixes (`B/copy2/red2.xml`) | 4 failed / 52 passed, only the cases for the two defects |
| Recovery suite (`B/gate/`) | 1771 -> 1831 passed, no skips, all old cases kept (56 new here, 4 added to P2's file after its gate) |
| C7 / C6 | 663 passed / 463 passed + 25 opt-in skips, same cases as P2 |
| Coverage | control 1634 -> 1637 of 1798; service 1638/1999 -> 1709/2070 (81.94% -> 82.56%); verify 518 -> 521 of 603 |
| Scope (`B/gate/accept.py`) | 666 of 668 frozen inputs unchanged; the two product files above changed |
| Ruff | format and F pass; configured findings in the two product files unchanged, none in the new test file |
| Source and security review (requested Fable) | GO with amendments, then GO on the follow-up with text amendments; all adopted |
| Broken variants (`B/mut/`, `B/mut3/`, `B/copy3/`) | 46 of 47 caught. The survivor releases the lock and takes it again at once; the variant that really releases it early is caught |

**Tests changed after the full gate.** The 1831 / 663 / 463 runs used test bytes `b36ef826`. Main then strengthened three cases and added two (denied password in control rows, corrupt current database). Product bytes are identical. Only this file was rerun with the isolation cases: 62 passed three times, then 63 passed on the final bytes. That last run covers every line of the new service methods, including the two lines the gate listed as new gaps. Freeze: `B/gate/verified-final.json` (669 inputs).

## Remaining limits

- Until B-final rebinds authentication, no review can be created after a restore.
- Not tested: an uncertain commit during publication, and a failing source close after publication. Both are required before E.
- Protection variants of a generation change and a lost source are required in P3b before the kind is enabled.
- Running previews are not excluded from a restore or a full backup; see "Recorded for later stages" in the contract.
- Other code still opens databases through unescaped paths; listed in the contract, decide before release.
- Real services, frontend and whole-project coverage: NOT RUN.
