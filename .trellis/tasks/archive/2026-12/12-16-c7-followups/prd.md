# C7 Follow-up: Restore Technical Acceptance

## Current Administrative Closeout / C8 Handoff — 2026-12-16

After disclosure of the remaining stale-comparison defect and immediate pre-product backend coverage decrease, the user accepted the current state and explicitly requested commit, local merge and closeout for C8 dependency handoff. Follow c8-handoff.md and verification.md: administrative completion with user-accepted known limits, NOT a retroactive technical PASS. Source remains unchanged; exhausted repair counters and failures remain. C8 implementation still needs its own plan/safety review and execution approval. No push, deployment, worktree/branch removal or temporary-resource cleanup. Prior execution authorities below are historical, not current runtime/Git restrictions where the latest request explicitly supersedes them.

## Historical Approved Product Remediation — 2026-12-16

User explicitly approved the reviewed6group product-remediation-plan.md, broadening writes to its7productionpaths+direct tests/minimum docs under ONE sequential Sonnet writer. Budget: one concentrated correction delivery plus at most one in-scope repair/reverification, preserving all prior3rounds/failures; no automatic successor. Main preserves task/parent/decision records and accepts only after new full gates/fresh independent T/two final reviews. Previous automatedPASSdoes not carry over to changed code. No implementation writer outcome is presumed.

User separately approved isolated synthetic app/browser validation, including creation of temporary random test accounts/credentials and task-owned app processes/port outside8888. No real data/config/credentials/systemd/production services, C5-wide acceptance or C8restore, no Git/cleanup authority. Temporary validation directory retained until cleanup is separately authorized. Only main owns this runtime phase after writer quiescence.

## Previous Narrow Continuation — 2026-12-16

After the original2additional repair rounds were exhausted, user separately approved3non-invasive diagnostic runs,2temporary phase-timing runs, agy+Fable read-only diagnostic assistance, then **explicitly selected one T5-only timeout budget change5000→15000ms plus ONE additional complete acceptance round**. This supersedes only the no-timeout-change rule for `DeferredResponseIdentityT5.spec.js`'s single case; global runner/timeout/concurrency, all actions/assertions/mocks, production/shared setup/config remain unchanged. It is an accepted test execution-budget change, **not a performance/root-cause fix**. Historical FAILs/counters remain. No automatic next repair round.

Main is sole writer of that tiny T5 test delta; previous implementers completed. Round3 freeze and serial full checks running; no result presumed. Complete baseline/evidence in progress.md, timeout-diagnosis.md and consultation-diagnosis.md. Independent testing and two final audits still required after main checks pass. User approved continuation through remaining lint/build/backend coverage/reviews, not Git/data/deploy operations.

## Goal / Status

User approved the bounded plan and separately approved isolated Bandit installation via structured questions on 2026-12-16. Baseline preparation; no implementation writer dispatched yet. Parent: `11-15-crf-versioned-delivery`; original C7: `archive/2026-12/11-15-system-full-backups`. Close the failed C7 automated acceptance gates without rebuilding the feature or implementing C5/C8. The user requested handling C7 leftovers on 2026-12-16. This is a proposed additional bounded remediation authorization, not a reset of historical repair counters or a claim that the archived task passed.

Worktree `/home/decade/crf-editor-c7-followups`, branch `task/c7-followups`, baseline `3662170`. Main checkout has unrelated in-progress Trellis migration changes: do not copy, amend or repair them. The installed relay instructions govern this run; use existing task scripts without upgrading the worktree tooling.

## Confirmed Facts

- Original C7 was administratively completed/archived with technical acceptance **FAIL**, not approved for deployment. Authority/evidence: archived `task.json.meta.closure` and `relay-state.md:16–28`.
- Backend tests passed (4793 passed / 32 skipped), but total coverage `19629/21358` is below pre-C7 `15718/16913`; src `19444/21139` is below `15535/16696`. Both are above 80%. With unchanged denominators, 226 additional covered src statements would meet both no-decrease gates; this is arithmetic, not a quota for superficial assertions.
- Frontend `npm test` and coverage both exited 1 on the 5000ms test at `frontend/tests/component/DeferredResponseIdentityT5.spec.js:61`. Isolated unchanged test passed; root cause remains unproven. Coverage reports were not generated.
- Frontend original pre-C7 imported-file baseline: lines `8823/9419`, statements `10299/11422`, functions `2871/3135`, branches `7867/9378`. Do not relabel this as all-source coverage.
- Bandit is still absent from the existing Python environment (read-only availability probe on 2026-12-16). No installation performed. Final two independent read-only audits were not run.
- Static reconciliation found the final round12 fixes present (strict selectors/hashes, request-limit code, closed SnapshotError translation, manifest/member/formal-count bounds, source-root overlap). Preserve these behaviors and regressions. A duplicate identical `_project_logo_paths` helper remains a quality observation only, not a confirmed behavioral defect; omit unrelated cleanup.
- Source identity verified on 2026-12-16: product commit `efba6ab` is an ancestor of `3662170`; all 70 tested inputs match historical freeze map `8d1dc01f450d69a851ee76f62c57de98b2a628feffc09054b545afc43fcb2f88` (0 missing/changed). Archived task metadata moved as expected and is not a missing product input. Historical missing lines are therefore useful planning evidence; fresh prechange measurements are still mandatory.

## Requirements

1. Retain the original pre-C7 coverage baseline, archived failures, accepted trusted-directory threat boundary, finite ceilings and all C7 semantics. Fresh evidence must record revision, dirty state, commands, original exits and omissions.
2. Add meaningful behavioral/fault tests for C7 storage, inventory, sealing, retention, admin/API and worker/reader failures as needed to restore backend total AND src coverage to at least the original exact fractions and >=80%. Exercise real code; mock only external boundaries. No no-cover exclusions, altered collection, lowered thresholds or unrelated-module tests to inflate the score.
3. Diagnose the frontend timeout using original full-suite commands and bounded per-stage instrumentation. Do not infer environmental or pre-existing cause from isolated success or historical comments. Keep the A→B→A external-write scenario, real editor/Element Plus interaction, accepted-write sequence and conflict assertions intact. No raised timeout, skipped case, relaxed warning gate, runner/concurrency change or production rewrite just to obtain green.
4. Restore successful full frontend tests and comparable imported-file coverage, each metric >=80% and no decrease against the pre-C7 fractions. Add C7 frontend behavior tests only if the actual coverage report shows a C7-owned deficit.
5. Perform a fresh test-only independent verification after all writers quiesce, main actual-diff/security review, and two fresh read-only final perspectives over the integrated C7 feature plus this delta. Reviewers report only; no self-fixes. Static scan status remains explicit, independent of manual review.
6. If diagnosis needs production code changes, shared test setup changes, fixture contract changes, new dependencies/configuration or a larger write scope, stop with the root cause, minimal proposed delta and verification before modifying those paths. Test-only changes must not conceal an application bug.

## Acceptance

- [ ] Historical baseline evidence/commands preserved and 70-input T freeze matched to product at `3662170`; before any test/source edits, fresh full backend coverage, unchanged `npm test` and original frontend coverage runs recorded at `3662170`, serially with runtime/host-load metadata.
- [ ] Full backend pytest passes; comparable total coverage >=`15718/16913` and src >=`15535/16696`, each >=80%, computed using exact integer cross-products, also no decrease against valid fresh prechange measurements.
- [ ] Full `npm test` and original Vitest coverage command pass; all four frontend metrics meet original fractions and >=80%, with imported-file scope and file count disclosed. After a supported timeout correction, two additional consecutive runs of BOTH original failing commands pass unchanged. Not reproducing the historical timeout is reported as `NOT REPRODUCED / root cause UNRESOLVED`, not a fix; that acceptance item stays partial unless the user explicitly accepts the residual uncertainty.
- [ ] Narrow regressions include affected C7 and retained T5 conflict assertions; lint/build/changed-Python format and lint checks pass or explicitly identify pre-existing findings. No unrelated fixes.
- [ ] Fresh independent tester verifies frozen inputs; main reviews actual delta; two independent final read-only audits report no unresolved critical/high in-scope issue. Any remaining issue is separately reported, never administratively relabeled PASS.
- [ ] Bandit run and findings recorded if separately authorized/available; otherwise BLOCKED/NOT RUN and technical closure remains partial, not scanner PASS.
- [ ] Evidence maps C7 AC8 and parent P-AC8/P-AC12/P-AC13/P-AC14 to checks, while preserving C5/C8/native/scale omissions. Original archive history is unchanged; parent receives only a minimal current follow-up pointer.

## Out of Scope / Stop Boundaries

No C5 browser/file-picker acceptance, C8 restore, native Word/WPS/macOS, power-cut or production-scale claims. No actual data/config/credential inspection, manual credential generation, application/systemd/8888 operation, real backup/cleanup/restore, dependency/build/release/CI changes, new runner, external source transfer, Git commits/merge/push/archive/removal or unrelated refactoring. Proposed setup authorization explicitly includes lockfile-only `npm ci` in this task worktree, registry network access and existing dependency install lifecycle scripts; no lockfile/dependency edits or private source upload. Bandit installation requires a separate scoped decision.

Historical repair counters stay intact. Proposed authorization: at most two additional consolidated repair/verification rounds for the listed acceptance failures; the initial B/F targeted changes plus agreed verification count as round 1, and one further targeted correction/verification is round 2. Prechange reproduction/diagnostic-only runs are not repair rounds. The two historical frontend command failures occurred before any targeted fix and therefore are observations, not two failed targeted repairs; they remain recorded. The global same-issue two-failure diagnostic checkpoint still applies. Exhaustion, denial, new ownership conflict or material scope change stops work; no automatic third round.

## Board

- [x] Inspect parent/C7 closure and current source evidence; isolate worktree; create linked planning task.
- [x] Fresh read-only plan review, dispositions, user approval of scope/write boundaries/budget; isolated Bandit install separately approved.
- [x] Mandatory full prechange backend/frontend runs completed; tests PASS, backend and all four frontend coverage no-decrease gates FAIL; current lifecycle in progress.md.
- [x] Slice B backend coverage and F frontend behavior/streaming coverage; main corrected new scaffold/tautological-assertion defects, no production edits.
- [x] Freeze, integrated full checks and fresh independent testing pass; original frontend test/coverage pair succeeds3consecutive times after explicitly accepted T5-only budget change.
- [ ] Two final read-only audits (both dispatched/running), verified findings disposition and final evidence handoff; no automatic next repair or administrative closeout.
