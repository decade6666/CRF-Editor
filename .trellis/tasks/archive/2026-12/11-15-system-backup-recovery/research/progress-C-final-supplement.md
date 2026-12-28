# C Final Supplement Round 6 — Progress

Date: 2026-12-18. Worktree `/home/decade/crf-editor-c8-exec`, branch `task/system-backup-recovery-exec`, HEAD `e32c4663fa4a67aa47ffec4a5641d6b1f20d679d`. Sole C product writer scope: three existing recovery service modules plus three existing owned tests; docs updated: `research/C-contract.md` and this file. No Git commit/push/merge, no new module/schema/version, no actual restore enablement, no production/live data changes.

## Implemented invariants

1. **Historical provenance vs independently loaded current authority**
   - `system_recovery_protection._read_trusted_anchor`/`current_trusted_snapshot` independently read control + marker and require present/initialized anchors, valid hex ids, marker counter == active counter, and valid prepared-generation coherence. Marker-still-active prepared state uses coherent active identity without healing/resetting anchors; marker advanced to prepared counter refuses coherence.
   - `load_protection` requires the caller snapshot to equal the independently loaded trusted snapshot, requires manifest configured/installation/control identity match, refuses future counter, equal-counter wrong generation, historical same-generation duplicate, and foreign/inconsistent anchors; preserves genuinely older history after a real later fence and never rewrites provenance bytes. Artifact verification propagates guard.
   - Service `_protection_for_request`, `verify_protection_manifest`, `read_request_protection_metadata` (read-only bounded no-follow scan with no directory creation) enforce fresh trusted authority. Test covers fabricated/future caller snapshots and real prepared/marker transitions.

2. **Guard continuity from preview through source resolution**
   - `system_recovery_verify.resolve_source` builds/passes guard into `_full_set_source` and `load_protection`; `_full_set_source` checks around catalog iteration, before/after C7 `open_package`, and per manifest entry. C7's internal sealed-member hashing remains unowned/uncancellable and is documented as a dependency.
   - `ensure_source_compatible` accepts/propagates deadline/stop/clock and checks guard before runtime fingerprint; `preview_recovery_source` passes guard into resolution/compatibility and removes owned scratch in `finally` even on cancellation. Tests cover stop before nested artifact hash, stop during nested hashing, custom clock/deadline expiry, and scratch cleanup.

3. **Full DB companion-bundle rollback**
   - `_restore_previous_resources` inspects active main plus all three `-wal`/`-shm`/`-journal` paths using regular/no-follow identity checks before restoring previous main. Proven target artifacts are journaled into free staged slots or unknown/ambiguous/colliding states refuse before old DB open; no overwrite/delete; no target sidecar remains beside restored previous main.
   - Rename-before-result reconciliation verifies target/active identities against durable intents, allows a later permitted attempt after an immutable failed same-attempt record, and reconciles pending restore/park evidence. Attempt lookup errors propagate (no silent attempt 0 fallback); rollback paths pass explicit durable attempt number; existing max 11 switch + 2×14 rollback = 39 intent contract verified by test.
   - `_verify_previous_dirs` verifies all suffixes and allows changed/missing/extra companions only when active DB is proven at the fixed rollback transform (and zero unrevoked credentials), not a blanket lineage rollback exemption.

4. **Terminal publication recovery**
   - Once authoritative control is terminal `completed`/`rolled_back`, `_finalize_target`/`_rollback_after_fence`/abort paths attempt authoritative receipt publication best-effort and never roll back or repeat activation on publication/read fault; terminal `RecoveryOutcome` may truthfully return `receipt_sha256=None`.
   - `_validated_terminal_receipt` is read-only and accepts authoritative+terminal or tentative+exact predecessor only after exact 14-key receipt validation, fresh anchors with no prepared fence, read-only protection metadata/pre-generation binding, recomputed activation binding, fresh plan descriptors + read-only sidecars, plan/state/generation/protection/manifest/retained-active-pair consistency, and actual contiguous rollback attempts. It projects authoritative terminal fields preserving `created_at` and returns its canonical SHA without writing.
   - `read_authoritative_receipt` returns `None` for nonterminal/abort requests, never silently publishes/repairs files, and rejects mutated/missing/extra/stale-phase/mismatched evidence. Receipt self-hash is treated as byte integrity only, not independent authority. Old post-fence terminal receipts after a later fence remain refused as an explicit A2 blocker.

5. **Receipt semantic binding**
   - Exact 14 fields (`format`, `outcome`, `direction`, `request_id`, `protection_id`, `manifest_sha256`, `binding_digest`, `plan_sha256`, `state_digest`, `generation`, `control_phase`, `rollback_attempt`, `authority`, `created_at`) with type/bounds/canonical checks; independent binding to A plan records/sidecars/state digest/retained pair/attempts/protection/generation. Optional reader filters run only after validation; no bypass filter.
   - Tentative-to-authoritative marking preserves matching tentative `created_at`; exact canonical projection SHA matches successful publication. Rollback attempt/publication faults and stale attempts tested; missing attempts fail closed.

## Files changed

- `backend/src/services/system_recovery_protection.py` — independent current anchor validation, strict snapshot/provenance checks, readonly request metadata lookup, guard propagation, exports.
- `backend/src/services/system_recovery_verify.py` — preview/source/guard continuity, nested hash checks, cleanup, compatibility guard.
- `backend/src/services/system_recovery_service.py` — readonly sidecars, strict plan/descriptor/sidecar binding, validated terminal receipt projection/best-effort publication, rollback companion-bundle proof/refusal/reconciliation, resume hardening, attempt error propagation.
- `backend/tests/test_system_recovery_protection.py` — new owned future-caller, prepared/anchor transition, and preview guard/nested hash/cleanup tests.
- `backend/tests/test_system_recovery_switch.py` — new owned service receipt/plan/resume/rollback companion/attempt/intent-count/no-lineage-exemption tests.
- `research/C-contract.md` — updated contract semantics, intent count, receipt authority/projection/publication, A2 blocker, limits/evidence.
- `research/progress-C-final-supplement.md` — this progress record.
- Unchanged: `system_recovery_storage.py`, `design_revision_service.py`, `recovery_storage_helpers.py`, `test_system_recovery_storage.py`, all non-owned source/probe/task paths.

## Verification evidence (final source except where noted)

All logs/JUnit are under `/tmp/crf-c8-exec-8J0sYD` with `C-final-supplement-*` names.

- **Pre-edit RED (main immutable oracles)**: `test_C_correction_postreview_repros.py` + `test_C_correction_receipt_companion_repros.py` → original exit 1, `5 failed, 5 passed` (the 5 passes are environment guards), log `C-final-supplement-red5-01.log`, JUnit `C-final-supplement-red5.xml`. After repair final run exit 0, `5 passed in 4.20s` (`C-final-supplement-five-red-oracles.log/.xml`).
- **Original protective fixtures**: the old priority node `test_should_allow_old_protection_for_same_installation_after_later_generation` is superseded/not applicable (fabricated future caller snapshot without real authority advance; original file unmodified). Remaining six node IDs unchanged passed: five priority node IDs `5 passed in 2.69s` (`C-final-supplement-main-five.log/.xml`) and device node ID `1 passed in 0.78s` (`C-final-supplement-main-device.log/.xml`). Main replacement `test_C_final_supplement_history_authority.py` passed pre-fix as regression `6 passed` with environment guards (`C-final-supplement-history-authority-before.xml`) and final inside focused run; SHA-256 matches `C-final-supplement-oracle-addendum.json`.
- **Owned C tests**: final focused run via `/tmp/crf-a1-pytest.sh` exit 0, `76 passed, 1 warning in 59.25s` (70 owned + 1 history regression + 5 env guards; `C-final-supplement-acceptance-C-core.log/.xml`). Pre-format owned-only run 70 passed (`C-final-supplement-owned-full-01.log`). New-test debug iteration had 13 passed/2 failed due to stale provider cache in test assertion and SQLite-created sidecar expectation; both fixed within owned tests, then 15/15 passed (`C-final-supplement-newtests-debug2.log`) and full owned 70 passed. TDD deviation: 15 new owned tests were not RED-first against unchanged product; the 5 main RED probes were recorded before product edits. No skips/xfails/exclusions.
- **Focused coverage**: JSON `C-final-supplement-acceptance-coverage.json`, total 3078/3833 lines = 80.3026% (display 80%), excluded_lines 0; `design_revision_service.py` 83.94%, `system_recovery_protection.py` 86.42%, `system_recovery_service.py` 76.41%, `system_recovery_storage.py` 83.82%, `system_recovery_verify.py` 81.09%. No global non-decrease claim; no invented floor.
- **Affected regressions** (final source after formatting): bridge/auth 412 passed (`C-final-supplement-acceptance-bridge-regressions.log/.xml`, exit 0); C6 154 passed (`C-final-supplement-acceptance-C6-regressions.log/.xml`, exit 0); extra control/generation 139 passed (`C-final-supplement-acceptance-extra-control.log/.xml`, exit 0).
- **Scoped format/lint/diff**: `ruff format --check` on 9 owned paths → `9 files already formatted`, exit 0 (`C-final-supplement-format.log`); `ruff check --select F` → `All checks passed!`, exit 0 (`C-final-supplement-lint-F.log`); `git diff --check` → exit 0 (`C-final-supplement-diff-check.log`).
- **Freeze/boundary**: against `C-final-supplement-main-before.json`, only 5 owned files changed; storage/design_revision/helpers unchanged; 4 frozen probes hashes unchanged; new history hash unchanged from addendum. No product changes outside owned slice; docs only allowed paths.

## Open seams / limits (not fixed in this round)

- **A2 blocker**: historical terminal receipts after a later generation fence cannot be independently proven with current A anchors (`active_counter == pre+1` only proves immediate transition). Refused fail-closed; needs request-bound fence counter/generation or immutable generation history from A2. No fabricated substitution/private control writes/waiver.
- **C7 dependency**: C7 `open_package` internal sealed-member hashing is unowned and not cancellable; C checks guard around it and per-entry. Remains an enablement blocker for strict bounded time.
- **Deadline policy lead**: shared target stop/overall budget may be consumed before rollback work; documented fail-closed availability lead, no deadline policy change in this round.
- **Abort reader**: `read_authoritative_receipt` remains `None` for `aborted_before_switch` and nonterminal phases; no silent publication/repair by readers.
- No actual production coordinator/B-final/D adapter/C7 admission integration, no real restore enablement, no real process/OS restart/OOM/production-scale/browser/multi-process proof; synthetic hermetic only. No commit/push/merge performed.
