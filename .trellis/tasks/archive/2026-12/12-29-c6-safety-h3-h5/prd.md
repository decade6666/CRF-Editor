# C6 H3–H5 and remaining delivery limits

Large task. Branch `task/c6-safety-h3-h5`, base `22f5990`. Source: delivery matrix L87–L90, `post-s5-safety-design.md` §§5–8. H1/H2 are already on `main`.

## Goal

An administrator can permanently delete a project with a very large quick history without blocking other users' saves, a restore is not repeatedly refused because of the background snapshot job, and every limit listed in matrix L90 is either closed with evidence or kept with a stated reason.

## Requirements

1. **Purge limit (H3, M4).** Manual hard delete and automatic recycle-bin cleanup both refuse a project whose quick history exceeds a fixed limit, before changing anything. Automatic cleanup skips it, continues with other projects, and the recycle bin shows why.
2. **Pre-cleanup (H3).** A current administrator can delete a recycled project's quick history after one explicit confirmation that shows the total loss. The server deletes in small exact batches; the administrator can stop between them. The project stays in the recycle bin. Formal archives, Word originals, Logo and restore receipts are untouched.
3. **Restore priority (H4, SEC-L2).** A restore preview or apply that meets a running background unit waits a bounded time and is served before the next background project. Background capture still makes progress. Restore requests are never queued beyond the request, stored or replayed.
4. **Export limits (export-H1).** Leftover SQLite planner statistics (`sqlite_stat1/3/4`) no longer make product exports fail, and a UNC source path becomes a valid read-only URI. Every other unsupported object still fails closed.
5. **Missing evidence (H5).** Tests for: a retired proposal across a restore A→B→A cycle (R10b/AC11b); no file operation outside the database during capture and cleanup (R1/AC1a); real age-based deletion for quick history through the round (B11).
6. **Matrix.** Recheck each L90 item against current evidence and update L87–L90. Historical failures stay recorded as history.

## Acceptance

- [x] A1 Both purge callers refuse at limit+1 and pass at the limit; refusal leaves database and files byte-equal in observed state.
- [x] A2 Automatic cleanup purges the other eligible projects when one is blocked; a blocked project never adds another project to the targets; preview and list show the blocked reason.
- [x] A3 Pre-cleanup: exact ids, literal confirmation, ≤500 rows and ≤64 MiB; rejects active/missing project, foreign/changed ids, pinned rows, non-admin, Agent token. Commit failure reports an unknown outcome and never retries.
- [x] A4 Final purge just under the limit holds the write lock ≤1.0 s and makes a competing writer wait ≤1.0 s, 3 samples for each caller, on this host.
- [x] A5 A restore that arrives during a background unit, also on the same project, succeeds without a second click when the slot frees within the wait bound; otherwise 409 `BASELINE_BUSY`. Background rounds finish and shutdown is not delayed beyond the existing drain plus the wait bound.
- [x] A6 Exports succeed on a database after `ANALYZE` and contain no `sqlite_stat*`; the UNC form is checked with a pure Windows path; other unsupported objects still answer 400.
- [x] A7 Requirement 5 tests exist and pass.
- [x] A8 Full backend and frontend suites pass; coverage ≥80% and not below 32,962/34,906 backend, 91.17/85.84/92.31/94.48% frontend; format, lint, build, gitleaks pass; no new Bandit or Ruff F finding.
- [x] A9 Real browser run on an isolated synthetic installation: blocked delete → pre-cleanup → final delete, and restore during a running background round, at 1440 px and 390 px.
- [x] A10 Docs, specs and matrix match the shipped behavior.

## Not in this task

Windows/UNC on a real Windows host, macOS, native Word/WPS layout, real power loss, separate physical disks, production data or scale, native file picker (B13, skipped by the user), online `VACUUM`, the 541 Ruff F and the ESLint format findings, worktree cleanup, commit/merge/push/deploy.
