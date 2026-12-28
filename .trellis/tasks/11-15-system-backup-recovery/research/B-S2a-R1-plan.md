# B-S2a R1 — Verified Safety/Resource Repair (no scope expansion)

## Current / authorization

S2a NOT ACCEPTED. Original sole writer returned/quiescent, exact two paths. Main structural audit exit0/18 probes PASS do NOT supersede fresh safety NO-GO. Read-only Fable source review a49d56e4 + fresh testing-only a4f62a6f (no fixes) found the defects below. Main independently read affected code and reproduced all three in `test_B_S2a_main_review_repros.py` v2: original exit1, 5 failed. v1 (4 fail/1 pass) preserved; its close injection hit an earlier safe missing-edge close, refined v2 targets the final handle's close with real underlying release. Zero product repair rounds consumed before R1.

R1 fixes exact frozen S2a acceptance, not new behavior/scope. ONE fresh requested-Sonnet sole writer, EXACT TWO paths:
- `backend/src/services/system_maintenance.py`: ONLY three new-baseline functions named below. All pre-S2a AST, imports/DTO/constants/other new helpers unchanged.
- `backend/tests/test_system_recovery_live_baseline.py`: strengthen the existing resource-tracker test (one test function) and append new regressions; every other existing statement/fixture/test identical.

No concurrent writer, no recursive helpers, Git/live/config/deps/settings/install/cleanup/external transfer. Tool denial/block => STOP, no retries/rerouting. Wait for main's currently running original full gate to end before edits; its original results retained, then re-freeze handoff inputs. No relaxing skip/xfail/exclusions/assertions. No broad refactor. Main owns records/oracles/full gate.

## Verified defects / exact repair

### F1 — lexical `//` aliases bypass disjointness

Source `_baseline_validate_layout` ~1220 compares Path.is_relative_to; Linux `//tmp/...` and `/tmp/...` get different lexical anchors but component walk opens the same root. Actual config properties preserve `//` for history/backup. Main two real-config cases both accept nested/backup-overlapping managed roots contrary to frozen plan:
1. upload `/tmp/T/uploads`; history `//tmp/T/uploads/logos` → history objects nested in logos.
2. backup `//tmp/T/uploads`; ordinary upload `/tmp/T/uploads` → managed roots under backup.

ONLY add a conservative rejection to `_baseline_validate_layout`, BEFORE any traversal: inspect all FOUR lexical path spellings (`db_path`, `upload_path`, `design_history_path`, `system_backup_root`) and refuse ambiguous double-slash root anchors (`Path(...).anchor == '//'`). Do NOT resolve symlinks, normalize by following links, or change original path/disjointness predicates/allowlists. Keep rest of function unchanged.

### F2 — close error leaks another still-owned fd

In `_baseline_open_chain` finally ~1200, a raised `handle.close_target()` runs `handle.close_parent()` but skips cleanup of `current_fd`. With keep_parent=False, the latter still owns the final target's immediate parent. Main acquisition-live-map test calls original target close (actual release), then injects EIO once, resulting in one leaked different fd. Generic refusal doesn't close it.

ONLY restructure this final cleanup to put `current_fd` close in an independent outer `finally` covering the handle cleanup. Preserve ordering of target then parent cleanup and ownership transfer. Do NOT retry a failed close (fd may already be released/reused). All still-owned descriptors receive one close attempt even when a different close fails. Do not mask failure as success.

### F3 — extra read outside initial DB extent

`_baseline_hash_database` ~1510 issues os.read(fd,1) after remaining reaches zero, even on zero-size input. This contradicts exact read-budget contract; no data is accepted incorrectly but a growing ceiling-sized file can consume ceiling+1.

ONLY remove that EOF read/probe and its associated refusal. Keep fstat + named metadata postchecks for persistent growth, nlink/ctime/size/identity validation, existing guards and bounded loop intact. Do NOT change plan to permit extra reads.

## Required new/strengthened tests

1. Both F1 alias cases through real AppConfig properties; expected generic refusal and no traversal entered (spy pass-through actual `_baseline_open_chain`). Include a normal disjoint layout still accepted; no root-proof simplification.
2. F2 lifetime tracker tracks LIVE acquisition ownership, not cumulative fd numbers; actual open→close removes one live acquisition, so numerical reuse cannot hide a leak. Check in finally for BOTH ordinary observation errors and injected close-release-then-EIO; the injection targets real final-target close. Assert all other acquired fds/iterators closed after generic refusal. Clean up only synthetic probe-owned descriptors after capturing failure, if necessary to prevent poisoning tests; never retry injected close.
3. F3 zero and nonzero initial sizes, read spy restricts every DB request to remaining initial extent; static DB succeeds, DB growth still refused by postchecks; total bytes requested <= initial extent.
4. Cross-root aggregate file cap: private `_baseline_MAX_FILES=2`, TWO valid managed roots, 2 files in first + 1 in second. Directories count2 is valid; only combined file count3 triggers. Each root separately within cap. Keep old directory-count test; do not claim it already tested files.
5. Deadline expiry DURING managed enumeration (present managed root and one real scandir entry), real traversal reached, real cooperative guard expires via controlled monotonic seam; no sleep, helper replacement, or bare already-expired fixture as substitute.

RED first for new regression file cases before modifying source; then minimal fix and GREEN. Existing whole test module may contain setup-only false evidence described above; strengthen only the single resource tracker test and append, don't rewrite other tests to fit implementation.

## Main acceptance / evidence

- Main review-repros v2 (5 RED) + original18 probes unchanged and PASS after fix.
- Structural audit layers: pre-S2a old AST still identical; relative to S2a handback only `_baseline_validate_layout`, `_baseline_open_chain`, `_baseline_hash_database` changed, plus permitted test tracker + appended cases. All654 nonowned sources/original oracles/HEAD/status stable; new main repro added explicitly at freeze.
- Full eleven-module recovery/C7/C6 regressions + format/F/diff, all prior ratios; maintenance missing<=66, original4 excluded lines only, genuinely new code covered. Configured lint remains identical preexisting10. Record original full-driver failure or success separately, never overwrite evidence.
- Fresh independent changed-source/security review, focused F1/F2/F3 and test repair, before acceptance. Requested model aliases are not identity/diversity proof; agy NOT RUN (prior privacy-safe invocation unavailable).

## Fresh plan-review disposition

Requested-Fable reviewer aeb15287: GO after original gate returns, no additional policy/product change. Main adopts the evidence nuance: helper wraps ANY Exception, including assertions in spies, so spy violations/milestones must be recorded and asserted OUTSIDE capture. Close-error regression proves one actual target release, exactly one injected EIO, no duplicate close and no outstanding acquisition BEFORE cleanup. Ordinary-error iterator assertions must prove real participation as well as balanced exits. Growth mutation occurs before metadata postcheck, not from EOF read, and out-of-budget read attempts are asserted absent even on refusal. Normal disjoint path control uses the same traversal spy. These tighten tests, not the product contract.

No S2b integration or whole-C8 acceptance follows from this plan.
