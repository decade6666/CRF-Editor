# Next Prerequisite: Cooperative C7 Reader Guard — Read-Only Draft Notes

## Status / authority

Requested-native-Fable a2cc9de8666238ce3 returned conditional-GO advice for an optional cooperative guard through the C7 package reader into C8 source resolution. This is original C8's bounded-reader prerequisite, not new schema/dependency/HTTP API or source/readiness authority. Do NOT dispatch before A3a/R1 acceptance and a fresh exact reviewed four-file plan/input freeze. No product writer exists for this seam; all notes below are proposals/current-source facts.

## Current-source facts verified by main

`backend/src/services/system_backup_reader.py:427–488`: member hashing uses at most1MiB reads with exact bytes/digest/identity checks and finally close, but no per-chunk guard. Tree collection walks without guard, stores every observed declared/undeclared name, then hashes expected entries in order and finally rejects extras. Thus fixed-size reads are not cooperative cancellation and `actual` grows with undeclared names.

`open_package:496–537` validates initial directory/manifest metadata BEFORE acquiring the lease; then acquires shared lease BEFORE reading/parsing/verifying payload and returns a PackageReader retaining it. Existing outer BaseException releases lease on error. Do not repeat the imprecise claim that no metadata verification happens before lease; preserve actual lifetime contract.

`system_recovery_storage.WorkGuard.check:81–85` raises constant cancelled/timed-out SystemRecoveryError using stop/deadline/clock; C8 currently checks before/after unguarded open_package but not inside member hashing. Deadline is absolute monotonic/cooperative, not a hard wall-time/I/O interruption guarantee.

## Candidate exact scope to review later

1. reader.py: optional `check: Callable[[],None] | None` on open_package and private _verify_sealed_members/_hash_member, local neutral callable dependency (NO C8 WorkGuard import cycle). Public verify_sealed_members alias default behavior unchanged. check None calls zero callback and preserves old caller compatibility.
2. recovery_verify.py: only _full_set_source passes existing guard.check into open_package and updates the truthful boundedness comment. C8 cancellation errors propagate unchanged; no new broad mapping.
3. tests/test_system_backup_reader.py: APPEND only new guard/lease/descriptor/unchanged-payload/integrity/default-path tests.
4. tests/test_system_recovery_storage.py: APPEND only real full-set resolve stop/deadline tests using approved hermetic fixtures.

Guard at entry before filesystem work; after lease acquisition inside protected try; around bounded manifest read/parse; per tree directory/name and declared-directory construction; before expected hash and EVERY chunk read; before successful return so late stop cannot leak live reader. Callback exceptions propagate without OSError integrity translation; put callbacks outside _open_member's translating catch. Close all owned fd/walker/lease on exceptions, never create/repair sources or release someone else's lease.

Bound aggregate `actual` to declared entries/directories plus a Boolean undeclared_seen flag; compute declared dirs with per-entry checks, prune undeclared subtrees, retain original ordered expected missing/hash precedence and final undeclared rejection. No new MAX_FILES limit across full C7 manifest: records also count there, so that would silently reject valid sets. Do not rewrite directory traversal to a new fd framework in this slice without scope review.

## Important residuals / corrections to planner advice

- A single manifest read and parse up to16MiB remains a cooperative blind interval. A blocked open/stat/read has NO finite wall-time upper bound: say one such operation can occur between guard checks, not that “worst-case overrun” is time-bounded. No thread kill/fsync claims.
- os.walk materializes each directory's listing before per-name callbacks; aggregate name set can be bounded while one directory listing remains potentially large. No complete hostile-filesystem memory bound claimed.
- Existing onerror=None unreadable-directory behavior remains a residual; don't silently treat skipped directories as verified new semantics. Existing missing/integrity checks must remain.
- Planner suggested /proc-fd-count tests with skips on unsupported hosts. Prefer externally checked live acquisition/close milestones (plus Linux /proc observation where available), no skipped critical resource-lifetime evidence or cumulative ever-closed fd-number false proof. First release is Linux/POSIX; no new platform claim.
- Check old tests' monkeypatch signatures before passing a new `check=None` keyword into private helpers: default caller semantics/test hooks need source-based adaptation without weakening existing tests.
- Preserve nofollow, nlink, regular/opened identity/size/hash semantics and default error ordering. A callback is a cooperative stop hook, NOT source eligibility, authorization, atomic-write protection, root continuity or reader readiness.

No tests or code run/changed for these notes. Agy NOT RUN because prior privacy-safe invocation unavailable; requested native alias/exposed identity not independently proven. Exact plan, failing-first guarded tests, old C7 regressions, scope/coverage and independent review remain mandatory before any adoption.
