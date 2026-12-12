# WSL2 Cold Diagnostic — No S2 Clearance

## Current Human Decisions

The human first selected independent native Linux, then explicitly changed the setup to “用当前WSL环境模拟Linux”. A second AskUserQuestion selected **diagnostic only, do not open S2**, not acceptance of weaker host-uncontrolled evidence. A third AskUserQuestion authorized a restricted read-only Windows query: locate this WSL distribution's VHDX host drive and its available space, report only drive/capacity (no full personal path), and use verified results for this diagnostic's space bound. No business data/credentials, configuration changes, host restart, global cache clearing, production or Git lifecycle is authorized.

This fresh phase board supersedes only the near-20k continuation board's current next-action pointer. Keep its historical S1a/H1/C1–C6/N1 evidence and immutable small snapshots intact. C6 remains the existing in_progress task/worktree; no duplicate task. Main is sole writer; Fable reviews the real diagnostic setup and finished evidence. No S1b/S2 or other C6 runtime implementation follows from a diagnostic pass.

## Frozen Tool Baseline

- Scale: `1cc66eaa1df72ae1cf3a8f40456b5cc659a93234ea1cbb225d0a5aaf159ae867`.
- Cold tests: `c69f38e39adb39823adf7a36dbd3f950516750b10545659e52760728004edd8f`.
- Helper: `fd1975566b095551e29f60a89df9ec34cd903682419a1c983039af2f56cf8962`.
- Measurement tests: `e238951ef319b13f9f01f0bff6980221a0de7145188d4f1e0554d43240e4e592`.

Fable's final static/tool review found0blocking and closed N1; main's latest focused tools100/affected296passed,1 default scale skip, src91.3056% and helper89.5753%. These do not establish large-profile or production acceptance. Existing~69GiB roots are not opened/copied/removed.

## Diagnostic Protocol / Board

- [x] Record the actual human choices: current WSL2, diagnostic only, restricted metadata query permitted.
- [x] Verify existing branch/task/frozen tool hashes and available Windows executable; no code changes.
- [x] Query only the matching current-distro registry metadata, confirm an ordinary nonlinked VHDX path exists, derive the host drive and available bytes; no full path output or retention.
- [x] Cross-check Windows drive space with its existing Linux mount; verify guest/evidence/temp capacity and the unchanged conservative growth+reserve bound. No host mount or storage change.
- [x] Create the new private persistent evidence directory outside OS temp; preserve preflight/operator JSON, a Chinese diagnostic-only README and4 byte-verified frozen tool-source copies exclusively (0600/0700/fsync). Do not overwrite/remove prior evidence.
- [x] Fable reviewed the actual preflight/setup: GO for exactly one diagnostic-only run, subject to R1–R6 below. S2 remains closed.
- [x] Ran the unchanged exact pytest node once in detached background, no timeout/coverage/xdist/rerun, with the five markers and required environment scrub. Exit1: STOP after32 operations. No `.py` changed and no log was read/polled while running.
- [x] Main independently parsed the final JSON/chain:3 seeded profiles,32 recorded operations with valid guest-cold/sampler checks;4 final user/project-export observations not run after STOP. Source116-entry manifest start/end and outer11 source hashes match. No repeat.
- [x] Fable independently parsed the original32 observations and evidence chain: STOP confirmed, no recorded INVALID,4 expected not-run labels, source/log/manifests intact. They ran no pytest/scale/retry/Windows query and wrote nothing.
- [x] Final diagnostic handoff is STOP/no repeat/no S2, with the clock and isolation caveats below. This closes only the requested diagnostic phase; C6 remains unfinished/in_progress.

## Actual Preflight (2026-11-30)

Authorized read-only query follows Microsoft WSL disk-space documentation (matching DistributionName→BasePath→ext4.vhdx) and .NET DriveInfo.AvailableFreeSpace semantics. It checks the one VHDX's ordinary file and ancestor metadata, rejects reparse points/nonlocal/nonfixed/unready drives, and retains no full personal path. Windows drive C: is verified; its existing `/mnt/c` mount source and total-size match independently. Available space was514.53GB on both views, guest155.42GB; largest-profile guest requirement21.37GB and conservative host-growth+reserve bound175.71GB. Sysfs whole-device capacity274877906944B; no disk name is hard-coded.

Persistent private root: `/home/decade/.local/state/crf-editor/c6-f2-cold-evidence/2026-11-30-diagnostic-v1/`; existing ancestors inspected (no symlinks), new directories0700, `host-space-preflight.json`0600/O_EXCL/file+directory fsync. These facts are a pre-run check, not a storage guarantee; the actual test repeats its own space checks each profile.

Before requesting Fable review: loadavg0.104/0.099/0.029, MemAvailable14695416kB, CPU/I/O/memory PSI10/60/300 averages0.00. The initial **exact-name** check missed `npm exec` names; the inference that npm/npx were absent was incorrect. Fable found MCP npm/uv/Python processes present but idle, and the existing local main-checkout service idle (review-reported PID171). Do not stop/reconfigure/query its business endpoints. LAN requests or background loops may add same-device noise. Record process CPU metadata before/after, without command lines, environment values or service changes. This is not global/host isolation proof; no parallel heavy work is started by this session. No previous DB root is opened.

## Fable GO / R1–R6 Run Conditions

1. Rehash4 tools+7 production files immediately before start. No worktree `.py` edit until exit; source drift makes the run INVALID. ListAgents showed only this main session and the idle Fable reviewer at the pre-run checkpoint; record this in the private run metadata.
2. Project-venv pytest from this worktree's backend; one exact node with `-q -s`, no coverage/xdist/reruns/extra plugin flags. Remove proxy/TMPDIR/SQLITE_TMPDIR and inherited F2 markers; set only the five explicit F2 inputs. Preserve the hermetic conftest.
3. Detached background invocation with no process timeout; do not poll/read the log while running. No kill/TERM that would bypass the harness finally.
4. Console uses umask077/O_EXCL/noclobber-equivalent. On exit record status/start/end, fsync+SHA log and post-run load/PSI/MemAvailable plus CPU counters for the review-reported service and MCP/runtime processes. Paths stay private0600; never publish Linux-local or Windows personal paths.
5. Exactly one attempt. STOP is final; INVALID/incomplete and pre-seed NOT RUN are preserved and reviewed before any repeat. No pass fishing. Around midnight, record any overlap with local00:00 logrotate/dpkg timers; no timer changes. Fable reported tmpfiles-clean next tomorrow22:15, fstrim inactive and apt around06:xx, not a guarantee of future inactivity.
6. After exit deliver result/environment/manifest/log names and SHAs, exit code, actual size of only the new `/tmp/crf-c6-f2-*` root and this board. Expected retained size is roughly prior-run scale (~11.5GiB average across partial/full old roots), not a limit/promise. Preserve new large DBs (no removal authority), disclose OS temp-cleanup risk and host-cache-uncontrolled pass limitations. Fable independently parses the final operations/stop point; no S2 follows.

## Finished Attempt1 — STOP, No Repeat

Command (from the isolated worktree backend): `/home/decade/.venvs/crf-editor/bin/python -m pytest tests/test_design_quick_scale.py::test_should_measure_f2_storage_export_and_purge_components -q -s`. Only the five F2 markers were set: guest-cold / diagnostic-only / verified `/mnt/c` / the private evidence root / quiet-guest=1. Proxy variables, TMPDIR/SQLITE_TMPDIR, inherited F2 markers and hidden pytest/tracing inputs were removed by the launcher. The detached process had no timeout; pytest reported1failed/1existing deprecation warning/136.68s, runner exit1/monotonic141.980s. No repeated run or code change.

**STOP:** `1000000:M5-full-history`, reason `export time increment >=5s`. Its same-kind baseline0.681744s, history5.801964s, paired increment5.120219s, no export exception. This crosses the original threshold; do not retune/retry or convert it to a tool defect. History at this profile stores2041408698B quick payload across2016 scheduled records plus the maximal-valid protection fixture. Positive-device temp increment ratio at the stopped export1.002533× retained payload, below the1.5× stop. Report minimum-baseline sensitivity separately: full5.708433s; it is not substituted for the paired stop rule.

Profiles0.1/0.5/1MB recorded12/12/8 operations =32 of36. Four not-run items after STOP: largest-profile user-baseline/user-history/project-baseline/project-history. Main verified every recorded cold status and zero residency/read-counter condition, sampler errors empty, maximum gap24.837ms≤100ms. The minimum positive expected-byte process-read ratio is1.00001;18 writer probes are ready/error-free/nonbusy, maximum hold2.973085s and wait2.987692s, handshake within hold. The stopped export's cold observation is valid; STOP remains decisive. This is component diagnostic evidence, not an S2/job/restore test or production capacity claim.

Source116-entry start/end manifests are valid/equal, and the outer4 tool+7 production hashes remain unchanged. Main verified result/environment SHA chain, manifest bindings and console SHA. Private artifacts under the existing evidence root:

| File | SHA256 |
| --- | --- |
| `result-crf-c6-f2-e0g1g9vi.json` | `4bb6928237194380e1949361d997cb335a8ee9653bdff1a6c421426a68a7e445` |
| `environment-crf-c6-f2-e0g1g9vi.json` | `db6b93292a56154173af40230a0d7c638eb7f078bd97f7d3e8226dda941457e2` |
| `manifest-crf-c6-f2-e0g1g9vi.json` | `38380b13ffdbbd8c903ddbe6de08169e409b3f258ffdd3a3cbf45b5f73e024b0` |
| `pytest-diagnostic-1.log` | `58877c622ecdfe376c1452a33802e2bf03c69378679a174be11b465f29b4cd6b` |
| `main-diagnostic-analysis.json` | `b82aa219663d37390330980ea94dfec2e5d5b02c43b9076d532b4b7be3e4ebeb` |
| `diagnostic-audit-index.json` | `45afe33be517731e300e857f852ad86fa787b584aef972e5d303bc186ea66abd` |

`run-start.json`/`run-exit.json` retain exact invocation, permissions/class, start/end and pre/post process/load evidence; no environment/command-line secret dump. Service PID171 (role from review, CPU sampled through /proc only) averaged0.08452% CPU over the interval; MCP/runtime processes remained present. Load went0.010/0.015/0.000→1.625/0.600/0.218, post MemAvailable14677280kB. No local-midnight crossover (UTC14:56:28.913→14:58:47.443). The recorded UTC span138.530s differs from monotonic141.980s by3.450s; cause not isolated, disclosed rather than hidden. Performance gates use perf_counter, not UTC; do not change the stop because of this clock observation. Windows/other same-device traffic remains uncontrolled.

Only the new `/tmp/crf-c6-f2-e0g1g9vi` was traversed for size metadata:24 files,15.505GiB allocated (exact byte counts in main analysis). It remains untouched/retained; OS temp policy may later remove it. No old root was opened, copied or removed. Small evidence is already persistent/private0600, directories0700, O_EXCL+fsync; the audit index binds14 existing evidence/source files at its capture time, not future review notes. Fable's final parse confirmed STOP and intact evidence. S2 stays closed by explicit human choice and this STOP.

## Security Scan Triage — Original Failure Preserved

Raw private-evidence Gitleaks stdin scan failed exit1 with49 `generic-api-key` findings, not a clean scan. Main paused unrelated work, retained only RuleID/artifact/line/column metadata (no raw Secret/Match values), and did not edit ignore/config rules. Findings were environment7 + manifest14 + console14 + result14. The first bounded column-to-source-field check verified21 known source-SHA matches;28 long-line locations remained unresolved, honestly preserved at that checkpoint.

A structured differential check then recomputed all116 captured in-root `.py` source SHAs and normalized only exact verified source-manifest path/SHA value pairs **in memory**, keeping other bytes/scanner rules/original files unchanged. It replaced114/228/228/228 known SHA fields in those four artifacts. Same-rule differential scan exited0 with0 findings. This establishes that the49 original detections are caused by noncredential source hashes; no credential disclosure is confirmed within this evidence scope. It is not a claim that the original raw scan passed or that the entire repository is secret-free. No secret values were displayed, no credential/config was inspected or rotated, and no production action followed.

Private metadata/triage files are `gitleaks-redacted-report.json`, `gitleaks-finding-classification.json` (21 verified/28 then unresolved), and `gitleaks-classification-final.json` (SHA `f1d8b72af5c346b0a2b2959595cba10a67fd0c33c34ec0e124e52e1f78fa0f7a`). All original performance artifacts remain byte-identical; the performance STOP and no-rerun/no-S2 boundary are unchanged. The independent value-free source check corroborated the7 keyword files×7 copies pattern and all116 actual hashes; the main's differential scan was not independently executed.

## Independent Final Verification / Clock Boundary

Fable independently recomputed the original paired increment, checked all32 guest-cold/sampler observations and18 probes, expected4 missing labels, source116-entry equality/11 outer hashes, every14 audit-index binding, all reported SHA references, log's single C6_F2_RESULT equality to saved result+evidence, modes and pre/post metadata. They confirmed STOP, not INVALID. They did not run pytest/scale/retries/Windows queries or write files. Main's security classification is separate: the reviewer independently verified all116 source digests and the7 keyword-bearing filenames×7 manifest copies explain49 findings, but did not run the scanner/differential scan.

New limitation from independent clock metadata: guest `/proc/stat` btime decreases while idle, CLOCK_BOOTTIME−CLOCK_MONOTONIC≈0 and clocksource is `hyperv_clocksource_tsc_page`. Together with the recorded mono/UTC gap this supports an ongoing relative-clock-rate discrepancy of roughly2%–2.5%, not merely a capture-order artifact. Main's one read-only post-review snapshot independently observed btime−39s from the recorded run start and confirmed perf_counter uses CLOCK_MONOTONIC; saved `clock-postreview.json` SHA `c69324b3f42d5e001ab5e62af1858a52e5322083cf002c6fabb870dfcd2492b8`. No Windows reference was queried and the underlying cause is unisolated; do not claim an independently measured host-wall duration.

The measured excess is0.120219s (~2.34%), inside that relative discrepancy. Honest interpretation: **a STOP at the5-second boundary, not a clear large performance overrun**. Keep the unchanged perf_counter-based gate and final single-attempt STOP; no alternate-clock correction, threshold relaxation or rerun to turn it into a pass. The other measured timing gates share this caveat. Source integrity/cold residency/actual reads remain valid under the recorded rules; this does not qualify native/production-like evidence.

Limits not independently established: the inline launcher was not preserved as an execution-time script artifact, so exact outer clock/capture order cannot be separately audited from that script; no retroactive script is fabricated. Windows cache/background activity and complete filesystem-access absence are not proven; the main command inventory targeted no old large root. No result is inferred for4 unrun observations. These limits accompany the confirmed diagnostic result, not permission for more experiments. No further performance/clock investigation, implementation, source change, removal or S2 follows without new scope/authority.

## Private Final Handoff

`RESULT.md` is the Chinese final readme in the private evidence root; the original pre-run README remains immutable, not an instruction to rerun. `final-evidence-index.json` (SHA `6d3c086ef7af828759511329e7b81eba0bdee8da72b46070fba38716c10209c3`) binds20 prior evidence/tool/triage/clock/result files;21 files including that final index. Original14 audit bindings remain byte-identical. All files0600/directories0700 with fsync and no overwrite. Later project-board text is not part of that capture. The raw scan failure and intermediate unresolved classification remain preserved, not rewritten as clean scans. No further run, native-host claim, S2, commit/merge/archive/removal or deployment.

## Subsequent Review Routing (2026-12-01)

After the human's latest `继续`, the next bounded action is the read-only S1b approach review in `s1b-plan.md`, under the existing review-gated C6 continuation. Fable's artifact-only boundary review supports that routing, not code-start authority. This diagnostic remains closed/STOP; its result supplies no S1b permission and the cold gate remains unsatisfied. No rerun or S2. Later project-board updates do not alter the immutable private evidence index or its captured files.

## Unchanged Stops

Writer hold/probe wait≥5s or SQLITE_BUSY; any export failure; paired export increment≥5s; positive-device peak temporary-space increment>1.5× retained quick stored bytes. Preserve STOP-before-INVALID. No global cache clearing, timeout/codec/cap/algorithm change or automatic storage/export rewrite. Absolute/minimum-baseline sensitivity and host-uncontrolled limitations stay visible.
