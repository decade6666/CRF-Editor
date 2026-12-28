# A2b P2 — reading a retained protection as a restore source: ACCEPTED (2026-12-24)

**Accepted for opening and verifying source content only.** `TARGET_KINDS` is unchanged and nothing calls the review resolver yet. Contract: [P2 content contract](A2b-P2-content-contract.md). Builds on [P1](A2b-P1-main-gate.md). Next: [P3 contract](A2b-P3-review-contract.md).

## Change

- `system_recovery_verify.py`: protection receipts, protection branch of `resolve_request_source`, new `resolve_review_source`, optional pin requirement in `_full_set_source`, `inspect` callback in `preview_recovery_source`.
- New `test_system_recovery_protection_source_content.py`: 30 cases.
- Added by main after review: with `inspect`, the private copy must equal the source hash and size before the callback runs.
- sha256: verify `0141a59a`, test `24a20192`.

## Evidence

N = `/tmp/crf-c8-exec-8J0sYD/P2-FsQ5OZxC/`.

| Check | Result |
| --- | --- |
| Writer's tests on the original product (writer report, `N/red-root`) | 11 failed / 7 passed; the passes are 5 isolation cases, the pin regression and the existing-auth fence test |
| Copy comparison test before its product change (`N/r1/d.log`) | failed as expected |
| Recovery suite (`N/gate2/`) | 1744 -> 1771 passed, no skips, all old cases kept (26 new here, 1 from P1's last test edit) |
| C7 / C6 | 663 passed / 463 passed + 25 opt-in skips, same cases as P1 |
| Coverage | verify 444/526 -> 518/603 (84.41% -> 85.90%); other modules unchanged |
| Scope (`N/gate2/accept.py`) | 666 of 667 frozen inputs unchanged; four functions changed, four added |
| Ruff | format and F pass; the 4 existing findings remain, none added |
| Source and security review (requested Fable) | GO, then GO on the follow-up; all test findings closed |
| Broken variants (`N/mut2/`, `N/tail/`) | 36 of 37 caught, plus 3 of 3 for the last checks. A2 survives because the same type check is repeated right after it |

**Uncovered line:** 743, that repeated type check. It cannot be reached through the public function and is kept as a guard.

**Tests changed after the full gate.** The 1771 / 663 / 463 runs used test bytes `3f73abf3`. Main then added four cases: changes after the last control read, and a copy that cannot be opened. Product bytes are identical. Only this file was rerun: 35 passed with the isolation cases, three times. The variant run used the version without the last of these cases. Freeze: `N/gate2/verified-final.json` (668 inputs).

**Process notes.** Main stopped the first full gate at about 81% because the candidate was superseded; no result is claimed from it. Three of main's own test drafts failed first through wrong test setup or a wrong expected code, not a product defect.

## Remaining limits

- A protection holds no lease; safety comes from re-hashing.
- `load_protection` may report a generation change as 422 instead of 409.
- An oversized integer or extreme nesting in a manifest could raise a plain error in older code. It also needs an altered registry row.
- Real services, frontend and whole-project coverage: NOT RUN.
