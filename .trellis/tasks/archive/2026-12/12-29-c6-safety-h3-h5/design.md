# Design

## 1. Purge limit (slice A)

`project_purge_service.py` owns one check used by both callers:

```python
PURGE_MAX_HISTORY_BYTES = 256 * 1024 * 1024
PURGE_MAX_HISTORY_ROWS = 5_000            # snapshots + reviews + receipts
@dataclass(frozen=True)
class PurgeWork: stored_bytes: int; snapshots: int; reviews: int; receipts: int
def measure_purge_work(session, project_ids) -> dict[int, PurgeWork]   # metadata only, grouped SQL, never the payload
def purge_block_reason(work) -> Literal["history_bytes", "history_rows"] | None
```

- Both callers, after the exclusive `reserve_project_history_purge` lease: end the read state, `begin_snapshot(session, write=True)`, reload the project with `populate_existing`, recheck `deleted_at` and the limit, then purge. pysqlite opens no transaction for SELECT and recycle-bin restore takes no lease, so the check must run under the write lock. Every refusal or skip rolls back, so the loop never carries the lock to the next project.
- Manual: 409 `{code: "PURGE_HISTORY_LIMIT", message: "该项目的快速历史过大，需先清理快速历史后再彻底删除"}` in the route's existing detail shape. When receipts alone exceed the row limit the message says cleanup cannot help.
- Automatic: `build_cleanup_plan` selects targets exactly as today, then moves blocked ones to a new defaulted `blocked_ids`. Their size still counts as removed during selection, so a blocked project never causes a newer project to be deleted instead. `total_bytes_after` and `would_converge` report the real result. `matched_rules_for` covers blocked ids. Execution rechecks under the write lock. The run result gains `blocked_count`; project id and reason are logged once per run.
- Additive response fields: recycle-bin rows get `quick_history_bytes`, `quick_history_count`, `purge_block_reason`; preview items get `purge_block_reason` and also list blocked projects that a rule matches, with their `matched_rules`. `estimated_size_bytes` keeps its §11 meaning.
- The limit covers quick history only. Formal archives, agent rows and the design graph are deleted in the same transaction and stay unlimited; the docs say so and the A4 fixture includes them.
- The numbers are candidates. A4 decides: if a sample exceeds 1.0 s, halve the byte limit and measure again. Earlier evidence: 128 MiB 0.13 s, 2,000 rows of each kind 0.28 s, about 2.9 GB 3.48 s.

## 2. Pre-cleanup (slice A)

New `routers/recycled_quick_history.py`, `services/recycled_quick_history_service.py`, `schemas/recycled_quick_history.py`; reuses `BaselineRoute`; `/quick-history/cleanup` is added to `CONTROL_REFUSALS` so the 64 KiB cap and its own 422 text apply. `AdminArchiveScope.authorize` refuses recycled projects, so the service has its own preflight and reauthorization that require `deleted_at IS NOT NULL`. The GET takes the shared lease and one read snapshot.

- `GET /api/admin/recycled-projects/{project_id}/quick-history` → project id/name, `PurgeWork` counts, both limits, `purge_block_reason`, `pinned_count`, project totals `scheduled_count`, `protection_count` and `last_capture_seq` (the one confirmation is bound to these), and `batch {snapshot_ids, count, stored_bytes, scheduled_count, protection_count, first_capture_seq, last_capture_seq}`. The batch is the oldest unpinned snapshots by sequence, through the existing `take_deletion_batch` (500 rows / 64 MiB).
- `POST .../quick-history/cleanup` body `{snapshot_ids: [1..500 unique 32-hex], confirm_history_loss: true}` (literal `true`) → `{deleted_count, deleted_bytes, purge_block_reason}`.
- Order: authenticate → exclusive removal lease → `BEGIN IMMEDIATE` → reauthorize → project must be recycled (404 otherwise) → all ids present (409 `RECYCLED_HISTORY_CHANGED`) → no active pin (409 `BASELINE_BUSY`) → existing `delete_quick_snapshots` → commit. Failure after submit: 500 `RECYCLED_HISTORY_CLEANUP_FAILED`, message says to re-read, no retry.
- Deletes snapshots (their reviews cascade). Receipts, status highwater, files and design rows stay. If receipts alone exceed the row limit, cleanup cannot help; the GET shows it and the UI says so.
- Protection snapshots may be deleted here because the project itself is about to be deleted; the UI names their count.

## 3. Recycle-bin UI (slice C)

`AdminView.vue` keeps the `hardDeleteProject` body and both confirmations. It gets a 快速历史 column and, for blocked rows, a reason and 清理快速历史 instead of an enabled 彻底删除. The cleanup preview table marks blocked projects as 不会删除 with the reason. New `RecycledHistoryCleanupDialog.vue` + `useRecycledHistoryCleanup.js`: read → show total count, bytes, protection count and highest sequence → one confirmation → sequential exact-id batches with progress and a stop button, ending as soon as the project is under the limit, nothing deletable is left, or anything fails. A batch is never resent. Closing the dialog stops after the current batch. After a 5xx or a lost connection it shows an unknown outcome and only offers a re-read. Stale responses after close or project switch are dropped.

## 4. Restore priority (slice B)

This replaces the 2026-12 proposal of an immediate 409 plus a quiet window: a person cannot reliably click inside a window, while a bounded wait makes the first click succeed.

`design_baseline_state_service.py`:

```python
MANUAL_SLOT_WAIT_SECONDS = 10.0
MAX_MANUAL_WAITERS = 4
def c6_heavy_slot(*, wait_seconds: float = 0.0)          # default keeps today's behavior
def yield_to_manual(stop, *, timeout) -> bool            # used only by the round, holds nothing
```

- One `threading.Condition` guards `busy` and `waiting`. A nonblocking attempt also fails while someone waits, so the background job cannot overtake a restore.
- Restore preview and apply pass the wait. The fifth waiter gets 409 at once. Timeout gives the same 409. Waiting is before any database transaction.
- Lock order becomes slot → lease in preview, apply and the background unit, and the lease is released before the slot. Otherwise apply fails on the lease of the project being captured before it can wait, and a waiting apply would block its own project's history reads. Leases never block, so no cycle exists.
- An apply waits without a lease, so an outcome lookup can run meanwhile. `pending_restore(project_id)` marks the project from before the wait until slot and lease are released; a lookup that finds no receipt while it is set answers 409 `BASELINE_BUSY`, not the 404 that means "not committed". Added after the diff review reproduced a false "not committed" followed by a commit.
- `notify_all` on release and whenever a waiter leaves; monotonic deadline; the constant is read at call time so tests can shorten it.
- The round calls `yield_to_manual` before each unit while the slot is busy or someone waits, holding no lease, session or slot, for at most 30 s per project, checking `stop` every 0.25 s. After the bound it tries once; that unit may be `skipped_busy` and is checked again next round, so the round always moves on.
- `c6_heavy_slot` is per process; multi-process deployment stays unsupported.
- C8 drain counts the waiting request like any other request; the wait bound adds at most 10 s.

## 5. Export (slice D)

`_plan_group` skips tables named exactly `sqlite_stat1`, `sqlite_stat3`, `sqlite_stat4`; any other `sqlite_*` table still fails. `_attach_source` uses `src.utils.readonly_uri`. **Existing-test change:** in `test_database_export_product_copy.py` the `analyze-stats` refusal case is replaced by an unknown `sqlite_*` table that must still be refused, plus new positive tests.

## 6. Existing tests that change (user approval)

1. `test_restore_writer_inventory.py`: register the new router module, `(9, 10)` → `(9, 11)`.
2. `test_database_export_product_copy.py`: the `analyze-stats` refusal, §5.
3. Slot-busy cases in the restore preview/apply test files: shorten only the new wait constant; assertions stay.
4. Opt-in `test_design_quick_scale.py`: call the purge inside its own write transaction.

## 7. Tests that must fail first

Each slice writes the failing test before the change. Slice D's evidence tests for unchanged code must be shown to fail against a deliberate temporary fault, then the fault is removed.
