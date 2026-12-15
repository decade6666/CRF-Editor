# Relay Progress — Slice A (storage/control)

- Timestamp: 2026-12-13 (approved trusted-directory continuation, consolidated round 3)
- State: COMPLETE (provisional) — trusted-directory contract implemented, RED→GREEN, format/F clean, quiescent
- Step: Gate0 (snapshot verified) → RED → minimal GREEN → format/F → evidence

## Round 3 — trusted-directory boundary (supersedes strong F1 only)

Historical rounds 1/2 and F1's two failed targeted repairs remain failed and are NOT
erased or relabelled. This round implements the approved revised boundary
(`research/redo-trusted-directory-continuation.md`): trusted service-owned directory,
static/access-time checks; owning same-UID/root concurrent tampering is out of scope.

### Changes (owned paths only)

- `system_backup_storage.py`:
  - `_walk_trusted` / `_open_trusted_child` / `_ensure_private_directory`: fd-based,
    per-component no-follow ancestor walk; every ancestor UID0-or-service-owner, group/
    world write refused unless sticky; exact-sticky shared ancestor (`/tmp`) accepted only
    with a trusted non-writable child; missing chain created 0700 exclusively then
    re-verified; root/layout exact 0700 service-owned (unsafe existing entry refused, not
    silently fixed).
  - `pinned_control_database`: re-walks the trusted chain each access, requires service
    root 0700 + recorded root identity, refuses control/completed companions that are
    linked/non-regular/multi-link/foreign-owner/not-0600 BEFORE SQLite opens; control fd
    validated 0600 single-link service-owned, exact identity. Removed path `chmod`.
  - Removed FALSE claims: fd path is explicitly documented as NOT an inode binding; the
    same-UID within-gap swap is out of the threat model.
- `system_backup_control.py`: WAL + `synchronous=FULL` on initialize AND every connection
  before transactions, verified (wal,2) or fail; `close()` now terminal (post-close access
  fails closed, idempotent) instead of dropping the guard while keeping cached init.
- Errors/types/manifest/config unchanged in behavior; false-capability comments corrected.

### RED / GREEN (evidence `/tmp/c7-round3-A-7wx2q/`, before-state `/tmp/c7-round3-before-qfulkhgz`)

- RED (before-state source overlaid under new tests): exit 1, 6 failed / 135 passed —
  terminal close, existing unsafe companion refusal, non-0700 root, non-sticky group-
  writable ancestor, untrusted sticky-immediate-child, mocked foreign-owner.
- GREEN (owned focused suite): exit 0, 141 passed.
- ruff format --check (11 owned): exit 0; ruff check --select F (11 owned): exit 0.

### Tests added (owned)

- storage: 0700 bootstrap, unsafe-mode refusal (not silently fixed), sticky trusted-child
  accept, non-sticky writable refusal, untrusted sticky child refusal, symlinked ancestor,
  mocked foreign owner (no real chown).
- control: terminal+idempotent close, fresh-store reuse after close, concurrent-then-close,
  WAL/`synchronous=FULL` on every connection, private WAL/SHM without umask mutation,
  unsafe existing companion refusal, real subprocess crash with committed uncheckpointed
  WAL recovering status/actor/durable owner/integrity (NOT power-cut proof).

### Seam / boundary

- No public Python/HTTP seam change: `ControlStore` method signatures/DTOs unchanged;
  `backup_root`/`control_path`/`ensure_private_file`/`pinned_control_database`/
  `pinned_control_supported` signatures unchanged; `close()` remains present, now terminal.
- Same-UID within-gap mutation race: historical out-of-scope FAIL, no passing test, not
  relabelled PASS. Synthetic subprocess crash is not physical power-failure proof.
- Unsupported platform still fails closed (`SYSTEM_BACKUP_UNSUPPORTED`, 422); no new
  unconditional Linux-only product gate; native Windows/macOS acceptance NOT established.

- Blocker: none for slice A. Local green is provisional, not independent T/acceptance.
- Next: main checks 11-file delta/seams before B; integrated T/review after all A–F.
