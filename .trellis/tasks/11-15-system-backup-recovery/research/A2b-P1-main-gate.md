# A2b P1 — choosing a retained protection as a restore source (control rules): ACCEPTED (2026-12-24)

**Accepted for the control database rules only.** `TARGET_KINDS` is unchanged, so no product path can use a protection as a source yet. Contract and later amendments: [A2b plan](A2b-protection-source-plan.md). Next: [P2 content contract](A2b-P2-content-contract.md).

## Change

- `system_recovery_types.py`: `ProtectionSourceBinding`, `ProtectionSource`, receipt field `protection_binding`.
- `system_recovery_control.py`: eligibility check, `protection:<id>` pin key, checks at publication, acceptance and staging, receipt binding validation, `list_protection_sources()`.
- New `test_system_recovery_protection_source_control.py`: 45 cases.
- Added by main after review: `_validate_hex` requires an exact `str`; a producer whose outcome differs from its phase raises STORAGE_INVALID.
- sha256: control `cffddbe0`, types `bade22a3`, test `079a247f`.

## Evidence

N = `/tmp/crf-c8-exec-8J0sYD/P1-e5oKPwgw/`, I = `/tmp/crf-c8-exec-8J0sYD/P1independent-Ctdp8JJJ/`.

| Check | Result |
| --- | --- |
| Tests on the original product (`N/old/neg.xml`) | 25 failed / 7 passed; the passes are 5 isolation cases and 2 checks of unchanged behaviour |
| Follow-up tests before the follow-up product change (`N/r1/pre`) | 7 failed / 33 passed, only the two new rules |
| Recovery suite (`N/gate2/`) | 1700 -> 1744 passed, no skips, all old cases kept |
| C7 / C6 | 663 passed / 463 passed + 25 opt-in skips, same cases as S1 |
| Coverage | control 1554/1718 -> 1634/1798 (90.45% -> 90.88%), types 393/393, other modules unchanged |
| Scope (`N/gate2/accept.py`) | 664 of 666 frozen inputs unchanged; only the planned functions differ |
| Ruff | format and F pass; no added findings; 3 existing ones in control remain |
| Source and security review (requested Fable) | GO, then GO on the follow-up |
| Test-evidence review (separate agent) | No product defect; 20 test gaps, all closed |

**Broken variants.** 75 variants ran against the strengthened test file (`N/mut2/`): 67 caught, 8 survived. Five are equivalent changes (A05, A09, A16, A17, X03: another check already refuses). Two are caught by related suites (P06, F03, rerun). One (L05, list stops at the first ineligible row) was caught only sometimes, because ids are random and rows can share a timestamp. The list test now checks both positions and caught it in 6 of 6 runs.

**One new uncovered line:** `raise _store_invalid()` for missing fence evidence, control line 2417. It cannot be reached: the phase check runs first and the evidence reader raises for a missing row. Kept as a guard.

**Tests changed after the full gate.** The 1744 / 663 / 463 runs used test bytes `c478ba8c`. Main then added one case (two administrators holding the same protection; two release variants fail only on it, `N/rel/`), one unchanged-rows assertion and the list change. Product bytes are identical. Only the affected file was rerun: 50 passed, three times. Freeze: `N/gate2/verified-final.json` (667 inputs).

**Process notes.**
- The writer temporarily put the original product back to repeat RED, against its brief. Final bytes were checked.
- Main stopped the first full gate after its recovery run (1727 passed) because the candidate was superseded.
- The first `accept.py` run failed on a class docstring. The script was corrected (`accept-v1.*` kept).

## Remaining limits

- Four retained pairs block every new restore and nothing frees a slot. User decision needed before release.
- `_validate_actor` accepts a `str` subclass as generation; make it exact in P3a.
- An empty list is not proof that no copies exist.
- File content is not checked here (P2). Real services, frontend and whole-project coverage: NOT RUN.
