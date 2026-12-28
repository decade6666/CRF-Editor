# B-final — crash points that block a restore permanently (2026-12-24)

**Not a fix.** Evidence from a private copy equal to the A2c-3 freeze. Restore is disabled, so no installation is affected. Fix these before restore is reachable (AC4).

Method: a forked child process ends with `os._exit(9)` at the chosen point; each later boot calls `resume_incomplete_recovery` with a new process identity. Synthetic data only. This is process death, not power loss. The restore source is always in DELETE journal mode, as the product creates it.

## Permanent blocks

| Kill point | Live DB in DELETE mode | Live DB in WAL mode (product setting) |
| --- | --- | --- |
| Inside the target activation transaction, on the staged DB | blocked | blocked |
| Inside the rollback activation transaction, live DB never switched | blocked | recovers if killed early, blocked once SQLite has written to `-wal` |
| Inside the rollback activation transaction, after switching back | blocked | blocked |
| Rollback, directly after putting back the main file, `-wal` or `-shm`, before the result is recorded | recovers | blocked |

| Halfway through writing the protection manifest | every boot refuses, request stays `quiescent` | same |
| Halfway through writing the rollback intent file | blocked | blocked |

**Without any crash:** on an installation with no projects and a WAL live DB, an ordinary rollback fails ("回滚后的数据库伴随文件缺失") and the next boot blocks. DELETE mode works.

- Rows 1 to 3: SQLite's own `-journal`, `-wal` or `-shm` from the interrupted transaction is treated as an unknown file on both attempts.
- Row 4: `_main_restore_state` opens the live DB read-only before its companions are back. After the main file or `-wal`, SQLite then creates new companions that collide with the parked ones. After `-shm`, resume refuses the recorded identity; the exact cause is inferred, not shown.

## Recovered or aborted safely

- All renames of the forward switch, before and after: 36 of 36 cases.
- Rollback renames: 33 of 36; the other three are row 4.
- 12 cases inside or around protection capture, and 4 while writing the marker temp file. That temp file stays on disk afterwards.
- After the rollback transaction has committed but before its connection closes: 4 of 4.
- After fence prepare, after marker replacement, after the full switch. A stop right after the fence uses one of two attempts, then recovers.

While the DB is parked, inspection reports `blocked_active_missing`. Resume works from there, but startup never calls it.

**Discarded run.** `kill1.log` did not simulate a new process identity and shows false refusals. Use `kill2.log`.

Files: `/tmp/crf-c8-exec-8J0sYD/Bfinal-LL0IJekM/` (`kill2.log` to `kill6.log`, probes in `p/backend/tests/test_probe_kill*.py`).

Not tested: power loss, a protection as the restore target, a non-empty parked `-wal`.
