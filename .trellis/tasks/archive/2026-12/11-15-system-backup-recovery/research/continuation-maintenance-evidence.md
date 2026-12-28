# C8 continuation — maintenance and UI host evidence (2026-12-22)

**IN PROGRESS / BLOCKED.** This is not a product acceptance, an activation, or authorization for a deployment. Execution tree `task/system-backup-recovery-exec`, `e32c4663fa4a67aa47ffec4a5641d6b1f20d679d`. Before and after the focused runs: 100 dirty entries (36 modified, 64 untracked groups), no frontend product delta. All 659 product/test inputs in the prior handoff snapshot still match SHA-256. The execution tree is not the main checkout. No unrelated modifications are included in this evidence.

## Continuity and stops

The prior Plan handback `a9ebd765f094674f3` did return a conditional recommendation (requested `fable`; earlier recorded response metadata `claude-fable-5-2`, identity not authenticated). Its historical running flag is obsolete. The prior main session ended with a safety stop. S1 is **not accepted**; do not reissue the stopped work or substitute a different worker. No S1 probe, repair or acceptance in this continuation. All existing attempts, stops and historical failures stand. The old handoff gate and its dated evidence are preserved, not rewritten. No attempt to enable a partial restore, skip A–D or grant F credit for task notes.

## Main verification on unchanged product inputs

`/tmp/crf-c8-exec-8J0sYD/` is the private evidence root. No real configuration, business data, host service, port, live recovery or browser was used. No dependencies were installed. These are present-tense checks on selected existing suites, not a full rerun or evidence of a new UI.

| Check | Result | Evidence relative to the private root |
| --- | --- | --- |
| Hermetic backend, existing isolation + bootstrap + drain + admission + route suites | **PASS**, original exit 0, 101 passed (5/45/21/16/14), no skipped cases; existing dependency deprecation warning. Input checksum recheck passed. | `B-maintenance-current-Ia3rAeUZ/{test.log,report.xml,exit,inputs.sha256}` |
| Existing C7 host and scheduler, same backend wrapper in a separate fresh directory with `tests/test_system_backup_jobs.py tests/test_system_backup_scheduler.py` | **PASS**, original exit 0, 64 passed, same dependency warning, input checksum recheck passed. Not evidence of integrated C8 shutdown. | `Jobs-current-ZrbtgRSP/{test.log,report.xml,exit,inputs.sha256}` |
| Existing frontend session, base path and system backup transport (Node v24.14.1) | **PASS**, original exit 0, 86 passed, 0 skipped/cancelled. | `UI-host-current-MH3W1Bjw/{node.log,node.exit}` |
| Existing admin host and workspace components | **PASS**, original exit 0, four files, 151 passed. Template compiler warning in existing `DesignerWordPreview.vue` about `tr` directly under `table`; no out-of-scope repair. | `UI-host-current-MH3W1Bjw/{mount.log,mount.exit}` |

Run descriptions (from the worktree's backend and frontend directories respectively; the recorded temporary directory is **not** for reuse):

```bash
# backend — BASE was a fresh, previously absent directory inside the isolated evidence folder
CRF_DISABLE_BACKGROUND_JOBS=1 PYTHONDONTWRITEBYTECODE=1 bash /tmp/crf-a1-pytest.sh -c pytest.ini -p no:cacheprovider -q --tb=short --basetemp="$BASE" --junitxml="$REPORT" tests/test_test_environment_isolation.py tests/test_system_recovery_lifecycle_{bootstrap,drain,admission}.py tests/test_system_recovery_route_drain.py
# frontend
node --test tests/{basePathDeployment,systemBackupIntegration,systemBackups,useApiSessionRace,useApiSystemBackupDownload}.test.js
npm run test:component -- tests/component/{AppWorkspaceBehavior,QuickRestoreApplyHost,SystemBackupsHost,SystemBackupsPanel}.spec.js
```

**NOT RUN**: full suites, build, global lint, coverage, independent final testing, crash/activation/browser or production acceptance. No inference of ≥80% or non-decrease; the original denominators and F requirements in [implement.md](../implement.md) still apply. Existing tests cover rejection on timeout and absent callbacks, not successful production startup resume. The two frontend suites cover the old host; no C8-specific E test was executed. No command here authorizes production changes or cleanup.

## Background completion — A2c deferred, no early writer

Question: can an unregistered shutdown adapter be implemented before the earlier gates without affecting ordinary jobs? Requested `fable` Plan `a77d838e3823f93ac` (exposed type Plan; backend identity unverified) advised **NO-GO now**. The interface exists, but truthful completion would affect the active worker shutdown path, not just define a dormant class. Main retains the ordered plan rather than authorize a premature live-path change. The reviewer disclosed extra read-only local context beyond its named list (including the beginning of the plan, supporting backend modules and runtime library source). No writes or runtime tests were reported by the reviewer. No implementation or independent runtime acceptance follows from that review.

Main confirmed: `backend/src/background_jobs.py:423–425` requires `system_backup` when the host is active. `backend/src/services/system_maintenance.py:585–613` runs bounded adapter waits and distinguishes missing from failed adapters. The registration in `backend/tests/test_system_recovery_lifecycle_drain.py:369–385` uses `_FakeC7Adapter`; line 342 expects refusal without a real adapter. `backend/src/services/system_backup_worker.py:335–370` puts capture and scheduled retention in the same worker and joins via the outer future. Passing existing tests does **not** prove the production adapter exists. The reviewer's cancellation, stop/submit ordering and callback timing concerns are test hypotheses, not reproduced defects or authorization to change the worker.

Future A2c test design (NOT RUN): use a real host with synthetic local jobs, explicit start/finish signals and no live services. Check (1) held engine and expired wait retain ownership until release; (2) controller failure stays blocked, ordinary shutdown still waits; (3) held retention tail counts until completion; (4) no submission after stop; (5) stop after a due claim leaves a definite recorded outcome and releases the owner; (6) cancelled caller does not imply a worker finished; (7) idle, failed, immediately completed and repeated joins settle correctly. Preserve existing unadapted-backend checks. B-final alone registers the real adapter. No change to the current sequence, old assertions or budgets.

## Unpublished planning deliverables

- [E host acceptance matrix](E-host-acceptance-matrix.md) — E01–E14, including distinct service availability, request outcome and session lifetimes. All NOT RUN. The approved sequence holds E until A–D gates. No existing tests or expectations were edited.
- [F operator runbook draft](F-prep-operator-runbook-draft.md) — Chinese and English. Requested `fable` Plan `ad316a3cbcdee7bf3` recommended against early README publication and for a task-only draft. Main accepted this advice: startup still lacks resume callbacks and routine operations would need cross-references first. No F acceptance. Checked matching code/location literals, no operational commands, 14 unique ordered E identifiers, local links, UTF-8 and whitespace. Main wrote the records; no product writer. Exposed agent type Plan, no authenticated backend identity. External review not used: ordinary external review is outside the workspace's §5 exception.
