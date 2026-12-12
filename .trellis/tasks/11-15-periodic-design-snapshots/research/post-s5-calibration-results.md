# H0 Baseline Calibration — Partial Result, Failed Run

## Authority / Scope

The human selected **授权有限基线校准（推荐）** for `research/post-s5-calibration-scope.md`: one finite run, ≤2 GiB new artifacts, ≥5 GiB free before start/large cases, ≤12 profiles ×3 samples, unchanged ≥5 s writer-hold/competing-wait STOP. No implementation, real data, server/browser/credentials, cache eviction, deployment or Git lifecycle.

## Result: NOT a Complete Pass

- Command: `/home/decade/.venvs/crf-editor/bin/python /tmp/crf-c6-h0-tools-0ie4Do/calibrate.py`, script syntax compiled first. Run exit **1**.
- Profiles 1–11 completed all **33** samples. Their functional postconditions and FK checks passed. No completed sample hit a measured ≥5 s hold/wait stop.
- Profile 12 sample 1 failed in the **temporary measurement script**, before calling the capture unit: `TypeError: run_quick_project_unit() missing 1 required keyword-only argument: 'policy'`. The manual probe thread then timed out waiting for a unit that never started.
- This is a harness setup defect, not a supported product failure or performance-threshold STOP. No silent retry, script repair or repeated calibration was run.
- Profile 12 has **no recorded valid sample**. Its maximum-row preparation/decode happened before the exception but was not durably recorded; do not count it as measured evidence. Samples 2–3 were not run. Manual admission/fairness remains unproven.

## Completed Samples (actual stored bytes, warm/unknown cache)

All rows below have three samples. Times are successful test-owned `BEGIN IMMEDIATE`→COMMIT return (including preflight and probe handshake), not HTTP route admission latency.

| Profile | Actual quick MiB / snapshots | Reviews / receipts | Max writer hold s | Max competing wait s |
| --- | --- | --- | --- | --- |
| nominal8 manual | 8.066 / 8 | 0 / 0 | 0.0581 | 0.0959 |
| nominal8 scheduled | 8.066 / 8 | 0 / 0 | 0.0982 | 0.1225 |
| nominal32 manual | 32.265 / 32 | 0 / 0 | 0.0529 | 0.0684 |
| nominal32 scheduled | 32.265 / 32 | 0 / 0 | 0.1016 | 0.1176 |
| nominal64 manual | 63.522 / 63 | 0 / 0 | 0.0561 | 0.0690 |
| nominal64 scheduled | 63.522 / 63 | 0 / 0 | 0.0976 | 0.1262 |
| nominal128 manual | 128.052 / 127 | 0 / 0 | 0.1260 | 0.2059 |
| nominal128 scheduled | 128.052 / 127 | 0 / 0 | 0.1163 | 0.1451 |
| metadata100 manual | 0.069 / 100 | 100 / 100 | 0.0447 | 0.0697 |
| metadata500 scheduled | 0.346 / 500 | 500 / 500 | 0.1760 | 0.1921 |
| metadata2000 manual | 1.383 / 2000 | 2000 / 2000 | 0.2756 | 0.2478 |

Maximum observed hold **0.2756 s**, maximum competing wait **0.2478 s**. These numbers do not select a final safe purge threshold. Small receipt JSON (`{}`) and expired review storage fixtures are used; maximum-size real receipt structures, old-host cold reads and future accounting triggers are not represented.

## Evidence and Main-Session Recalculation

- Raw report: `/tmp/crf-c6-h0-run-9xORQR/report.json`; SHA-256 `fdc288a8c3370c7faf4d3ca2ef666fe0c0b9b208dd0d9d75572845e6acb53bbb`.
- Script: `/tmp/crf-c6-h0-tools-0ie4Do/calibrate.py`; SHA-256 `8e944effc7fc178c1194622f5d812e8f5f41479d5b875fdfecd06d5486d7a81e`.
- Log: `/tmp/crf-c6-h0-tools-0ie4Do/run.log` (33 result lines, then the setup/probe traceback). No payload or credential dump.
- Main parsed the raw report, verified 11 unique completed profiles × samples1/2/3, independently recomputed every threshold flag and per-profile maxima, and compared **133** source/helper hashes to the unchanged worktree and generated source copy. This is main verification, not an independent second-agent audit.
- Python **3.10.21**, SQLite **3.53.1**; all measured connections reported `foreign_keys=1`, `journal_mode=wal`, `busy_timeout=5000`, `synchronous=2` (FULL), `secure_delete=0`, `page_size=4096`, `temp_store=0`. The helper's FULL setting differs from production connect's NORMAL; do not transfer these numbers as native production results.
- Manual route function called directly with test-owned Session/config and a passwordless synthetic User object; auth/HTTP was not exercised. Scheduled service used the same isolated writer. Source was copied byte-identically so config path resolution stayed under the generated root; no real config/runtime DB access.
- Highest allocation recorded after a completed sample: **1428.617 MiB**. Total generated allocation after the failed final-profile preparation: **1485.125 MiB** (<2 GiB). Initial free space about196 GiB; no resource-envelope stop observed. Not a submillisecond peak-space sampling claim.

## Cleanup (Done, Recoverable)

- By the standing rule and confirmed trash method, inspected regular-file/link identity and open handles; `gio trash` moved **34** old DB paths (including the previous retained test DB), logical **1426.461 MiB**.
- Only the newest diagnostic DB remains: `/tmp/crf-c6-h0-run-9xORQR/near-limit-decode-and-two-project-boundaries-s1/baseline.db`. It contains the failed-profile setup, not a passed fairness result.
- Manifest: `/tmp/crf-c6-h0-tools-0ie4Do/cleanup.json`. All moved source paths verified absent and only one DB retained. Script, copied source, raw report and log preserved; no permanent deletion or physical-space-reclaimed claim.

## Record Verification / Review

- `/home/decade/.venvs/crf-editor/bin/python -I /tmp/crf-c6-h0-tools-0ie4Do/verify_records.py` — **passed** after correcting the record checker's initial inventory-count assumption. The cleanup manifest has 34 moved entries and a separate retained entry, not 35 entries inside `inventory`. The first check failed on that assertion; only the record checker changed. The failed calibration runner/report remain byte-identical and no measurement was repeated.
- The final record check recomputed the table, timing flags, source/helper hashes, moved-path absence and one-DB retention using metadata only; it also checked task JSON/state, local document links, whitespace, active-log size and frozen S5 file hashes. The only existing S5-file changes are the authorized current task/decision records, not code/tests/specs.
- `git diff --check` — **passed**. Main reviewed the actual task/planning/log delta against the preceding scan copy and the new results record; no independent second-agent review of this result record was performed.
- Final local secret-scan invocation: `python3 -I /tmp/crf-c6-s5-secret-scan.py h0records1`. Its external result/manifest is `/tmp/crf-c6-s5-scan-h0records1-manifest.json`; that file records exit status, file hashes and changes during scanning. Read that result rather than extending S5's older frozen scan to this phase or assuming success from the command's presence here.
- **Not run in this documentation-only closure:** additional calibration, backend/frontend code tests, coverage, lint/build, browser/HTTP or production validation. Earlier S5 suite results remain historical evidence, not fresh tests of an unimplemented safety amendment. No environment constraint required skipping a planned code test; the failed calibration and consumed one-run authorization are the measurement blocker.

## Next Gate (Not Authorized Yet)

Either retain this partial baseline and keep fairness/H0 incomplete, or request explicit permission to repair **only** the missing `policy` arguments and run the unfinished final profile in a separately bounded continuation (at most three samples; do not rerun the 33 completed samples). Preserve this failed report/script/log. Any continuation must still stay within the total original artifact envelope or return a resource blocker, not silently expand it.

No product code/default/schema/API/PRD/AC changed. No final quota/purge/fairness threshold chosen; no implementation, full-suite rerun, deployment, Git operation or automatic H1 continuation.

## Subsequent Bounded Continuation (2026-12-06)

After this failed run was closed, the human separately authorized only profile12 in a new temporary entry: at most3 fresh samples and256 MiB new artifacts, retaining this failed evidence. That continuation completed3 samples; results, hashes and the newer one-DB cleanup state are in [post-s5-calibration-continuation.md](post-s5-calibration-continuation.md). The original run and hashes here remain failed/unchanged, not retroactively a36/36 pass. Earlier retained-DB statements above describe this phase's cleanup and are superseded only for current retention status. No further measurement or safety-amendment implementation follows automatically.
