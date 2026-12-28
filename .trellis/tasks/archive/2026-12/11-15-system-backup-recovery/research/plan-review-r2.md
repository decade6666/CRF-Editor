# C8 R2 Re-review and Final Text Correction

## Independent R2 Result

Native read-only Plan fallback requested `fable`, handle `a133a34337b2752d9`. Returned one remaining blocker BG1; R1 B1/B2/B3/B4/B5 mechanisms were accepted within the stated limits, B6 was accepted only as an explicit HUMAN SCOPE DECISION. Reviewer said a text-only correction plus main's narrow check would make the plan CONDITIONAL GO for human discussion, never implementation/deployment permission. Main host metadata did not verify actual executing model identity; the worker-reported Fable5.2 prompt label remains self-report only.

R2 read the revised design/implementation, activation contract and R1 disposition, with narrow online-state/session searches. It did not re-review parent R18 or C7 Principal/provenance claims; main retained its earlier direct checks. It did not validate agy restriction proof. No runtime tests or product writes were performed.

## BG1 (blocking in the returned R2) and Main Correction

1. **Old generation integrity wording.** Rollback was required to revoke/rotate the DB it activates while design said the old generation always stayed intact. Corrected: old namespace generation remains pristine UNTIL rollback activation; its declared online/Agent safety DML intentionally changes it, while the separate verified protection remains immutable pre-operation evidence. Do not claim transformed rollback byte identity.
2. **Partial/multiple transformation attempts.** Fixed BOTH target and rollback plans before fencing/DML: private seed, canonical per-ID target values/revisions, bounded sidecars and durable digest. Target revision max(current,target)+1; rollback max(current,planned-target)+1, with int64/cap checks before fencing. Apply SET-to-recorded-values plus Agent revoke in ONE SQLite transaction; batches only within that transaction, no per-batch commits. Reapply is idempotent and verifies/skips matching plan digest, not fresh rotation/increment.
3. **Fence/no-switch ambiguity.** Any committed/marker-advanced matching fence, even before first rename intent, ALWAYS belongs to rollback activation/audit-only readiness. Only a proven pre-fence abort may reopen the unchanged old runtime without security changes. No interrupted recovery path calls ordinary init_db/healing.
4. **Matching verification.** Receipts verify recorded activation-plan/post-transform logical digests. F crash matrix now includes mid-batch at attempt1/2, each activation COMMIT boundary, and committed fence→first rename gap. Rollback readiness selects PREVIOUS-state admin path, not selected-target proof.

These changes are in `research/activation-safety-contract.md` §§1/3, `design.md` §§6–9, `implement.md` §3F. Main's narrow text checks/official task validation must be recorded separately from the independent verdict. No third independent review is claimed.

## Other R2 Clarifications Applied

- External marker contains installation UUID + immutable control UUID + fence counter, NOT a hash of mutable control.sqlite3. Entire VM/WSL/disk snapshot rollback of both trusted anchors is explicitly outside the trust boundary; no hardware monotonic guarantee.
- B's actual recovery/rollback startup wiring depends on BOTH C identity/storage and D revocation/admin-readiness interfaces, with B the sole main/database owner.
- At most one rollback attempt per process; a failed attempt1 remains `rollback_pending_restart` behind the generic blocked shell. Only an external restart may consume remaining attempt2. No immediate in-process retry, exit-induced loop or cross-boot counter reset.
- Target password-proof failure counters persist in external control across restart.
- Pre-fence safe abort resumes its proven runtime without bootstrap/healing; interrupted pre-fence startup uses audit-only readiness for that boot.
- F must deliver a READ-ONLY operator runbook for blocked states/evidence/what-not-to-change and requesting separately authorized repair. No reset/offline recovery tool is silently added.

## Human Discussion / Remaining Gates

At the R2 return, the meaningful unresolved product choice was whether parent R18 accepts a first release restricted to a functioning, protectable current installation plus read-only blocked-state runbook, or whether the plan must also include a separately reviewed offline/degraded-protection path for corrupt/unbootable/terminal-blocked state. The latter changes architecture/scope and needs further plan work, not automatic implementation authority.

Other approval items before any future implementation: Linux supported local filesystems/single process/no reload/per-namespace same-device siblings; whole-machine snapshot rollback exclusion; upgrade/global fenced logout and Agent revocation; target-admin password-proof privacy/rate limits; current/target H2 NULL-paused/max-reserve; two cross-boot rollback attempts/four retained pairs/no automatic cleanup; separate render-free selectable protection; formal synthetic credential/service/destructive test permission. C7 technical FAIL and prior repair stop remain untouched.

No C8 task start, implementation, real data/config/credential access, service start/stop, backup/restore, deletion, commit/merge/push or deployment occurred. Plan discussion readiness is not security/runtime/production acceptance.

## Main Narrow Check / Human Scope Resolution

Main ran 11 document-only assertions covering fixed target/rollback plans, single-transaction idempotence, immutable protection evidence, fence/no-switch classification, B→C/D wiring, cross-boot/no-immediate-retry budget, immutable marker identity, persistent proof counters, matching crash matrix, mandatory runbook and explicit parent-scope decision. All passed; original command exit0. C8 and parent official context validation both passed; tracked `git diff --check` passed. Large source-spec injection warnings remain and require original-section reads. No product/runtime/coverage tests were run; no third independent final-version audit is claimed.

The formal human answer on 2026-12-16 was **受控回档首版（推荐）**: accept functioning/protectable-current-state first release plus read-only operator runbook, defer corrupt/unbootable/terminal-blocked offline/degraded recovery. H1 is now RESOLVED and must not be asked again. This settles the product-envelope choice only; remaining Gate0 behavior/model/test permissions, C7 technical prerequisite closure and explicit implementation approval remain pending. Deliver the plan and stop; no automatic implementation or new C7 repair.
