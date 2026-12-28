# A2b remainder — retained protection as a restore source

**P1 reviewed and amended 2026-12-24; P2 and P3 need their own review before dispatch.** S1 is accepted and frozen ([gate](S1-R1-main-gate.md)). The P1 contract at the end takes precedence over the summary here. Covers item 3 of "Remaining original order" in [implement.md](../implement.md). Approved intent: design.md section 7, "A retained verified protection can be selected for a later separately confirmed whole-system recovery".

Read-only planning by requested Fable (`aeb465337e84390d0`, no tests run). Main checked in source: no callers of `publish_review`, `accept_request` or `verify_target_admin_proof` in `src`; `pin.set_id` is unconstrained TEXT; acceptance refuses at four retained pairs; pairs are activated before the request finishes; version equality is required. The rest is planner source reading.

## Decisions

- **No schema change.** The pin key is `"protection:" + protection_id` in `pin.set_id`, with the existing `purpose` values. C7 looks up exact set ids, so backup retention is unaffected.
- **Eligibility lives in control**, in `_protection_admission_in(connection, id, digest)`, not in `load_protection` or `resolve_source`, which capture and rollback call before a pair is active. All must hold:
  1. registry present and the row decodes through `_protection_registry_in`;
  2. artifact `verified`, manifest hash equal to the expected hash;
  3. pair `active` and bound to this protection;
  4. producing request `completed` or `rolled_back` (ACTIVE alone is not enough), never `blocked`;
  5. fence evidence of the producing request matches the artifact pre-counter and pre-generation, post-counter not later than the active counter;
  6. no pending generation change;
  7. the pair `old_generation_id` equals the first 32 characters of the fence pre-generation.
- Checked inside the existing write transactions for review publication, acceptance and staged publication, and in read transactions before and after the content read. For protection the pin key is checked before eligibility, so existing altered-row tests keep their codes.
- **Receipt** gains a last field `protection_binding`, default `None`: producer request id, pair id, pre-counter, pre-generation. Required for protection, `None` for full_set. Exact-`str` checks precede value operations, as in S1/R1.
- **Content:** `load_protection` rehashes every file and copying hashes again, so a change is refused before the fence. It holds no lease; nothing deletes protections today. The pin is a durable hold for any future cleanup, not a file lock.
- **`TARGET_KINDS` changes last**, since it opens control and auth together.

## Slices, one writer at a time

| Slice | Files | Work |
| --- | --- | --- |
| P1 control | `system_recovery_types.py` (dataclasses only), `system_recovery_control.py`, new `test_system_recovery_protection_source_control.py` | eligibility, pin key, dispatch by kind, receipt binding, read-only `list_protection_sources()` on the same rule |
| P2 content | `system_recovery_verify.py`, new `test_system_recovery_protection_source_content.py` | receipt shape, protection branch in `resolve_request_source`, preview callback, review resolver |
| P3a proof, P3b enablement | `system_recovery_service.py`, the enum line in `system_recovery_types.py`, new `test_system_recovery_protection_source_restore.py` | internal review method: resolve, run the administrator proof on the verified candidate, then `publish_review` (P3a). End-to-end restore tests, then the enum line last (P3b) |

P3's review method serves both kinds: full_set has the same missing link today (preview needs a pin, only `publish_review` creates one, and that needs the proof first). `compatibility_digest` and `contract_digest` stay inputs; their formula belongs to E.

Existing tests stay byte-identical. If one has to change, stop: that needs separate sign-off. P1 tests patch only `system_recovery_control.TARGET_KINDS`; P2 also patches `system_recovery_types.TARGET_KINDS` where it exercises auth; P3 tests patch neither.

RED first, per slice: each eligibility rule refused on its own; loss of eligibility between review and acceptance leaves all rows unchanged; wrong-kind pins refused both ways; only the owner's pin released; drift and changed bytes refused with no staged output; restore a full set and then its protection, including forced rollback; wrong password or non-administrator creates no review or pin.

## Known limits to disclose

- At four retained pairs every new restore is refused, from a protection or a full set, and the app has no way to free a slot. A restore aborted after protection registration also keeps its slot. So an installation gets at most four restores that reach that point. Kept as is; needs a user decision before release.
- One process may make one rollback attempt, for any request. A restore that follows a rolled-back one in the same process therefore has no in-process rollback: a failed switch stays pending until restart. By design, and already true for full sets. P3 tests must expect `RESTART_REQUIRED` or use a different process id.
- Until B-final, a restart after a restore is blocked by retained artifacts, so a protection is usable only in the process that made it. Even there, no new review is possible after a restore until B-final rebinds authentication ([P3 contract](A2b-P3-review-contract.md)).
- A protection made by another app version is refused, as for full sets.
- One malformed registry row makes all protections unavailable. The UI must not show that as "no copies".

Protections from rolled-back restores are offered too, labelled with that outcome (delegated decision; design text does not exclude them).

## P1 contract (frozen for dispatch)

Review by requested Fable `af2c4be7eedb9094e`: NO-GO on the earlier text, GO with these amendments. Main checked them against control.py (decoder checks, fence reader, caller error codes, process-wide rollback limit) and adopted all.

**Files.** `system_recovery_types.py`: new dataclasses and the receipt field only; `TARGET_KINDS` unchanged. `system_recovery_control.py`: `_validate_target_fields`, `publish_review`, `accept_request`, `_request_source_authority_in`, `_validate_authority_receipt`, plus new helpers and the list method. New `tests/test_system_recovery_protection_source_control.py`. All existing tests stay byte-identical.

**Types.**
- Frozen `ProtectionSourceBinding(producer_request_id: str, pair_id: str, pre_counter: int, pre_generation: str)`.
- `RequestSourceAuthority.protection_binding: ProtectionSourceBinding | None = None`, last field.
- Frozen `ProtectionSource(protection_id, manifest_sha256, producer_request_id, producer_outcome, created_at, verified_at, total_bytes, stored_bytes)`.

**Admission.** `_protection_admission_in(connection, target_id, expected_manifest_sha256, *, unavailable) -> ProtectionSourceBinding`, in this order: `_validated_install_generation_in`; no pending generation; registry and row; verified and hash; pair active; producer phase `completed` or `rolled_back`; `_request_fence_in`; pre-counter equality; `old_generation_id`. Pre-generation, post-counter and pair binding are already enforced by the existing decoders and need no second check.

**Errors.**

| Condition | Result |
| --- | --- |
| No registry or row, not verified, wrong hash, pair not active, other producer phase | `unavailable()`: publish 404 NOT_FOUND, accept 409 REVIEW_MISMATCH, staging 422 UNSUPPORTED, same as full_set |
| Pending generation change | STALE_STATE 409 |
| Pre-counter or `old_generation_id` contradiction | STORAGE_INVALID 500 |
| Existing decoder errors | unchanged |

**Pin.** One helper `_source_pin_key(kind, target_id)`: raw id for full_set, `"protection:" + id` for protection. Used at the insert, both accept checks and the staging check. For protection, the pin is checked before eligibility at accept and staging; full_set order is unchanged. Exact replay stays ahead of all source checks.

**Receipt validation.** Exact binding class, exact `str`/`int` fields before any value operation, valid hex, `0 <= pre_counter < snapshot.counter`. Protection requires a binding, full_set requires `None`; otherwise INVALID_INPUT 400. `_validate_target_fields` also requires `type(target_kind) is str`. Receipt validation accepts exactly the two literal kinds and does not consult `TARGET_KINDS`.

**List.** `list_protection_sources() -> tuple[ProtectionSource, ...]`, one read transaction, same rule. No registry: empty tuple. Ineligible rows skipped. Corrupt or pending state raises. Docstring: eligible does not mean compatible with this app version.

**Tests.** Every refusal uses a positive control in the same test: eligible succeeds, one stored fact changed is refused with the exact code and status and all control rows unchanged, fact restored succeeds. Without that, refusals pass on unchanged code. Build producers through control calls, ending in `completed`, and in `rolled_back` through `begin_rollback_attempt` and `complete_rollback_attempt`. Cover:
- publish, accept, authority read and staged publication for both outcomes, no new `run` or `set_catalog` rows, the exact pin key;
- each eligibility rule; `verifying`, `rolling_back` and `blocked` producers with an active pair;
- pre-counter alone: one unbound `provider.fence()` first, then rewrite the evidence row, expect 500;
- eligibility lost before accept and before staged publication;
- wrong-kind pins refused both ways; binding missing, extra, non-exact class or non-exact fields refused;
- cancel, expiry and request end release only their own pin; C7 `is_pinned` for the raw id stays false;
- list results for empty, eligible, ineligible, pending and corrupt states; unpatched `TARGET_KINDS` still refuses protection.

### Amendments after review (2026-12-24)

- **Outcome.** Right after the producer phase check, the stored `outcome` must equal the phase; otherwise STORAGE_INVALID 500.
- **Exact strings.** `_validate_hex` requires `type(value) is str`, so every id and digest argument is covered, not only `target_kind`. This also closes the bare `request_id` limit recorded in the S1 gate.
- **List.** Without a registry table the result is `()` even during a pending change. With a registry, pending raises even when it holds no rows.
- **For P3a.** `_validate_actor` still accepts a `str` subclass as `actor.generation` (older than P1, no product caller). Make it exact when P3a builds the actor.
- **For the UI.** The list skips a producer with an unknown phase and cannot show an active pair without a registry row. An empty list is not proof that no copies exist.
