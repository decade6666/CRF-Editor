# C postreview round 7 progress

Task: `11-15-system-backup-recovery` (C slice), worktree `/home/decade/crf-editor-c8-exec`, branch `task/system-backup-recovery-exec`, HEAD `e32c4663fa4a67aa47ffec4a5641d6b1f20d679d`.

## Scope

- Sole product writer: `backend/src/services/system_recovery_service.py`.
- Owned tests: `backend/tests/test_system_recovery_switch.py` (60 tests: corrected two fixtures, added 20 tests incl. shared `_switched_case` helper; pre-existing 40).
- Docs: appended round7 evidence to `research/C-contract.md`; this file is the new round progress note.
- No private-oracle edits, no commits, no schema/API/public-format changes, no new modules/runners/deps.

## Changes

1. **Rollback companion provenance (all rollback states, pre/post previous-main restore).**
   - Added `_require_staged_companion_source_proof`, `_require_staged_companion_target_proof`, and `_precheck_rollback_companion_provenance` with three branch helpers; invoked at the top of `_restore_previous_resources` after path/regular checks and before `_prove_main_parked`/`_prove_target_active`/`_main_restore_state`/any rename/DB open.
   - Active→stage companion source moves require nonempty prior durable `restore_staged` intents for the matching `db-{suffix}-restore-staged` label whose expected identity equals the active companion's metadata identity, with no verified result and failed actual identity empty or equal. Stage-present/active-absent moves require matching prior intents with actual identity matching any non-intent result.
   - Existing recorded previous-companion restore/hash/journal checks are unchanged. `path_identity` is metadata (dev/ino/mode/size/mtime), not cryptographic content proof. Unproven moves refuse with integrity error before any movement; evidence is preserved.
2. **Terminal generation precedence.**
   - `_authoritative_terminal` now uses only the validated durable receipt projection generation, otherwise `None`; removed `current_trusted_snapshot(...).generation` and pre-fence `view.generation` substitutions.
   - `_terminal_outcome_after_publish` validates fallback via `_validated_fallback_generation` (64-hex string, not equal to pre-fence `view.generation`), raises integrity on projection/fallback conflict before publishing or any retry, else returns projection or known fallback.
3. **Owned fixture corrections (authorized).**
   - `test_bundle_rollback_parks_every_target_companion_suffix`: unexplained post-switch target companions now expect refusal and byte preservation (no parking/movement).
   - `test_rollback_intent_labels_stay_within_11_switch_plus_14_per_attempt_contract`: uses recorded pre-switch previous companions for healthy rollback, retaining all ≤11/14/39/64 bounds and subset assertions.

## TDD / verification evidence (`/tmp/crf-c8-exec-8J0sYD`)

- Pre-product RED private probes + env: `C-round7-red-01.log` — **2 failed, 5 passed, exit 1** (both current immutable postreview probes failed; 5 env guards passed).
- Pre-product owned switch file: `C-round7-owned-preproduct.log` — **9 failed, 51 passed, exit 1** (genuine REDs: corrected bundle fixture + unproven pre/post companion, self-attestation, provenance mismatch, and terminal-generation tests). Two replay tests adjusted to seed genuine pending intents then passed unchanged product (`C-round7-owned-red-characterization.log`, 2 passed, exit 0; characterization, not RED).
- Post-fix owned switch file: `C-round7-owned-green-01.log` — **60 passed, exit 0** (101.89s).
- Current private probes + env: `C-round7-green-02.log/.xml` — **7 passed, exit 0**.
- Final C-core (storage/protection/switch owned + 5 valid priority nodes + device + correction postreview + receipt/companion + history authority + current postreview probes + 5 env guards) after formatting: `C-round7-final-C-core.log/.xml/.json` — **111 passed, exit 0** (116.65s).
  - Focused coverage: four new modules **2942/3574 = 82.3167%** (0 excluded); service **1568/1936 = 80.9917%** (disclosed separately); five-module total 3240/3929 = 82.4637%; unchanged `design_revision_service.py` 298/355 = 83.9437%. No skips/xfails/timeouts/denominator surgery.
  - Previously missing service branches in the targeted corrective ranges are exercised (e.g. 1627–1644, 1654; 1866–1910 equivalents; 1988–2085 equivalents; 2695–2712 equivalents); remaining misses are mostly defensive error branches and untouched public orchestration paths.
- Regression scopes (post-edit): bridge/auth `C-round7-bridge-regressions.log/.xml` — **412 passed, exit 0**; C6 `C-round7-C6-regressions.log/.xml` — **154 passed, exit 0**; extra control `C-round7-extra-control.log/.xml` — **139 passed, exit 0**.
- Scoped checks: format `C-round7-format-final.log` — 7 files already formatted, exit 0; lint F `C-round7-lint-F-final.log` — all checks passed, exit 0; diff `C-round7-diff-check-final.log` — exit 0.
- Freeze: `C-round7-main-before.json` comparison confirms only service + switch test changed; all six private oracle hashes unchanged.

## Limits / seams

- Worker report only; main retains independent verification/acceptance and final integration global coverage non-decrease.
- No real WAL replay, OS crash, power-failure atomicity, production coordinator/API/UI wiring, or actual restore enablement claimed.
- Automatic convergence of unknown companions remains out of scope; conservative refusal preserves evidence for main/A2/B policy.
- No new external API/DTO/schema/format; no commit/push/merge.
