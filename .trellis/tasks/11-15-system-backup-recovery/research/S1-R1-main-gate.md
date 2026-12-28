# S1 / R1 — request-owned restore source: ACCEPTED (2026-12-24)

**Accepted for S1's bounded scope only:** full-set source consumption by `stage_target` and atomic staged publication. Supersedes the NO-GO in [S1-main-gate.md](S1-main-gate.md), which stays as history. Plan and amendments A1-A6: [S1-R1-repair-plan.md](S1-R1-repair-plan.md). C8 as a whole is not complete and restore is not enabled.

## Authority

The earlier session ended S1 with a safety stop. On 2026-12-23 the user explicitly told main to continue and finish S1. No denial occurred in this run. This was the second repair round; the criterion was met, so the two-failure checkpoint did not trigger.

## Change

- `system_recovery_control.py` `_validate_authority_receipt`, `system_recovery_verify.py` `_valid_authority_receipt_shape` and `_valid_snapshot_shape`: exact `type(x) is str` for every receipt and snapshot string, before any value operation. No other product change; error codes unchanged.
- `test_system_recovery_request_source.py`: appended after the frozen 95646-byte prefix; 24 new cases.
- Final sha256: control `ed3a78c0`, verify `da69bd6a`, test `1d5477aa`.

## Evidence

N = `/tmp/crf-c8-exec-8J0sYD/S1R1-ZrHzazsB/`, E = `/tmp/crf-c8-exec-8J0sYD/S1R1-evidence-pnnflWrI/`.

| Check | Result |
| --- | --- |
| Defect on unchanged product (`N/red.xml`) | exit 1, 3 failed / 5 passed; alternate set opened |
| New tests on unchanged product (`N/w-red.xml`) | exit 1, 18 failed / 51 passed, exactly the A2 list plus the alternate-set case |
| Same probe after the change (`N/probe.xml`) | exit 0, 8 passed; zero opens |
| Recovery suite, before / after | 1676 / 1700 passed, no skips, all old cases kept |
| C7 / C6, after | 663 passed / 463 passed + 25 opt-in skips. Not rerun before the change; same counts as the earlier S1 gate |
| Coverage, 12 modules | every ratio at least 80% and not lower than before; no new exclusions or uncovered lines (`N/accept.py`) |
| Scope | AST: only the three functions differ; 663 of 666 frozen inputs unchanged |
| Ruff | format and F pass; no added diagnostics; the 7 existing ones in the two product files remain |
| Source and security review (requested Fable) | GO |
| Test-evidence review (separate agent) | GO; 13 deliberately broken variants all caught (`E/results/matrix.txt`) |

**Change after the full gate.** The evidence review showed that a COMMIT + BEGIN inserted between recomputation and phase change (`x_split`) passed every test. Main added a statement trace to test B requiring exactly one final COMMIT after recomputation. With it `x_split` fails, the unmodified copy passes 69/69, and `write=False` and omitted-update variants still fail (`N/recheck/`). The 1700 / 663 / 463 runs used the previous test bytes (`507bfe60`); after this test-only edit only the affected file was rerun (`N/b.xml`, 69 passed). Product bytes are identical in both. Freeze: `N/verified-final.json`.

Main also narrowed one appended helper to catch `SystemRecoveryError` only and renamed an unused variable, removing two new lint findings.

The writer reported test content it did not recognize. Replaying its recorded edit on the preimage gives the exact file it saw, so the content was its own.

The first after-change gate stopped before the recovery suite because main's own script failed on an empty log. The script was fixed and the whole gate restarted; the failed output is kept as `N/after-*`.

## Remaining limits

- The bare `request_id` argument is still checked by `is_hex_id` only; resolver and publish reject the resulting receipt. Tighten `_validate_hex` before any route uses it.
- `_coherent_snapshot` and `load_protection` compare snapshots after `isinstance` checks. No product route supplies a forged one.
- The generic `transition_request` still accepts `staged_verified` without a receipt; no product caller passes it.
- The legacy `_full_set_source` keeps the old pattern; no product caller reaches it.
- Same-user directory substitution and blocking I/O remain out of scope. Whole-project coverage, frontend and real services: NOT RUN.
