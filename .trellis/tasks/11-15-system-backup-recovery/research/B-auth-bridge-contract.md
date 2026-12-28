# B auth bridge contract — managed startup/auth binding plumbing

Status: B-owned original planned wiring implemented for main review/acceptance. This is
not a repair round, not D2 central issuer cutover, and not actual restore enablement.
Authority: `research/B-auth-bridge-brief.md` after main accepted D1 core. Worktree
`/home/decade/crf-editor-c8-exec`, branch `task/system-backup-recovery-exec`, base HEAD
`e32c466`. C remains independently active on disjoint storage core and ADD-only shared
design-revision work; no whole-tree freeze is claimed.

## Scope

Product changes are limited to:

- `backend/src/services/system_recovery_bootstrap.py` — managed binding ownership,
  explicit public bind/close/lifecycle methods, bounded shutdown close order and
  legacy fresh verification flag.
- `backend/main.py` — explicit lifespan registration for normal, recovery_audit and
  verified fresh normal_unavailable sessions after the real B decision and before
  ordinary upload mkdir/init_db/status/jobs/auth serving; binding failure becomes a
  generic blocked shell.

Tests added/changed:

- `backend/tests/test_system_recovery_lifecycle_auth_bridge.py` (new).
- `backend/tests/test_system_recovery_lifecycle_bootstrap.py` (only the existing
  stop-failure cleanup fixture now closes the managed binding before its manual
  registration/lock release).

No D1 module/tests, central issuer/auth/deps/routes, Agent, C, A, C7, database, jobs,
system_maintenance, await_drain, conftest, UI, config, or runner changes were made.

## Public session bridge API

`ApplicationBootstrapSession` exposes:

- `bind_recovery_auth() -> RecoveryAuthBinding` — public standalone/app registration
  helper. It verifies the real `ApplicationBootstrapSession` instance (never invents
  epochs or bypasses initialized claim requirements) and delegates to D1's
  `register_recovery_auth_binding(session, validate_lifecycle=..., close_admission=...)`
  using the session's real provider/lock/controller. Blocked sessions are refused with
  `RECOVERY_AUTH_BLOCKED` and register nothing. Fresh `normal_unavailable` sessions use
  the explicit legacy mode; initialized normal/recovery_audit sessions use
  `MODE_GENERATION` regardless of production-only restore capability
  (`capability.available is False` is valid for ordinary initialized development).
- Idempotent active bind: while the managed binding is open and valid, a repeated
  `bind_recovery_auth()` resolves it through D1 and returns the same binding without
  adding another global registry entry. If that binding is invalid or fenced,
  resolution raises its closed D1 code (for example `GENERATION_CHANGED`) and no new
  binding is registered — no auto-refresh or readiness bypass.
- Closed/dead reuse: after manual/owned close or session shutdown, bind raises
  `RECOVERY_AUTH_LIFECYCLE_LOST`; a closed binding is never silently returned.
  Registration failure stores nothing and adds no registry entry.
- `close_recovery_auth_binding() -> None` — idempotent explicit close of the
  B-managed binding only. Manual D1 bindings on other/same sessions are never
  unregistered by this bridge. On close failure it marks the controller blocked (when
  present) and raises bounded `RuntimeError("auth_binding_close_failed")` without
  dropping provider/lock or clearing ownership.
- `recovery_auth_binding` property — current open managed binding, else `None`.
- `recovery_auth_blocked` property — whether the B-owned admission-loss callback fired.
- `validate_recovery_auth_lifecycle() -> None` — B validator passed to D1:
  - generation modes: current PID, session not shut down/incomplete/auth-admission
    closed, initialized business mode, real provider/lock/controller present, and
    `lock.verify()` (owner PID, closed state, path/inode identity, mode and ownership).
    D1 additionally checks provider identity/snapshot/lifecycle.
  - legacy fresh mode: current PID, not shut down/incomplete/auth-admission closed,
    B-verified fresh flag set only by `start_application`'s verified FRESH unsupported
    branches, exact unavailable structural/capability shape, and no
    provider/lock/controller/snapshot. This is an in-memory lifetime/session identity
    check; it performs no per-token SQL or control rescans.
  - blocked/invalid states fail closed.
- `block_after_auth_binding_failure() -> None` — main startup-failure conversion: sets
  blocked mode/state/public code (`auth_binding_failed` internally, generic
  `recovery_blocked` publicly), marks an existing controller blocked, or for a
  controller-less legacy session registers a blocked maintenance controller. Provider,
  registration and process lock are retained for shutdown cleanup. It registers no
  auth binding and creates no legacy/unbound fallback.

Callbacks supplied by the bridge:

- Generation `close_admission`: mark the B-owned auth admission closed and call
  `session.controller.mark_blocked()` (real maintenance controller; fails closed and
  makes subsequent HTTP 503).
- Legacy `close_admission`: mark the B-owned auth admission closed (meaningful
  observable state; validator then also fails closed). The legacy callback is not a
  no-op.

## Shutdown / close order and errors

`ApplicationBootstrapSession.shutdown()`:

1. Keeps existing behavior: repeat shutdown is idempotent and returns the captured
   outcome; `_shutdown_incomplete` or owned work/tickets/workers returns retained
   `ShutdownOutcome(False, ...)` with controller blocked and no provider/lock release.
2. Otherwise the managed binding closes BEFORE provider close, controller
   registration/context release and process-lock release. Manual D1 bindings are
   untouched. If the binding is already closed by its caller, shutdown records that
   state without double-closing.
3. If binding close raises or reports not closed, controller is marked blocked,
   `ShutdownOutcome(False, "auth_binding_close_failed")` is returned, and the binding,
   provider and lock are retained while auth remains authoritative. A later retry
   (after the fault is resolved) closes the binding and completes normal shutdown.
4. Existing provider/registration close failures retain lock/ownership as before.
5. For a legacy `normal_unavailable` session, binding close occurs before the session
   is marked shutdown-done; no provider/lock exists.

While a real held worker retains ownership, shutdown returns `owned_work_active`, the
controller is blocked, the process lock stays held and the managed binding remains
active/authoritative until the worker genuinely finishes; a later shutdown closes the
binding then provider/registration/lock and leaves D1 unbound. No registry stack entries
leak across repeated App TestClient lifespans, close failures or retries.

## Main lifespan wiring

- `start_application()` itself still performs NO automatic auth registration; direct B
  core callers and D1 tests keep explicit binding semantics.
- `main.lifespan` calls `session.bind_recovery_auth()` only when the real B session
  has `starts_business` — normal, recovery_audit and verified fresh
  `normal_unavailable` — immediately after startup decision/capture and before upload
  mkdir, `init_db`, screenshot status, background jobs, or any ordinary auth serving.
- Normal initialized development sessions bind strict `MODE_GENERATION` while
  `capability.available is False`; production sessions bind the same strict generation
  mode. Verified fresh unsupported `normal_unavailable` registers only D1's explicit
  legacy context and keeps ordinary upload/init/status/jobs/cleanup startup and
  shutdown. Recovery-audit sessions bind generation mode but still skip ordinary
  mkdir/init_db/jobs/cleanup. Blocked sessions register no binding.
- Any binding registration failure is caught in main; only the exception type name is
  logged (no raw detail/path/actor/payload), the session is converted via
  `block_after_auth_binding_failure()`, and the minimal shell yields generic
  maintenance 503 responses through the outer middleware with no upload mkdir,
  ordinary DB initialization, jobs or cleanup. For normal/audit the original lock and
  blocked controller are retained during the shell and released by shutdown; for
  legacy a blocked controller is registered and closed on exit. No login without
  generation binding and no legacy fallback is produced.
- `main.lifespan` calls `session.shutdown()` in `finally` on normal, audit, blocked,
  binding-failure, ordinary startup-failure and cancellation paths, without double
  close or resurrecting an ended controller; retained outcomes are logged with their
  bounded reason code.
- Central JWT issuer/decoder/deps/routes remain unchanged: tokens still carry only the
  existing payload (no `recovery_generation` claim) until D2. No actual C/D recovery
  callbacks are supplied by main until both are accepted and A2 readiness wiring is
  approved; `start_application` still receives no callbacks here.

## Post-fence behavior and future B-final obligation

An external/in-process `provider.fence()` invalidates the managed binding with
`RECOVERY_AUTH_GENERATION_CHANGED`, invokes the B admission-loss callback (controller
blocked), and leaves `session.snapshot` unchanged/stale. This bridge does not copy
`provider.snapshot()`, refresh `session.snapshot`, or open admission automatically;
rebinding the same invalidated session fails with the cached generation-changed error.
Future B-final must close/replace the dead session and explicitly publish a verified
refreshed snapshot under lifecycle/receipt control before creating and registering a
fresh binding. During expected maintenance, C/coordinator code must use the explicit
verified snapshot/narrow D readiness path rather than resolving ordinary JWT auth
context after a fence; this bridge performs no auth helper calls in drain paths and
does not clear B drain proof on its own.

## Standalone D2 fixture contract

D2 unit issuer tests without `TestClient` must use a REAL B session and the public
bridge, not a global `conftest` session/binding (a persistent global B session/binding
would make the app TestClient's real startup hit `lock_busy` or leave stale registry
entries). Recommended shape:

```python
config = synthetic_initialized_or_fresh_config(tmp_path)
session = run_application(config)          # real B/A session; explicit callbacks only if needed
try:
    with session.bind_recovery_auth() as binding:   # public bridge helper / context manager
        # exercise D1 token claim helpers / D2 issuer here
        ...
finally:
    session.shutdown()                     # closes binding before provider/lock, idempotent
```

Calling `binding.close()` explicitly is also safe (idempotent); a later
`session.shutdown()` recognizes the closed binding and completes provider/lock release.
To test legacy freshness, obtain the session from real `start_application` on a fresh
unsupported platform/filesystem root; do not hand-construct a fake legacy session or
invent snapshot/epoch values. D2 owns its existing `test_auth` updates and app request
lifespan tests continue to use the managed binding automatically.

## Remaining dependencies (not implemented here)

- D2 central issuer/decoder/dependency/login/Agent-owner cutover and claim regression
  tests; central JWT behavior is intentionally unchanged in this slice.
- C actual activation security-hook adoption/coordinator use of explicit verified
  snapshots and D readiness; no C/D restore callbacks wired in main yet.
- A2/B-final explicit post-fence/restore snapshot publication and re-registration,
  actual recovery resume callbacks, and restart of drained loops/C7 host.
- C7 typed `system_backup` drain adapter, actual C8 restore enablement, native
  Word/WPS production acceptance, and global no-decrease/full-suite measurement (main
  final integration owns those). No whole-C8/security/production acceptance is claimed.
