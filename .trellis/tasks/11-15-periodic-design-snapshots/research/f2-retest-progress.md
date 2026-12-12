# F2 36/36 Retest After Product-Only Export

Phase board for the single retest that follows the accepted export root-cause slice ([export-root-cause-progress.md](./export-root-cause-progress.md)). Same C6 task/worktree/branch; main is sole writer; Fable `c6-post-stop-review` reviews statically. No threshold change, no S2 work, no commit/merge/deploy.

## Human Decisions (2026-12-02, AskUserQuestion)

- Environment: current WSL. A full 36/36 pass counts as qualifying pre-S2 evidence (`CRF_C6_F2_EVIDENCE_CLASS=guest-only-accepted`). S2 approach review and human S2 confirmation stay separate.
- Cold reads: per-file guest-cold as on 2026-11-30; no global cache clearing.
- Temp space: allowed. After the test, remove earlier test-DB copies and keep only the newest run's DBs.
- H1: keep fail-closed refusal; documented as known limitations (README zh/en 320, contract §18 rule 8).

## Preflight Finding — Frozen Harness Cannot Validate Product-Only Exports

- `_export_component` passes `source.stat().st_size` as the expected cold bytes (`backend/tests/test_design_quick_scale.py:657-659`). `classify_cold` requires `process_read_bytes*10 >= expected*9` (`backend/tests/quick_cold_helpers.py:232`). Without a STOP, `_record_operation` asserts a valid cold observation (`test_design_quick_scale.py:740-744`).
- 2026-11-30 evidence: old exports read the whole source. Examples: `100000:M5-full-history` expected 232484864 / process 232517632 B; `1000000:M5-full-history` 2045001728 / 2045014016 B. The baseline file is 344064 B.
- The new export reads only the schema and product tables/indexes (`_validate_form_field_schema`, `_copy_product_snapshot` in `database_export_service.py`) and never history pages. History-export reads therefore fall far below 90% of the file, and the run would end with `F2 invalid cold observation` at the first history export (operation 8 of 36), whatever the timing. Running unchanged would waste the single attempt.
- `_observe_export` patches `exports.sqlite3.connect` and `exports.tempfile.NamedTemporaryFile` (`test_design_quick_scale.py:638-649`). The export module still calls both through the module attributes (`database_export_service.py:16/18/197/288`). But no existing test runs `_export_component` against the new copy, so the combination is unproven.
- No run was started. The four frozen tool hashes and the prior seven production hashes are unchanged (2026-12-02 recheck).

## Fable Review (2026-12-02) — Conditional GO, No New Human Decision

`c6-post-stop-review` statically reviewed Q1–Q5: all conditional GO, no NO-GO. They judged the TA a faithful adaptation, not a weaker gate. A return to the human is needed only for a ratio, eviction, STOP or evidence-class change. Fable ran nothing and wrote nothing.

Required conditions:

- **C1 — floor fails closed.** A dbstat or query error, or a measured component below one page, fails before the operation. The floor must be at least `page_size*(1+tables)`; this catches a `sqlite_master`/`sqlite_schema` name slip that would otherwise zero the expectation.
- **C2 — no mapped pages left.** The floor connection is closed explicitly (`contextlib.closing`), with `mmap_size=0`. It is computed before eviction and before the `_observe_export` patch.
- **C3 — record the basis.** Each export result records `basis="product-read-floor"`, the schema/table composition, source bytes, and info-only product index bytes.
- **C4 — state the narrower proof.** Reports must say the export cold proofs (18 in this run; the review text said 12) cover only the product read set (schema plus product tables, no indexes), not the whole history file.
- **C5 — real smoke test.** Add a real guest-cold integration smoke in `test_design_quick_measurement.py` before re-freeze. It runs full, user and project exports on product data plus several MiB of private payload. It asserts a valid cold observation, `process >= 0.9*floor`, `device >= process`, and process well below the file size.
- **C6 — absolute evidence path.** The launcher asserts an absolute, already-resolved evidence path; `~` would mean NOT RUN.
- **C7 — evidence size margin.** The result JSON must stay well below `write_evidence`'s 1 MiB cap.
- **C8 — cleanup safeguards:**
  - Clean up only if the new root actually seeded DBs.
  - Remove each literal path with `--`, no globs and no `-f`, checking every exit code.
  - Re-verify before each removal: lstat, uid, st_dev, no symlink, special file or mount inside, `nlink==1`.
  - The 14 outputs must also match the diagnostic run's mtime window.

Suggestions adopted:

- Take the table set from `exports.plan_product_copy`, so the rule is not reimplemented with `LIKE`.
- RED1 also asserts the explicit table set, case-variant private exclusion and an unchanged source SHA.
- RED2 also asserts a positive floor that is equal across the three kinds.
- Record statvfs before and after cleanup, and tell the human the host VHDX does not shrink automatically.
- Parse-time info checks: every export has `process >= floor`, and every history export has `process` far below the history file size.
- The protocol limitations state that `/mnt/c` as the VHDX drive is reused from 2026-11-30, not re-verified.

C7 pre-check: the 2026-11-30 result JSON was 106930 B for 32 operations. Scaling to 36 operations plus about 12×1.5 KB of C3 fields projects roughly 140 KB, against the 1048576 B cap (`quick_cold_helpers.py:286-303`). Actual: 18 exports carried C3 fields, and the result was 109246 B.

## TA Result (2026-12-02) — Accepted and Re-Frozen

- **Prewrite backups:** `~/.local/state/crf-editor/c6-s1b-evidence/2026-12-02-retest-ta-prewrite/` (0700/0600). They match the frozen scale `1cc66eaa…` and measurement `e238951e…` hashes.
- **RED:** 6 failed / 29 passed in `test_design_quick_measurement.py`. The failures were the missing `_product_read_floor`/`_SCHEMA_STAT_NAME` and `KeyError 'cold_expectation'`; the real smoke had already run its exports on the old basis.
- **GREEN:** 35 passed. The focused cold + measurement + scale + export-product-copy suites gave 144 passed / 1 skipped (the default scale skip), three runs after the final edits. Without junitxml, only the existing starlette deprecation warning appears.
- **Real guest-cold smoke** (device valid, zero residency, source about 6.3 MB): floor 110592 B; process = device = 290816–303104 B for full, user and project.
- **Checks:**
  - `ruff format --check` clean.
  - `ruff check` on the two files shows 22 findings, equal to the prewrite baseline; the two new DTZ001/UP035 hits were fixed. `ruff check` is not a project gate.
  - Actual diff reviewed: one helper, one call site, a result field and the four tests.
- **Fable delta review:** GO to re-freeze; C1/C2/C3/C5 satisfied. Accepted LOW notes:
  - `plan_product_copy` ExportError is uncaught. An unsupported schema would end the run as incomplete instead of an export-failure STOP; the fixed fixture schema cannot trigger it.
  - No optional EXPLAIN assertion was added. The same venv SQLite 3.53.1 scratch check showed `INDEX 0x2`, and a missing name constraint would only cost time, not validity.
  - The C5 bound `process < 0.9*size` depends on readahead; the margin here is about 0.3 MB versus 6.3 MB.
- **Re-frozen tool hashes:**
  - scale `b032114fe8d087b01a94ef7bee83b11a2e1b70608035a5add34713e0158858b3`
  - measurement `14c0ef19f24ee2a37f3694a5d21eb1e4cc38bc955c2354b6beb15231b9492a53`
  - cold tests `c69f38e39adb39823adf7a36dbd3f950516750b10545659e52760728004edd8f` (unchanged)
  - helper `fd1975566b095551e29f60a89df9ec34cd903682419a1c983039af2f56cf8962` (unchanged)
- **Docs synced:**
  - `quality-guidelines.md` C6 observation section: §3 expectation bullet, §4 matrix row, §6 tests, §7 pair.
  - README zh/en line 593 and `backend/.claude/CLAUDE.md` line 91, both within the existing line.
  - No G0 range touched.

## Retest Preflight (2026-12-02 14:35 local)

- **Evidence root:** `/home/decade/.local/state/crf-editor/c6-f2-cold-evidence/2026-12-02-retest-v1/`, created exclusively by `/tmp/crf-c6-retest-tools-20261202/prepare.py`. Ancestors are real directories; root and `tool-source/` are 0700, files 0600, with exclusive create plus file and directory fsync.
- **Files and SHA-256:**
  - `expected-hashes.json` `5f9516c36d2715fa7337184f7c39818438e99f03d5242219c1dbf4c62bb2633e`: the 4 re-frozen tools, the prior 7 production files and `database_export_service.py` `b657c0062d68751698cb3b7bc7bbc817830d7ea88a8025d92e00e8f44b1da7f6`, which equals the export-closure manifest entry.
  - `launcher.py` `0842145ff26348458685d4895ff3f3e5345b9a54061b1163f9ee4f02e619758d`
  - `operator-preflight.json` `a3183eae75eb934a9eec436672c62c00437b00ca5119f3bcbd83b67ddd800d51`
  - `README.md` (Chinese) `22f7e16a325f0a810b69c90c32e4badec3afdeb289fefe3e386828e568b5ed7e`
  - five byte-verified `tool-source/` copies.
- **Launcher (Fable suggestions adopted):**
  - Scrubs by name: exact proxy/TMPDIR/SQLITE_TMPDIR/LD_PRELOAD names plus the `CRF_C6_F2_`, `PYTHON`, `PYTEST_`, `COV_CORE_` and `COVERAGE_` prefixes. Names are recorded, values never.
  - Requires an absolute, resolved, 0700 root and execution of the root copy (C6).
  - Unreadable inputs, a hash mismatch or unavailable pre-run state write a NOT RUN start record and exit 3.
  - Dry run in a `/tmp` scratch root: a deliberate hash mismatch gave NOT RUN, exit 3, and no log or pytest.
- **Operator preflight records:**
  - human decisions, reviews and agents checkpoint (main plus the idle Fable reviewer);
  - statvfs for guest, temp, evidence root and `/mnt/c`, and whole-device bytes;
  - load, PSI and MemAvailable;
  - the C7 projection;
  - seven limitations, including the `/mnt/c` reuse and the C4 product-read-set scope.
- **Planned launch (after Fable setup GO):** one detached background command from `/home/decade`:
  `set -o noclobber && umask 077 && /usr/bin/python3 -I <root>/launcher.py <root> > <root>/launcher-console.txt 2>&1`
  No timeout, polling or kill.

## Proposed Tool Adaptation (TA) — Accepted with C1–C5

- Add `_product_read_floor_bytes(source)` to the scale harness.
  - It opens the source read-only (`file:` URI, `mode=ro`) before cold eviction.
  - It sums `dbstat` page bytes for `sqlite_schema` plus every non-`sqlite_%` table whose folded name is not in `exports._excluded_tables()`.
  - Index pages and `sqlite_sequence` are omitted. Whether source index pages are read depends on SQLite's transfer path, while table pages are read by both the transfer copy and the fallback copy. The floor is a conservative lower bound.
  - Each lookup uses dbstat's name constraint (scratch-DB `EXPLAIN QUERY PLAN` → `INDEX 0x2`), so it never walks the history B-tree.
- `_export_component` passes that floor as the expected cold bytes, in guest-cold mode only.
  - These stay unchanged: eviction and zero-residency proof, `device >= process`, the 90% ratio, every STOP rule and threshold, and the writer/purge components.
- RED-first tests in `test_design_quick_measurement.py`:
  1. **Floor tracks product data only.** Build two scratch DBs with identical product rows, one also holding about 2 MB of private quick payload. Their floors are equal, and the floor is far below the file size. Extra product rows raise the floor.
  2. **Wiring and compatibility.** Use a small `_seed_product` DB plus private rows, with a fake `cold.observe_operation` that records `expected` and yields `prepared`. Running `_export_component(..., guest_cold=True)` for full, user and project under the real `_observe_export` must give: no `error_type`, a product-only output, and recorded `expected` equal to the floor and below the file size.
- After GREEN, run in this order:
  1. focused tool tests, export tests and a `ruff format --check` on the changed files;
  2. actual diff review;
  3. Fable delta review;
  4. re-freeze the changed tool hashes (scale, measurement). The helper and cold-test hashes stay.
- Scope is test-only. No production code, threshold, timeout, codec, cap, algorithm, dependency or runner change.

## Retest Protocol (After TA Acceptance)

The protocol reuses R1–R6 from [wsl-cold-diagnostic.md](./wsl-cold-diagnostic.md) with these deltas:

- **Markers:**
  - `CRF_C6_F2_SCALE=guest-cold`
  - `CRF_C6_F2_EVIDENCE_CLASS=guest-only-accepted`
  - `CRF_C6_F2_CONFIRMED_HOST_MOUNT=/mnt/c` — the VHDX drive verified on 2026-11-30. Guest-side capacity is rechecked; no new Windows query.
  - `CRF_C6_F2_EVIDENCE_DIR=~/.local/state/crf-editor/c6-f2-cold-evidence/2026-12-02-retest-v1` — absolute path, mode 0700.
  - `CRF_C6_F2_QUIET_GUEST=1`
- **Launcher.** It is a saved script, copied into the evidence root with its SHA before start; this closes the prior "inline launcher not preserved" limit. Before start, it verifies:
  - the frozen tool hashes;
  - the production hashes: the prior seven plus `database_export_service.py`;
  - a whole-backend `.py` SHA map, taken pre and post.

  Any mismatch means NOT RUN.
- **Run rules (unchanged).** Same scrub list and exact node with `-q -s`, detached background run, no timeout, polling or kill. Exactly one attempt: STOP is final, and an INVALID result is preserved and reviewed.
- **Pre-run state (2026-12-02):**
  - guest free 137676197888 B; `/mnt/c` free 511543726080 B (statvfs);
  - whole-device capacity 274877906944 B, unchanged;
  - load 0.00/0.02/0.07, PSI 0, MemAvailable 14599348 kB;
  - agents: main plus the idle Fable reviewer.
- **Pass criterion.** All 36 operations are recorded, with no STOP and a valid evidence/manifest/source chain. That is qualifying pre-S2 evidence under the human's class. S2 still needs Fable approach review and human confirmation.

## Cleanup Plan (After the Run Exits; Human Instruction)

- **Targets.** Seven owner-only real directories, none of them symlinks:
  - the six warm-run roots from 2026-11-30 00:40–01:29: `/tmp/crf-c6-f2-{2yg_ll1v,95fln9l1,bcjamt19,k2xf3tve,pyk9n9m0,voom_41p}`;
  - the diagnostic root `/tmp/crf-c6-f2-e0g1g9vi` (15.505 GiB).

  The new run's root, named in its result, is kept along with its retained export outputs.
- **Attributable outputs.** The 14 `retained_output` files listed in the diagnostic result JSON (`/tmp/tmp*.db`) are also included. The other `/tmp/tmp*.db` files (327 total, 42184704 B, mostly ordinary test runs) cannot be attributed safely, so they are not touched and are only reported.
- **Before removal.**
  1. Re-list the targets.
  2. Confirm each is a real directory or regular file on the root device, owned by the user, with no symlink inside and `nlink==1` for every file.
  3. Record names, counts and allocated bytes.

  The persistent small evidence under `~/.local/state/crf-editor/` is never a target.
- **Method.** Permanent removal per verified target (`rm -r --one-file-system`). Trash would not free the space the instruction aims to reclaim. The contents are synthetic, regenerable fixtures whose results are already in private evidence.
- **Not targets.** `/tmp/crf-c6-xfer-probe/`, `/tmp/crf-c6-dbstat-probe/` and the `/tmp/crf-c6-*` logs/coverage files are small task temp files, and their removal is still pending separate confirmation.

## Retest Result (2026-12-02 14:40–14:42 local) — PASS

- **Run.** One detached attempt after the Fable setup GO (06:39:57 UTC).
  - Launcher exit 0; pytest `1 passed, 1 warning in 117.89s`.
  - Monotonic 120.07 s, 06:40:32–06:42:32 UTC, no local midnight crossing.
- **Verdict.** 36/36 operations recorded, with no STOP, no INVALID and no incomplete operation. Every cold observation is valid. The sampler's max gap was 0.0188 s, with no errors.
- **Exports.**
  - Max paired increment: 0.1149 s at `1000000:M5-full-history`, where the 2026-11-30 STOP was +5.120219 s. Min increment: −0.2330 s.
  - Minimum-baseline sensitivity: full 0.1167 s, user 0.1568 s, project 0.0048 s.
  - Max export time 268.1 ms; max positive temp increment 114688 B.
- **Export cold proofs (C4).**
  - All 18 used the product read floor of 110592 B.
  - Process reads were 204800–307200 B, all at or above the floor. The history files are 232476672 / 1036193792 / 2044997632 B.
  - The proofs cover only the product read set (schema plus planned product tables, no indexes), not the whole history file.
- **Writers.** Max hold 3.4804 s and max probe wait 3.5372 s, both at `1000000:M4-admin-history`.
  - Both are below 5 s, with a 1.46 s (29%) margin.
  - The 2026-11-30 maxima came from different items: hold 2.973085 s (admin-history) and wait 2.987692 s (scheduled-recycle-history). The same admin-history item was 2.973085 / 2.98125 s then. It is now about 17% (hold) and 19% (wait) slower.
  - Other items moved both ways; for example, 500000 recycle-history fell from 2.276 to 1.330 s. Fable reads this as cold-read I/O variance, which one sample cannot prove.
  - No SQLITE_BUSY and no probe error.
- **Chain.**
  - The single `C6_F2_RESULT` line equals the saved result, and the evidence status is valid.
  - The manifest binds the result and the environment.
  - The source map has 120 entries and is identical at start and end; `source_unchanged` and `backend_py_unchanged` are true.
  - Scrubbed names: `NO_PROXY`, `all_proxy`, `http_proxy`, `https_proxy`, `no_proxy`.
- **New evidence files** (same root, append-only):
  - `run-start.json` `764ef865…`
  - `run-exit.json` `7ea2531c…`
  - `pytest-retest-1.log` `03377546…` (110171 B)
  - `result-crf-c6-f2-u77e6ulr.json` `35fb76c7…`
  - `environment-…` `9ce2ac2f…`
  - `manifest-…` `3b0d0a6c…`
  - `main-retest-analysis.json` `7a0c951b…` (5284 B)
  - `launcher-console.txt` (empty)
- **Meaning.** This is qualifying pre-S2 evidence under `guest-only-accepted`. It does not open S2, which still needs a Fable approach review and a recorded human confirmation.
- **Limits (unchanged).**
  - The Windows host and VHDX cache are uncontrolled.
  - The `/mnt/c` check is reused from 2026-11-30.
  - There is no global workload isolation.
  - The guest clock-rate discrepancy is still unexplained.
- **Fable independent parse (2026-12-02; static, read-only).** PASS confirmed. Fable recomputed everything from raw fields instead of trusting stored stop flags:
  - the 36-operation set;
  - cold validity per `quick_cold_helpers.py:213–234`;
  - writers, the 9 export pairs and temp increments;
  - the floor composition: 110592 = schema 57344 + 13 tables × 4096;
  - the chain: the result line re-serializes to `35fb76c7…`, and the 120 source entries equal the launcher's independent backend map.

  The result JSON was 109246 B (C7). Two LOW wording notes, both fixed on this board: N1 (writer comparison) and N2 (the C4 count is 18).
- **Fable observations (non-blocking):**
  - S2 input: the M4-history hold is dominated by the cold read of the whole history (about 2.04 GB at about 0.59 GB/s). A rough estimate from this run's cold-read throughput, which depends on the host, puts the 5 s limit at a single hard delete over about 2.9 GB of history.
  - The guest clock gap this run was 0.34% (120.0701 s monotonic vs 119.6604 s UTC).
  - Other runtimes used 12 CPU ticks during the run.
  - Fable did not observe the `/tmp` contents or the cleanup execution.

## Cleanup Result (2026-12-02 14:52 local) — Done

- **Script.** `/tmp/crf-c6-retest-tools-20261202/cleanup.py` ran `verify`, then `remove`. Immediately before each `rm`, it re-checked:
  - the name pattern;
  - real directory, or single-link regular file;
  - owner and `/tmp` device;
  - no symlink, special or shared file inside;
  - no mount inside, per `/proc/self/mountinfo`;
  - no process handle via `cwd`/`root`/`fd`/`maps` (pid numbers only);
  - for outputs, an mtime inside the diagnostic window, 14:56:28.913–14:58:47.443 UTC.

  None of the 21 targets had SQLite sidecars: there was no `-wal`, `-shm` or `-journal` beside the 14 outputs, and the old roots held only `.db` files.
- **Permanently removed (永久删除).**
  - 7 roots (144 files) plus the 14 attributed diagnostic outputs: 158 files, 84.589 GiB allocated.
  - Command: `/usr/bin/rm [-r --one-file-system] -- <literal path>`; every exit code was 0.
- **Space.**
  - `/tmp` available went from 113.349 to 197.938 GiB. The 84.589 GiB freed equals the allocated total.
  - No open handles remained afterwards.
  - The Windows `ext4.vhdx` does not shrink automatically.
- **Kept.**
  - The newest root `/tmp/crf-c6-f2-u77e6ulr` (36 files, 15.505 GiB) and its 18 outputs (2359296 B).
    - The 36 files are 24 `.db`, 6 empty `-wal` and 6 `-shm` (32768 B each), checked by name and size only.
    - The sidecars belong to each profile's `baseline.db` and `history.db` sources. They were likely left by read-only (`mode=ro`) connections, which cannot remove them on close (Fable's INFO reading; not traced to a specific connection).
    - The WAL files are empty and the cold file lists contain only main DBs, so the evidence is unaffected.
  - All evidence roots. The post-check found every retest evidence hash unchanged.
- **Not touched** (not attributable, or awaiting separate confirmation):
  - 313 unattributed `/tmp/tmp*.db` files (40460288 B allocated);
  - `/tmp/crf-c6-xfer-probe/`, `/tmp/crf-c6-dbstat-probe/` and `/tmp/crf-c6-retest-tools-20261202/`;
  - the `/tmp/crf-c6-*` logs.
- **Reconciliation with the plan (Fable L4).** The plan's figure (327 files, 42184704 B) used apparent sizes and included the 14 diagnostic outputs: 40349696 (the 313 unattributed, apparent) + 1835008 (the 14 outputs, apparent) = 42184704 B exactly. The result above reports the allocated size of the 313 files. `freed_bytes` exceeds the per-file allocated sum by 102400 B; this matches the removed directory blocks, which the per-file sums do not count.
- **Record.** `cleanup-record.json` `d3689b99ddab2b1d334a7eedaa39594523918816fb8ea1848c935bebd7d04713` (15814 B, 0600, exclusive create). The executed script is preserved beside it as `cleanup-script.py` `00b9312ca08de18bc38e03e4c50e518a8745c84df11fa351f88dbcabc22ea9e0` (11303 B, 0600).
- **Fable C8 compliance check (2026-12-02; static, read-only): no C8 deviation.** All four C8 conditions and both adopted suggestions are met, and the board sections match the record and the script. Nothing needs rollback or redo. Notes:
  - **L1.** The script did not machine-check that the new root had seeded DBs. The operator checked this from the result evidence (three history sizes; 36 operations ran on their copies). It is satisfied in fact.
  - **L2.** The record lacks a start time and the script's own SHA. Its binding to the script rests on three things: byte equality of the preserved copy, mtime order (tool copy 06:51:28 UTC, before `recorded_utc` 06:52:09), and a record structure that matches the script. Future tools should embed both values.
  - **L3.** The residual files listed under "Not touched" must be disclosed to the human as awaiting separate confirmation; do not remove them unprompted.
  - **L4** is reconciled above; the INFO about the 36-file root is explained under "Kept".
  - Fable confirmed by metadata alone (no root or DB opened) that the 21 removed paths are gone, `u77e6ulr` is the only `crf-c6-f2-*` left, and the 19 kept paths exist. The 13 prior retest evidence hashes and the diagnostic index hashes (20 + 14) are unchanged.

## Checklist

- [x] Record the human decisions (session.log, export board).
- [x] Preflight finds the frozen-harness incompatibility; no run started.
- [x] Fable review of the TA, retest protocol and cleanup plan: conditional GO with C1–C8.
- [x] TA RED → GREEN → focused checks → diff review → Fable delta review → re-freeze.
- [x] Retest preflight (evidence root, README, tool copies, launcher) → Fable setup GO (06:39:57 UTC).
- [x] Single detached retest run: PASS 36/36.
- [x] Main and Fable independent parses: both PASS; Fable's LOW N1/N2 are fixed on this board.
- [x] Cleanup and size report.
- [x] Bookkeeping: board, session.log, task.json, continuation pointer (and the export board's later-gates line).
- [x] Record Fable's static C8 compliance check of `cleanup-script.py` and `cleanup-record.json`: no deviation; L1–L4 and the INFO are recorded above.
