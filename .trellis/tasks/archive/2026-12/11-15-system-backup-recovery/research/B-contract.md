# B contract — lifecycle, maintenance admission, drain and early startup (initial slice)

Authority: `research/B-brief.md`; branch `task/system-backup-recovery-exec`, HEAD `e32c466`.
This slice implements B's admission/drain/engine-fence/process-lock/bootstrap foundation only.
It does **not** implement C/D restore, copy, switch, rollback execution, target authentication
proof, or B-final startup recovery wiring, and does **not** claim whole-C8 acceptance.

## O1. Admission tickets (`src/services/system_maintenance.py`)

- `MaintenanceController` is the process-local state holder. Ordinary HTTP work is admitted by
  `MaintenanceAdmissionMiddleware` with `acquire_request()` **before** reading the request body,
  resolving dependencies, authenticating, or touching DB/files. The ticket is bound with
  `bind_ticket()` and released only in `finally` around the complete `await self.app(scope, receive, send)`;
  this includes streaming bodies, dependency teardown and response background cleanup.
- `MaintenanceAdmissionMiddleware` is a pure-ASGI middleware registered last in `main.py`, so it is
  the outermost HTTP layer. Non-HTTP scopes pass through. Rejection is the only public maintenance
  response: status `503`, JSON `{"detail": "Service temporarily unavailable for maintenance", "code": ...}`
  where `code` is only `recovery_in_progress` or `recovery_blocked`, with security headers,
  `Cache-Control: no-store`, `Content-Length`, no cookies, no paths/actors/phases/source IDs/request IDs.
  Rejections do not call `receive` or the inner app and never queue writes.
- `TicketHandle.close()` is idempotent and ownership-checked. A child may be opened only through
  its own live parent (`open_child`), including after admission closes, so an admitted chain can
  finish internal work. After the parent closes, no new child can be minted from it. A detached
  worker without a bound ticket can only acquire a new root while admission is still open.
- `bind_ticket()` is explicit ContextVar propagation across async/thread boundaries; a thread ID or
  process mutex is not request identity. `attach_worker(handle, thread/future)` registers a real
  handle. Quiescence separately counts live workers (via `is_alive`/`poll`/`done`) so closing a
  ticket before the real thread/future stops never counts as drained.
- Coordinator tickets (`acquire_coordinator`) are excluded from ordinary drain waits by default
  (`exclude_coordinator=True`), but included when explicitly requested. The coordinator is
  joinable, distinct from ordinary HTTP work, and acceptance response/session/ticket must finish
  before calling drain (no self-deadlock).

## O2. Typed drain adapter and maintenance drain

- `MaintenanceDrainAdapter` protocol:
  `async stop_and_drain(timeout: float) -> AdapterDrainResult`.
  `AdapterDrainResult(backend, drained, detail_code="", unadapted=())` reports the outcome for a
  named backend. Callers register adapters with `register_drain_adapter(adapter)` and declare
  required backends with `require_backend(name)` / `clear_required_backend(name)`.
- `drain_for_maintenance(timeout, *, exclude_ticket=None)`:
  1. closes admission (`recovery_in_progress`) before invoking adapters;
  2. invokes every registered adapter within the bounded deadline;
  3. treats missing required backend registration, `unadapted`, non-`AdapterDrainResult`, adapter
     exception or timeout as failure (`adapter_unadapted` / `adapter_failed`);
  4. waits for ordinary tickets, children and live workers to stop;
  5. fences the engine gate, then calls `database.quiesce_engine_for_maintenance()`.
  Any failure/timeout/refusal leaves admission closed, public code `recovery_blocked`, engine gate
  closed and `_last_drain_proven=False`; it never claims drained and refuses reopen.
- B registers the `background_jobs` adapter in `start_background_jobs`: it sets the quick-history
  stop event, sends `host.stop_host()` (not host shutdown/retention), cancels/awaits B-owned loops
  (`recycle_bin_cleanup`, `docx temp sweep`, `quick history`, `system_backup_scheduler`) and reports
  timeout honestly. The B adapter deliberately does **not** call C7 host shutdown or drain C7
  retention/worker tails.
- C7 ownership seam: when the system-backup host starts, B calls
  `controller.require_backend("system_backup")`. A C7-owned adapter must be registered and must
  stop/drain the C7 host/worker/retention tails through this protocol. While absent, drain returns
  `adapter_unadapted` and blocks (tested). B does not edit C7 files or pretend C7 is drained.
- `reopen_pre_fence()` is the only B reopen primitive. It requires a proven drain, zero ordinary
  tickets/children/live workers, engine still quiescent; it calls
  `database.reopen_engine_after_abort()`, increments the epoch (invalidating old tickets), reopens
  admission/gate and clears drain proof. It never calls `init_db`/healing. It does not restart any
  background loops/host that were stopped; restarting after a pre-fence abort needs a separate
  owned lifecycle step (not yet wired by B-final/C/D).

## O3. Engine fence and close/reopen protocol (`src/database.py`)

- `get_engine()` calls `ensure_engine_allowed()` before and inside `_engine_lock`; while the
  maintenance controller gate is closed it raises `EngineFencedError` and never lazily recreates a
  missing/empty live DB or calls `init_db`.
- Session pool `checkout`/`checkin` events maintain `engine_checked_out_count()`.
- `quiesce_engine_for_maintenance()` requires an active maintenance controller with the gate closed,
  refuses if checked-out connections are nonzero, disposes the engine, clears module engine state,
  then scans `/proc/self/fd` for open handles referencing the configured business DB family
  (`db`, `db-wal`, `db-shm`, `db-journal`, including deleted names). It raises
  `EngineQuiescenceError` with `reason`, `checked_out` and `open_handles` counts if proof fails;
  unreadable `/proc/self/fd` is also a refusal. It never blindly closes another live task's raw
  SQLite handle. Callers must close their checked-out sessions and raw handles before proof.
- `reopen_engine_after_abort()` only clears engine stats when `_engine is None` and checked-out
  count is zero; it does not initialize or heal a DB. The next `get_engine()` reopens the proven
  existing runtime using existing configuration.

## O4. Process lifetime and fail-closed startup (`src/services/system_recovery_bootstrap.py`)

- `start_application(config, callbacks=None) -> ApplicationBootstrapSession` is called by
  `main.lifespan` before `Path(upload_path).mkdir`, `init_db`, screenshot self-check, background
  jobs, or any C7 constructor/reconcile.
- Single-process lock: `fcntl.flock(LOCK_EX | LOCK_NB)` on `database_parent/crf-recovery-lifecycle.lock`
  (mode `0600`, no-follow open under trusted parent directory) is acquired before inspection/load/
  fence and held until session shutdown. It is distinct from provider RLock and C7 owner rows.
  In a forked child, the inherited lock fd is discarded without `LOCK_UN` (parent keeps ownership),
  and controller/engine operations reject a PID mismatch; the child gets a blocked shell. The lock
  name does not match A's `.crf-recovery-*` artifact scan. Default DB parent containing the
  separate `system_backups` sibling is accepted.
- Trusted paths: `validate_trusted_paths(config)` walks existing path prefixes from `/` without
  following symlinks, requires owner trust, refuses group/world-writable components (unless a
  sticky parent applies) and rejects DB/marker/backup/namespace real-path overlaps. It uses raw
  configured absolute paths where available so symlink parents cannot alias switched namespaces.
  Filesystems come from `/proc/self/mountinfo` per namespace; only local `ext4`, `xfs`, `btrfs`
  are supported. Per-namespace device identity is recorded; there is no global same-device rule.
- Decision order: inspect installation FIRST via A's `generation.inspect_installation`. Fresh
  initialization happens only through A's unambiguous `FRESH` state via
  `SystemRecoveryGenerationProvider.initialize()` plus marker verification. Initialized clean state
  loads via `provider.load()` and must match the inspected snapshot. Non-fresh/non-initialized,
  missing DB/marker/control, partial/mismatch/unknown artifacts, unclean request state, status
  read failure, or inspection failure all return a blocked session (`mode="blocked"`,
  `public_code="recovery_blocked"`) before mutation.
- Blocked shell: `ApplicationBootstrapSession.starts_business` is false. `main.lifespan` yields a
  minimal ASGI shell without upload mkdir, auth, main DB, migrations/healing, date/job startup or
  ordinary cleanup; the outer maintenance middleware returns generic 503 for browser/static/API/
  login/upload/import/export/download/backup routes. No restart-repair loop exists.
- Normal shutdown: `main.lifespan` runs existing `stop_background_jobs` + screenshot cache cleanup
  only when `normal_shutdown_allowed()` (normal startup and controller still open/unfenced).
  Blocked/fenced/switching states skip normal purge/DB/restart work and log the skip; they do not
  abandon owned work while claiming drained. `session.shutdown()` closes the provider, restores the
  controller ContextVar and releases the process lock, idempotently. Journal force-exit remains a
  later mechanism.
- Incomplete/fenced recovery resume seam: `RecoveryStartupCallbacks(storage, auth)` requires BOTH
  callbacks with `resume_startup(context)` and `verify_readiness(context)` (sync or awaitable).
  Both must return `RecoveryResumeOutcome(completed=True, quiescent=True, direction in
  {pre_fence_abort, target, rollback})`; B then re-inspects the installation (must be INITIALIZED,
  no pending fence/artifacts/active request, active DB present) and reads maintenance status
  (`normal`) before `provider.load()`. Any absent/invalid/failing/lying callback leaves the
  generic blocked shell (`callbacks_missing`, `callbacks_invalid`, `callback_failed`,
  `callbacks_unverified`, `recovery_incomplete`). B does not implement actual C/D recovery and
  never treats a no-op callback as success. `main.lifespan` currently supplies no callbacks, so
  incomplete recovery stays blocked until B-final/C/D wiring.
- Unsupported capability decision (reported for main review): recovery is available only on
  Linux local supported filesystems, single worker, production mode with no `--reload` in
  `sys.argv` and process lock held (`RecoveryCapability.available`). On unsupported platform
  (non-Linux) or unsupported filesystem, a **FRESH anchorless** installation keeps ordinary
  application startup compatible (`mode="normal_unavailable"`, no controller/lock/anchors created);
  an **initialized/anchored** installation gets only the blocked shell (`reason_code=
  unsupported_platform`/`unsupported_filesystem`). No fallback bypass or false recovery capability
  is advertised.
- Caller obligations preserved from A/C/D (not modified here): inspect/load/fence only under the
  lifecycle owner with no generation cache after loss; probes use read-only WAL-safe control
  access and never initialize lost control; bootstrap inspects before any ordinary C7 constructor
  can recreate control; request-bound fence commit atomically sets auth_fenced (no direct
  transition to auth_fenced and no abort after prepared/committed fence; fenced/no-first-rename is
  rollback class, not pre-fence abort); production rollback omits boot override; interrupted
  attempts become durable blocked with no same-boot retry loop; C owns deadline-limited execution
  and must not falsely reopen on timeout; C uses frozen unique `step_id` on intents and owned
  retained-pair lifecycle; D uses atomic proof reservation and server-derived actor generation
  without whole ReviewPublication serialization. B does not pass fixture-only
  `process_instance_id` in production callers; the boot cap is 2 per request across boots plus
  1 actual process, not 2 global lifetime.

## O5. Shutdown / lifecycle integration (`main.py`, `background_jobs.py`)

- `main.lifespan` captures the bootstrap session on `app.state.recovery_session`, installs the
  maintenance controller, and on normal mode preserves existing startup order: upload mkdir,
  `init_db`, screenshot status, job startup. Existing lifespan behavior and tests remain.
- `background_jobs.py`: B-owned loops acquire root tickets at startup; worker threads get explicit
  child tickets via `_await_owned_thread` or quick-round wrapper, bind their ticket in the thread
  and close it in `finally`; cancellation during await still waits for the real thread via
  `await_with_drain(..., track_child=False)` because the child is owned around the real future.
  `start_system_backup_jobs` acquires a scheduler root ticket and marks C7 host backend required.
- `docx_screenshot_service.py`: `start()` creates an owned child ticket before starting the
  screenshot thread (including before semaphore wait inside `_run`), attaches the real Thread
  handle before `start()`, binds inside the thread and closes last in `finally`. If thread start
  fails, the newly created task (only if still owned by this call) and ticket are cleaned up.
- `await_drain.py`: `await_with_drain(awaitable, *, track_child=True)` opens a child ticket for
  the awaitable when a controller/ticket is bound, shields and drains on cancellation as before,
  and closes the child only after the inner future truly finishes. Existing callers (upload
  streaming, C6 quick rounds) keep their behavior; callers that already own a child pass
  `track_child=False`.

## O6. Hermetic fixture (`tests/conftest.py`)

- Before `import main`/auth, the session fixture keeps the existing isolated `TEST_ROOT`, forced
  `CRF_DATABASE_PATH`/`CRF_STORAGE_UPLOAD_PATH`/random `CRF_AUTH_SECRET_KEY`, `CONFIG_FILE`
  redirect and other `CRF_*` env scrub. It additionally creates an empty valid SQLite file at
  `TEST_ROOT/crf_editor.db` (mode `0600`) and initializes a real orphan anchor/control under
  `TEST_ROOT` using `initialize_hermetic_installation` (real A provider; no mocked provider or
  production exemption). No additional forced env keys and no automatic H2 budget were added.
- Tests use real file-backed states, real threads/processes and real A control/generation scans;
  every fixture/subprocess root is task-owned under pytest temp paths.

## O7. Uncovered/unowned seams and required dependencies (main decisions)

1. **Unowned direct `run_in_threadpool` cancels**: `backend/src/routers/projects.py:103,130,160`,
   `backend/src/routers/import_docx.py:235,254,384,403,509`,
   `backend/src/routers/agent_tools.py:124,278` call executor threads directly rather than through
   `await_with_drain`. In a handler cancellation their request ticket can close while the thread
   is still alive. Proposed minimal amendment (outside B sole-writer scope): wrap each call as
   `await await_with_drain(run_in_threadpool(...))` (for `DocxScreenshotService.start` at
   import_docx:403, preserve the bound parent ticket around the call so the screenshot child
   attaches to the request, or pass `track_child=True` around it). Do not silently edit these
   route files in B.
2. **C7 typed adapter**: `backend/src/services/system_backup_worker.py:349` and
   `backend/src/services/system_backup_scheduler.py:204` use direct `loop.run_in_executor` and
   C7 host/retention work is not tracked by B. C7 must provide a `MaintenanceDrainAdapter` named
   `system_backup` that stops/drains its host worker/retention tail and reports truthful
   outcomes; until then `require_backend("system_backup")` blocks drain. B does not edit C7.
3. **C/D callbacks and B-final wiring**: actual rollback/switch/recovery startup callbacks and
   coordinator thread are not implemented here. `main.lifespan` does not yet pass
   `RecoveryStartupCallbacks`; incomplete/fenced installations stay blocked. C+D and A2/B-final
   must wire callbacks and activation/reopen flows; absent either callback must remain blocked.
4. **Restart after pre-fence abort**: B can reopen admission/engine on a proven drain, but does not
   restart loops/host stopped by the background/C7 adapters. A later lifecycle step must restart
   or reinitialize them under current ownership before reporting normal service.
5. **Windows/frozen render**: `frozen_render_windows_process.py` threads/processes are outside
   supported Linux recovery capability; no Windows/macOS recovery claim is made. `frozen_render_service.py`
   subprocesses run synchronously inside their owning request/host operation; C7 must cover its
   own worker/process tails if any.
6. **Fork residual**: lock and controller reject forked child acquisition/engine use and tests
   prove it, but a directly accessed inherited Python provider/session object in child memory is
   not a process-lock guarantee; child startup gets blocked shell instead. A's fork-safe provider
   assumptions remain main/A2 review items.

## O8. ROUND2/2 consolidated safety addendum (supersedes earlier wording where stricter)

Authority: `research/B-round2-brief.md`; executed in the same worktree/branch, no commit. This
addendum records the stricter contracts now implemented by the 12 B-owned files; it does not
implement C/D restore, C7 adapter, target authentication or recovery enablement.

### O8.1 Audit-only boot and startup fence

- `start_application` establishes a blocked `MaintenanceController` and registers it globally
  (`register_controller` / `ControllerRegistration`) immediately after acquiring the lifecycle
  lock and BEFORE lock verification, inspection, provider construction/load/initialize or C+D
  callbacks. All early failure/refusal paths keep that provisional controller blocked and attached
  to the lock/provider. On a verified clean or recovery-resumed decision, a final normal/audit
  controller is constructed and `registration.replace(final)` swaps the global controller in place
  under `_active_lock` with no transient gap; `registration.close()` removes only its own slot and
  refreshes the top controller without resurrecting an ended controller. Overlapping lifespans are
  LIFO and fork/child processes reject foreign-owner controller operations.
- Startup states are explicit: fresh/clean initialized -> `mode="normal"` (`starts_business=True`,
  `audit_only=False`); verified recovery-resumed boot -> `mode="recovery_audit"`
  (`starts_business=True`, `audit_only=True`); blocked/refused -> `mode="blocked"`
  (`starts_business=False`); unsupported-platform/filesystem fresh -> `mode="normal_unavailable"`.
- `main.lifespan` skips upload mkdir, `init_db` (create_all/migrations/healing), screenshot
  backend probe, background jobs and cleanup for blocked and `audit_only` sessions. Fresh
  `normal_unavailable` remains on ordinary startup/shutdown (main verified actual mode/property
  and lifespan source after R2; it is not recovery audit mode). An audited recovery-resumed
  boot yields the existing runtime with no ordinary DB
  initialization/mutation; C/D callbacks operate through narrow handles while the provisional
  controller fences ordinary engine access (`ensure_engine_allowed`/event gates raise
  `EngineFencedError`).
- Constructor/inspection/callback/cancellation paths close a newly opened provider when safe and
  retain lock/registration/pending-owned-work conservatively. A safe failed startup with no
  owned work closes its registration and releases its lock (no orphaned lock-busy). Cancellation
  (`BaseException`) releases resources only when no owned work remains; otherwise it keeps the
  blocked controller/lock.
- Recovery resume capability is enforced, not just advertised: `RecoveryCapability.available`
  requires supported Linux platform, supported local filesystems, production mode, no `--reload`
  and the process lock; `_resume_incomplete_recovery` validates callbacks then refuses with
  `recovery_unavailable` before invoking them when unavailable. Future recovery accept/resume/
  coordinator entry points MUST call `ApplicationBootstrapSession.require_recovery_capability()`
  (or the equivalent capability gate) before any authoritative action. Ordinary clean
  development startup of a fresh/clean installation remains unchanged; initialized C8 state stays
  fenced/blocked as before. Testability uses approved synthetic production config
  (`CRF_ENV=production` + synthetic auth secret, no real secret/env config).

### O8.2 Shutdown ownership until real work ends

- `ApplicationBootstrapSession.shutdown()` returns a bounded synchronous `ShutdownOutcome`
  (`closed`, `retained_reason`). It marks the controller blocked and checks
  `controller.has_owned_work()` (all tickets including coordinator family, and live worker
  handles) before closing anything. It retains provider/controller registration/lifecycle lock
  while owned work remains, on provider or registration close failure, or after
  `note_shutdown_failure()`. Calling `shutdown()` again after owned work ends (or a failure is
  resolved) safely finalizes and releases the lock. No force-kill or blind close; retained
  session state is observable via `ShutdownOutcome` and `owned_work_drained()`.
- `main.lifespan` normal shutdown captures `stop_background_jobs` failure via
  `note_shutdown_failure()` and does not suppress it; screenshot cache purge runs only when
  `not stop_failed and session.owned_work_drained()`. Otherwise it skips purge, notes shutdown
  failure and retains the lock/blocked controller; the outer `finally` calls `shutdown()` which
  conservatively retains while work remains.
- Worker handles accepted by `attach_worker` are restricted to `CompletionSignalledWorker`,
  `threading.Thread`, `concurrent.futures.Future`, `asyncio.Future` and `subprocess.Popen`;
  unsupported types raise `TypeError` before a ticket/child is minted (never counted as stopped).
  Observation exceptions count as alive; cancelled `asyncio.Future` is conservatively alive
  because cancellation does not prove its underlying thread stopped. Background quick rounds
  attach `CompletionSignalledWorker(completion)` where the event is set in the worker's `finally`
  after the real round ends. Scheduling/start failures close only the newly created ticket/task
  (screenshot `start()` removes its new `_tasks` entry only if still its own; background loop
  startup closes its own acquired loop tickets; C7 scheduler failure clears its requirement/attr
  and closes its scheduler ticket).
- `start_background_jobs`/`stop_background_jobs` and `start_system_backup_jobs` propagate and
  clean up their own startup/shutdown failures without claiming success. C7 host shutdown failure
  is not swallowed into a "stopped" claim; host `shutdown()` failure is re-raised after
  resetting the quick stop state.
- Fork child discards inherited process-lock fd by closing it WITHOUT `LOCK_UN`; parent keeps
  ownership.

### O8.3 Cached-engine fence and real quiescence

- The engine gate is enforced at SQLAlchemy `do_connect`, `connect` (before PRAGMAs) and
  `checkout` (before stats mutation) as a current-process/lifecycle and current-engine-generation
  check (`_assert_engine_allowed`: active controller gate plus identity `_engine is engine`).
  A retained Engine after dispose or a stale Engine after reopen raises `EngineFencedError` and
  cannot reconnect, update stats or mutate DB state. `checkin` remains ungated so checked-out
  connections can close/return during drain.
- `quiesce_engine_for_maintenance` resolves the durable target from explicit `db_path`, the
  controller config, or `engine.url.database`. Unknown target -> `EngineQuiescenceError(
  "db_path_unknown")`; checked-out connections remain refused before dispose; listdir or
  non-ENOENT readlink failures during `/proc/self/fd` scanning -> `fd_scan_unavailable` (refusal,
  never zero-handle success). It disposes the engine, clears module engine state, and requires
  zero open raw handles before proof. Callers must close their own checked-out/raw handles first;
  B never closes foreign handles.
- Explicit non-file SQLite test mode: targets exactly `":memory:"` or starting `"file::memory:"`
  are treated as no-file targets with proof `open_db_handles=0`; this is a narrow explicit mode
  with no production bypass. Missing/empty/unknown paths stay refused (`db_path_unknown`).
- `reopen_engine_after_abort` still requires no current engine and zero checked-out connections;
  old/retained engine instances stay permanently stale and cannot mutate after reopen.

### O8.4 Durable pre-fence reopen authority

- On successful `drain_for_maintenance`, `_capture_drain_proof` binds proof under lifecycle lock
  verification to exact `config`, A inspection `INITIALIZED` with no pending fence/artifacts,
  active DB present, exact `GenerationSnapshot` (installation/control/generation/counter +
  active DB identity), current maintenance status `normal`/`recovery_in_progress`, complete
  request projection (`total <= MAX_PROJECTION_PAGE`, identity+phase list), pre-fence-only
  nonterminal requests, consistent active marker/status, and per-request journal totals. Any
  unknown/partial/unreadable state refuses drain (blocked `state_refused`).
- `reopen_pre_fence` holds the controller condition with `_reopening` set, requires proven
  pre-fence drain and zero owned work, verifies the lifecycle lock, re-inspects A installation
  (refuses prepared fence, marker-advanced/committed fence, changed generation/snapshot, pending
  artifacts, active post-fence request, loss/unknown state), reads current maintenance status
  (must be `normal`), verifies request set identity/total unchanged, terminal requests unchanged,
  every recorded nonterminal request now `aborted_before_switch`, and for each recorded active
  request journal new events after the recorded seq are exactly `["aborted_before_switch"]`.
  It then calls `reopen_engine_after_abort()`, re-checks proof not invalidated/blocked, increments
  epoch, reopens admission/engine, clears proof and `_reopening`. Memory zero-handles/timer alone
  can never reopen. It uses public A inspection/control readers only and never calls `init_db`.
- Legitimate proven clean pre-fence abort reopen remains supported without init_db; restarting
  loops/C7 host stopped by adapters remains an explicit B-final/A2 dependency.

### O8.5 Platform, paths, mount info, lock identity and capability

- `validate_trusted_paths` runs BEFORE acquiring the lock so no lock parent directory is created
  before trusted inspection; a minimal private lock-parent bootstrap (`0700`/trusted owner check)
  is separate from ordinary app mkdir/DB/control/healing and missing initialized state with an
  existing control still blocks rather than being treated as fresh. Lock acquisition is under the
  validated trusted parent.
- `ProcessLockHandle` captures `(st_dev, st_ino)` identity and `verify()` re-checks owner PID,
  closed state, fstat/path identity, regular file, uid, nlink=1 and mode `0600`; replaced/unlinked/
  mode-changed lock raises `BootstrapRefused("lock_replaced")`. Verification is performed before
  authoritative inspection/provider actions, fresh initialize/marker check, clean load, after
  callbacks and before drain proof/reopen. Same-UID/root/host guarantees remain outside B.
- `/proc/self/mountinfo` filesystem classification selects the longest matching mount; among
  equal-length candidates it cross-checks mount major:minor device numbers against the actual
  `st_dev` of the path and picks the matching/latest identity. When `st_dev` is supplied and no
  candidate matches, classification returns unsupported (network/hidden overmount cannot be
  hidden by first-wins). Per-namespace device handling and default layout are unchanged.
- Non-Linux unsupported heuristic now uses A's public `inspect_installation(config)` FRESH rule:
  only `FRESH` keeps ordinary `normal_unavailable` startup; a C7-only control without C8 state
  tables is not evidence of C8 initialization. Any non-FRESH/unknown/corrupt/partial state or
  inspection exception blocks. No unsafe fallback or silent recovery enablement was added.
  Native Windows/macOS acceptance remains NOT RUN.
- `RecoveryCapability.available` is the explicit gate (see O8.1); `RecoveryCapabilityUnavailable`
  and `ApplicationBootstrapSession.require_recovery_capability()` expose it to future callers.
- `ControllerRegistration.replace/close` and registration stack preserve global admission across
  sibling ASGI tasks/native threads and overlapping lifespans; an ended lifespan's cleanup cannot
  restore a previously closed controller.

### O8.6 Remaining caller contracts / deferrals (unchanged ownership)

1. Future recovery accept/resume/coordinator entry points must call the capability gate before
   action and use narrow C/D handles, never ordinary cached `get_engine`.
2. C7 typed `system_backup` adapter is still required (`require_backend("system_backup")`);
   no fake success or C7 edit was added.
3. Actual C/D restore/rollback/switch, coordinator thread, B-final startup callback wiring, and
   restart of loops/C7 host after pre-fence abort remain unimplemented and owned elsewhere.
4. Main verified direct route `run_in_threadpool` cancellation gaps in import_docx.py and
   agent_tools.py remain outside B scope; native-cancellation probe shows a live offload can
   outlast its HTTP ticket while registry quiescence reports drained. Earlier projects.py gap
   was incorrect: all three imports already use await_with_drain, and baseline hash is unchanged.
   No route files were changed; see current B-entry-matrix correction / B-main-gate evidence.
5. Main-owned private repro tests require isolated synthetic production config before
   `import main` (see `research/progress-B-R2.md` for the exact fixture requirement); production
   capability guards were not weakened.

## O8.7 Approved B-SUPPLEMENT (current implementer evidence; pending main acceptance)

This section records the one human-authorized bounded supplemental round (total round 3, not a
reset). It closes O8.6 item 4 (the direct route offloads in `import_docx.py` and `agent_tools.py`)
and tightens pool accounting, handoff verification, and background worker scheduling ownership.
Items 1–3 and 5 remain unchanged responsibilities/deferrals.

### O8.7.1 Route offload ownership (7 direct calls)

- `routers/import_docx.py`: preview `parse_full`, preview `DocxScreenshotService.start`,
  screenshot-start fallback `parse_full`, screenshot `start`, and cleanup
  `cleanup_old_caches` are each awaited through
  `await await_with_drain(run_in_threadpool(...))`. `routers/agent_tools.py`: dispatch
  `_execute_tool` and result lookup `_load_operation_result` are wrapped the same way.
- Wrapping preserves body parsing, auth/rate-limit/precondition order, existing exception mapping,
  response headers/envelopes (`Cache-Control: no-store` for Agent), and single worker execution; no
  retry, resubmit, or Agent wire/DTO/fingerprint change was introduced.
- `await_with_drain` creates its owned `await_drain_worker` child when a bound request ticket
  exists and keeps it until the real inner worker finishes; native cancellation or repeated
  cancellation waits for worker completion before dependency Session teardown/upload discard runs.
  ContextVar propagation reaches the worker, so `DocxScreenshotService.start` still opens its
  existing registered `screenshot_thread` child tied to the request context; after parent release
  that child remains tracked until its worker ends. Screenshot service code was not edited.
- Queued work behind an exhausted AnyIO default thread limiter remains owned and runs once; the
  cancelled request does not release ownership early.
- C7 typed drain adapter remains required and is not faked.

### O8.7.2 Bootstrap handoff verification

- In `system_recovery_bootstrap.start_application`, before creating the final controller and calling
  `registration.replace(controller)`, the provisional controller is checked with
  `provisional.has_owned_work()` (registered tickets and attached real workers), for both normal
  and recovery-audit paths. A leftover returns the existing blocked-session path with
  `reason_code="owned_work_active"`, retaining the provisional blocked controller, registration,
  and process lock.
- Do not treat callback `quiescent=True` alone as proof and do not discard callbacks' legitimate
  owned stores. Clean callbacks with zero owned work still transition normally (including
  `recovery_audit`).
- Existing `shutdown()` retention behavior completes this contract: while leftover work remains it
  returns `ShutdownOutcome(False, "owned_work_active")`, the process lock remains busy; after the
  real worker stops, a repeated `shutdown()` closes and releases the lock.

### O8.7.3 Pool accounting by persistent pool-entry marker

- `database.py` uses SQLAlchemy 2.0.54 `ConnectionPoolEntry.record_info` marker
  `_crf_c8_checked_out`. `_on_checkout` first runs the existing engine/lifecycle gate, then under
  `_engine_stats_lock` sets the marker only when absent and increments `checked_out` once.
- `_on_checkin` (ungated) pops only that record's marker and decrements only if the record owned an
  admission (and count > 0). A rejected checkout raises before setting its marker, so its failure
  checkin cannot debit another checked-out connection.
- `record_info` persists across invalidation/reconnect; invalidation emits checkin for the held
  admission and reconnect emits a fresh checkout on the same record, tracking each admission
  exactly once. No new dependency; engine fence, fd scan, stale-engine and lifecycle gates remain.

### O8.7.4 Owned worker claim on scheduling failure

- `background_jobs._await_owned_thread` keeps `asyncio.to_thread` (preserving the main postreview
  fixture injection boundary) and uses a lock-guarded claim `pending -> running` by the worker or
  `pending -> abandoned` by the exception path.
- The worker closes its owned child ticket in `finally` after the real job ends. If `to_thread`
  fails before the worker claims, the exception path atomically abandons and closes the child. If
  the worker has claimed/started (or the outcome is ambiguous), the exception path never closes the
  child; the worker's `finally` owns release, and quiescence remains blocked until real completion.
  Cancellation of the outer await still waits for the claimed worker; the child is not released
  early and the job executes once.
- No new executor/service/helper API; `_run_round_draining` unchanged.

### O8.7.5 Evidence summary

- New executable coverage: `backend/tests/test_system_recovery_route_drain.py` (14) plus 6 appended
  lifecycle tests (`test_system_recovery_lifecycle_bootstrap.py` 2, `_drain.py` 4). All 20 were RED
  before implementation (10 failed/10 passed) and GREEN after (20 passed).
- Full focused suite: 96 passed; lifecycle suite 82 passed; affected regressions 417 passed;
  extra Agent/auth/import/threadpool 366 passed; main safety/context + isolation 14 passed; main
  postreview 3/3 passed on its unchanged fixture; negative-control bare offload probe remains
  expected FAIL (1 failed/5 passed).
- Focused coverage: 1700/2519 = 67.49%; `system_maintenance` 90.09%,
  `system_recovery_bootstrap` 85.50% (two-module 1125/1280 = 87.89%). Focused per-module numbers
  for edited routes/pool/jobs are in `progress-B-supplement.md`; global floors remain for main
  final integration.
- Scoped format check exit 0 (10 files formatted); scoped lint `--select F` exit 1 with 4
  preexisting HEAD findings only (no new findings); `git diff --check` exit 0.
- Exact commands, original exits, coverage and residual deferrals are in
  `research/progress-B-supplement.md`; row-level entry matrix addendum is in
  `research/B-entry-matrix.md`.

## O9. Original planned B auth bridge addendum

This is the original planned B-owned startup/auth binding plumbing, not a repair round and not
D2 central JWT cutover. Full contract and D2 fixture instructions:
`research/B-auth-bridge-contract.md`; evidence: `research/progress-B-auth-bridge.md`.

### O9.1 Ownership, registration and modes

- `start_application` performs no automatic auth binding; direct B callers keep the explicit
  binding contract. `main.lifespan` explicitly calls `session.bind_recovery_auth()` immediately
  after the real B decision/capture and before ordinary upload mkdir, `init_db`, status, jobs or
  auth serving, but only when `starts_business` is true.
- Normal initialized development and production sessions register strict
  `MODE_GENERATION` through D1's public `register_recovery_auth_binding` using the real B
  session/provider/lock/controller even while development restore capability is unavailable.
  Recovery-audit sessions also bind generation mode and still skip ordinary initialization and
  jobs. Verified fresh unsupported `normal_unavailable` sessions bind only D1's explicit legacy
  context (based on B's `start_application`-verified fresh lifetime flag) and preserve ordinary
  startup/shutdown. Blocked sessions register nothing.
- The bridge delegates lifecycle validation to the real session: generation mode verifies PID,
  not-shutdown, initialized business mode, provider/lock/controller presence and real lock
  identity/ownership (`lock.verify()`), plus D1's provider/snapshot checks; legacy freshness
  verifies PID, not-shutdown, the B-verified fresh flag, exact unavailable structural/capability
  shape and absent provider/lock/controller/snapshot without per-token SQL rescans.
- Admission loss invokes the B callback: generation sets the auth-admission-closed flag and marks
  the real maintenance controller blocked (subsequent HTTP 503); legacy records the meaningful
  closed flag observed by its validator.

### O9.2 Binding lifecycle, close order and failure retention

- `bind_recovery_auth` returns the same live binding on repeated calls after resolving it through
  D1; an invalid/fenced binding raises its D1 code and is never silently replaced or refreshed.
  A closed binding, post-close rebind or post-shutdown bind is refused with bounded
  `RECOVERY_AUTH_LIFECYCLE_LOST`; closed bindings are never returned and the global D1 binding
  stack does not accumulate entries across repeated lifetimes.
- `close_recovery_auth_binding` closes only the B-owned binding (idempotent), leaving manual D1
  bindings intact. Its bounded close failure leaves provider/lock/ownership held and marks the
  controller blocked, allowing retry.
- `shutdown()` closes the managed binding before provider close, controller registration release
  and lock release only when safe: incomplete shutdown/owned work still returns retained status
  with the binding active/authoritative and the lock held. Binding close failure (or a binding
  that does not report closed) returns `ShutdownOutcome(False, "auth_binding_close_failed")` and
  retains the binding/provider/lock rather than dropping auth authority; retry closes and
  completes. Already-closed bindings are not double-closed. A held worker keeps ownership blocked
  until it truly finishes, then the next shutdown closes binding then provider/lock.
- In `main.lifespan`, a binding registration failure logs only the exception type, converts the
  session to generic blocked maintenance state (registering a blocked controller for the
  controller-less legacy case), and yields the minimal generic 503 shell with no ordinary
  upload/DB/jobs/cleanup and no raw error path leakage or unbound legacy fallback. `finally`
  calls `session.shutdown()` on normal, audit, blocked, binding-failure, ordinary startup-failure
  and cancellation paths without double close.

### O9.3 Deferred boundaries

- Central JWT issuer/decoder/deps/routes are unchanged; tokens carry no recovery-generation claim
  until D2. D2 unit tests without `TestClient` use a real isolated B session and the public
  `session.bind_recovery_auth()` context/helper, with no global session/binding added to
  `conftest`; D2 owns its `test_auth` updates.
- Plan feedback successful callbacks/final resume wiring remains gated on both D and C
  acceptance plus A2; this slice wires no actual restore callbacks.
- Provider fencing invalidates the bridged context and blocks admission without auto-refreshing
  `session.snapshot` or rebinding; no auth-helper calls clear B drain proof. Future B-final must
  explicitly close/replace the dead binding/session, publish a verified refreshed snapshot under
  lifecycle control, and only then register a fresh binding; C/coordinator must use the explicit
  verified snapshot/narrow D readiness path during maintenance.
