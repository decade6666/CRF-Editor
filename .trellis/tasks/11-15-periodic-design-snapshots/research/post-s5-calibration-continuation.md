# H0 Profile-12 Continuation — Three Samples Completed

## Authority / Scope

- On 2026-12-06 the human formally selected **授权第12组补测（推荐）** through AskUserQuestion. This is one separately bounded continuation of the existing C6 task, not permission to repeat the original run, implement the safety amendment or deploy.
- Preserve the original failed script/report/log and their hashes from `post-s5-calibration-results.md`. Never import/execute the original runner's top level: it has a report-existence guard and a 12-profile entry point.
- A new temporary entry may add the two required `policy=QuickHistoryPolicy()` arguments and select only `near-limit-decode-and-two-project-boundaries`, at most three fresh synthetic DB samples. The four reused measurement/helper function bodies otherwise stay identical to the failed runner; isolate/bootstrap/report/resource code is new for this separate entry.
- New test artifacts (DB/WAL, source copy, scripts/logs) ≤256 MiB. Conservatively charge the old retained/trashed calibration artifacts at **1536 MiB**, above their last observed 1485.125 MiB plus tools; old+new ≤1792 MiB, below the original 2 GiB. Moving a DB to trash never resets this charge or proves physical-space recovery.
- Require ≥5 GiB free before each sample, preflight an additional **132 MiB** working allowance per sample and check actual allocation. The new process lowers only its own `RLIMIT_FSIZE` to64 MiB (one DB + one WAL ≤128 MiB plus4 MiB allowance); any file-size error stops without raising the cap. SQLite temp files stay under the generated root. Report storage is preallocated64 KiB, exclusively created, fixed-length written and checked before/after writing. Allocation checks are segmented, not a filesystem-wide hard quota or continuous peak trace. Any exception, failed invariant or resource ceiling stops this continuation without automatic retry. Original ≥5 s writer-hold/competing-wait stops remain unchanged; this profile does not repeat the purge contention probes or establish a new latency threshold.
- Keep only the newest test DB after the run, using the standing authorized recoverable-trash method after link/inode/open-handle checks. Preserve metadata/log evidence. No real config/runtime DB/data/credentials, conftest/lifespan, server/browser/HTTP, cache eviction, host/proxy/provider change, 8888/systemd, product/PRD/AC/default/API/schema edits, C5/C7 or Git/task lifecycle.

## Exact Temporary Paths

- Tools: `/tmp/crf-c6-h0-cont-tools-W1ptop`.
- Generated source/data/report: `/tmp/crf-c6-h0-cont-run-Ng26Y9`.
- Original evidence remains under `/tmp/crf-c6-h0-tools-0ie4Do` and `/tmp/crf-c6-h0-run-9xORQR`.
- Existing backend interpreter: `/home/decade/.venvs/crf-editor/bin/python` (3.10.21). Source copy must match all 133 original source/helper hashes before imports; synthetic config resolution stays under the new generated root.

## Task Board

- [x] Revalidate the original failed evidence, unchanged code and existing task `in_progress`; formal bounded continuation authorization obtained.
- [x] Prepare the isolated single-profile runner; syntax and AST preflight before measured work. `python -I /tmp/crf-c6-h0-cont-tools-W1ptop/preflight.py` passed: confirms the original two missing required arguments, exactly two new policy keywords, equivalence of the four reused function bodies, one profile/three-sample entry, 133 source/helper hashes and empty-root/free-space prerequisites; no product imports or DB creation executed.
- [x] Bounded independent Opus read-only review; main disposition before execution. Initial review found two limitations; correction-only review found one report-failure blocker, reproduced and fixed by main with two RED→GREEN report-only checks (details below).
- [x] Execute once, three samples completed; exit0, no automatic retry or earlier purge-profile replay.
- [x] Main recalculated raw evidence,133 source/helper hashes and read-only FK checks; results/limits below, not an independent performance audit.
- [x] Recoverable cleanup moved three older primary DBs and four sidecars; one newest primary plus its two diagnostic sidecars retained.
- [x] Synchronize current records and verify actual diff/JSON/links/sizes/result hashes/cleanup/scope. Final secret-scan outcome is recorded externally at the manifest below, not inferred from this checkbox. Original failed run stays failed; no new code test/coverage/build/browser pass implied.

## Review / Disposition Before Execution

- Independent Opus advisory review (read-only, seven tool calls, no execution/import/edits) found zero definite new must-fix defects, and identified two limitations. Main verified the actual runner excerpts and owns the disposition, not risk acceptance by reviewer.
- **Inherited scheduling:** the event notifies slot entry but does not guarantee the manual thread runs before release. A delayed attempt could be admitted and fail the expected-busy assertion. Keep that failure if it occurs; do not auto-retry or call it a product fairness defect.
- **Resource detection/report window:** per-sample reserve and end checks were segmented, not a hard global allocation quota; the former final-report write could allocate a new block after the last check. Main added the process-local64 MiB file cap,132 MiB preflight, isolated SQLite temp path and fixed/preallocated report with pre/post checks. This changes only the authorized new bootstrap/resource/report entry, not measurement/helper ASTs or product settings. Allocation checks remain segmented and are not mislabeled continuous peak measurements. Correction-only Opus recheck (two Read calls) found a new report-reliability blocker: an exhausted-resource check could prevent the stopped state being written, even leaving a completed marker after a post-write failure. Main reproduced both triggers with `test_report_failure.py` (two expected RED failures), then added an emergency writer restricted to this run's already allocated report, exact fixed length, only `state=stopped`; it admits no more samples, creates no report and does not waive DB/resource gates. If even this overwrite fails, stderr explicitly says failure persistence failed and the process re-raises. Both report-only checks passed GREEN, including unchanged report allocation; no calibration/product import/DB ran. The last small fix had no further independent recheck; main accepted it based on the actual diff and reproduced checks, not claimed independent approval. Those checks preceded measured work; the single completed execution is recorded below.
- Main preflight passed again after the resource changes, including four-function AST equivalence except the two required `policy` arguments, fixed report allocation/checks and file-cap presence.

## Actual Execution / Evidence

- Command: `/home/decade/.venvs/crf-editor/bin/python -I /tmp/crf-c6-h0-cont-tools-W1ptop/profile12.py > /tmp/crf-c6-h0-cont-tools-W1ptop/run.log 2>&1` (exclusive shell redirection). Exactly one execution; **exit0**, state `completed_profile12_baseline_only`, three results, no recorded errors. No previous purge profile rerun.
- All three encoded rows: **24.192 MiB stored /31.937 MiB expanded**. The function's actual assertions passed: first project unit returned `unchanged`, second returned `captured`, manual slot attempt during the first unit returned `BASELINE_BUSY`, explicitly sequenced between-unit attempt was admitted. Main's later read-only FK checks were empty on all three generated DBs; no product labels/payload values were printed.

| New sample | Preparation s | Direct decode s | Unchanged-project unit s | Manual attempt ms | During / explicit gap |
| --- | --- | --- | --- | --- | --- |
| 1 | 4.7573 | 1.7038 | 1.6808 | 0.0188 | BASELINE_BUSY / admitted |
| 2 | 4.5715 | 1.6305 | 1.6564 | 0.0197 | BASELINE_BUSY / admitted |
| 3 | 4.7621 | 1.5454 | 1.7405 | 0.0183 | BASELINE_BUSY / admitted |

- These are decode/unit timings, **not writer-hold or competing-writer-wait timings**. The original five-second purge stops were unchanged and not rerun here. This observed slot opportunity does not select a quiet-window duration or prove concurrent fairness, bounded starvation or deployed capacity.
- Python3.10.21 /SQLite3.53.1; warm/unknown cache, no eviction. All connections reported FK1/WAL/busy_timeout5000/synchronous2(FULL)/secure_delete0/page_size4096/temp_store0. Production NORMAL differs. Process-local64 MiB file cap did not trigger; the measured-run metadata reports maximum/final new allocation **171.895 MiB**, conservative old+new **1707.895 MiB**, below256 MiB/2 GiB; ≥5 GiB checks passed (about193.9 GiB still free). Source/helper files133 matched original and worktree. Segmented samples are not a continuous peak trace; the diagnostic file cap is another reason not to transfer results as native production performance.
- Raw report: `/tmp/crf-c6-h0-cont-run-Ng26Y9/report.json`; SHA256 `e2f416df18b22bb9fd1de6ba464c79fda7f2a4dbb531409cf455977aa14f7d5e`.
- Executed runner: `/tmp/crf-c6-h0-cont-tools-W1ptop/profile12.py`; SHA256 `1eca74691501d1475898bc40ffefa42898d90c7b1aa6b51870576e69468037f3`.
- Log: `/tmp/crf-c6-h0-cont-tools-W1ptop/run.log`; SHA256 `befe9f1cba3af25978cc98f7e50280ed36d18f953deef3050e9b5704f5e9a095`.
- Original failed script/report hashes from `post-s5-calibration-results.md` verified unchanged. Across the two separately authorized executions there are33 valid purge samples plus3 valid boundary samples; **not** a single uninterrupted36/36 pass, nor completed H0 design/threshold approval or C6 acceptance.

## Verification / Recoverable Cleanup

- `python -I /tmp/crf-c6-h0-cont-tools-W1ptop/verify_result.py` — passed after correcting its initial no-sidecar assumption. The first ordinary `mode=ro` FK audit created empty WAL and32 KiB SHM files; the initial verifier failed only its final sidecar-absence assertion. The subsequent audit uses `mode=ro&immutable=1` after confirming no nonempty WAL, and accepts documented empty sidecars. No measured runner/report changed or measurement repeated. All three FK checks passed before cleanup.
- Metadata-only link/inode/owner checks and `lsof` open-handle checks preceded `gio trash` of **3 primary DBs +4 sidecars** (7 paths,169.586 MiB logical): original failed-profile DB plus the first two new sample DBs/sidecars. No permanent deletion or trash emptying; no physical-space-reclaimed claim. Manifest `/tmp/crf-c6-h0-cont-tools-W1ptop/cleanup.json`.
- Only `/tmp/crf-c6-h0-cont-run-Ng26Y9/near-limit-decode-and-two-project-boundaries-s3/baseline.db` remains, plus its empty WAL and32 KiB SHM diagnostic sidecars. Raw reports, scripts, copied sources and logs retained. Current records supersede earlier phase statements naming a previously retained DB, without rewriting exact historical archives.
- The prior decision log was preserved exactly before the next decisions would exceed20000 characters: `.context/history/archives/c6-session-through-h0-stop-2026-12-06.log`,18790 Unicode chars/19017 bytes, SHA256 `e01028a34e381106077539888070081ff3aefd92713034880b034180dcd82f00`. This is history preservation, not task archival/Git lifecycle.
- Final record command: `python -I /tmp/crf-c6-h0-cont-tools-W1ptop/verify_final.py` (includes result hashes, cleanup state, local links/JSON/size and frozen S5 scope); `git diff --check`. Final secret command: `python3 -I /tmp/crf-c6-s5-secret-scan.py h0contfinal1`; external outcome/hashes `/tmp/crf-c6-s5-scan-h0contfinal1-manifest.json`. Command presence is not proof of success; use their actual output/manifest.
- **Not run:** additional calibration, original33 purge samples, full backend/frontend tests or coverage/lint/build, browser/HTTP/admin/auth acceptance, cold-host/production measurements, future ledger/trigger/priority behavior. No environment blocker was used to skip a planned product test; product code was unchanged. Report-only regression tests are not full product regression tests.

## Interpretation / Gates

Measure a valid near-limit expanded record, direct decode, one unchanged capture unit, a manual slot attempt during that unit, an explicitly sequenced attempt between units, and capture of the second project. This proves only the observed opportunities in this artificial sequence. It is not a concurrent starvation bound, HTTP/admin authorization acceptance, deployed/cold-host performance or evidence for the proposed priority/fairness mechanism, which remains unimplemented. The 33 earlier purge samples are not repeated or relabeled. Any final threshold, concrete safety-amendment approval and implementation remain separate.
