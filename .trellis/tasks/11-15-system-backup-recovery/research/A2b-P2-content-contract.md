# A2b P2 — reading a retained protection as a restore source

**Reviewed and amended 2026-12-24. Dispatch only after P1 is accepted.** Parent: [A2b plan](A2b-protection-source-plan.md). Review by requested Fable: GO with amendments, no tests run. Main adopted all of them; the draft's second manifest read, path check and repeated identity checks are dropped as redundant.

## Scope

- `backend/src/services/system_recovery_verify.py`
- new `backend/tests/test_system_recovery_protection_source_content.py`

Nothing else changes, including every existing test. `TARGET_KINDS` stays unchanged, so nothing becomes reachable. Start from the accepted P1 `system_recovery_control.py`.

Existing tests pin these:
- `_open_full_set_package` is called with four positional arguments.
- `resolve_request_source` makes exactly two control reads around one open and uses neither `verify.probe_control` nor `ControlStore`.
- No new file-mutating call may appear in any other function of `system_recovery_verify.py`.

## Existing facts

- `load_protection` checks the manifest hash, installation and control identity, and that counter and generation do not contradict the current anchors. It rehashes every file and builds paths from the layout. It does not check which request produced the copy.
- Control requires `protection_id == derive_protection_id(request_id, installation, control, generation, counter)` for every registry row. Recomputing the id from the manifest provenance therefore binds all of these.
- A protection holds no lease (`close` does nothing). A full_set holds a process-local shared read lease until closed.
- `_full_set_source` requires an existing pin. A review has none until `publish_review`.

## Changes

1. **Receipt shape.** `_valid_authority_receipt_shape` accepts `full_set` with `protection_binding is None`, or `protection` with an exact `ProtectionSourceBinding`: exact `str`/`int` before value operations, hex lengths 32/32/64, `0 <= pre_counter < snapshot.counter`. Otherwise INTEGRITY_FAILED 422.

2. **`resolve_request_source`.** full_set is unchanged. For protection, import `load_protection` inside the function (existing pattern) and call it with the receipt's id and hash, `snapshot`, and the guard's deadline, stop and clock. Its errors pass through. Then `_require_protection_producer(source, authority.protection_binding.producer_request_id)`.
   - `_require_protection_producer(source, producer_request_id)`: `derive_protection_id(...)`, with installation, control, generation and counter from `source.provenance`, must equal `source.source_id`; otherwise INTEGRITY_FAILED 422.
   - Order: first control read, guard, load, producer check, guard, second control read, backup-root check, guard. Any failure after the load calls `source.close()` and re-raises. The `sets/<id>` directory and path checks apply to full_set only.

3. **`resolve_review_source(config, *, control, target_kind, target_id, expected_manifest_sha256, snapshot, deadline=None, stop=None, clock=None) -> VerifiedSource`**, for use before a pin exists:
   1. `guard.check()`.
   2. Exact `str` kind, id and hash, valid hex, exact valid `GenerationSnapshot`; otherwise INTEGRITY_FAILED 422. A kind other than the two literals is UNSUPPORTED 422. `TARGET_KINDS` is not consulted.
   3. `current_trusted_snapshot(config, guard)` equals `snapshot`; otherwise GENERATION_MISMATCH 409. Its own errors pass through.
   4. protection only: one entry of `control.list_protection_sources()` has this id and hash; otherwise NOT_FOUND 404. Its own errors pass through.
   5. full_set: `_full_set_source(..., guard=guard, require_pin=False)`; `require_pin` is keyword-only and defaults to `True`; `control` is not used. protection: `load_protection`, then `_require_protection_producer` with the listed producer.
   6. Repeat 3 and 4, then `guard.check()`. Any failure after content is open calls `source.close()` and re-raises.

   The caller keeps the source open until `publish_review` returns. That call is the authoritative eligibility check.

4. **`preview_recovery_source(..., inspect: Callable[[sqlite3.Connection], None] | None = None)`**, last keyword. After `verify_candidate_database` succeeds: when `inspect` is given, the re-hashed copy must equal the source hash and size, otherwise INTEGRITY_FAILED 422 (added after review); `guard.check()`, open the private copy with `file:...?mode=ro`, no authorizer, call `inspect(connection)` once, close the connection in `finally` before the scratch directory is removed. Failure to open is INTEGRITY_FAILED 422. A callback exception propagates unchanged, including `RecoveryAuthError`. The return value is ignored. `PreviewResult` is unchanged. Keep `mkdtemp` and `rmtree` directly in this function; removal stays best effort. Without `inspect`, behaviour is unchanged.

## Tests

Use existing helper modules only. Patch `system_recovery_control.TARGET_KINDS` for control calls and `system_recovery_types.TARGET_KINDS` only where auth runs. Build producers with real captured files (`create_pre_protection`) and real control calls, fencing through the session's provider. Every refusal asserts exact code and status beside a positive control in the same test.

- A protection request resolves for a `completed` and a `rolled_back` producer. With `system_recovery_control.TARGET_KINDS` explicitly patched to `frozenset({"full_set"})` the same receipt is refused by the first control read (STORAGE_INVALID 500) and `load_protection` is not called.
- Producer check, both resolvers: before the consumer's review is published, change only `provenance.generation` in the manifest and store the new hash in the registry row. First assert that `load_protection` accepts it, then that the resolver refuses with INTEGRITY_FAILED 422.
- Changed, extra, missing or companion file, changed manifest: INTEGRITY_FAILED 422. Missing manifest: NOT_FOUND 404.
- Eligibility lost during the content read: request UNSUPPORTED 422, review NOT_FOUND 404. A wrapped `load_protection` shows `close` was called once.
- Receipt binding missing, extra, non-exact class, non-exact or out-of-range fields (`pre_counter=False` included): INTEGRITY_FAILED 422 with no control read and no load.
- Review resolver, full_set: delete all pins for the set, assert there are none, then resolve. While open, `set_removal_lease(timeout=0)` is busy. After `publish_review` and close, `tombstone_set` is refused as PROTECTED. The lease is free after every error.
- Review resolver: control rows unchanged; snapshot mismatch 409; each step 2 refusal.
- Regression only, passes today: `_full_set_source` without a pin is still refused by default.
- `inspect`: called once; a write through the connection fails; not called when verification fails; connection closed and scratch empty after success and after an exception.
- `inspect` running the real `verify_target_admin_proof` for both kinds, with an administrator whose hash comes from `auth_service.hash_password`, written to the source database before sealing or capture (other schemes and the seeded placeholders are unusable). The correct password returns a proof. A wrong one raises `RecoveryAuthError` unchanged, records one failed attempt and leaves scratch empty.
- A fence changes the generation and an existing authentication binding does not follow it. Use `registered_binding` from `tests/test_system_recovery_auth_helpers.py`: leave the first binding before any fence, then set `session.snapshot = session.provider.snapshot()` and register a new one. This is test-only and stands in for the B-final rebind.
- Cancel and deadline are 409 at guard points. During a protection file hash the existing result is INTEGRITY_FAILED 422; assert that, do not change it.

## Known limits

- A manifest with a huge integer or extreme nesting could raise a plain error in `system_recovery_protection.py` (older code). Its hash is checked first, so this also needs an altered registry row. Not changed here.
- The full_set lease relies on the single-process lock. While a review holds it, cleanup of that set waits 2 seconds and stops with BUSY.
- Nothing enforces a protection's pin today. Safety comes from re-hashing: a removed or changed protection is refused. Any future delete function must refuse a pinned protection in the same control write transaction that removes it.
