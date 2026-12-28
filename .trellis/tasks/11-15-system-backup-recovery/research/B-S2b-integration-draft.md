# B-S2b Integration Draft — NOT Frozen / NOT Dispatched

## Gate / authority

S2a first bounded R1 active; S2b product writer MUST wait for S2a acceptance. This draft is a source-grounded successor outline, not permission to widen the original B goal or change human choices. Human Q3/Q4 remain mandatory. No new task/worktree/Git/startup/live/config/settings/deps/cleanup or external transfer.

## Intended sole-writer files

- `backend/src/services/system_maintenance.py`: proof additions, capture integration, small independently named audited verifier/helpers; narrow staged-history refusal before zero/nonzero dispatch. Existing zero-artifact serving protocol otherwise identical.
- NEW `backend/tests/test_system_recovery_lifecycle_audited_reopen.py`.

All original tests/helpers, S2a baseline implementation, generation/I1/I2/I3/control/service/bootstrap/database/auth/schema/DTOs read-only. New private fields/helpers are implementation details, no new public API or readiness bool. Exact shape/AST boundary must be frozen in the final reviewed plan.

## Main-confirmed integration facts

- `drain_for_maintenance` already computes absolute monotonic deadline, closes ordinary gates, awaits adapters/owned work, then awaits `quiesce_engine_for_maintenance`; `_capture_drain_proof` follows. Thread/call timeout is not proof of worker termination. New baseline stays synchronous and cooperatively bound to the remaining deadline; no unjoined hash thread.
- `register_protection_intent` atomically adds `protection_started`; `complete_protection` atomically transitions to `protection_verified` and adds that event. Thus a legitimate nonzero audit needs an exact approved history, not the zero path's single new abort event.
- `abort_before_switch` writes tentative receipt, transitions terminal, then tries authoritative marking. Receipt SHA None normally means a tentative file exists. Public control transition is the correct intent-only fixture when no discoverable manifest exists.
- `_quiescence_probe_locked(True,None)` masks coordinator-family children/workers as well as root; new audit must reject those children/workers too. `reopen_engine_after_abort` checks engine/checkouts but not raw-family handles; new audit must check raw-family handles with all its own descriptors closed.
- New audited path requires the same attached verified process-lock object from eligible drain through reopen, not a lock attached/replaced only afterwards. Legacy lock-less zero cases remain except Q4 staging refusal.

## Proposed proof fields (settle exact type/names in final plan)

Append defaults to `_DrainProof` for backward/internal compatibility: audited baseline (`_LiveBaseline | None`), original lexical four-root binding, actual lifecycle-lock object, captured bounded immutable active journal prefixes. Keep original fields intact. Candidate = existing active pre-fence owner, proper in-progress status, attached verified lock, controller registration/identity valid. No-lock/no-active-owner proof remains eligible only for legacy zero route; never silently downgrade a baseline capture error to None for a candidate.

At capture retain original zero-TOTAL/initialized/no-pending checks and bounded request/journal validation. Pass the original drain deadline to baseline. Capture full journal entries from the already fetched pages, not just totals; preserve original totals for legacy path. Baseline/config/lock must be bounded by repeated snapshot/control observations and lock checks; any drift/error is existing state_refused with gates shut. Do not persist baseline, roots or payload.

## Proposed reopening order

1. Retain outer condition lock/PID/proof identity/gate/_reopening guards and existing return protocol. Add Q4 refusal for relevant active request's recorded or current staged history BEFORE artifact-count dispatch. This includes already-staged-at-drain → abort-only suffix → zero files; do not leave a permanent zero-path exception.
2. Zero artifacts: original checks/phase+journal-suffix behavior stay otherwise unchanged. No I1/I2/I3/baseline/receipt audit calls merely for zero path. Q4 guard can use captured prefix and existing journal observations; exact placement needs review.
3. Nonzero: enter ONLY for legacy installed-branch BLOCKED_ARTIFACTS; require valid audited eligibility, same lock/config/controller/proof, status in-progress on proof, no live child/worker (including coordinator family), no unexplained raw DB-family handles. No audit failure→legacy fallback.
4. S1 binding must be AUDIT_ANCHORS_BOUND with exact proof snapshot, positive count, no pending/active request and marker/control/DB present. I1 inventory complete/zero unknown; require only canonical protection entries in fixed four roles; reject stage/old/temp/newline alias/companions/unsafe type/link/owner. Compare repeated I1 observations, not just counts; settle any direct-count alias semantics explicitly.
5. I3 one-transaction metadata bundle snapshot equals proof, registry present, exact bounded pages/fences, every referenced fence evidence None; no prepared generation (I3 refuses). Conservative one active proof owner, one matching artifact/pair; no old-terminal owner supplying leftovers, no other rows. Artifact installation/control/pre-counter/pre-generation EXACTLY proof, not merely historical ≤.
6. I2 projection complete/no reasons, all projected entry/artifact/pair classifications owned_incomplete only, exact singleton intent_unfenced or verified_incomplete consistent with intent/verified row and incomplete pair. Zero unknown or metadata_verified_retained anywhere. Resolve entries through protection_id→row→request/pair; pair projection protection_id can be None. Exact totals/no unbound extras; explicit pre-fence evidence check despite I2 labels.
7. Current request page/status/history: normal status; complete unchanged ID set/total, prior terminal phases unchanged; sole former nonterminal now aborted_before_switch phase+outcome, same generation/no rollback attempts. Full bounded journal sequential1..total, correct request IDs, captured prefix identical. Exact sequence for audited owner: accepted, admission_closed, quiescent, protection_started, [protection_verified iff artifact verified], aborted_before_switch. Drain cut may be any legitimate prefix; no duplicate informational/plan/fence/staging event. Reject staged_verified even if no stage artifact remains.
8. Optional receipt read-only, never publication/repair: `<backup_root>/recovery/receipts/<request>-aborted.json`. Only genuine absent is allowed; present must be private trusted bounded regular single-link no-follow, canonical JSON exact schema (`_receipt_document`), matching request/protection/manifest/proof generation/outcome/direction, nullable binding/plan/state/rollback fields, valid bounded UTC timestamp, authority-phase pair either authoritative+aborted or tentative+actual final pre-abort phase. Intent row with no registered manifest cannot corroborate a non-null manifest claim: fail closed. No service `read_authoritative_receipt` (does not support abort); no creating `sidecar_directory`.
9. Compare new live baseline with drain baseline. Repeat status/request/journal + coherent I3, receipt observation, I1, S1 and require identical values; no need reproject identical inputs. Repeat config/lock/proof/quiescence/raw handles after own descriptors close. Existing `reopen_engine_after_abort`, post-invalidated check, one epoch increment, admission/gate open, proof consume follow ONLY on success. Exceptions become MaintenanceStateError with no new public leak; gates/epoch remain unchanged on refusal.

## Required real/synthetic evidence

- Intent-only protection leftover (public register intent, canonical protection-id sibling, public abort transition) succeeds.
- Real synthetic WAL-mode DB + actual SystemRecoveryService.create_pre_protection then abort without staging succeeds, including authoritative, tentative with receipt SHA None (fault only authoritative marking), and genuinely absent receipt variants. Prove hash equality, no bootstrap/migrations/healing, no file/receipt/registry edits, lazy engine reopen/epoch+1 once. No target set needed before staging.
- Negative unknown/extra/symlink/hardlink/FIFO/marker-temp/stage/old/companion/role gaps, snapshot/control/I1 drift including second pass, foreign old-terminal owner, active/committed/prepared fence, >100 history, extra events, staged abort incl all-zero at drain, malformed/noncanonical/oversize/mismatched receipt, live DB bytes/inode/managed mutations, unsafe family, active coordinator child/raw handle, replaced/missing lock, proof invalidation, capture deadline/error.
- Re-drain with retained artifacts stays refused; startup unmodified/blocked. Existing zero tests unchanged except explicit new Q4 regression; no new audit calls on zero route.

Final plan must reconcile exact proof field names, count semantics, repeated-observation order, receipt schema validation and deadlines against current accepted source, then get fresh read-only plan review before one writer. No blanket code generation from this outline.
