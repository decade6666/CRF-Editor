# A2b P3 — creating a restore review, then enabling protection sources

**Reviewed and amended 2026-12-24. [P3a accepted](A2b-P3a-main-gate.md); [P3b accepted](A2b-P3b-main-gate.md).** Parent: [A2b plan](A2b-protection-source-plan.md). Builds on [P1](A2b-P1-main-gate.md) and the [P2 contract](A2b-P2-content-contract.md). Review by requested Fable: GO with amendments, no tests run; main adopted all of them.

## Why

`publish_review` needs an administrator proof and creates the pin. No product code opens the selected source, checks the backup-era password on it and publishes the review. This is missing for full_set too. HTTP routes stay in stage E; `control.accept_request` is already atomic and needs no service code here.

## P3a — one internal method

Files: `backend/src/services/system_recovery_service.py`, `_validate_actor` in `system_recovery_control.py`, new `backend/tests/test_system_recovery_review_creation.py`. `TARGET_KINDS` unchanged. `create_review` makes no file-changing call itself (the mutation inventory test pins this).

`SystemRecoveryService.create_review(actor, *, target_kind, target_id, expected_manifest_sha256, compatibility_digest, contract_digest, admin_username, admin_password) -> ReviewCreation`. Frozen `ReviewCreation` holds `publication: ReviewPublication` and `preview: PreviewResult`. Both digests stay inputs; E computes them on the server from facts known before the call.

Order:
1. `_require_ready()`: BLOCKED 409.
2. Control's module-level `_validate_actor(actor)`, then `_validate_target_fields(...)` with all five target arguments: INVALID_INPUT 400. The service does not import or read `TARGET_KINDS`.
3. `admin_username` and `admin_password` are exact `str`, the stripped username is not empty and can be encoded as UTF-8, the password is 1 to `PROOF_MAX_PASSWORD_BYTES` UTF-8 bytes. Otherwise `RecoveryAuthError(RECOVERY_AUTH_PROOF_INPUT_INVALID)`, raised outside any `except` block, because a chained `UnicodeEncodeError` holds the whole password. No attempt is counted.
4. Take a module-level lock without waiting; if held, BUSY 409. Release it in `finally`, after the source is closed. (Design: one preview per installation.)
5. `guard = self._guard("preflight")`, `guard.check()`. Use this guard's deadline, stop and clock for every later call.
6. `snapshot = self._session.provider.snapshot()`; its errors pass through. `actor.generation != snapshot.generation`: GENERATION_MISMATCH 409.
7. `self._control.maintenance_status()` is not `normal`: BUSY 409.
8. `_require_current_admin(actor)`.
9. `self._control.check_proof_allowed(actor.user_id)`: PROOF_LIMIT 429. Without it a rate-limited administrator still triggers full hashing.
10. `resolve_review_source(...)` with this snapshot.
11. `preview_recovery_source(..., source=source, inspect=callback)`. The callback calls `verify_target_admin_proof` with a context built only from this call's actor, snapshot and selector, and `self._config.admin.username`, and keeps the proof in a local closure.
12. `guard.check()`, `_require_current_admin(actor)` again, then `publish_review(...)` with the same local values while the source is open.
13. Close the source in `finally`.

Rules:
- `_require_current_admin(actor)` opens `config.db_path` read-only through an escaped URI and reads the row for `actor.user_id`. Username and `auth_version` must match and `is_admin` must be true; otherwise STALE_STATE 409. An unreadable database is STORAGE_INVALID 500.
- `_validate_actor` requires `type(actor) is RecoveryActor` and exact `str` for username and generation.
- `preview_recovery_source` must always run before publication: it is what refuses a full_set from another installation.
- A proof carries no actor or source. The binding exists only because one call uses the same local values.
- Wrong password, unknown user, non-administrator, unusable hash: `RECOVERY_AUTH_PROOF_DENIED`, one failed attempt, no review, no pin.
- Other `RecoveryAuthError` and `SystemRecoveryError` results pass through unchanged. If reading the account, or recording or releasing the attempt, fails, the reservation stays counted.
- Before publication: generation changed is GENERATION_MISMATCH 409, or INTEGRITY_FAILED 422 when `load_protection` notices it first; source no longer eligible is NOT_FOUND 404; cancel or deadline at a guard is INTEGRITY_FAILED 409.
- If the publication commit is uncertain (OUTCOME_UNKNOWN 500), or closing the source fails after publication, a review may exist whose token was never returned. The actor's next review replaces it, or it expires after 10 minutes.
- The password is never stored, logged, placed in an exception or returned. The review token stays out of `repr`.

Tests: real sealed set and real captured protection; an administrator whose hash comes from `auth_service.hash_password`, written to the source database before sealing or capture; a bound authentication context. `write_sealed_full_set` adds its own pin: delete all pins for the set before calling `create_review`, and call `admit_registered_full_set`. Service clocks are monotonic and control clocks are wall time; do not share one fake clock.
- Correct proof publishes a review for full_set, and for protection with both `TARGET_KINDS` names patched; pin key, proof fields and preview match the source.
- Each denial: exact error, one failed attempt, no review, no pin, scratch empty, lease free.
- Disabled kind (both names patched to `frozenset({"full_set"})`), non-exact actor or kind, bad digest, bad password input: refused with no file opened and no attempt recorded.
- Second concurrent call, active restore, exhausted attempts: refused before any file is opened.
- Administrator demoted, or `auth_version` changed, before start and between proof and publication: nothing published. Same for a generation change and a lost source.
- full_set cleanup is refused while the source is open and after publication.
- A new review replaces the actor's old one only after its own proof succeeds.
- The password appears in no control row, log record, exception text or chain, or result `repr`.
- Cancel and deadline.

## P3b — enabling protection as a source

Files: the `TARGET_KINDS` line in `system_recovery_types.py`, new `backend/tests/test_system_recovery_protection_source_restore.py`, two existing tests (below).

- Write the end-to-end tests first, using `create_review` for both restores and patching no `TARGET_KINDS` (except in the two refusal tests below). Before the enum change they must fail at the second `create_review` with INVALID_INPUT 400.
- Success: restore a full set, then the protection made by that restore. Every table equals its state before the first restore, except `project_design_state`, which equals the second target plan, and `agent_credential.revoked`, which is 1 everywhere. Referenced Logos, organization Logos and history originals are byte-identical. Unreferenced files are not restored. If another table differs, stop and report it rather than widening the exception.
- Rollback, in its own installation: fail a rename during the second restore only. The outcome is `rolled_back` without patching the process id. Files equal the state just before the second restore; `project_design_state` equals the rollback plan; all credentials are revoked.
- The actor of the second restore must exist in the database activated by the first.
- Before the enum change, with both names patched: `create_review` on a protection refuses a generation change and a lost source between proof and publication; nothing is published.
- Then set the line to `frozenset({"full_set", "protection"})`. The new file asserts that exact default.

**Changed existing tests.** Both exact changes were confirmed by the reviewer; no other existing test may change.

1. `test_should_refuse_protection_when_target_kinds_unpatched` is renamed `test_should_refuse_protection_while_kind_is_disabled` and sets the disabled value explicitly right after `_initialized`. Every assertion stays.
2. By main, together with the enum change, in `test_system_recovery_review_creation.py`: `test_should_keep_protection_kind_disabled_and_not_import_target_kinds` becomes `test_should_not_import_target_kinds`. The old default assertion is removed because the new P3b file asserts the new default; the `hasattr` assertion stays, and the section comment above it is reworded.

Enabling the kind leaves restore unreachable: no route or product caller constructs the service before B-final and E.

## Authentication after a restore

A restore changes the generation, and an existing authentication binding does not follow it. Tests use `registered_binding` from `tests/test_system_recovery_auth_helpers.py`: leave the first binding before `apply_recovery` or any fence, then set `session.snapshot = session.provider.snapshot()` and register a new one. Test-only, in place of the B-final rebind.

**Limit:** until B-final adds that rebind, the product cannot create any review after a restore, even in the same process.

## Recorded for later stages

- **B-final exit condition:** complete a restore, restart normally, create a review for its protection, run a real drain, restore it, restart again. Today one completed restore leaves retained files, and those files block the next application start (`inspection_blocked`, reproduced by main) and also the real drain (`system_maintenance.py:738`). Do not expose restore before this passes. Every protection restore meets this block.
- B-final: also test a crash and restart during a restore whose target is a protection.
- B-final: the readiness context's `source_identity` is the hash of the new pre-restore protection, not of the selected source.
- Later tests: rollback after all resources were switched; restoring a protection made by a rolled-back restore; a second rollback in one process; the four-pair limit with a protection target; different project sets; WAL files present.
- E: recheck the current administrator at acceptance (design, review paragraph).
- E or B-final: a restore can be accepted while another administrator's preview is still running, because the preview is not registered as owned work. The resulting review cannot be accepted while that restore is active or after its generation fence. If that restore is aborted before the fence, the review stays valid until it expires; live data was not switched, and acceptance rechecks generation, source and pin. Not traced: the preview's second read of the live database could coincide with the file switch. Drain or exclude running previews before a switch.
- E: error mapping must also cover `RECOVERY_AUTH_GENERATION_CHANGED`, UNSUPPORTED 422 for a set already unusable when opened, and INTEGRITY_FAILED 422 when the generation marker and control disagree.
- E: do not retain exceptions from this call or use a handler that prints local variables; traceback frames hold the password.
- Other recovery code still builds SQLite URIs without escaping (service `_read_design_states` and `_unrevoked_credentials`, three places in verify, one in protection, `system_backup_inventory.py:271`, `system_backup_service.py:159, 220, 578`). A data path containing `#`, `?` or `%` can select the wrong file. The app's own engine URL (`database.py:93`) is also unescaped; per the reviewer SQLAlchemy cuts it at `?`, so with such a path the app and this check could read different files (not run). Decide before release.
- Before E: tests for `create_review` when the publication commit is uncertain (OUTCOME_UNKNOWN), and when `source.close()` fails after publication.
- E or B-final: previews must also be mutually exclusive with a full backup. Control has no public read of the backup owner; acceptance already refuses while a backup runs.
- E or release notes: once a protection request is stored, code with the kind disabled cannot read its source authority (STORAGE_INVALID 500). Consider this before any downgrade.
- Scratch removal is best effort. A failed removal leaves a private database copy with password hashes; decide in E whether that must block publication.
