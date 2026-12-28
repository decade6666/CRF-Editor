# B-S2b P2 / R1 — Accepted in Unused Observer Scope

## Disposition

P2 and its first main-reviewed bounded R1 are ACCEPTED only as an unused private read-only abort-receipt observer. No caller, nonzero reopen, readiness, startup, source eligibility or whole-C8 acceptance follows. Original renewed human authority permits P3 planning and execution after its reviewed freeze. Historical failures and stop boundaries are preserved.

Worktree: `/home/decade/crf-editor-c8-exec`; branch `task/system-backup-recovery-exec`; HEAD `e32c4663fa4a67aa47ffec4a5641d6b1f20d679d`. Existing dirty/untracked C8 state retained. Frozen R1 plan SHA256 `6dc087f36d22921477fbfb7d77e612782d3a6b74804e0f0e5a1056eb2c068a65`.

Accepted source SHA256:
- `backend/src/services/system_maintenance.py`: `748c1b5e12b3ecedf4c8d3c9a39f4b448521f73bbc525201b8896dc7615a7519`.
- `backend/tests/test_system_recovery_lifecycle_audited_reopen.py`: `05db70b1754c21ed80f140bc81e56f5fb910d7cf3910aceb858a13ed5452e51c`.

## Exact scope and TDD

Main scope audit original exit 0: product differs from R1 preimage by ONE NUL preflight assertion only; tests change exactly the three allowed nodes and append four tests. Pre-P2 test bytes remain an identical 43875-byte prefix. All 655 non-owned sources, six C oracles, 24 main oracles, HEAD and filtered product status are unchanged. Evidence: `/tmp/crf-c8-exec-8J0sYD/B-S2b-P2-R1-main-handoff-audit.json`.

Main checked actual worker chronology: test edit at call 29, full modified module RED at call 30 (1 failed, 213 passed; original exit 1 recorded in `/tmp/crf-c8-s2b-p2-r1-worker/red.exit`), first product edit at call 31. Thus full-matrix RED precedes product edit, but the plan's first-edit-within-five-calls target was missed. This is recorded, not retroactively relabeled compliant. Earlier P1/initial-P2 fixture, delivery and evidence gaps remain in their historical gates.

## Main runtime / coverage — PASS

Commands: run the main scope audit; then `B-S2b-P2-R1-main-prepare-gate.py` and `B-S2b-P2-R1-main-verify.py` with the isolated project Python. Scripts/evidence live in `/tmp/crf-c8-exec-8J0sYD/`. Driver original aggregate exit **0**:

| Check | Result |
| --- | --- |
| Targeted seven-file coverage suite | 439 PASS, exit 0 |
| P1 repair oracles | 6 PASS, exit 0 |
| P2 receipt oracles | 30 PASS, exit 0 |
| P2 evidence oracles | 15 PASS, exit 0 |
| Format / F checks / diff whitespace | all exit 0 |
| Source/status stability | PASS |
| Maintenance coverage | 1437 / 1503 = 95.608782%; 66 missing; four historical excluded lines |
| Immediate coverage floor / exclusion identity | PASS; no new executable gaps or exclusions |

The nine unchanged full-S2b oracles still have child exit **1**, with **8 PASS / 1 FAIL**. The sole failure is `test_should_reopen_matching_intent_abort_once_without_mutating_leftover`, deliberately not implemented until P3. It is not skipped, rewritten, xfailed or counted as whole-S2b PASS. Driver aggregate 0 means its intermediate expectation was met, not that this positive recovery path works.

## Independent checks

- Testing-only `af161ad16d4ce2afd`, requested session inheritance (exposed identity unverified): exactly one modified-module run using `/tmp/crf-a1-pytest.sh`, background jobs disabled, bytecode/cache disabled, unique basetemp. Original exit **0**, **214 PASS**, one pre-existing BlockingPortal deprecation warning, 19.54 s. No independent coverage/global-suite claim.
- Configured Ruff before/current comparisons: maintenance **16 → 16**, tests **3 → 3**, zero added/removed diagnostics by `(code, message, stripped source line)` multiset. Four Ruff exits **1** because existing debt remains; comparison exit **0**. Incremental PASS, NOT absolute Ruff clean.
- Actual-diff reviewer `adf38a862e91f84ee`: fresh requested `model=fable`, `subagent_type=Plan`; static read-only **GO**, no blocking findings, no runtime/coverage verification. Main verified the actual launch arguments. The report's ambiguous statement that the “requested Fable fallback did not run” is not adopted: the native requested-Fable review did return; agy was NOT RUN because the prior privacy-safe invocation was unavailable. Neither the alias nor the response proves exposed model identity or diversity.
- Main reconciles the nonblocking historical `.closes` trace difference: unowned successful closes no longer append, but no existing caller reads `.closes`; the externally checked violations/live-acquisition contract is stronger. No unsolicited followup edit. Optional self-test message/attempt assertions remain nits, not unsafe-acceptance evidence.

## Limits / next gate

Present receipts for intent rows remain unprovable and refused; genuine absence is allowed. Staged/startup receipt compatibility and Q4 provenance remain completion blockers for their later scope, not tamper findings or permanent waivers. No atomic cross-store, malicious ABA, native/production or OS cross-user proof is claimed.

Full eleven-module recovery/C7/C6 regression, whole backend/frontend coverage, browser/native/production acceptance were NOT RUN in this bounded R1; full integration remains due at P3/F. No Git commit/merge/push/archive, live configuration/data/service, dependency/settings, cleanup or private agy transfer occurred. Next: freeze and independently review P3's exact nonzero verifier/dispatch plan before a sole writer.
