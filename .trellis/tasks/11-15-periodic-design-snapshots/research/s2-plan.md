# C6 S2 — Automatic Quick Capture, Retention and Loop (Lead Approach and Board)

## Authority (2026-12-02)

- Latest human instruction, verbatim: “后面的任务由你fable主导，需要审阅的交给opus，opus给出的意见仅作为参考”.
- Reading: the main session leads, decides and remains sole writer and acceptance owner in `/home/decade/crf-editor-c6-s1a`, `task/periodic-design-snapshots`, base/HEAD `ef40884`, task in_progress. Reviews go to a read-only Opus subagent; its findings are advisory, and main verifies them against code before acting. The Fable teammate `c6-post-stop-review` is no longer the reviewer of record.
- Standing human instructions still apply: “需要用户审核的内容交给fable执行，风险过大时再让用户选择” and “给用户确认的内容通通给fable执行”. Routine product and technical decisions, including the S2 start gate, are therefore lead decisions. These still return to the human:
  - any threshold change or measured F2-style stop;
  - production, 8888, real data, config or credentials;
  - deleting anything outside hermetic tests;
  - Git lifecycle or deployment;
  - dependency, runner or CI changes;
  - PRD requirement or acceptance changes.
- Not authorized by this document: commit, merge, push, deployment, Trellis archive, worktree removal, residual `/tmp` cleanup, C7/C8.

## S2 Gate Check

1. Qualifying evidence: [f2-retest-progress.md](./f2-retest-progress.md) PASS 36/36 under the human-accepted `guest-only-accepted` class. The human said “当前 WSL，达标可作 S2 依据”. Satisfied.
2. Approach review: this document plus the Opus advisory review recorded below.
3. Start confirmation: a lead decision recorded below after the review. The 5 s hold/wait gates and all F2 stops are unchanged.

## Existing Building Blocks (verified 2026-12-02)

- S1a:
  - Models and guards: `models/design_quick.py`, `services/design_quick_state_service.py`. Snapshots are immutable. Sequence numbers are allocated `last_capture_seq+1` under the insert trigger, with an advance trigger and a pin delete-guard using `expires_at>CURRENT_TIMESTAMP`.
  - Codec: `services/design_quick_codec.py`.
  - Storage DML: `services/design_quick_storage_service.py` provides `insert_quick_snapshot` (creates the status row and checks the high-water mark) plus `take_deletion_batch` / `delete_quick_snapshots` (500 rows / 64 MiB, caller-owned transaction).
- S1b:
  - Reads, status and cleanup preview: `services/design_quick_reader.py`.
  - Pure planner: `services/design_quick_retention.py`.
  - File policy: `config.py`, `design_history.quick`; age 7 days on, size off.
  - Explicit delete: `services/design_quick_deletion_service.py`.
- Admission:
  - `project_history_access` (shared) and `project_history_removal` (exclusive) are in-process leases in `services/design_baseline_state_service.py:33-60`.
  - No heavy slot exists yet.
  - `services/await_drain.py` provides `await_with_drain`.
  - `background_jobs.py` has two loops that use `asyncio.to_thread`, with no stop event or drain.
- Capture primitives:
  - `capture_project_design(session, project_id)` (`design_snapshot_service.py:366`) reads one physical snapshot.
  - `read_design_revision` (`design_revision_service.py:50`) returns the full `incarnation:revision` tag.
- Truthful-flag sites still hard-code false:
  - DTO `Literal[False]` at `schemas/design_quick_history.py:142/180`;
  - reader `design_quick_reader.py:317/422`;
  - contract `cross-stack-contracts.md:1623/1624`;
  - tests `test_design_quick_history_api.py:233/512` and `test_design_quick_cleanup_preview_api.py:94`.

## Slicing

- **S2a — per-project unit:**
  - capture, dedup, latest verification, capture-coupled and standalone cleanup, status persistence;
  - heavy slot and shared retention queries.
  - No loop, lifespan, API or DTO change.
- **S2b — round and loop:**
  - paged round service and the 300 s loop;
  - lifespan stop/drain and truthful availability flags (DTO `bool`);
  - docs/contract and the round, shutdown and busy measurements.
- Each slice follows the same steps:
  - RED-first;
  - focused GREEN, then full backend with nondecreasing coverage against the baseline below;
  - ruff format check, actual diff and security review;
  - Opus advisory delta review;
  - board closure.

## S2a Decisions

- **D1 Module:**
  - New `backend/src/services/design_quick_capture_service.py`: `run_quick_project_unit(project_id, *, policy, now, ...) -> UnitResult`.
  - Synchronous and worker-thread safe. Each unit opens and closes its own `Session(get_engine())`, with no request or shared session.
  - Test seams (session factory, clock, free-space probe, stop event) are keyword parameters, not globals.
- **D2 Admission:**
  - Order: `project_history_access(project_id)`, then a nonblocking heavy slot, then fresh transactions. Release in reverse order on every path.
  - A lease or slot conflict returns `skipped_busy` without touching the DB; the result goes to the round/log and is not persisted.
  - Heavy slot: new `c6_heavy_slot()` in `design_baseline_state_service.py`. One `threading.Lock` per process with `acquire(blocking=False)`; busy raises `SnapshotError(BASELINE_BUSY,409)`.
  - S3 restore-preview/apply will reuse the slot later. The S1b-2 preview and C3 comparisons stay ungated.
- **D3 Read phase:**
  - Deferred `BEGIN` on the unit connection, then read the project row and owner join.
  - Missing project: absent, no write.
  - Recycled: `skipped_recycled`. Unowned (NULL or missing owner): `skipped_unowned`. Both persist status only; cleanup is not evaluated and history is untouched.
  - Active project: read the full tag R, the status row, and the max-`capture_seq` scheduled row with its payload. Decode-verify that row (codec, hashes, project agreement); the result is `valid | unusable | none`.
- **D4 Capture decision:**
  - Skip capture (`unchanged`) only when:
    - the latest row is verified; and
    - either `latest.source_revision == R`, or `status.last_checked_revision == R and latest.capture_seq == status.last_capture_seq`.
  - The high-water clause stops a stale short-circuit after explicit deletion of the row that was checked. Protection rows never satisfy dedup.
  - Cached deterministic failure: `status.failed_revision == R` and `capture_status ∈ {failed_limit, failed_invalid}` means no attempt and the same code is reported. Any other combination retries.
  - Otherwise:
    - run `capture_project_design` inside the read snapshot, then roll back;
    - encode outside any transaction, then round-trip decode the new payload so it is verified by construction;
    - if the verified latest has the same `restorable_hash`, the result is `checked` (persist `last_checked_revision=R`);
    - otherwise publish.
- **D5 Writer publish:**
  - Space preflight: the DB volume needs at least 1 GiB plus 2 × the new stored bytes free. Otherwise the result is `failed_storage` and nothing is deleted.
  - `BEGIN IMMEDIATE` with the existing 5000 ms busy timeout. Locked or busy means `skipped_busy`, **not persisted** (review M3).
  - Recheck: project active, same `owner_id`, same full tag R, and the same latest scheduled identity `(id, capture_seq)` or still none.
    - A missing project means absent, with no write.
    - Any other mismatch writes `skipped_changed` in the same writer.
    - `owner_id` and `deleted_at` do not advance R (`design_revision_service.py:37`), so they are rechecked explicitly.
  - Insert the scheduled row (`label='自动快照'`, `creator_name='system'`, `creator_user_id=NULL`, `created_at=now`).
  - Run cleanup and the status update in the same transaction, then COMMIT once.
  - Any exception rolls back the whole transaction, so old history survives.
- **D6 Cleanup:**
  - Rows, age, pins and lifecycle are read **under the writer** with the S1b-2 predicates: SQL `created_at < typed cutoff`, pins `consumed_at IS NULL AND expires_at>CURRENT_TIMESTAMP`.
  - `plan_quick_retention`, then delete only `next_batch` through `delete_quick_snapshots`: at most 500 rows and 64 MiB, oldest-first, never skipping a large row.
  - Captured units clean up in the same transaction. `unchanged`, `checked` and cached-failure units use a standalone writer.
  - **Anchor recheck (review H1):** every cleanup writer re-reads the max-seq scheduled `(id, capture_seq)` and requires it to equal the read-phase verified identity, or the row just inserted.
    - On mismatch nothing is deleted. Cleanup is NULL with reason `changed`.
    - Capture becomes `skipped_changed`, except that a cached failure at an unchanged R keeps its code.
    - Leases are process-local, so this is the cross-process guard.
  - The standalone writer also rechecks active lifecycle, `owner_id` and R, with the same mismatch handling.
  - Interpretation, recorded per review: design §3's "with no capture needed" includes a cached deterministic failure. The verified anchor still protects recovery, so ordinary age/size retention continues there. The unit that first fails deletes nothing. That one-unit asymmetry is intentional.
  - Never deleted:
    - the verified anchor and pinned rows (both still count toward the size quota);
    - manual and protection rows (never candidates).
  - Unusable latest: `cleanup_suspended`, `latest_unusable`, no deletion. Only a cached-failure unit (capture not attempted) reaches it; a unit whose capture attempt fails evaluates no cleanup, so its cleanup stays NULL.
  - **A unit whose capture attempt fails deletes nothing**: no standalone cleanup in that unit.
- **D7 Status** (amended by review M2/M3). Status uses UPDATE-then-INSERT, never an UPSERT, because the `status_insert` guard fires before conflict resolution. It never writes `last_capture_seq`.
  - Every persisted unit also writes `checked_at=now`.

  | Unit situation | `capture_status` | Revision fields |
  | --- | --- | --- |
  | absent, stopped, lease/slot busy, SQLite writer busy | not persisted | — |
  | recycled / unowned at read | `skipped_recycled` / `skipped_unowned` | untouched |
  | `unchanged` / `checked` decision committed | same | `last_checked_revision=R`, `failed_revision=NULL` |
  | cached deterministic failure | cached `failed_limit`/`failed_invalid` | untouched |
  | captured | `captured` | `last_checked_revision=R`, `failed_revision=NULL`, `last_captured_at=now` |
  | capture/encode/new-verify deterministic failure (D8) | `failed_limit` / `failed_invalid` | `failed_revision=R` |
  | other pre-writer failure, low space | `failed_internal` / `failed_storage` | untouched |
  | deadline before a writer | `deadline_exceeded`; a cached unit keeps its code | untouched |
  | writer recheck mismatch | `skipped_changed`; a cached unit at unchanged R keeps its code | untouched |
  | publish transaction/commit fault | follow-up `failed_internal`/`failed_storage` | untouched |
  | standalone cleanup transaction fault | follow-up keeps the decision row above | as that row |

  - `cleanup_status` is the plan's projection (`cleanup_complete|cleanup_partial|limits_unmet`) or `cleanup_suspended` with reason `latest_unusable`.
  - Otherwise it is NULL, with `cleanup_reason`:
    - NULL when not evaluated: lifecycle skip, a failed capture attempt, or both rules disabled;
    - `changed` for a writer recheck mismatch;
    - `cleanup_failed` for a cleanup transaction fault;
    - `deadline_exceeded` when the deadline hits before the cleanup writer.
  - `cleanup_reason` is the open `str|None` already in the status DTO (`schemas/design_quick_history.py:130`). S2b documents this closed set in the contract.
  - Follow-up and failure writes are best-effort. They are skipped once stop is set, logged on failure and never retried within the unit.
  - After any publish-phase failure (low space, transaction or COMMIT fault) and after a standalone cleanup fault, the follow-up re-reads the latest scheduled identity. If it has moved, nothing is written: the outcome is uncertain and the next unit settles it, so a committed capture is never labeled failed. (The standalone guard was added after delta review #2.)
- **D8 Error mapping** (amended by review M1). Only content failures raised before the writer are cached:
  - by `capture_project_design`, `encode_quick_design` or the new-payload round-trip decode;
  - with code `SNAPSHOT_LIMIT_EXCEEDED` (`failed_limit`) or `SNAPSHOT_INVALID` (`failed_invalid`).
  - Everything else is not cached:
    - registry/dialect `SNAPSHOT_SCHEMA_UNSUPPORTED` (code drift) and writer-side helper 413s are `failed_internal`;
    - SQLite locked/busy is `skipped_busy` (not persisted);
    - disk-full, I/O or `OSError` from the space probe is `failed_storage`;
    - anything else is `failed_internal`.
  - Logs carry project ID, codes, counts and exception type only, never design data.
- **D9 Deadline and stop** (amended by review M3):
  - The cooperative 30 s monotonic per-project deadline and the stop event are checked:
    - after latest verification and before capture, inside the read snapshot;
    - after encoding and before the writer.
  - Deadline means `deadline_exceeded` with no publish. Stop means an internal `stopped` with no publish and no write.
  - A running SQLite statement, capture or decode is never interrupted.
  - The drain upper bound is therefore not "30 s + 5 s". It is the in-flight phase (latest decode or capture, or encode up to the maximum row) plus at most one 5 s busy wait and the writer hold. S2b measures it (E5) rather than promising a constant.
- **D13 Memory:** keep only the latest row's identity, `source_revision` and `restorable_hash` after verification. Drop the decoded design and payload before capturing; encoding peaks at about 394 MB on the maximum row (`f2-measurements.md:46`).
  - Every handled exception is reduced to codes (`_Failure`) inside its `except` clause. A capture, encode or round-trip failure therefore keeps no traceback, and the captured design is released before the failure record is written (delta review #1).
- **D14 Lease interactions (documented, tested):**
  - While a unit runs, its shared lease makes an in-process explicit quick delete return 409 `BASELINE_BUSY`.
  - `reserve_project_history_purge` raises `BASELINE_BUSY` the same way. The recycle-bin job logs it and retries on its next round.
  - Acquisition is nonblocking, so there is no deadlock.
- **D10 Clocks:**
  - `created_at` is the injected or `utcnow` naive UTC value.
  - Newest and oldest come only from `capture_seq`.
  - Equal-time rows (`created_at == cutoff`) are retained; backward and future clocks retain.
- **D11 No side effects:** no file, rendering or Agent calls, no design-revision or fingerprint change, no logged payload.
- **D12 Shared queries:**
  - Make these `design_quick_reader.py` helpers public and parameterize them by `(session, project_id)`:
    - the retention-row query;
    - the active-pin query;
    - the lifecycle classification;
    - stored-row decode.
  - Move pure `age_cutoff` to `design_quick_retention.py`, re-exported by the reader.
  - The preview and the job then share one predicate. Preview output stays unchanged, pinned by the existing preview tests.
  - Add `c6_heavy_slot()` beside the leases. Reuse `begin_snapshot` from the access service for the explicit `BEGIN` / `BEGIN IMMEDIATE`. pysqlite never begins for a SELECT, so this is required before the first lifecycle read.

## S2b Decisions (finalized 2026-12-02 after S2a acceptance; amended by the approach-review dispositions below)

- **E1 Round** — new `backend/src/services/design_quick_round_service.py`:
  - `run_quick_round(*, stop=None, session_factory=_app_session, policy_loader, now=datetime.utcnow, clock=time.monotonic, unit=run_quick_project_unit, page_size=100) -> QuickRoundResult`, where `QuickRoundResult` holds the round status, units run, captured, busy, failed, deleted rows/bytes and `persisted`. Synchronous; worker-thread safe.
  - The policy is loaded once at round start, uncached (`load_config().design_history.quick`; M1 below), so a saved policy applies from the next round, within 300 s.
  - Enumeration: keyset pages of 100 project IDs (`id > after ORDER BY id LIMIT 100`), each page in its own short session. All projects are enumerated; lifecycle skips stay the unit's job (D7).
  - A stop check runs before every page and every unit. Each unit gets a fresh `now()`.
  - Per-project isolation: a unit that raises (only a non-BUSY admission error can) is logged as WARNING with project ID and exception type, counted as failed, and the round continues.
  - A config or enumeration failure ends the round as `failed_internal`.
  - Round row: UPDATE-then-INSERT `key='round'` (`project_id NULL`, `last_capture_seq=0`) with `round_status` and `checked_at`.
    - `completed` only if no stop arrived before the round finished, even during its last unit; `stopped` otherwise (lead fix refined by delta review #1, see "S2b Progress"); `failed_internal` as above.
    - Every round write is best-effort: one attempt, logged on failure, never retried.
    - `disabled` is never written; it stays reserved. Disabled is shown by the live flags (E3).
  - Logging: one summary line per round, at INFO when anything was captured, deleted, busy or failed, or the round did not complete, and at DEBUG otherwise. No design content.
- **E2 Loop** — `background_jobs.py`:
  - `_quick_history_loop(stop, *, run_round, monotonic, sleep, interval=300)`: a startup round at once, then rounds at due times `start + k·300 s`. After an overrun, missed slots are skipped: no catch-up and, with one task, no overlap.
  - Each round runs in one worker thread through `await_with_drain(asyncio.to_thread(run_round, stop))`. A round exception is logged and the loop continues. `CancelledError` propagates only after the drain.
  - `start_background_jobs(app)` also creates `app.state.quick_history_stop` (a `threading.Event`) and `app.state.quick_history_task`.
  - `stop_background_jobs(app)` sets the stop event **before** cancelling any task, then cancels and awaits each task as today, then clears the state.
  - Drain bound, restating D9: the in-flight unit phase, plus at most one 5 s busy wait for that unit's writer, plus the best-effort `stopped` round write, itself at most one 5 s busy wait. Measured in E5, not promised as a constant.
- **E3 Truthful flags:**
  - `quick_history_available(app) -> bool`: the quick task exists and is not done.
  - DTO `automatic_capture_available` and `automatic_cleanup_available` become `bool`. `history_status(..., *, automatic)` and `cleanup_preview(..., *, automatic)` take the value from the router (`request.app`).
  - Under `CRF_DISABLE_BACKGROUND_JOBS` both stay false, so the existing hermetic assertions still hold.
  - `test_background_jobs_flag.py`: the enabled-start test also patches the quick round runner (no DB access) and stops every job through `stop_background_jobs`.
- **E4 Docs:** README zh/en, `backend/.claude/CLAUDE.md`, `.claude/index.json` and the contract.
  - Replace the "no 5-minute capture or automatic cleanup" statements.
  - Contract lines 1623/1624: flags become live booleans; add the round semantics. `disabled` is reserved, and a recorded round may be historical, left by an earlier enabled process.
  - Disclose the disable env, the single-node limit, the drain bound and the M4 purge extrapolation. M4 itself stays with the human.
- **E5 Measurements:** an opt-in `test_design_quick_round_measurement.py`, skipped unless `CRF_C6_S2B_MEASURE=1`, following the `CRF_C6_F2_SCALE` precedent. It is hermetic and synthetic, uses `tmp_path`, and runs once with results recorded here:
  - an unchanged round time with a near-maximum latest row, which verification decodes;
  - shutdown drain time with an in-flight unit through the real loop and `stop_background_jobs`;
  - round time with one project behind a held external writer at the production 5 s busy timeout;
  - a deadline unit, with an injected short deadline.

### S2b Approach Review — Dispositions (Opus `s2-approach-review`, advisory; lead-verified 2026-12-02)

No BLOCKER/HIGH. Every cited anchor was re-read before deciding; these lines amend E1–E5 above.

- **M1 adopted (contract gate).** `cross-stack-contracts.md:1622` leaves P2 (`lru_cache` miss/read versus replace+clear stale insertion) unfixed and requires review before a producer consumes the policy. The round's default loader is therefore the uncached `load_config().design_history.quick`, read once per round; any load error ends the round `failed_internal` before any unit runs (fail closed). Test: a stale cached `get_config` value versus the file — the round uses the file. Admin policy GET keeps the disclosed P2 limitation.
- **M2 adopted.** uvicorn 0.27.1 skips `lifespan.shutdown()` on force-exit (second SIGINT; `server.py:296-297,332-334`), so `stop_background_jobs` never sets stop and the drain would wait for the rest of the round. The loop's first cancellation now sets stop before draining (worker shielded; a worker error during that drain is logged and the cancellation stays the outcome). Test: cancel without `stop_background_jobs`; the in-flight round observes stop and the drain ends promptly. SIGTERM/systemd is unaffected.
  - **Premise corrected by the delta review (#2, lead-verified):** `stop_background_jobs` does run on that path. `asyncio.run` teardown cancels the lifespan task too, and its `finally` (`main.py:154-157`) awaits `stop_background_jobs`. The real gap was the `to_thread` wrapper Task: teardown cancelled it with the others, so the drain returned at once and later lifespan cleanup could overlap the unit. The worker is now an executor Future. The loop's own `stop.set()` is kept for cancels of the loop task alone.
- **M3 adopted.** (a) Browser logout: no server logout route exists; the job never consumes a browser credential. The lifespan test shows anonymous and expired-token requests are rejected while the loop stays alive and its next due round still runs (short interval via a test-only `functools.partial` of the loop, no production seam). (b) Restart: start/stop/start on one app yields a fresh unset stop event, a new task, an immediate startup round and the flag true again. (c) An API test runs real rounds on the API engine and shows status distinguishing captured/unchanged/failure items and the round, with the flag true while live and false when disabled.
- **LOW, adopted:** keep the best-effort `stopped` write (Q2; the loop starts no round once stop is set; the quick task is awaited last). E4 defines availability as loop liveness with freshness from `round.checked_at`, and `automatic_cleanup_available=true` with `exclusion_reason=disabled` as "policy off" (Q4). E4 discloses that the desktop tray quit (`app_launcher.py` `os._exit(0)`) has no lifespan and no drain; only SQLite atomicity protects it. E5 adds an event-loop heartbeat max-gap during an unchanged round over a near-max latest row (Q3, GIL), the drain with stop raised at the start of `_capture` on a near-max design, and the drain with the unit writer and the `stopped` write both behind a held writer. `conftest.py` forces `CRF_DISABLE_BACKGROUND_JOBS=1` (was `setdefault`) with a guard in `test_test_environment_isolation.py`, so an exported `0`/empty value cannot start the default-on loop in tests.
- **Not adopted (recorded):** a loop-owned thread-safe running flag instead of reading `Task.done()` from the threadpool — the read is benign in CPython. Q3 write amplification needs no narrowing (writers hold the lock for milliseconds).

## Risk Dispositions (lead)

- **F2 extrapolation (about 2.9 GB in a single hard delete ≈ 5 s, this host) — human-owned pre-deployment decision (review M4):**
  - S2's own DML stays within the measured budgets, but S2 is the only producer of the history that final/recycle purge must delete.
  - Under the default policy, scheduled history per project is bounded only by 2016 × stored bytes (≤32 MiB per row).
  - A project storing about 1.5 MB per capture and changing continuously passes about 2.9 GB within 7 days. Purge hold is dominated by a cold read of the whole history: 3.48 s at about 2.04 GB on this host, a 29% margin.
  - Recycle-bin auto-purge is off by default, but an admin purge or an enabled recycle rule could hold the writer past the 5 s busy timeout of concurrent editors.
  - Design §2 returns such scale/save-contention trade-offs to the human.
  - Lead decision: this does **not** block implementing S2a/S2b in the worktree, because nothing runs outside hermetic tests without a separate deployment authorization.
  - **Before default-on capture runs anywhere outside tests**, the human chooses one of:
    - (a) accept with disclosure and visible retained bytes;
    - (b) a default size rule, which changes the PRD default "size rule initially off";
    - (c) a separately authorized bounded-batch quick-history purge.
  - The lead's recommendation is (a) for now, with a revisit before any real-data rollout.
- **Writer margin 29% (3.54 s):** this belongs to purge items. S2 batches stay within the measured 500 rows / 64 MiB budgets.
- **Shutdown drain:** bounded by the in-flight phase plus at most one 5 s busy wait and the writer hold (D9). Measured in S2b, not promised as a constant.
- **Multiple processes:** leases and the slot are process-local. The writer rechecks (publish identity, H1 anchor identity, lifecycle/owner/R) prevent stale publication, duplicates and unverified-anchor deletion across processes. The single-node limitation is documented, as for the recycle bin; production runs one worker (`main.py:487`).
- **D4 short-circuit cost:** after a protection insert (S3) or explicit deletion of the max-seq scheduled row, every round repeats capture and encode until the next scheduled capture. This is correct but costs CPU. Revisit in S3 (for example, a checked-anchor column). It is not changed in S2.

## RED-first Test Plan

### S2a — `backend/tests/test_design_quick_capture.py` (hermetic, real file-backed WAL)

1. **First capture and dedup:**
   - initial capture (seq 1, origin scheduled, `source_revision=R`, status fields);
   - unchanged (no row, latest decoded);
   - restorable change (seq 2).
2. **Non-restorable changes:**
   - list-order-only and Logo-reference-only changes give `checked`, and the next unit gives `unchanged` without capture (spy);
   - A→B→A against latest A gives `checked`.
3. **Stale short-circuit guard:** explicit deletion of the checked latest at an unchanged R gives a new capture, with the next sequence number and no reuse.
4. **Corrupt latest:**
   - recaptures even at an unchanged R, then cleanup resumes and the corrupt row follows age eligibility;
   - with a cached failure, the result is `cleanup_suspended/latest_unusable` and nothing is deleted.
5. **Failures:**
   - `failed_limit` and `failed_invalid` are cached at R (no second attempt), and capture retries after R changes;
   - transient failures are not cached;
   - failed attempts delete nothing.
6. **Busy and concurrent changes:**
   - lease conflict, heavy slot held, and SQLite writer busy (short-timeout seam) give `skipped_busy`;
   - a concurrent design write or latest deletion between phases gives `skipped_changed`;
   - all of these retry next unit.
7. **Lifecycle:** recycled and unowned (NULL or missing owner) skip capture and cleanup with history retained.
8. **Age cleanup:**
   - oldest-first; anchor retained even when old; protection and pinned rows retained, including the conservative expiry second;
   - equal-time, backward and future clocks retain;
   - ordering follows `capture_seq` under non-monotonic `created_at`.
9. **Size cleanup:**
   - rule on: the per-project quota counts the anchor and pins;
   - `limits_unmet` is visible.
10. **Budgets:**
    - 501 eligible rows: 500 deleted (`cleanup_partial`), the rest next unit;
    - a 64 MiB boundary exact versus +1 byte;
    - a large row blocks later ones.
11. **Storage and commit faults:**
    - low space gives `failed_storage` with no insert and no delete;
    - an injected in-transaction or commit fault keeps every old row and records a failure status.
12. **Deadline and stop:**
    - deadline exceeded or stop set before the writer means no publish;
    - a deadline in a cached unit keeps the cached code.
13. **Isolation:**
    - no design revision, Agent fingerprint or file change;
    - the unit's own Session;
    - logs carry no payload.
14. **Cross-process and race guards (review gaps):**
    - the anchor deleted from a second connection before the standalone writer deletes nothing (H1);
    - two units without process-local leases publish exactly once, the other `skipped_changed`;
    - recycle, owner transfer, `rotate_project_design_identity` or purge between phases;
    - a commit mid-capture never leaks into the payload (one coherent read);
    - a pin inserted after the read is honored;
    - an equal-content max-seq protection row still allows scheduled capture;
    - a restart with a new engine causes no duplicate and honors the cache;
    - un-recycle or owner restore resumes eligibility.
15. **Content and failure scoping:**
    - captured payload equals `capture_project_design`, including unplaced definitions, legacy `field` rows, paper orientation and annotations;
    - code-drift `SNAPSHOT_SCHEMA_UNSUPPORTED` is not cached (M1);
    - a standalone cleanup fault keeps the capture decision and cache (M2);
    - the in-process lease makes an explicit delete busy during a unit (D14).

### S2b — `backend/tests/test_design_quick_round.py` and `test_background_jobs_flag.py` additions

- Paging over 100 projects; stop between projects; per-project failure isolation.
- Enumeration failure gives `failed_internal`; round status upserts.
- The loop runs once at startup, then on due time, with no catch-up after an overrun (injected clock/sleep).
- Cancel during a round:
  - stop is set first;
  - the drain waits for the in-flight unit;
  - `CancelledError` then propagates;
  - the drain time is measured.
- Disabled env creates no quick task. The start/stop wiring works.
- Truthful flags are false or true by loop state; the DTO accepts `bool`.

## Opus Advisory Approach Review (2026-12-02) and Lead Decision

- **Reviewer and scope:** read-only Opus subagent `s2-approach-review`. It created and changed no files and ran no tests.
- **Verdict:** no BLOCKER; 1 HIGH, 4 MEDIUM, several LOW.
- **Cleared:** D4 found sound, with no counterexample across deletion, protection rows, multiple processes and rotation. Also cleared: D2 order, the D5 publish recheck, D3, D10–D12, the E2 drain semantics, non-persisted lease/slot busy, and NULL cleanup when not evaluated.
- **Main verified the cited anchors before acting:**
  - registry/dialect 409 (`design_snapshot_service.py:189-197`);
  - busy timeout 5000 on every connection (`database.py:74`);
  - open `cleanup_reason: str|None` (`schemas/design_quick_history.py:130`);
  - the Logo reference is the SHA-256 of the path string (`design_snapshot_service.py:256`);
  - owner/recycle do not advance R (`design_revision_service.py:37`).
- **Dispositions (the review is advisory; main decides):**
  - H1 accepted (D6 anchor recheck).
  - M1 accepted (D8 scope).
  - M2 accepted (D7 table, follow-up keeps the decision).
  - M3 accepted (writer-busy not persisted, extra check, best-effort writes skipped when stopping, bound restated).
  - M4 becomes a human-owned pre-deployment decision (Risk section), not an implementation blocker.
  - LOW accepted:
    - UPDATE-then-INSERT;
    - live-task flags;
    - `disabled` reserved in the contract;
    - per-unit clock;
    - follow-up after a commit exception;
    - freeing the decoded latest;
    - documented lease interactions.
  - Deferred: comparing `restorable_design_hash` before compressing. It would double-validate on every real change, and the repeated-recapture cost is an S3 concern.
- **Lead decision (under the human's 2026-12-02 delegation): S2 start GO for S2a** with the amended D1–D14.
  - S2b decisions are finalized after S2a acceptance.
  - No threshold, PRD, deployment, Git or real-data action follows.

## Baseline

- Prechange full backend, run in the background on unchanged source/tests:
  - log `/tmp/crf-c6-s2-baseline-backend-20261202.log`
  - coverage JSON `/tmp/crf-c6-s2-baseline-coverage-20261202.json`
  - script `/tmp/crf-c6-s2-run-baseline.sh`
- Result 2026-12-02: `3572 passed, 1 skipped, 3326 warnings in 568.77s`, exit 0.
  - The run count includes the six harness tests added by the F2 product-read-floor adaptation.
  - Coverage, all: 13417/14619 = 91.7778%. Coverage, src: 13234/14402 = 91.8900%.
  - Per module:
    - `background_jobs.py`: 43/70, missing 34–87 loop bodies;
    - `design_quick_reader.py`: 151/151;
    - `design_quick_storage_service.py`: 70/70;
    - `design_quick_retention.py`: 59/59;
    - `design_baseline_state_service.py`: 42/42;
    - `design_quick_codec.py`: 118/118;
    - `schemas/design_quick_history.py`: 131/131.
  - Log SHA `38386494602bda4f652e0ac110b46a0de79c4ef0a472f689ccf98f9e004d1c10`; JSON SHA `25c265ddeed774bda4edb85bcbb81a526332aeb288c37c4d7c76468aa5185755`.
  - The ignored coverage data files under `backend/` come from the standard coverage command.

## S2a Progress (2026-12-02)

- **Files:**
  - new `backend/src/services/design_quick_capture_service.py` (`run_quick_project_unit`, `QuickUnitResult`, `MIN_FREE_BYTES`, `database_free_bytes`);
  - D12 in `design_quick_reader.py` (public `decode_stored_quick_design`, `retention_rows`, `active_pin_ids`, `project_lifecycle_query`, `project_lifecycle`; preview output unchanged) and `design_quick_retention.py` (`age_cutoff`, re-imported by the reader);
  - `c6_heavy_slot()` in `design_baseline_state_service.py`;
  - tests `quick_capture_helpers.py`, `test_design_quick_capture.py`, `test_design_quick_capture_cleanup.py`;
  - `test_design_quick_delete_api.py`: the two "never decode" patch targets renamed to the public name, assertions unchanged.
- **RED:** both new test files failed at collection with `ImportError` for the missing module.
- **GREEN, focused:** 56 passed on the first implementation run; 57 after the log-level test below.
- **Existing related suites after the D12 refactor:** all `test_design_quick_*.py` plus `test_design_baselines.py` gave 695 passed, 1 skipped.
- **Mutation probes** (throwaway plugin `/tmp/crf-c6-s2a-mutants/s2a_mutants.py`, source untouched). Each mutant was caught:
  - no H1 identity recheck: 3 failures;
  - no owner/lifecycle recheck: 2;
  - no high-water clause: 1;
  - pins read in the read phase: 1;
  - failing unit cleans: 2;
  - all-INFO logging: 1.
- **Test-design refinement:** the byte-budget test lowers `storage.MAX_DELETE_BYTES` to 64 KiB instead of writing more than 64 MiB per case. This follows the precedent in `test_design_quick_storage.py:214`; the real 64 MiB constant stays pinned at `:331`.
- **Lead implementation decisions** (within D1–D14):
  - stop is also checked before admission;
  - the default free-space probe is `shutil.disk_usage` on the DB directory; a non-file DB raises `OSError`, which maps to `failed_storage`;
  - lifecycle-skip status writes use the best-effort writer, so `persisted` reports the outcome;
  - routine recorded outcomes (`unchanged`/`checked`/lifecycle skips with no deletion) log at DEBUG, everything else at INFO/WARNING;
  - failure log lines say `failure=` rather than `capture_status=`, because a standalone cleanup failure keeps the capture decision.
- **Test-plan gap check** (items 1–15 against the written tests). Three tests added, focused total now 61 passed:
  - a missing-owner lifecycle case: legacy dangling `owner_id` maps to `skipped_unowned`, then resumes;
  - pinned rows count toward the size quota;
  - stop set between phases (after verification, after encoding): no publish and no status write.
  - Each is guarded by a mutant: phase-stop removal caught by 4 tests, owner-id lifecycle by 1, pins excluded from the quota by 3.
  - The pin expiry-second boundary is already pinned by the now-shared predicate test, `test_design_quick_cleanup_preview_api.py:230-250`.
- **First full regression** (`/tmp/crf-c6-s2a-run-full.sh`, started before the log-level change): `3628 passed, 1 skipped` in 588 s, exit 0, i.e. baseline 3572 plus the 56 S2a tests at start.
  - Its coverage JSON is **not usable**: the capture module was edited mid-run, so recorded line numbers no longer matched the source at report time. Even import-time lines read as missed.
  - The run still counts as test evidence. Coverage is re-measured in the final full run, with no file edits during the run.
- **Uncovered-path tests** (D7 semantics). Focused total now 73 passed; capture module 99% focused coverage:
  - a commit that succeeds and then raises keeps the committed `captured` status, with nothing relabeled;
  - an unwritable failure record is logged and the unit continues;
  - stop or purge before the failure record writes nothing;
  - a missing project reports absent;
  - read-phase failure mapping (internal / busy / storage, nothing cached or deleted);
  - a busy standalone writer is not recorded;
  - default free-space probe, file-backed and in-memory;
  - non-busy admission errors propagate.
  - Remaining uncovered: `_app_session`, the production default factory that S2b wires.
- **Opus advisory delta review** (`s2a-delta-review`). The lead verified each anchor; dispositions:
  - #1 LOW, memory: a capture/encode/round-trip failure kept its traceback, and with it the captured design, alive through the failure record. Fixed with `_Failure`/`_describe` (codes only, built inside each handler). RED first: a weakref probe saw the design alive at the record.
  - #2 LOW: the standalone failure follow-up now carries the latest-identity guard. RED first: it recorded after the latest moved. Low space also uses the guarded publish-failure path, and `_publish_failed` is merged into `_failed`.
  - #3 LOW, doc: D6 now says only cached-failure units reach `cleanup_suspended`.
  - #4: already covered by the commit-then-raise test.
  - #5 MEDIUM, test gap: two cached-unit mismatch tests. A deleted anchor keeps the cached code with reason `changed`; a revision move gives `skipped_changed` with `failed_revision` untouched.
  - #6: `contend_first_writer` blocks only the first writer, so both busy tests now show "not recorded" rather than "recording blocked".
  - #7: post-encode deadline; lease/slot release after a refused admission; the D14 test also covers `reserve_project_history_purge`. Absent-at-read and the follow-up absent check were already covered.
  - The `_record_lifecycle` stop branch is kept, for consistency with the other stop outcomes, and is now tested.
- **Opus re-check of the fixes:** no introduced defect, nothing above LOW.
  - Adopted, tests only:
    - the purge race logs no "status not recorded" warning;
    - a content-code read-phase error maps to `failed_internal`;
    - the weakref probe no longer calls `gc.collect()`, so a reference cycle would also fail;
    - the after-verification stop asserts that no capture ran;
    - the cached-deadline test asserts `cleanup_reason`.
  - Not adopted; known limits, pre-existing and self-correcting on the next unit:
    - a standalone COMMIT that succeeds and then raises is relabeled `cleanup_failed`;
    - a failed mismatch commit on a revision-only change still writes the old decision;
    - the encoded payload (≤32 MiB compressed) stays referenced through the checked, deadline and publish-failure paths. This is bounded and does not raise the peak.
- **Mutation probes after the fixes** (same throwaway plugin). All 22 were caught:
  - the 9 earlier probes again, now with more catching tests (identity recheck 4, failing unit cleans 3, phase stop 5);
  - delta probes: retained exception 1; follow-up ignoring the latest 2; busy persisted 3; cached mismatch never kept 1; cached mismatch ignoring revision 1; no post-encode check 2; lifecycle stop ignored 1; leaked admission 1.
    - The leak probe first had to retain the popped callbacks. A dropped stack lets CPython finalize the generator context managers, which releases the lease anyway.
  - re-check probes: no follow-up absent check 1; read-phase errors cacheable 1; first checkpoint skipped 4; deadline reason dropped 3; GC-only cycle keeping the design 1.
- **Full regressions with coverage:**
  - after the fixes: `3652 passed, 1 skipped` in 557 s, exit 0. Log SHA `c1b9d311a9593e49d8cc9fa8c0f589a50d6517885d733ecc7438a9077909c28f`.
  - **final tree** (after the test-only re-check changes): `3653 passed, 1 skipped` in 560 s, exit 0, with no file edits during the run.
    - Coverage 91.9621% all (13775/14979) and 92.0742% src (13592/14762), against the 91.7778% / 91.8900% baseline.
    - Per module: capture 346/348 (only `_app_session`), reader 147/147, retention 67/67, state service 50/50.
    - Log SHA `e6576aea08c2708d225f6e07b4dacaf8f54b39507ab7a8d5514e0d97cff653dd`; JSON SHA `2a675992b06eea4363688881cd44247676dfb3748c172433be7f7aafdcd07b2f`.
  - The focused total is 81 passed.
- **Lint and security pass:**
  - `ruff format --check` is clean.
  - `ruff check` is not a project gate. It reports only patterns already present in existing modules: fixture-import F811/F401, naive-UTC DTZ, and the intended broad `except` (BLE001).
  - No new input surface, routes, files, Agent or credential access. Logs carry IDs, codes and exception type names only; status writes are parameterized ORM statements.
- **Acceptance (2026-12-02):** S2a accepted by the lead. M4 stays with the human before any non-test enablement. S2b is next. Nothing is committed, merged or deployed.

## S2b Progress (2026-12-02)

- **Files:**
  - new `backend/src/services/design_quick_round_service.py`. As implemented: `run_quick_round(*, policy_loader=configured_quick_policy, stop=None, session_factory=_app_session, now=datetime.utcnow, unit=run_quick_project_unit, page_size=100, **unit_options) -> QuickRoundResult`. There is no round-level `clock`; `clock`/`free_bytes`/`deadline_seconds` reach each unit through `unit_options`.
  - `background_jobs.py`: `QUICK_HISTORY_INTERVAL_SECONDS`, `_run_quick_round_sync`, `_run_round_draining`, `_quick_history_loop`, `quick_history_available`, plus the start/stop wiring (stop set first, quick task awaited last).
  - `design_quick_reader.py` (`history_status`/`cleanup_preview` take a keyword-only `automatic`), `schemas/design_quick_history.py` (field comments only) and `routers/design_baselines.py` (passes `quick_history_available(request.app)`).
  - tests:
    - new `test_design_quick_round.py` (36 items after the re-check) and `test_quick_history_loop.py` (20);
    - new opt-in `test_design_quick_round_measurement.py` (5 items, skipped by default);
    - additions to `test_background_jobs_flag.py` and `test_test_environment_isolation.py`, plus the quick-runner patch in `test_docx_temp_isolation.py`'s enabled-start test;
    - `quick_capture_helpers.make_quick_db`;
    - `conftest.py` forces `CRF_DISABLE_BACKGROUND_JOBS=1`.
- **RED (each confirmed before GREEN):**
  - round module `ImportError`;
  - missing loop/flag attributes;
  - the router calling the reader without `automatic` returned 500;
  - stale cached policy used (M1);
  - a bare cancel did not raise stop (M2);
  - the env guard failed with `0` exported;
  - an interrupted final unit was recorded `completed` (below);
  - after the delta review: a stop during the final unit whose record was suppressed or which finished still gave `completed`; a round whose only event was a cleanup fault counted no failure and logged at DEBUG; a forced-exit teardown ran later lifespan cleanup before the in-flight round finished.
- **GREEN, focused:**
  - 147 passed on round, loop, flag, isolation, history API and cleanup-preview API after the approach-review fixes;
  - 132 passed on capture, capture-cleanup, round, loop, flag and isolation after the stop fix below;
  - 119 passed on round, loop, docx isolation, flag, isolation and `await_drain` after the delta-review fixes.
  - No new warnings; only the pre-existing Starlette `BlockingPortal` and JWT key-length warnings appear.
- **Approach-review dispositions:** see "S2b Approach Review — Dispositions" above (M1, M2, M3 and the adopted LOWs).
- **Contract-verification fix (lead):** while checking each new contract claim against the code, a stop arriving during the final unit of the final page left the round `completed`, although that unit reported `stopped`. With a single project, every in-round stop hit this.
  - RED: a parametrized test failed for the interrupted case.
  - First fix: a unit result with `stopped=True` ended the round `stopped`. Delta review #1 below replaced it with a stricter round-level rule.
- **Opus delta review** (`s2b-delta-review`, advisory). No CRITICAL, HIGH or MEDIUM; 5 LOW plus doc nits. The lead re-read every cited anchor before deciding:
  - **#1 adopted, stricter:** a stop could suppress the last unit's record without `stopped=True` (`_follow_up` skips on stop), so the round said `completed`. Rule now: `completed` only if no stop arrived before the round finished. This is checked after the final page; the per-unit check became redundant and was removed. It avoids changing the accepted S2a unit. Test: three last-unit outcomes (interrupted, record suppressed, finished) all give `stopped`.
  - **#2 adopted, with a code change:** see the M2 correction above. A RED teardown test showed the order "shutdown cleanup, round finished". The worker is now `loop.run_in_executor(None, contextvars.copy_context().run, run_round, stop)`, and the order is reversed. Docs fixed: the contract row and Wrong/Correct, the module docs, and the `_cancel_in_flight` docstring. E5 ran before this change, but its graceful-path drain is unchanged.
  - **#3 adopted:** `test_docx_temp_isolation.py`'s enabled-start test now patches `_run_quick_round_sync`. A cancel-probe test pins "stop before any cancel". The graceful-stop test is renamed to what it pins.
  - **#4 adopted:** `_Tally` counts `cleanup_reason=cleanup_failed` as a failed unit, so such a round logs at INFO. The exact classification is pinned: five failure codes and cleanup faults count, seven success/skip codes do not.
  - **#5 adopted:** new tests for no page read after stop, codes-only round logs (no message, no `exc_info`), and INFO for an unrecorded completed round.
  - **Doc nits adopted:** the README "about 2016, not a hard cap" wording (restarts, active pins); the writer hold in the drain bound; missing or empty config means defaults, as at startup; the Windows open-handle note.
  - **Not verified, recorded:** a real uvicorn process with signals end to end (the teardown test emulates the forced return path), Windows desktop, and Python ≥3.12 executor-shutdown behaviour.
- **E5 measurements** (run once; WSL2 x86_64, Python 3.10.21, production `busy_timeout` 5000 ms and `synchronous=NORMAL`; synthetic `tmp_path` DBs):
  - near-max rows (payload JSON 33,488,894 bytes): capture round 4.456 s with max event-loop gap 0.084 s; unchanged round 1.827 s with max gap 0.103 s;
  - drain with stop raised at the start of a near-max capture: 3.808 s;
  - drain with the unit writer and the `stopped` write both behind a held writer: 10.017 s, within systemd `TimeoutStopSec=30`;
  - round with one project behind a held writer: 5.053 s (4 units);
  - 0.5 s deadline unit: 4.321 s, failed=1.
  - Output `/tmp/crf-c6-s2b-e5-measure-20261202.txt`, SHA-256 `8d8386c1f0b482b698c444dbeee43f94705bcb6fb6c8d486096ff4daf2d11274`.
- **Docs and contract (E4):**
  - README zh/en: automatic quick history, plus stopping, performance and capacity notes, including the M4 disclosure;
  - `backend/.claude/CLAUDE.md` and `.claude/index.json`;
  - new contract subsection "C6 S2 Automatic Quick History", with S1b amendments: P2 avoided by the producer, live flags, reader signatures, Base case;
  - `quality-guidelines.md` "Test Session Isolation": the forced disable;
  - `database-guidelines.md`: a pointer to the S2 contract.
- **Lint:** `ruff format --check` is clean. `ruff check` is not a project gate (`ruff.toml` enables no lint rules) and reports only patterns already accepted in S2a and pre-existing modules.
- **Mutation probes:** throwaway plugin `/tmp/crf-c6-s2b-mutants/s2b_mutants.py`; source untouched. The focused set was round, loop, flag, history-API and cleanup-preview-API; the baseline gave 144 passed. All 16 mutants were caught:
  - round:
    - cached `get_config` policy: 1;
    - no stop check between units: 1;
    - an interrupted unit ignored: 1;
    - descending keyset pages: 6;
    - unit exception not isolated: 1;
    - insert-only round row: 2;
    - all-INFO round logs: 1;
    - policy per unit: 1;
    - one shared clock value: 1.
  - loop:
    - no stop on cancel (M2): 1;
    - no drain: 1;
    - catch-up after an overrun: 1;
    - the loop dies on a round error: 1;
    - a round after stop: 1.
  - flags:
    - hardcoded false: 5;
    - ignores `done()`: 1.
  - Output: `/tmp/crf-c6-s2b-mutants/mutants-20261202.txt`.
- **Mutation probes, round 2** (after the delta-review fixes; `/tmp/crf-c6-s2b-mutants/s2b_mutants_r2.py`). Every mutant ran the round, loop and flag suites; flag mutants also ran the history and cleanup-preview API suites. The baseline gave 162 passed. All 23 mutants were caught:
  - round:
    - cached policy: 1;
    - no stop check between units: 1;
    - no end-of-round stop check: 3;
    - no before-page stop check: 1;
    - descending pages: 9;
    - unit exception not isolated: 1;
    - exception text in the unit log: 1;
    - tracebacks in round logs: 4;
    - insert-only round row: 2;
    - all-INFO logs: 1;
    - quiet rule ignoring `persisted`: 1;
    - cleanup fault not counted: 2;
    - policy per unit: 1;
    - one shared clock value: 1.
  - loop:
    - no stop on cancel: 1 (the bare-cancel stop test);
    - no drain: 2 (the drain test and the forced-exit teardown test);
    - `to_thread` Task worker: 1 (the forced-exit teardown test);
    - stop set after cancelling: 1;
    - catch-up: 1;
    - the loop dies on a round error: 1;
    - a round after stop: 1.
  - flags:
    - hardcoded false: 5;
    - ignores `done()`: 1.
  - Output: `/tmp/crf-c6-s2b-mutants/mutants-20261202-r2.txt`.
  - Probe artifact, both rounds: the drain-failure test (`test_should_keep_the_cancellation_when_the_round_fails_while_draining`) also failed under every mutant that replaces the drain. The probes' drain handler swallows the round error without logging (`s2b_mutants.py:148-149`, `s2b_mutants_r2.py:95-96`), and that test asserts the warning. Those failures are not counted above. Every mutant still fails at least one other test.
- **Full regression with coverage** (`bash /tmp/crf-c6-s2a-run-full.sh -s2b`, after all fixes, no edits during the run): `3709 passed, 6 skipped` (1 pre-existing and 5 opt-in measurements) in 681.76 s, exit 0.
  - Coverage: 92.1171% all (13941/15134) and 92.2303% src (13758/14917), against S2a's 91.9621% / 92.0742%.
  - Per module:
    - round 108/108;
    - `background_jobs.py` 100/116 (the missing lines 43–96 are the pre-existing recycle/docx loop bodies);
    - capture 346/348 (`_app_session` only);
    - reader 147/147;
    - router 192/197 (the missing lines are pre-existing S1b defensive paths; S2b lines 19, 325 and 355 are covered).
  - Log SHA `bb560cd86049b76f86b4a42b067c4630a61e35a53d52081fa041e52c82f8b9d3`; JSON SHA `5609cbce8f97f346fefc3ead70385a69f2597781ee9181af8818a04303162942`.
- **Diff and security review (lead):**
  - No new route, input surface, file, Agent or credential access.
  - Logs carry IDs, codes, counts and exception types only, now pinned by tests.
  - Status and round writes are parameterized ORM statements.
  - Recorded pre-existing pattern, not changed: `stop_background_jobs` stops at an earlier task's non-cancel exception. The loops catch per-iteration errors, so this is unreachable in practice; stop is set before any cancel.
- **Opus re-check of the fixes** (`s2b-delta-review`, advisory; the lead verified the anchors): all five LOW fixes hold, with no regression and nothing above LOW.
  - **Optional LOW test gap, adopted.** A double-count mutant of the failed tally (`+` instead of `or` at round service :75) survived every shipped round test. The lead confirmed a unit can carry both causes: a cached-failure unit keeps its failure code, and a non-busy cleanup error then adds `cleanup_failed` (`design_quick_capture_service.py:453,465-475`).
    - Fix: one new parametrize row, `failed_storage+cleanup_failed`, expecting one failed unit.
    - Probe round 3 (`/tmp/crf-c6-s2b-mutants/s2b_mutants_r3.py`): before the row the mutant survived (35 passed); after it only the new row fails (1 failed, 35 passed). Output: `mutants-20261202-r3-before.txt` and `mutants-20261202-r3-after.txt`.
  - **Reviewer-reported runtime evidence, not rerun by the lead.** An emulated forced exit used real uvicorn 0.27.1 `LifespanOn` and a Starlette lifespan mirroring `main.py:147-161`, on asyncio and uvloop 0.22.1, with and without a worker exception.
    - In all four runs the round finished before `stop_background_jobs` returned and before later lifespan cleanup.
    - Teardown took 0.51–0.52 s for a 0.5 s post-stop phase, and a worker exception was logged once.
    - The reviewer's focused run gave 77 passed and its probes 23 passed; its files are under `/tmp/crf-c6-s2b-review/`.
  - **Benign, no change:**
    - A stop landing after the final check but before the round row is written still records `completed`; every unit had already returned.
    - An enumeration error records `failed_internal` even when stop is set, as the contract states.
- **After the re-check:**
  - `test_design_quick_round.py` has 36 items.
  - Focused run (round, loop, flag, history API, cleanup-preview API, isolation and `await_drain`): 175 passed.
  - `ruff format --check`: clean (275 files).
  - The full regression above was not rerun. The source is unchanged since it ran, and the new row only tests an already-covered line (coverage measures `src` and `main`, not tests).
- **Acceptance (2026-12-02):** S2b accepted by the lead, which completes S2 (S2a + S2b).
  - M4 stays with the human before any non-test enablement. The loop is default-on outside tests, and nothing has run outside hermetic tests.
  - S3a is next, starting with an approach review.
  - Nothing is committed, merged or deployed.

## Board

- [x] Verify worktree/base/status, the gate evidence and the plan rows (implement.md S2, design §2/§3/§6, PRD R4/R6/AC2–AC4), and inventory the building blocks.
- [x] Prechange baseline result recorded (3572 passed / 1 skipped, 91.7778% / src 91.8900%).
- [x] Opus advisory approach review recorded; lead decision and S2 start (S2a) recorded. M4 is pending with the human before any non-test enablement.
- [x] S2a: RED, then GREEN, then full regression with coverage, diff/security review, Opus delta review, acceptance (2026-12-02; evidence in "S2a Progress").
- [x] S2b: decisions finalized, RED, then GREEN, full regression, docs/contract, measurements, Opus delta review and re-check, acceptance (2026-12-02; evidence in "S2b Progress").
- [x] Task records (task.json, post-s1b-continuation.md, session.log) synchronized at each acceptance (S2a; S2b, with the session log archived first as `c6-session-through-s2a-2026-12-02.log`).
