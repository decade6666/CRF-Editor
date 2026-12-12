# Relay Progress

- Updated: 2026-12-09T00:25+08:00 (CST)
- State: STOP enforced after a final-state validation failure. A released TEMPORARY HOLD for VALIDATION-ONLY completion (delivery `2812bd28-346a-4989-858b-967719573c05`); no source/test/doc/format writes were made. Freezing final written state: only the exact3 approved paths + this progress changed; HEAD `ef40884`. F7r3 implementation + targeted GREEN complete. All3 coverage attempts stay distinct: attempt1 initial FAIL, attempt2 one failed targeted repair FAIL, attempt3 PASS all8 raw gates. First lint exit1 is console-only (raw artifact overwritten on rerun) — permanent gap, not reconstructed.
- Approved writes: only `frontend/src/composables/quickHistorySafety.js`, `frontend/tests/quickHistorySafety.test.js`, `frontend/tests/component/QuickHistorySafety.spec.js`, plus this progress and executor artifacts.
- Final-state checks run into fresh `executor/reports/repair3/final-*` paths:
  - Unchanged A reproducer `final-a-reproducer.log`/`.exit` → original **0 (PASS)**.
  - Default `npm test` `final-npmtest.log`/`.exit` → original **exit 1**. node:test `1239/1239 pass, fail 0`. vitest: `73` files, `72 passed / 1 failed`; `1656 tests`, `1 failed | 1655 passed`. Failure: `Error: Test timed out in 5000ms` at `frontend/tests/component/DeferredResponseIdentityT5.spec.js:61` (a file OUTSIDE the exact3 approved paths, using the default 5000ms testTimeout). Cause NOT inferred; no self-fix, no rerun.
- Remaining final-state checks NOT RUN under STOP: frontend lint, build, read-only Prettier `--check` all11 paths, coverage. `final-*` artifacts exist only for the A reproducer and npm test. No source/test/doc/format writes after the failure; the run left no active process. Extra round3 budget spent; no fourth round. Earlier pre-final-block runs (node 1232, npm 1653, build, prettier all11) are historical, superseded by this final-state failure.
- RED (original, before helper change): `node --test tests/quickHistorySafety.test.js` → 7 failed on the new F7r3 block. All 27 embedded producer-oracle positives already accepted.
- GREEN: helper enforces finite capture/restore implication tables, exact `Math.max(limit-stored,0)` headrooms, both-unconfigured requirement, observed-count priority, coherent pairs.
- Two of my OWN newly added expectations were wrong and corrected (not oracle/old tests); fixtures with incoherent headrooms were corrected in-place (derivations only, assertions unchanged).
- Historical R2 artifacts remain under `executor/reports/repair2/`; they do NOT cover R3.

## R4 — F7 authorized exception (new sole B, Sonnet requested), 2026-12-12

- Scope: exactly `frontend/src/composables/quickHistorySafety.js`, `frontend/tests/quickHistorySafety.test.js`, `frontend/tests/component/QuickHistorySafety.spec.js`, plus this progress. HEAD `ef40884`; no commit/Git/lifecycle. Ordinary CLI artifacts under `~/.c6-h2-f7-evidence-3i6lisq9/B/` (fresh exclusive names, machine exits).
- Root cause per Fable ruling + read-only producer check (`design_quick_safety_service.py:216–242`): (1) `configuredShape` validated `scheduled_limit_bytes` with `isLimitOrNull` but only required `protection_limit_bytes !== null`, so a zero/non-positive protection limit passed (the T3 FAIL); (2) quota codes were one-way only, so ready/storage labels could stand in for an exhausted side.
- Minimal GREEN: apply `isLimitOrNull` to `protection_limit_bytes`; add exact equivalences `capture_admission === 'scheduled_limit' ⇔ scheduled_stored >= scheduled_limit` and `restore_admission === 'protection_limit' ⇔ protection_stored >= protection_limit`. Oracle/old controls untouched.
- Tests first, RED captured before helper change (actual original exits):
  - `B/red-diagnostic.log`/`.exit` → exit0 console reproduction: T3 zero protection limit, ready overrun, protection-full storage pair all returned `true` (holes confirmed).
  - `B/red-pure.log`/`.exit` → **exit 1**, 43 tests / 38 pass / 5 fail.
  - `B/red-mounted.log`/`.exit` → **exit 1**, 44 tests / 41 pass / 3 fail.
- GREEN after helper change (actual original exits):
  - `B/green-pure.log`/`.exit` → **exit 0**, 43/43 pass.
  - `B/green-mounted.log`/`.exit` → **exit 0**, 44/44 pass.
- Fixture corrections only (assertions unchanged): two mounted synthetic overrun views (F4 rerun usage 11 MB / F4r2 usage 110 MB) now carry the producer-consistent `capture_admission: 'scheduled_limit'`; without it they were demonstrably incoherent (stored ≥ limit but labeled ready).
- Added coverage: both zero limits with otherwise consistent codes (incl. exact T3 replica), equality/overrun at both sides with ready and matching storage pairs, explicit negative for the original ready overrun, and two mounted matching-positive-budget contradiction flows (unconfirmed, warning, no success, one guarded reread, single PUT).
- `npm run lint` → `B/lint.log`/`.exit` **exit 0**, 3185 warnings / 0 errors.
- Read-only formatting `npx prettier --check` on the three files: initial **exit 1** (2 test files); `prettier --write` restricted to those two allowed files (`B/prettier-write.*`), then `B/prettier-check-final.log`/`.exit` **exit 0**.
- Post-format reruns (fresh exclusive artifacts): `B/green-pure-postformat.*` exit0 43/43; `B/green-mounted-postformat.*` exit0 44/44.
- Scope check vs `before.json`: only the 3 allowed frontend files differ; `relay-state.md` and `system session.log` also differ but are A-owned updates, not touched by B. No full suite/coverage/browser/T4/A final checks performed here.
- State: quiescent; no active test/build process; no Open Questions.
