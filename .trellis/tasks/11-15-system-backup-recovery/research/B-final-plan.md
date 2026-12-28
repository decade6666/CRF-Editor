# B-final — recovery coordination and startup recovery

**2026-12-24. Slices 1a and K1 are dispatched, each to one writer in a private copy; main integrates.** The first two writers (2026-12-24) returned without product code or a test run and hit no blocker. Main split slice 1 and fixed the details below; this is not a repair round. Source planning by a requested Fable agent; main measured the points marked "measured". Restore stays unreachable: no route, no UI.

**Exit condition** ([P3 contract](A2b-P3-review-contract.md)): complete a restore, restart normally, create a review for its protection, run a real drain, restore it, restart again.

## Slices, one writer each

| Slice | Content | State |
| --- | --- | --- |
| 1a Recognised leftovers at startup | Startup, resume and the provider load accept files that belong to a finished request | [accepted](B-final-1-main-gate.md) |
| 1b Recognised leftovers in a drain | The real drain accepts them too; exit-condition test | [accepted](B-final-1-main-gate.md) |
| K1 Crash-safe files | Staged database, sidecar files, no open of an incomplete bundle | [accepted](B-final-2-main-gate.md) |
| K2 Interrupted rollback | Prove and finish an interrupted rollback activation; zero projects | [Combined gate with E](E-main-gate.md) — accepted at gate round 4 (label `final4`; round 3 was superseded) |
| 2 Startup recovery | Callbacks and readiness adapter; route a parked database into resume | [accepted](B-final-2-main-gate.md) |
| 3 Rebind and reopen | Authentication, engine, loops and backup host after a restore; cancelled drains | [Combined gate with E](E-main-gate.md) — accepted at gate round 4 (label `final4`; round 3 was superseded) |
| 4 Coordinator and exclusions | Owned thread, adapter registration, previews and full backups exclude each other | [Combined gate with E](E-main-gate.md) — accepted at gate round 4 (label `final4`; round 3 was superseded) |

Slices 1 and K share no product files. Slice 2 is written on top of 1a and 1b in a private copy. Slices 3 and 4 follow in order, because they edit the same modules.

## Slice 1 rule

`inspect_installation`, `inspect_anchor_binding` and the projection labels keep their results; existing tests pin them. A separate check, used only by startup, resume and the real drain, accepts leftovers when all of this holds:

- Inventory complete, no unknown reserved names, anchors bound, and a second full read equals the first.
- Every file is service-owned, has the expected type and belongs to a finished request:

| Phase | Accepted files |
| --- | --- |
| `completed` | complete protection labelled `metadata_verified_retained`; `old` files that match the verified `park_old` records exactly, companions included: none extra, none missing, main database always present; no `stage` |
| `rolled_back` | the same protection; all four `stage` files; companions only with a verified `restore_staged` record; no `old` |
| `aborted_before_switch` | protection may be incomplete; `stage` only if the journal has `protection_verified`; no fence evidence; no `old`. Never a restore source |

- Refused: `blocked` or unfinished requests, unknown tokens, links, wrong types, missing roles, duplicates.
- A marker temp file passes only as a service-owned regular file, mode 0600, one link, whose bytes are the canonical marker of this installation, or the start of it (also empty), with a counter from 1 to the active counter + 1. It needs no request.
- The drain accepts leftovers only from requests other than the active one. In-process reopening after such a drain stays refused.
- Only requests that own a protection are read, so the number of earlier requests does not matter. The first version read one page of 100 requests and blocked startup beyond that (measured by main with 101).

**Measured** (`/tmp/crf-c8-exec-8J0sYD/Bfinal-LL0IJekM/left1.log`): the files, labels and records after completed, rolled back and three kinds of aborted restore, in both journal modes, match this table.

Slice K keeps transforming the previous database in place, so the files a rollback leaves do not change.

### Slice 1 details

Files, 1a: new `src/services/system_recovery_retention.py`; `system_recovery_generation.py`; `system_recovery_bootstrap.py`; new `tests/test_system_recovery_retention.py`. 1b: `system_recovery_retention.py`; `system_maintenance.py`; new `tests/test_system_recovery_retention_drain.py`.

- New `inspect_startup(config)` returns the `inspect_installation` result, except that `BLOCKED_ARTIFACTS` becomes `INITIALIZED`, with its snapshot and the real `artifact_count`, when the rule holds. Any error or doubt keeps the original result.
- Structure: `inspect_startup` in `system_recovery_generation.py` calls `inspect_installation`. Only for `BLOCKED_ARTIFACTS` it calls `inspect_anchor_binding`, then `leftovers_recognised(config, snapshot, active_request_id=None)` from the new module (imported inside the function), then `inspect_anchor_binding` again and requires the same result. The new module reads metadata, the owning requests with their journals and switch records, and the inventory twice and requires equal values. It takes no `active_request_id`: an unfinished request is reported by the inspection, and files it owns are refused by phase.
- 1b: with an active request, `inspect_installation` already returns `INITIALIZED` with a positive count. The drain runs the same full check as without leftovers, including the live-file baseline, then calls `leftovers_recognised` and requires an unchanged inspection; files of the active request are refused. `_DrainProof.reopen_allowed` is false with leftovers or more than 100 requests, and reopening checks it first. Without that flag, reopening succeeded once someone had removed the leftovers (found in review, confirmed by a failing test).
- Startup, the check after a resume, and the provider's initial load use it. `provider.fence()` without a request keeps refusing leftovers.
- Real drain: with one active request, leftovers of other finished requests are accepted. The in-memory baseline for reopening is then not captured, so in-process reopening stays refused.
- A switch record does not name its companion; derive that from the existing step id labels (`db-main-park`, `dbwal-park` without a second hyphen, `db-wal-restore-staged`), for attempts 0 to 2. Require a verified record. Do not compare the stored path identity: it includes the device number, which can change across reboots.
- Never open a leftover database. A staged one may be damaged after a crash (slice K1).
- `aborted_before_switch`: a partial set of `stage` files is allowed, companions are not.
- Existing tests stay byte-identical. No new top-level recovery import in `system_maintenance.py`; no file changes from the new module.

RED, 1b: restore, normal restart, review its protection, real drain, restore it, restart again, in both journal modes. RED, 1a: normal restart after a completed, a rolled-back and each kind of aborted restore, in both journal modes. Refusals, each leaving startup blocked: unknown token, missing role, link, wrong type, `old` without a record, companion without a record, `stage` beside a completed restore, blocked request, foreign marker temp file, state changing between the two reads.

## Slice 2 details

Goal: after a process death during a restore, the next normal start finishes the abort or the rollback by itself and then serves.

Files: new `src/services/system_recovery_startup.py`; `system_recovery_bootstrap.py`; `main.py`; new `tests/test_system_recovery_startup.py`. `resume_incomplete_recovery` stays unchanged.

- Found while reviewing: `system_recovery_bootstrap.py` imported `fcntl` at the top and `main.py` imports that module, so the application could not start on Windows since slice B. The import is now optional. A simulated fresh start with the platform set to Windows runs ordinary startup; a real Windows run is still open (F).

- `startup_callbacks()` in the new module returns a `RecoveryStartupCallbacks`. Its storage part calls `resume_incomplete_recovery` with `soft_revoke_agent_credentials` and the readiness adapter. Its auth part checks the result.
- Existing tests replace `start_application` with a function that takes only the config, and require that a call without callbacks stays blocked. So `main.py` does not pass an argument: it calls `start_application(config)` inside a context manager from the bootstrap module that sets a `ContextVar`. An explicit argument wins; outside the context manager nothing changes. The restore code is imported only when there is something to resume; if that fails, the reason is `callbacks_unavailable`.
- Missing live database: `start_application` goes to resume when the state is `blocked_active_missing` and a request is unfinished. The storage part then requires a request that is already past the fence (`ROLLBACK_ALLOWED_PHASES`). Otherwise it refuses before changing anything.
- Readiness adapter, used during a rollback only; it refuses direction `target`. It compares `compute_admin_account_digest` of the live database with that of the verified protection database of the same request, for the administrator who started the restore, and requires the recorded `auth_version`. It opens both read-only through `Path.as_uri()`.
- Auth part: the request that was resumed must now be `aborted_before_switch` or `rolled_back`, and that administrator must be able to log in (`compute_admin_account_digest` on the live database). It opens the live database only then.
- Failures keep the installation blocked. Log the reason code or exception type, never paths, names or hashes. `main.py` logs the reason code when it starts the blocked shell.
- After a successful resume the session is `recovery_audit`: no `init_db`, no background jobs. The next restart is normal.

RED, with a real process death (forked child, `os._exit`) followed by `run_application` inside the context manager with a new process identity: killed before the fence; after the fence; after parking the live database (`blocked_active_missing`); after the full switch. Each ends in `recovery_audit` with the old data back, and one more start is `normal`. Refusals: missing live database with a request before the fence (request unchanged); changed password hash in the live database during a rollback; direction `target`; two failed attempts stay blocked; no callbacks outside the context manager.

## Slice K design

Recommended by the planner and adopted by main. The alternative, building the rolled-back database privately and swapping it in, avoids in-place changes but contradicts `activation-safety-contract.md:11-13` and breaks existing tests.

### K1 details

Files: `design_revision_service.py`, `system_recovery_storage.py`, `system_recovery_protection.py`, `system_recovery_service.py`, `system_recovery_verify.py`; new `tests/test_system_recovery_crash_files.py`.

- `apply_fixed_activation_plan`, target plans only, before the transaction: refuse WAL mode, then set `journal_mode=MEMORY` and require SQLite to confirm it. A target plan only ever runs on the disposable staged database; say so in the docstring. Rollback plans keep the on-disk journal.
- The cleanup stays inside `write_immutable_file`: `test_system_backup_file_mutations.py` lists file-changing calls by function. Existing tests replace `rename_durable` with a two-argument function, so call it positionally.
- `write_immutable_file` gets an optional keyword `scratch`: write and sync the file there, then `rename_durable` to the final name. On any failure neither the temporary nor a new final file remains, and an existing final file is never touched. The protection manifest, plans, intents and switch plan use it.
- `_main_restore_state` and `_restore_previous_resources`: for a pending or failed `restore_old` record, do not open the database. `_journal_rename` already decides from the recorded identity.
- `_active_matches_rollback_states` returns false without opening the database unless a valid rollback intent for this plan exists and no `old` database file or companion remains.
- `preview_recovery_source`: before SQLite opens the copied source, refuse it unless header bytes 18 and 19 are both 1. A WAL-mode source would leave companions that a rollback refuses.

Measured by main in a prototype (`Bfinal-LL0IJekM/proto`): 161 existing tests pass unchanged, and rows 1 and 4 and both half-written files recover. The header check, the validity of the intent and the failure paths were not part of it.

RED, with real process death: rows 1 and 4 and both half-written files of the [evidence](B-final-crash-evidence.md), row 4 also with a non-empty parked `-wal`; no open of the live database after the fence before the rollback intent exists; failure after the manifest rename; an existing final file is kept; WAL-mode source refused at review with nothing staged.

### K2 outline

Also covers a case found in the K1 review (older code): `db-main-park` is recorded but the rename never happens, attempt 1 then commits the rollback and dies. Attempt 2 refuses at `_main_restore_state` because the main file changed, and the request is blocked. The data is intact.

For the second attempt only, when the rollback intent is valid, nothing is parked, no record is unresolved, and a live companion differs from the recorded previous state: check scratch space before counting the attempt; check the companions without SQLite; let SQLite recover a private copy; compare every table with the verified protection, where only the design state and `revoked` columns may differ, and as a whole match either the previous state or the plan; then finish on the live file. A foreign companion stays refused with the live files unchanged. The same comparison replaces the check that fails with zero projects.

### K2 details

Files: new `src/services/system_recovery_rollback_proof.py`; `system_recovery_service.py`; new `tests/test_system_recovery_rollback_proof.py`.

- An interrupted rollback is recognised before the attempt is counted: a valid rollback intent, no parked database file, no unresolved database record. A pending `activate_staged` record is stale at that point and is ignored (found in review, reproduced with four failing cases). A foreign companion or missing scratch space is refused there and costs no attempt.
- The companions are checked without SQLite: they must fit the journal mode in the database header, and their own header must fit the page size. A journal that names a super-journal is refused. A companion equal to the recorded previous state is accepted.
- SQLite recovers a private copy in `recovery/scratch/<request id>`. The `-shm` file is not copied; SQLite rebuilds it. The directory is removed afterwards, also when a killed process left it.
- Every table of the copy is compared with the protection, row by row and by type. Only `incarnation`, `revision` and `revoked` may differ, and together they must equal the previous state or the plan.
- The same comparison replaces the old check of a transformed database. That check failed without projects, and accepted other changed rows. Right after its own commit, an attempt still checks only what it changed.
- Every start first removes a private copy that a killed proof of the same request left behind.

## Slice 3 details

Goal: after a restore or rollback in the running process, serve again with the new generation, or stay in maintenance until a restart.

- One session method does the rebind. It requires: admission closed, engine fenced, no ordinary work left, the lifecycle lock verified, the request `completed` or `rolled_back`, maintenance status normal, `inspect_startup` initialized without a pending fence or active request, and a provider generation exactly one step after the session's.
- Order: close the old authentication binding, take the new snapshot, register the new binding, allow the engine, open admission last. Any failure leaves the session blocked; a restart then decides.
- No `init_db`, migration or administrator repair runs. After a completed restore or a rollback in this process the background loops and the backup host start again on the event loop; a failure to start them is logged and reported, not hidden.
- An abort before the fence keeps using `reopen_pre_fence`, then restarts the loops. A drain that does not allow reopening stays in maintenance until a restart.
- The coordinator (slice 4) registers the backup drain adapter right before its drain. Two existing tests require that starting the background jobs does not register it, and they stay unchanged. All workers get their stop signal before the first wait.
- Old tokens must be refused after the rebind, and a new login must work.

## Slice 4 details

- An owned thread runs one accepted request: close admission, drain, check the live administrator, protection, staging, plans, apply, then slice 3. It uses a coordinator ticket.
- The live database is compared with the new protection before the fence, and the administrator is checked there too. A write by another program after the protection was taken would otherwise block the request after a crash. An account change after acceptance would otherwise make both rollbacks fail and block the request.
- A running preview is owned work, so a drain waits for it. Previews and full backups exclude each other.

## Slices 3 and 4: changes after the first source review

The first review (2026-12-25) was NO-GO for both slices. The fixes below were made in a private copy and went to a second review.

- **Drain.** A block set while the drain waits is final. The engine shutdown and the drain proof run on threads that keep a coordinator ticket until they end, also after a cancel.
- **Administrator.** Checked before admission closes and again after the drain, before anything is copied. A refusal before admission closes leaves the service running. The check before the fence stays.
- **Serving again.** After a restore or rollback the recorded receipt must validate first. After an abort the live files must equal the state captured in the drain.
- **Requests** stay refused until the background jobs are back. An abort whose jobs do not restart stays closed. A proven restore serves anyway and logs the missing jobs.
- **Shutdown.** The lifespan asks the coordinator to stop and waits up to 30 s. Before the fence the request aborts; after it the switch or rollback finishes. Service is not reopened. If the wait ends early, the lifecycle lock stays held and the next start decides.
- **Time limit.** Everything before the fence shares one limit: the overall limit minus switch and verify.
- **Trace.** Every way out of the thread is logged, also `SystemExit`.
- A loop task that is cancelled before its first step releases its ticket.

### After the second source review

The second review (2026-12-25) was again NO-GO for both slices and the API. Eleven findings and one logging concern were accepted. Most were reproduced with failing tests first. The fixes are in a private copy and went to the regression and a third review.

- **Stop and fence.** `apply_recovery` calls `enter_fence` right before the fence. A stop or the time limit counts until then; `request_stop` and `enter_fence` share one lock.
- **Abort** is bounded by time only. The stop that causes it no longer interrupts it.
- **Shutdown.** `close_recovery_coordinator` refuses new coordinators and returns the existing one. A failed or timed-out join is recorded as an incomplete shutdown. A stop also prevents the reopen (`may_open`) and the restart of the jobs.
- **Drain steps.** A failed executor submission gives up only work that no thread has taken.
- **Reopen.** Requests are refused at once while a reopen checks files; the event loop does not wait for the lock.
- **Configuration.** Storage paths and the reserved login name are part of the compatibility digest. They are compared again after the drain and before serving.
- **Reviews.** Expiry is read inside the write transaction. The backup scheduler releases expired reviews every tick. A source that fails to close cancels its review.

### After the third source review

The third review (2026-12-25) was GO for both slices and the API, with seven findings (N1 to N7). All were accepted. The fixes are in a private copy; a review of this change and the regression ran. The stage was not accepted at that point: the first gate run was refused and a late review found one point; gate round 3 (label `final3`) later accepted it and was then superseded by round 4, see [gate 3](B-final-3-main-gate.md).

- **N1.** A new restore is refused while a preview runs. Before, the drain could time out behind a long preview and close the service until a restart.
- **N2.** The first recycle-bin cleanup after a restore judges restored projects by their old deletion time. Behaviour unchanged; the preview tells it when automatic cleanup is on.
- **N3.** Once an acceptance may be stored, a later failure is reported as unknown, not as a refusal.
- **N4.** A request no longer waits on the lock when a reopen starts in the same moment.
- **N5.** A failed submission of a quick-history round gives up only work that no thread has taken.
- **N6.** The preview checks the room for its copy on the backup volume, and the shown free space includes that volume.
- **N7.** The access log drops the query also behind a path prefix.

A separate review of these changes was GO. Follow-up, each with a failing test first:

- The preview and the protection step also check the room for the copy of the live database on the backup volume.
- The preview reads the configuration before it publishes the review.
- A test of the shutdown left global state behind and made later tests in the same process fail. The product was not affected; the test now cleans up.

Kept: a request that runs longer than the drain limit of 180 s, such as a large download, aborts the restore, and the service stays closed until a restart. Data is unchanged. It is in the README draft. A retry that is refused after an uncertain commit is reported as unknown, which is the safe side.

Not changed, disclosed: a preview may overlap the retention work after a scheduled backup; temporary Word-import uploads are not bound to a generation; request threads of cleanup and delete after a native task cancel; the target readiness check compares the staged account with the switched one and is not a login.

## Questions raised as user decisions

| Question | Answer | Source |
| --- | --- | --- |
| May files of an aborted restore pass startup? | Yes, never as a source | design.md:53; recorded human decision Q4 |
| May the app stay in maintenance until a restart when safe reopening is unproven? | Yes | design.md:92 |
| Automatic backups after an interrupted restore | Startup is audit-only (design.md:120, 122). That jobs also stay off until the next normal restart comes from existing tests and the B entry matrix, not the design. Tell the user; show a message in E | |
| Rollback at startup keeps the port closed, up to 600 s per attempt, two attempts | Limits settled by design.md:144. The closed port follows from the synchronous resume; disclose it in F | |

## Limits

- If the upload or database path in the configuration is relative and is replaced by a symbolic link after a restore, startup stays blocked until the link is undone (put this in the operator notes, F).
- Process death only; power loss is not tested.
- The proof of an interrupted rollback runs in the second attempt. If the process dies there too, the request is blocked; the data is intact.
- A foreign file beside the live database, or missing scratch space, refuses every start without using an attempt. The log names the cause; put both in the operator notes (F).
- Not measured: whether the proof of a database near 8 GiB fits in 600 s.
- A process that is killed during a rollback uses one of the two attempts.
