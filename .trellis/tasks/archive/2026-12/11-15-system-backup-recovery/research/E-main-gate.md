# B-final K2, slices 3 and 4 and stage E — combined gate

## Current — 2026-12-27

**ACCEPTED for the automated scope (2026-12-27)** — gate round 4 (label `final4`, 2026-12-27; 702 inputs frozen in `Fgate/gate/verified-final.json`, `Fgate/accept-round4.log`, `Fgate/accept-freeze4.log`) exited 0 for every part and `accept.py` exit 0, `accept.py freeze` exit 0; main accepts this gate, the automated part of stage F and the security review verdict GO. One decision for [interrupted rollback, rebind and coordination](B-final-3-main-gate.md), the administrator API, the [panel](E-host-acceptance-matrix.md) and the repairs below. No separate B-only freeze. Stage F is accepted for its automated scope ([F-main-gate](F-main-gate.md)); C5 B16 browser recovery against a real backend is NOT RUN and needs the user's permission; open user decisions and follow-ups remain. History: gate round 3 (label `final3`, 2026-12-27; 697 inputs frozen in `Fgate/gate/verified-final3.json`) accepted this gate and was then superseded by round 4. This is not a release, merge or deployment decision; the Trellis task stays open.

Gate round 1 (recovery 2336 passed, 1 failed: the expired inventory probe) was refused by `accept.py`. Gate round 2 (label `final2`) passed format, F and diff; recovery 2341 passed; `accept.py` exited 0 in `checked` mode, and the result was deliberately not frozen because product code changed afterwards (`Fgate/accept-round2.log`). The final independent review (fable) returned NO-GO with one blocker: startup blocked the whole app for a foreign-owned/775/symlinked ancestor even when restore was never used (reproduced); it also found that the 60 s switch limit covered the full re-verification, transient descriptor errors locked the service, and panel disclosure texts. A second review returned NO-GO without a blocker: a dangling ancestor link was treated as never used, a half-made control file after disk-full blocked, and a 0755 backup root or unrelated entries blocked. The Sonnet round 2 (3001 passed) fixed the link but deleted files at startup and evaded the mutation inventory; the main session rejected it. The two-failure checkpoint ran agy (exit 0, SUCCESS) and a fable helper read-only; both named the same cause: "restore unusable here" was conflated with "recovery state may exist". The main session chose "delete nothing, decide from content" over agy's atomic creation (which would change C7). Opus ran the single diagnosed round: 3074 passed, 0 failed, 0 skipped (`M1/writer2/r3-final.xml`). The third independent review (fable, read-only, 2026-12-27) returned GO, no blocker, no regression. It had one should-fix (older gap): with relative configured paths, a database or upload path through a symlink whose target is missing (unmounted disk) was not seen, and startup opened a new empty installation; main reproduced it with the real start sequence. The issue's repair budget was used up, so the user was asked and approved one more small repair on 2026-12-27 ("同意，再修一次"), including that an installation that never used restore is then blocked too. Result: Sonnet added the check as the first Linux start-up step; 15 new tests (7 failed before the repair), full regression 3089 passed, 0 failed, 0 skipped (`M1/writer2/r4-final.xml`); main's reproduction is blocked with nothing created; the same reviewer confirmed the repair with GO. Its remaining minor gap: a missing directory followed by `..` hides a later broken link. Gate round 3 (label `final3`) later passed and froze (see above). Rule after this repair: on Linux, a relative or absolute database, upload, history or backup path that passes through a symlink that cannot be resolved blocks the whole app even if restore was never used; mount the disk and restart. A disk mounted directly at the configured path, or a link that points exactly at the mount directory (the empty directory still exists when the disk is missing), cannot be detected and would open as a new empty installation, so the disk must be mounted before the service starts (systemd `RequiresMountsFor` is the usual way).

## Round 4 — 2026-12-27 (supersedes round 3)

- **Full-suite failure.** Gate round 3 was frozen and then superseded: the first full back-end suite found 7319 passed, 1 failed (`test_restore_writer_inventory`: the new router was not classified) and 32 skipped, with total coverage 31757/34302 = 92.58% against 93.43% before C8; the per-module gates had not shown either.
- **User approval.** Register `system_recovery` in `test_restore_writer_inventory.py` (one entry, count 9 to 10; "同意登记").
- **Security review** of the assembled feature (fable, read-only): no Critical or High; M1 Medium (held requests turn a restore into an outage), L1 (`.gitignore`), L2 (project limit).
- **M1 repair.** Sonnet round 1 was rejected by main (hid real errors during maintenance; made a broken download look complete). Round 2 was NO-GO by the reviewer (a saved change could be answered 503). Two-failure checkpoint: agy (exit 0, SUCCESS) and a fresh fable helper, both read-only (`M1/diag2`); same root cause: "body not read by the application" was taken as "body not arrived" and "nothing committed". Alternatives: receive the whole body before the application (fable; bypasses early 413 limits, stores large uploads twice), or rewrite the security header middleware plus a narrower guard (agy). Main's delegated decision: remove the cut-off entirely, middleware identical to before, keep the 60 s refusal and disclose the rest, because no alternative stops slow readers and each would change every request. A fresh Sonnet ran the single diagnosed round: 3142 passed, 0 failed (`M1/writer2/gr-final.xml`). Reviewer's final verdict: GO, provided the full suite passes, plus the two disclosure points.
- **New refusal tests** by two Sonnet workers: 169 (service, coordinator, router, rollback proof) and 170 plus one case added by main (storage, verify, generation, protection, control); 197 and 300 formerly uncovered lines; mutation spot checks 10 of 11 (the other is a redundant check) and 11 of 11. They found an unclassified KeyError, fixed by main (a protection manifest listing the database under `files` is refused as invalid), red then green.
- **Integration.** 13 code/test files and `.gitignore`; gate set is now 44 files. Evidence for the previous versions: `Fgate/before-round4`. Final results: gate round 4 (label `final4`, 2026-12-27) exited 0 for every part and `accept.py` exit 0, `accept.py freeze` exit 0 (702 inputs in `Fgate/gate/verified-final.json`; `Fgate/accept-round4.log`, `Fgate/accept-freeze4.log`); the second full back-end suite on the final code exited 0: 7673 passed, 0 failed, 32 skipped; total coverage 32282/34328 = 94.04% (before C8 20032/21441 = 93.43%), src 32030/34039 = 94.10% (before 19847/21222 = 93.52%), no new coverage exclusions (`F/full3.log`). Main accepts B-final K2, slices 3 and 4, stage E and the automated part of stage F; C8 is accepted for its automated scope; C5 B16 browser recovery against a real backend is NOT RUN and needs the user's permission.

## Change

Round 3 had 32 files against J2: 16 changed, 16 added; round 4 adds 13 code/test files and `.gitignore` (gate set 44 files; the 44 files under `G/w` match the execution tree). `G/gate/accept.py` lists the paths. All eight frontend files also match `U/w`.

| Area | Files and behaviour |
| --- | --- |
| Backend host | `main.py`, `background_jobs.py`, `system_maintenance.py`, `system_backup_{control,guard,worker}.py`: registration, drain, shutdown, scheduling and exclusion of previews, backups and restores. |
| Recovery services | `system_recovery_{bootstrap,control,service,startup,storage,verify}.py`; new `system_recovery_{coordinator,rollback_proof}.py`. One owned execution, proof of interrupted rollback, rebind before reopening, per-volume space checks. |
| Administrator API | New `routers/system_recovery.py` and `schemas/system_recovery.py`. Under `/api/admin/system-recovery`: GET `capability`, `protections`, `requests`, `requests/{request_id}`; POST `preview`, `confirm`; DELETE `reviews/{review_id}`. Current administrator required. |
| UI | `DesignBaselinesView.vue` hosts the new `SystemRecoveryPanel.vue` and `useSystemRecovery.js`. Separate selection, impact preview, two confirmations, no automatic resubmission, fresh-login lookup by request. `LoginView.vue` prevents duplicate submission on Enter. |
| Backend tests | `test_system_recovery_review_creation.py` extended. New `test_system_recovery_{coordinator,rebind,rollback_proof,control_backup_reviews,api,space,after_restart,startup_paths,switch_window}.py`. Includes protection round trip, non-admin and Agent refusal, repeated confirmation, restart and blocked rollback. `test_system_recovery_api.py` adds four end-to-end cases (restored Agent tokens, logo/original bytes, a retention round, exactly seven routes); `test_system_recovery_startup_paths.py` covers the three startup outcomes, no deletion at start-up, partial initialization and transient lock errors. |
| Frontend tests | `LoginViewBehavior.spec.js` extended by six cases. New `systemRecoveryContract.test.js`, `SystemRecoveryPanel.spec.js`, `SystemRecoveryJourney.spec.js`. |

## Evidence

Combined round 1 (`G/gate/final-*`, `G/accept-complete.log`) **refused**. Counts are per suite, not additive.

| Check | Result |
| --- | --- |
| Recovery coverage | 2336 passed, 1 failed, exit 1. The temporary inventory probe still required no registered restore API. `accept.py` stopped on that failure. Separately, `system_recovery_verify.py` fell from 528/610 to 540/626. More lines covered did not prevent a lower ratio. |
| Jobs coverage / C7 / backup / C6 | 902 / 663 / 470 / 463 passed; C6 had 25 opt-in skips. Exit 0 each. |
| Frontend | Vitest 1987, node 1290 passed. Lint 0 errors, 3153 warnings. Both builds (`/`, `/crf/`) and frontend coverage ran successfully. Exit 0 each. Coverage collection alone does not prove no decrease. |
| Format / Ruff F / diff | Exit 0 each. |
| Separate backend checks | `N/writer2/after-restart-final.log`: 138 passed across restart, space, API and isolation. `cov-space-lines.log`: four unreadable-database cases passed; `cov-space.log`: 76 passed. |

Round 2 changes no product file. The temporary probe and its registration changed together. Four cases were added to `test_system_recovery_space.py`. Only format, F, diff and recovery coverage use `final2`. The other backend argument lists include neither changed test file (`G/gate/*.argv.json`). Frontend inputs are unchanged. The coverage floor remains 80% with no decrease. Round 2 (label `final2`) results: format, F and diff exit 0; recovery 2341 passed; `accept.py` exit 0 in `checked` mode; deliberately not frozen because product code changed afterwards (`Fgate/accept-round2.log`).

Round 3 (label `final3`) ran on the final startup code and passed every part: format, F and diff; recovery 2514 passed; jobs 902 passed; C7 663 passed; backup 470 passed; C6 463 passed and 25 skipped (opt-in measurements); vitest 1989; node 1290; lint; both builds; front-end coverage; every part exit 0 (`Fgate/gate/final3-*`). `accept.py` exited 0, then `accept.py freeze` exited 0 (`Fgate/accept-round3.log`, `Fgate/accept-freeze.log`); 697 inputs are frozen in `Fgate/gate/verified-final3.json`. Main accepted B-final K2, slices 3 and 4 and stage E with this gate; it was later superseded by round 4. Not a release, merge or deployment decision.

| Round 3 | Result |
| --- | --- |
| Recovery coverage | 2514 passed, 0 failed, exit 0 (`final3-recovery-coverage.xml`). |
| Coverage comparison | Every measured module at least 80 % and not below its baseline ratio (`Fgate/accept-round3.log`). New modules: `routers/system_recovery.py` 229/242 (94.63 %), `schemas/system_recovery.py` 19/19, `system_recovery_auth.py` 444/480 (92.50 %), `system_recovery_coordinator.py` 217/222 (97.75 %), `system_recovery_rollback_proof.py` 156/166 (93.98 %). Front-end lines, statements, functions and branches ratios all rose; see [F-main-gate](F-main-gate.md). |
| Common freeze | `accept.py freeze` exit 0; 697 inputs in `Fgate/gate/verified-final3.json` (round 3; superseded by round 4). |

Round 4 (label `final4`, 2026-12-27) on the final code passed every part and froze: format 54 files, F and diff; recovery 2900 passed; jobs 902; C7 663; backup 470; C6 463 passed and 25 skipped; vitest 1991; node 1290; lint 0 errors with 3153 existing warnings; both builds; front-end coverage lines 10174/10774, statements 11929/13111, functions 3176/3444, branches 9368/10950, all four ratios above the pre-C8 values; every measured module at least 80% and not below its baseline ratio (`Fgate/accept-round4.log`); `accept.py` exit 0, then `accept.py freeze` exit 0: 702 inputs in `Fgate/gate/verified-final.json` (`Fgate/accept-round4.log`, `Fgate/accept-freeze4.log`). New modules: `routers/system_recovery.py` 242/242, `schemas/system_recovery.py` 19/19, `system_recovery_auth.py` 444/480 (92.50 %), `system_recovery_coordinator.py` 231/234 (98.72 %), `system_recovery_rollback_proof.py` 166/166. Main accepts B-final K2, slices 3 and 4 and stage E with this gate and the automated part of stage F; the reviewer verdict for the assembled security review is GO. C8 is accepted for its automated scope; C5 B16 browser recovery against a real backend is NOT RUN and needs the user's permission. Not a release, merge or deployment decision; the Trellis task stays open.

The full backend suite with total coverage: first suite found 7319 passed, 1 failed (`test_restore_writer_inventory`), 32 skipped, total coverage 31757/34302 = 92.58% against 93.43% before C8; the second suite on the final code exited 0: 7673 passed, 0 failed, 32 skipped; total coverage 32282/34328 = 94.04% (before C8 20032/21441 = 93.43%), src 32030/34039 = 94.10% (before 19847/21222 = 93.52%), no new coverage exclusions (`F/full3.log`).

## Broken variants

- [B evidence](B-final-3-main-gate.md): 58 coordinator/API/exclusion runs, five targeted reruns caught; rebind 15/15; K2 21/22. V05 removed a redundant safeguard. Rollback intent already requires restored namespaces and verification runs again. P17 and V03 cases are now in the tree.
- `G/tmp/probe3-*.log`: unchanged control 7 passed. Extra route, extra route under another spelling, missing route and anonymous access each failed one check. The new probe compares the exact method/path list and requires 401 with `no-store` on every anonymous request. Both legacy backup assertions stay in place.
- Main reports the case comparison refused all five variants: replacement missing, old and new together, another case missing, unregistered addition, duplicate. See `G/before-round2/accept.diff` for the one-for-one registration. No independent replay here.
- `N/writer2/cov-space-mut-{invalid,missing}.log`: each broken variant failed two cases.

## Reviews

Main reports the following review outcomes. Roles are requested labels, not independent proof of model identity. The [earlier reviews](B-final-3-main-gate.md) preceded the combined gate.

| Space accounting | Evidence and result |
| --- | --- |
| First repair | Review NO-GO. Scratch and protection could use the same free bytes twice. |
| Second repair | `N/writer2/r2space-final5.log`: 2224 passed, 10 failed. Stop after two failures. |
| Diagnosis and one diagnosed round | Main reports two separate read-only diagnoses: agy CLI 1.6.1 and a fresh fable agent. `space3-safe-final.log`: 2242 passed. Independent fable review GO. |
| Seven follow-up items | `space4-final.xml` and `.log`: 2264 passed. `_peak_bytes` and `_copy_sizes` match `N/after-round3/src/services/system_recovery_service.py` byte for byte. See `N/review/{all-rounds,round3,round4}.diff`. |

### Final startup-code reviews

| Review | Evidence and result |
| --- | --- |
| Final independent review (fable) | NO-GO with one blocker: startup blocked the whole app for a foreign-owned/775/symlinked ancestor even if restore was never used (reproduced). Also: the 60 s switch limit covered the full re-verification; transient descriptor errors locked the service; panel disclosure texts. |
| Second review | NO-GO without a blocker: a dangling ancestor link was treated as never used; a half-made control file after disk-full; a backup root 0755 or unrelated entries blocked. |
| Sonnet round 2 | 3001 passed. Fixed the link but deleted files at startup and evaded the mutation inventory; the main session rejected it. |
| Two-failure checkpoint | agy (exit 0, SUCCESS) and a fable helper diagnosed read-only; both named the same cause: "restore unusable here" was conflated with "recovery state may exist". Main chose "delete nothing, decide from content" over agy's atomic creation (that would change C7). |
| Opus diagnosed round | 3074 passed, 0 failed, 0 skipped (`M1/writer2/r3-final.xml`). |
| Third independent review (fable, read-only, 2026-12-27) | GO, no blocker, no regression. One should-fix (older gap): with relative configured paths, a database or upload path through a symlink whose target is missing (unmounted disk) was not seen, and startup opened a new empty installation; main reproduced it with the real start sequence. |
| Repair after review | Repair done: 3089 passed, reviewer GO. The issue's repair budget was used up; the user approved one more small repair on 2026-12-27 ("同意，再修一次"), including that an installation that never used restore is then blocked too. Result: Sonnet added the check as the first Linux start-up step; 15 new tests (7 failed before the repair), full regression 3089 passed, 0 failed, 0 skipped (`M1/writer2/r4-final.xml`); main's reproduction is blocked with nothing created; the same reviewer confirmed the repair with GO. Its remaining minor gap: a missing directory followed by `..` hides a later broken link. |

## Experiments on the final code

- Main-session experiment: a backup host failing on two starts gives `normal_unavailable` three times, then normal, nothing deleted.
- A really full tmpfs with 36 free sizes: 35 reach normal by the fourth start; the exception is the partial first initialization measurement (about 208–312 KiB free blocked even after space was freed; 200 KiB or less and 320 KiB or more did not block). Logs `M1/out/probe/fullstart2.log`, `fullstart3.log`.

## Problems met

- The earlier B gate measured two modules without their own suites. The combined gate includes jobs and backup coverage. Its first refusal was a different issue: the old probe contradicted route registration. Main reports an Opus worker declined to edit the probe and registration because it could not verify the approval. Main received the decision directly and made both edits. See `G/before-round2/{probe,accept}.diff`.
- One Enter could send two login requests through implicit form submission and the keyboard handler. This pre-existing defect affected fresh login. C8 prevents the duplicate without disabling a later deliberate retry. See `U/before-login-fix/`, `U/login-red.log`, `U/login-fast-failure-red.log`, `U/login-focused-final.log` and `U/login-gate.txt`.
- The original J2 run artifacts were lost. The [execution state](execution-state.md) distinguishes the reconstructed baseline from surviving measurements.

## Limits

- A revocation journal above about 342 MiB on one volume can exceed the floor. Main reports that freeing space and restarting permits recovery without spending an attempt. Space checks do not reserve bytes. Thin provisioning, shared pools and allocation blocks over 4 KiB remain limits.
- Activity between preview and drain can cause refusal before switching. Some non-space limits are detected only after interruption. The old-file scan follows slot acquisition. `preview-*` and `protection-*` directories can remain. Four occupied slots block new restores. There is no release mechanism; how to free slots is an open user decision.
- Startup deletes nothing. A partial first initialization blocks and is not repeated silently; there is no in-app way out, and operators should ensure clearly more free space (at least some MiB) on the data and backup volumes before the first start after the upgrade.
- Remaining startup limits (all fail to the safe side and need manual removal of leftovers or a restart): a kill during the very first control-file write leaves a journal that blocks; a non-empty `-wal` without `-shm` blocks; more than 10000 entries directly in a parent directory blocks; any `flock` failure other than "busy" (some network mounts) is reported as `lock_busy`; a Python `MemoryError` during the check closes the service until restart. The reviewer derived the first two from reading and did not reproduce them.
- A request longer than the 180 s drain limit aborts the restore and may require a restart. A refused retry after an uncertain commit is shown as unknown. Chrome may repeat one page POST; the API test separately shows one restore starts. An unreadable current database uses candidate-database wording. K2 V05 remains redundant, not caught.
- NOT RUN: real power loss, truly full disks, real separate mounts, databases near 8 GiB within 600 s, real Windows startup, browser against a real backend. Browser evidence used a synthetic server only. No production claim.

## Delegated decisions

Main reports the following decisions. Main decided with reviewer advice where indicated. Reviewer names not supplied for the floor and login decisions are not inferred from other reviews.

| Question | Decision and reason |
| --- | --- |
| Count only the business volume? | Main applied the 1 GiB floor to the backup volume too. [Design §10](../design.md) requires it on each allocating volume. |
| Allow a persistently invalid referenced logo? | Main with fable: refuse rather than ignore it. Align the draft tests with refusal. See `N/review/round4.diff`. |
| Defer the old login defect? | Main kept the narrow LoginView repair and six new cases within C8. Fresh login must not send two requests for one Enter. |
| Continue ordinary repairs after two failures? | Main stopped and used both diagnosis helpers above before one diagnosed round. No further ordinary retry was substituted. |
| Worker assignment | User request reported by main: Opus workers instead of Sonnet from 2026-12-25. This did not delegate final acceptance. |
| Replace a failing check? | Main reports direct user approval by question dialog on 2026-12-27 for the exact seven routes plus anonymous refusal, not removal of a check. Earlier separate approval covered `test_system_recovery_lifecycle_stop_failure.py:529` only ([A2c-1](A2c-1-main-gate.md)). |
| Four lifecycle expectations blocked -> `normal_unavailable`? | User approval 2026-12-27: symlinked DB parent, symlinked namespace, containment overlap, and trusted paths before lock parent; a fifth approval covers an unrelated entry in a fresh backup root. |
| Which worker for the diagnosed round? | User approval 2026-12-27: "Sonnet first, Opus only if Sonnet cannot solve it". |
| Pre-fence re-verification limit? | Delegated decision: 300 s (the verify limit), not 600 s preflight; the fresh 60 s switch limit starts just before the switch plan/fence is written. |
| Startup handling of never-used installs? | Delegated decision: "delete nothing, decide from content"; startup deletes no files. |
| Extra marker re-check for a second process? | Delegated decision: no; only one process per data set is supported. |
| Repair after the third review? | User approval 2026-12-27: "同意，再修一次" for the relative-path missing-symlink gap, including blocking never-used installs. |

## Evidence locations

- Execution tree: `/home/decade/crf-editor-c8-exec`, branch `task/system-backup-recovery-exec`, base `e32c466` plus working changes.
- `G` = `/home/decade/crf-c8-work-20261226/Fgate`. `gate/accept.py` lists files and comparisons. `baseline/README.md` and `baseline/comparison.json` explain the reconstruction. `baseline/verified-final.reconstructed.json`: 679 inputs, SHA-256 `7e235de4e9d31a88c074bd7495de9c5a96d4ebfb234e7b37b74f26c6e9b61686`. Derived XML and counts are comparison inputs, not original reports.
- `N` = `/home/decade/crf-c8-work-20261226/E3api-fVN6sSPs`. Backend sources, review diffs and targeted logs. `diag/agy.exit` records exit 0; `diag/agy.ndjson` ends in SUCCESS with a response and no reported denial or error. This does not establish model identity.
- `U` = `/home/decade/crf-c8-evidence-rescue-20261226/key/E2ui-K7zF0cEl`. Panel sources under `w/`, synthetic browser records under `browser/run8/`. See the [host matrix](E-host-acceptance-matrix.md).
