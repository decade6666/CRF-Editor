# C8 Activation-Safety Contract — Approved Invariants / Implementation In Progress

CURRENT: the human approved controlled-rollback A–F implementation and isolated synthetic verification; A1/B foundation accepted, C/D1 now implement their exclusive cores. These invariant bodies remain acceptance requirements, NOT a claim that activation/auth/recovery is already implemented or enabled. D1 core precedes B-owned generation binding and D2 central-token cutover; final actual startup recovery requires BOTH C and D plus A2/B-final. Current authority/limits/repair counts: execution-state.md. Historical planning note follows.

This is the detailed body referenced by design §9. It is plan-only, subject to independent re-review and later human approval. C7 technical acceptance remains FAIL. No token/credential/DB operation is performed by writing this contract.

## 1. Online Design Identity Transform (C owns implementation)

On target AND rollback activation, renew every activated project's design incarnation with a fresh unpredictable identity, and advance revision beyond every relevant pre-operation/attempted target value. Before the auth fence or any activation DML, C computes and durably journals TWO fixed activation plans, bound to request/source/protection/epoch identities: target plan and rollback plan. For target ID `i`, `r_target(i)=max(pre-operation-current(i), selected-target(i))+1`; for rollback ID `i`, `r_rollback(i)=max(pre-operation-current(i), r_target(i) when present)+1`. Missing baselines count as zero. A private recorded seed plus canonical per-ID revision map and digest fixes each direction's new incarnation; NEVER generate new identities/recompute max against a partially modified DB on retry. Validate int64 room for BOTH plans and ≤100000 states before fencing. Store bounded plan sidecars (≤16 MiB each) under the external journal, fsync/hash them and reference their exact digest, never unbounded receipt rows.

After the fence, apply the TARGET plan on the staged DB before it becomes active. Apply the ROLLBACK plan on the previous DB about to serve, before any rolled_back receipt/admission. In either direction, one SQLite transaction applies ALL recorded online identity values AND D's credential soft-revocation callback, then checks recorded state-map digest, all-credentials-revoked and business/history invariants before COMMIT. Bounded read/update batches are allowed inside this ONE transaction; there are no per-batch commits. Journal an activation intent before DML. Reapplying is idempotent SET-to-recorded-values, not another increment/rotation; a matching committed plan is verified/skipped. A crash exposes either the prior full transaction or the recorded complete transform, never an accepted mixed batch. The receipt records/verifies the fixed plan/post-transform logical-state digests; it does not falsely require byte-identical SQLite file representation.

The old generation is pristine only until rollback activation: moving it back and applying declared safety transforms intentionally changes its online/Agent bookkeeping. The immutable verified protection copy remains the original pre-operation evidence and selectable recovery source. Source/protection files are never rewritten to pretend transformed rollback is byte-faithful. Both target and rollback plans are validated before the fence so a failed target cannot leave an unplanned identity-overflow problem during recovery.

This prevents an old draft/reloaded session at coincident revision N from overwriting different restored content. Extend the §17 activation-primitive contract explicitly for C8; do not silently treat the existing C6-only caller as already approved. No Agent fingerprint/business/OID/free-text content is changed by this online metadata transform. Frozen archive provenance remains historical, not rewritten to the new online identity. Add exact collision and same-ID/different-incarnation race tests through actual API and frontend contexts after fresh login and after rollback.

## 2. Browser Authentication Generation (A/D own their exclusive files)

Once the C8 external generation is initialized, newly issued/refreshed JWTs include it and decode strictly requires the current verified generation. Existing missing-claim JWTs are invalidated at this upgrade; no generation-zero legacy exception. This one-time forced login is an explicit rollout consequence requiring human approval. Preserve sub/name/ver/expiry validation and token-scoped frontend late-response guards.

Keep `create_access_token(user_id, username, auth_version)` signature unchanged; resolve verified generation internally. Freeze generation at admitted identity boundaries, never mint a post-fence token from a pre-fence DB identity. Cache only a verified initialized generation under the lifecycle lock; anchor/control failure closes admission, never guesses a fresh epoch.

## 3. Agent Credential Transform (D owns implementation)

On every successful or rollback activation, soft-revoke all Agent credentials in the DB about to serve, preserving rows, IDs, completed operations/results/audit and FK history. Do not delete credentials, rewrite fingerprints/results or increment every user's backed-up auth_version as a substitute for epoch. This is a declared security transform, not byte-identical restoration. Fresh browser owner login can issue a new Agent credential under existing uniqueness rules; revoked names remain reserved, so use a new name rather than silently freeing them.

Apply revocation in the SAME activation transaction after a committed auth fence, even if no resource switch has begun or the attempted switch rolls back. `fence_committed`/a durable matching fence-prepare whose marker advanced ALWAYS selects the rollback class on interruption; it can never take `aborted_before_switch` or ordinary bootstrap. Both an in-process failure and restart use the recorded rollback plan and audit-only activation path before the rolled_back receipt. A true pre-fence refusal/abort leaves authentication unchanged and can reopen the proven old runtime without init_db/healing; after an interrupted pre-fence startup, validate/close the request in the recovery fence and use audit-only readiness for that boot. No admission until the activated generation's security transforms and readiness receipt verify.

## 4. External Control Identity

Auth issue/validate, C7 Principal/policy-preview/manual-worker/replay/retention identities and recovery review/status authorization bind the same external generation coherently. A owns the C7 adapters; D does not concurrently edit them. Scheduled provenance is not a real user authorization. Current C7 manifest/pairs `auth_version` fields remain historical v1 provenance, not an invitation to add an unsupported generation field or rewrite existing originals/metadata.

Detailed outcome reads require fresh current-admin authorization after readiness. There is no standalone status bearer or unauthenticated recovery-detail API. Safe generic `recovery_in_progress`/`recovery_blocked` codes do not identify users, sources, paths or private phases.

## 5. Invariants and Gates

- Verify B's REAL hermetic bootstrap/generation initialization before D's token tests; central issuer callers retain their signature. D owns the inspected manual jwt.encode tests in `backend/tests/test_auth.py`; B owns fixture initialization/isolation in conftest.
- Target and rollback activation both test old/current/backup JWT+Agent rejection, fresh target-admin login, preserved completed results and online revision-N collision refusal.
- Non-admin, revoked current actor and changed generation cannot preview/publish/confirm/replay a recovery. A same ID/name/auth_version restored later is not the old external authority.
- Preserve genuine401 versus maintenance503 and stale-response token guards; old editor input is unsent/isolated, never auto-submitted after a fresh login.
- Explicitly disclose that a fenced/rolled-back recovery logs out all users and revokes existing Agents permanently; rollback never decrements the external fence counter or restores old authorization.
- No automatic password reset, environment-secret rotation, cross-project owner bypass, new Agent tool or transport change is part of C8. Target-admin password proof uses actual candidate login eligibility and independent strict failure-rate limits, never bootstrap repair.

Business account/design/history content follows the selected source except for the stated online design identity/Agent activation transforms and routine SQLite representation. Exact source/protection originals stay immutable. Auth/online safety bookkeeping must not be mislabeled as byte-faithful whole-DB restoration.
