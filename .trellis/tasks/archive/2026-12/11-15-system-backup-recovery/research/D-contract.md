# D Authentication Contract — D1 Core + D2 Central Cutover

## CURRENT D2 status — core cutover accepted, 2026-12-18

Main independently verified the approved D2 five-product-file cutover and exact test adaptations. Actual main69core/258focused/479issuer+25opt-inSKIP/191Agent/364recoveryPASS, plus9extra real-binding sanity/isolationPASS; before/after54sourcehashes/productstatus/SIXprivateCoraclesstable. Focused487/544=89.5221%,0excluded; every changedproductmodule>=80. Fresh read-only source/securityreview found no blocker. Formatting/diffPASS; **Fdiagnosticsremainexit1**, not a cleanlintPASS. Main runneraggregateoriginal1 reflects retainedFdiagnostics, not failingtests. Exactevidence/limitations in D2-main-gate.md and main-reconciled progress-D2.md. No whole-C8/globalno-decrease/actualrestore/native/browser/productionacceptance.

D2 NOW consumes the accepted D1 runtime/claim helpers below:
- Public `create_access_token(user_id, username, auth_version)` keeps EXACT3arguments; existingJWTpayload/TTL/algorithm preserved plusD1serverderivedclaim. Passwordutilityfunctionsremain usableunbound; issuer/decoderdoNOT.
- Internal `TokenIdentity` adds `recovery_context` defaultNone/compareFalse/reprFalse, notpublicDTO or changedthreefieldequality. `decode_token` verifiesJWTsignature/expiry thenD1claim; onlymissing/mismatchclaimcodes becomejwt.InvalidTokenError(401), otherRecoveryAuthError failures remainruntimeunavailable.
- Internal `refresh_access_token(user_id, username, auth_version, *, context)` requires an actual matching validatedcontext; no fallbacktocurrent/legacy. General protectedresponses andALL7ownerendpoints (4sharedrefreshcodesites) refreshthroughtheSAMEdecodedcontext. Login capturescontextafterexistingrate-limit andbeforepasswordlookup, thenusesitforissue.
- Generalruntimeerrors ->503fixedgenericdetail +Cache-Control:no-store/norefresh; ownerruntime503 ->existingdetail/INTERNAL/no-storeenvelope. Ordinaryinvalidtokens401unchanged. B's genericcodedmaintenance503shell untouched; no new uniforminflightauthmaintenancecode.
- Projectprofilefinalauthusesexistingget_current_userResponsechannel ratherthanseparateissuer; preflight/BEGINIMMEDIATE/flush/metadata/revision/commit/Logo compensationunchanged. Runtimefailbeforecommitrollsback/noheader.
- Initializedordinarydevelopment/counter0strict; explicitfreshunsupportednormal_unavailablelegacyONLY. Closing/replacingbindings(includingSAMEepoch/newbindingid) cannotrefresholdvalidatedprincipalintoanewcontext. B stillowns postfencerebind/snapshotrefresh; D2 doesnot reopenadmission orenableactualrestore.

The historical D1-only delivery status below describes the original core handoff. Statements that D1 itself did not change the central issuer remain true; D2 has now done that ORIGINALplannedadoption. RemainingA2/C7/B-Dcoordinator/readiness andwholeC8 gates are not waived; no furtherrepair/Git/live/dependency/cleanupauthority follows.

## D1 core acceptance and original handoff

STATUS: **D1 core ACCEPTED for bridge/C adoption only.** Main independently verified
6 original-development/isolation checks, 44 core/isolation checks and 77 auth/Agent
regressions (all original0), 439/477 focused coverage, scoped format/F/diff PASS and
stable relevant source hashes. Fresh read-only source review found no remaining
blocker in the three corrected areas. Original RED and earlier hold remain in
D1-main-gate.md; private compatibility probe stayed unchanged in development.
B-owned auth bridge may now implement registration/close plumbing; D2 central
cutover still waits for that bridge's acceptance. No actual restore, full D/C8,
global no-decrease, native or production acceptance follows. Public signatures
below are accepted CORE interfaces with their caller obligations.

Status: D1 implementation in `/home/decade/crf-editor-c8-exec/backend/src/services/system_recovery_auth.py`.
This document publishes the interface that C must inject, that the B/main-owned auth
bridge must register, and that D2 must consume after the bridge lands. No central JWT,
dependency, login, or Agent-owner route was changed by D1; no actual restore/startup
callback wiring, real paths/config/credentials, or production claim is included.

## Public module and error type

Module: `src.services.system_recovery_auth`.

`RecoveryAuthError(RuntimeError)` carries `.code` and fixed generic `.detail`. Details
never echo usernames, passwords, hashes, or input values. Closed codes:

- Binding/runtime: `RECOVERY_AUTH_UNBOUND`, `RECOVERY_AUTH_BLOCKED`,
  `RECOVERY_AUTH_INVALID_REGISTRATION`, `RECOVERY_AUTH_INVALID_CONTEXT`,
  `RECOVERY_AUTH_PROCESS_CHANGED`, `RECOVERY_AUTH_LIFECYCLE_LOST`,
  `RECOVERY_AUTH_GENERATION_CHANGED`.
- Token claim helpers: `RECOVERY_AUTH_TOKEN_CLAIM_MISSING`,
  `RECOVERY_AUTH_TOKEN_CLAIM_MISMATCH`.
- Target proof/readiness/transform: `RECOVERY_AUTH_PROOF_INPUT_INVALID`,
  `RECOVERY_AUTH_PROOF_DENIED`, `RECOVERY_AUTH_TRANSACTION_REQUIRED`,
  `RECOVERY_AUTH_SECURITY_TRANSFORM_FAILED`, `RECOVERY_AUTH_READINESS_FAILED`.

A's atomic proof limit (`SystemRecoveryError` with
`SYSTEM_RECOVERY_PROOF_LIMIT`, status 429) and storage errors (`SystemRecoveryError`)
propagate unchanged. D2 maps `RecoveryAuthError` codes to its existing auth error
surface; it must not collapse unbound/lifecycle/generation failures into a legacy
missing-token path.

Constants: `RECOVERY_GENERATION_CLAIM = "recovery_generation"`,
`MODE_GENERATION = "generation"`, `MODE_LEGACY_UNAVAILABLE = "legacy_unavailable"`.

Dataclasses (all frozen):

- `RecoveryAuthContext(mode, binding_id, pid, snapshot: GenerationSnapshot | None)`.
- `TargetProofSourceContext(actor: RecoveryActor, expected_generation:
  GenerationSnapshot, target_kind, target_id, expected_manifest_sha256,
  reserved_admin_username)`.
- `ActivatedAdminExpectation(direction, request_id, plan_id, plan_sha256,
  binding_digest, principal_user_id, principal_username, account_digest,
  target_proof: TargetAdminProof | None = None)`.
- `ActivatedAdminReadiness(direction, request_id, plan_id, plan_sha256,
  binding_digest, principal_user_id, principal_username, account_digest, generation,
  counter)`.

## Verified runtime binding (B bridge and D2)

```python
register_recovery_auth_binding(
    session: ApplicationBootstrapSession,
    *,
    validate_lifecycle: Callable[[], None],
    close_admission: Callable[[], None],
) -> RecoveryAuthBinding
```

- `RecoveryAuthBinding` is a context manager with `.binding_id`, `.closed`, and
  idempotent `.close()`. It is registered explicitly by main/B; the registry starts
  empty and every helper fails closed with `RECOVERY_AUTH_UNBOUND` when no binding is
  registered.
- Accepted real B sessions:
  - `mode in {"normal", "recovery_audit"}` with `state == "initialized"`,
    `starts_business`, matching `audit_only`, real `RecoveryCapability` with
    structural trust fields `supported_platform`, `supported_filesystems` and
    `single_process_lock` all `True`, real `SystemRecoveryGenerationProvider`, real
    `ProcessLockHandle` (open, current PID), real `MaintenanceController`, valid hex
    `GenerationSnapshot`, and provider `snapshot()` equal to `session.snapshot`.
    Provider closed/invalidated/mismatched, missing/inconsistent lock/controller, or
    spoofed structural capability is `RECOVERY_AUTH_INVALID_REGISTRATION`.
    The production-only destructive restore capability flags (`production_mode`,
    `reload_disabled`, and derived `capability.available`) are NOT auth binding
    requirements: an ordinary initialized Linux development session (or production
    session with reload enabled) binds as `MODE_GENERATION` with strict generation
    claims while `capability.available is False`. Actual restore capability remains
    enforced by B at recovery entry/coordinator and is never made available here.
  - `mode == "normal_unavailable"` only for B's real fresh/anchorless unsupported
    session: `state == "unavailable"`, `reason_code in {"unsupported_platform",
    "unsupported_filesystem"}`, `starts_business`, not `audit_only`,
    `capability.available is False`, no provider/lock/controller/snapshot, and
    capability fields consistent with the reason. Anchored unsupported sessions are
    B `blocked` and refused with `RECOVERY_AUTH_BLOCKED`; inconsistent legacy sessions
    are rejected. Initialized claimless/generation-zero sessions never fall back to
    legacy unavailability; generation counter 0 still carries the strict claim.
- Both callbacks must be callable (`validate_lifecycle` and `close_admission`).
  The callback is invoked once during registration; failure is
  `RECOVERY_AUTH_LIFECYCLE_LOST` and registers nothing.
- On every `current_recovery_auth_context()`, the top registered binding checks PID,
  cached invalidation, `validate_lifecycle`, B session/provider identity, and
  `provider.snapshot()`. A changed snapshot (including after `provider.fence()`)
  invalidates with `RECOVERY_AUTH_GENERATION_CHANGED`; provider/lifecycle loss
  invalidates with `RECOVERY_AUTH_LIFECYCLE_LOST`; each calls `close_admission` at most
  once. Invalid top bindings never fall through to older bindings. Explicit `.close()`
  removes only that binding; closing the top resumes an older still-valid binding.
- Forked children detect PID mismatch and fail `RECOVERY_AUTH_PROCESS_CHANGED` without
  resurrecting the parent's context. A binding never reads control state or creates a
  provider.
- B/main bridge obligations:
  1. Call `register_recovery_auth_binding(session, validate_lifecycle=session.lock.verify,
     close_admission=session.controller.mark_blocked)` after startup succeeds and
     before serving token fixtures/requests; store/keep the returned binding.
  2. Call `binding.close()` before `session.shutdown()` releases the provider/lifecycle
     lock (normal/recovery-audit) and before dropping the legacy session. Do not call
     registration for blocked sessions.
  3. Expose the real `session` to the bridge; no circular `main` import or lazy
     provider creation is needed. Legacy `normal_unavailable` uses explicit callbacks
     (B lock/controller are absent).
  4. Note B dependency: `ApplicationBootstrapSession.snapshot` is not updated by
     `provider.fence()`. An external/in-process fence invalidates the binding and calls
     `close_admission`; re-enabling auth after a fence requires B to own a refreshed
     startup/session (or explicitly refresh its snapshot under lifecycle control)
     before registering a new binding. D1 does not auto-advance the binding.

## Token claim helpers (for D2 cutover)

```python
current_recovery_auth_context() -> RecoveryAuthContext
require_recovery_auth_context(context) -> RecoveryAuthContext
attach_recovery_generation_claim(payload, *, expected_context=None) -> dict
verify_recovery_generation_claim(payload, *, expected_context=None) -> RecoveryAuthContext
```

- `attach_recovery_generation_claim` copies a mapping and never mutates the input. In
  verified generation mode it adds `recovery_generation` equal to the frozen server
  snapshot generation (including counter 0 — no generation-zero exemption). In
  verified legacy `normal_unavailable` mode it adds no claim. Pre-existing claim keys
  are rejected with `RECOVERY_AUTH_INVALID_CONTEXT`.
- `verify_recovery_generation_claim` checks the current binding and requires an exact
  string match in generation mode: missing key is `TOKEN_CLAIM_MISSING`; non-string or
  different value is `TOKEN_CLAIM_MISMATCH`. In legacy mode a claim is rejected as
  mismatch and a claimless payload is accepted only for that verified binding.
- `expected_context` is for refresh/reissue paths: the supplied context must equal
  the current binding context or `RECOVERY_AUTH_INVALID_CONTEXT` is raised. The
  validated context returned by `require_recovery_auth_context` is reused for the
  entire attach/verify operation; there is no second global context resolution that
  could observe a registry transition to an older or overlapping binding between
  validation and use. If a binding is closed/replaced after validation, the operation
  uses that validated linearization context (or refuses if validation itself fails);
  this is not an unbounded global atomicity promise after the helper returns. Payload
  validation order and error precedence are unchanged; input payloads are copied, not
  mutated, and generation remains server-derived. Old principals/contexts cannot mint
  tokens for a new generation; after an external fence, missing and old claims are
  both rejected.
- D2 must keep `create_access_token(user_id, username, auth_version)` as a 3-argument
  function: encode the existing payload, then attach the claim via the runtime helper.
  Strict decode calls `verify_recovery_generation_claim` before returning
  `TokenIdentity`; refresh and `get_current_user` must use the same strict path.
  D1 leaves the central issuer/decoder and all routes unchanged.

## Target admin proof (isolated candidate)

```python
verify_target_admin_proof(
    connection: sqlite3.Connection,
    *,
    username: object,
    password: object,
    context: TargetProofSourceContext,
    control: SystemRecoveryControl,
) -> TargetAdminProof
```

- Requires an active verified generation context; legacy or unbound contexts fail
  (`RECOVERY_AUTH_INVALID_CONTEXT` / `RECOVERY_AUTH_UNBOUND`) before any reservation.
  No HTTP path, upload, SQL from request, secret manager, or global config read occurs.
- Candidate connection must be a server-supplied `sqlite3.Connection` with exactly one
  main database (closed connections and connections with attached databases are
  refused). It is read-only in this helper; no commit/rollback/write.
- `context` must be a `TargetProofSourceContext` whose actor is a valid
  `RecoveryActor` for the current frozen snapshot (`actor.generation` and
  `expected_generation` must both match the runtime snapshot), `target_kind ==
  "full_set"`, 32-hex `target_id`, 64-hex `expected_manifest_sha256`, and nonempty
  `reserved_admin_username`. `reserved_admin_username` replaces the global-config
  reserved-admin check; no config is read during proof.
- Input behavior matches existing login source semantics plus the D bound:
  username/password must be strings, username is stripped and must be nonempty,
  password must be nonempty and at most 1024 UTF-8 bytes. Invalid input is
  `RECOVERY_AUTH_PROOF_INPUT_INVALID` before reserving an attempt and never echoes the
  input.
- Lookup: exact `User.username == stripped_username` first; if no row and
  `stripped_username.strip() == reserved_admin_username.strip()` (case-sensitive),
  fallback `TRIM(username) == stripped_username ORDER BY id`, matching existing login
  lookup semantics. Candidate row must have `is_admin` and a usable hash; password
  verification uses the existing `verify_password`/`has_usable_password_hash`
  implementations. Unknown user, wrong password, non-admin, broken/empty hash, and
  case/spacing mismatches all return the same generic
  `RECOVERY_AUTH_PROOF_DENIED` detail (no enumeration or dev-mode distinction).
- Budget: after context/connection/input validation, `control.reserve_proof_attempt(
  actor.user_id)` is the sole atomic admission gate (A enforces 5 actor / 20
  installation per 900s, counting reserved/in-flight/lost). Success calls
  `control.release_proof_reservation(reservation_id, actor_user_id=...)`; credential
  failure calls `control.complete_proof_failure(...)` before returning the generic
  denial. If release/failure recording fails, the error propagates and no proof is
  published; reservations remain conservatively counted. Unexpected verification
  interruption also leaves the reservation counted.
- Success returns only `TargetAdminProof(target_user_id, target_username,
  verified_at)` using the stored row username and a UTC `...Z` timestamp. No password,
  hash, token, log, or candidate mutation occurs; C/E bind the proof metadata/source
  digest, not a secret.

## Activation security transform (exact C injection hook)

```python
soft_revoke_agent_credentials(connection: sqlite3.Connection) -> None
count_unrevoked_agent_credentials(connection: sqlite3.Connection) -> int
verify_agent_credentials_revoked(connection: sqlite3.Connection) -> None
```

- Exact semantic callable for C: `soft_revoke_agent_credentials(connection)` accepts
  only an open `sqlite3.Connection` already inside the caller's transaction
  (`connection.in_transaction is True`), else `RECOVERY_AUTH_TRANSACTION_REQUIRED` or
  `RECOVERY_AUTH_INVALID_CONTEXT`. It never commits, rolls back, opens a connection,
  creates a Session, or returns a value.
- Inside that transaction it executes only
  `UPDATE agent_credential SET revoked = 1 WHERE revoked IS NULL OR revoked != 1`,
  then verifies zero unrevoked rows remain. It preserves all rows/IDs/token hashes,
  operation results, audit events, FKs/fingerprints, user `auth_version` values,
  proposals, and historical data; it does not free credential names or add any Agent
  wire behavior. Repeated calls are idempotent.
- SQL/table failure raises `RECOVERY_AUTH_SECURITY_TRANSFORM_FAILED` without rolling
  back the caller's transaction. C must call this hook inside its ONE activation
  transaction together with design incarnation/revision updates, verify revocation
  again before committing, and roll back both design state and revocation together on
  any fault/retry (retry is idempotent). A committed fence (even before the first
  rename) still selects the rollback security transform, so C must apply revocation to
  the previous DB in that rollback transaction.

## Activated-direction admin readiness

```python
compute_admin_account_digest(connection, *, user_id, username) -> str
verify_activated_admin_readiness(
    connection: sqlite3.Connection,
    expectation: ActivatedAdminExpectation,
    *,
    verified_generation: GenerationSnapshot,
    validate_lifecycle: Callable[[], None] | None = None,
) -> ActivatedAdminReadiness
```

- `compute_admin_account_digest` is read-only over the candidate connection. It
  requires the row ID/username to match, `is_admin`, and a usable password hash, and
  returns SHA-256 hex of canonical JSON containing `id`, `username`,
  `hashed_password`, `is_admin`, `auth_version`, `created_at`. The hash itself is
  never returned or logged; changes to any semantic field change the digest.
  Candidate row fields are type-validated without coercion: a malformed row such as
  NULL/non-integer/numeric-text/float/negative `auth_version` (or malformed ID/account
  value) refuses with the closed generic `RECOVERY_AUTH_READINESS_FAILED` detail,
  never a raw `TypeError`/`ValueError`, silent `int()` sanitization, or input echo.
  Readiness verification uses the same digest row validation and remains read-only on
  the same candidate connection with no commit.
- `ActivatedAdminExpectation` requires direction `target` or `rollback`, 32-hex
  `request_id`/`plan_id`, 64-hex `plan_sha256`/`binding_digest`/`account_digest`, a
  valid positive principal ID, and nonempty exact principal username. `target`
  requires a `TargetAdminProof` whose target ID/username match the principal (C/E bind
  the selected backup-era proof). `rollback` forbids any target proof and uses the
  pre-operation previous-state administrator expectation + digest instead.
- `verified_generation` is B's explicit validated `GenerationSnapshot` (32-hex IDs,
  nonnegative integer counter, 64-hex generation). Missing/invalid C/D/B expectation
  pieces fail `RECOVERY_AUTH_INVALID_CONTEXT`; row/hash/digest mismatches fail
  `RECOVERY_AUTH_READINESS_FAILED`.
- The candidate connection is read-only and must have exactly one main database. If
  `validate_lifecycle` is provided (actual C/B coordinator should pass B's lifecycle
  validator), it is called before reading and again after verifying the row/digest;
  callback failure is `RECOVERY_AUTH_LIFECYCLE_LOST`. No config read, bootstrap secret,
  migration, reserved-admin healing, or JWT issuance happens here. Success returns only
  safe `ActivatedAdminReadiness` metadata.

## C and D2 adoption boundaries

- C must not import this file while D1 is half-written/parallel; after main adopts D1,
  inject `soft_revoke_agent_credentials` and a direction-specific readiness verifier
  using the APIs above. C owns the fixed target/rollback plans, incarnation rotation,
  and transaction/rollback; D owns proof/digest/revocation/readiness primitives.
- D2 owns central issuer/decoder/dependency/login/Agent-owner cutover after the
  B/main bridge is wired and accepted. It must add full cutover regression tests with
  a REAL temporary B session (not permanent mocks) and keep existing auth tests
  green. Actual restore enablement requires both C and D plus A2; D1 grants none.
