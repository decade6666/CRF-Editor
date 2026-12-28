# B-S2b P3 — Initial Verification-Only Gate (Historical NOT ACCEPTED)

> Subsequent T1 evidence completion and the separately authorized C7 single-case clock correction passed main full integration and fresh independent gates. Current bounded acceptance is in `B-S2b-P3-T1-main-gate.md`. All original failures/evidence gaps below retain their historical outcomes; no whole-C8 acceptance follows.

## Authority / current disposition

Human formal answer `仅继续独立验收（推荐）` permits independent verification of the existing delivery while retaining historical first-write and full-matrix-RED ordering deviations. It does NOT authorize automatic code/test repair, another implementation attempt, weakened checks or whole-C8 acceptance. No writer is active. P3 is **NOT ACCEPTED** because required G3/G4 safety evidence is incomplete; no blocking product defect has been established by the completed source review.

Worktree `/home/decade/crf-editor-c8-exec`, branch `task/system-backup-recovery-exec`, HEAD `e32c4663fa4a67aa47ffec4a5641d6b1f20d679d`, retained dirty/untracked C8 snapshot. Plan SHA256 `7513ccc0305463a36b3cc7fbf82aed64b43521d29a956f12fc532edc75929427`.

Frozen delivered hashes:
- maintenance `4804d96e3098ffdf6cb2f3aff2dfe5467173fae8d85f70dc93b2e5bc0d3faf5d`.
- audited test module `a2a31672fd3a72c00e563f2a31ea56ad7f1cfb950c3c086799d30b4661480bdb`.

Historical delivery/RED evidence and deviations remain in `B-S2b-P3-retry-one-handback-gate.md`; they are not reclassified compliant by this verification.

## Scope / lint — PASS with preserved original failures and debt

Main original scope checker exit **1** rejected two appended literal test message constants, beyond the actual append-only contract. Versioned checker `B-S2b-P3-main-audit-v2.py` permits exactly those two constant names/values, and original exit **0** verifies:
- 655 non-owned sources, six C / 26 main oracle hashes, HEAD/branch/filtered dirty state/plan unchanged.
- Existing product delta exactly local import+dispatch, one new private controller method and EOF private helpers; other controller source bytes preserved.
- Accepted test 109725-byte prefix and AST unchanged; only appended test helpers/constants/cases.

No source/test change was made to appease the checker. Successful artifact: `/tmp/crf-c8-exec-8J0sYD/B-S2b-P3-main-handoff-audit-v2.json`; original failed checker remains untouched.

Main configured Ruff comparison: maintenance **16 → 16**, tests **3 → 3**, no added/removed diagnostics; comparison original exit **0**. All four underlying configured Ruff executions exit **1** for existing debt, NOT absolute clean. `git diff --check` exit **0**. Evidence `B-S2b-P3-main-configured-ruff-result.json`.

## Independent test and evidence review

Tester `ab1a56ba60682dfda`, requested session inheritance; exposed model identity unverified. Exactly ONE execution, original exit **0**, **414 PASS / one pre-existing BlockingPortal deprecation warning / 131.63 s / no skips**:

```bash
cd /home/decade/crf-editor-c8-exec/backend && CRF_DISABLE_BACKGROUND_JOBS=1 PYTHONDONTWRITEBYTECODE=1 /tmp/crf-a1-pytest.sh tests/test_system_recovery_lifecycle_audited_reopen.py /tmp/crf-c8-exec-8J0sYD/test_B_S2b_main_probes.py /tmp/crf-c8-exec-8J0sYD/test_B_S2b_P3_M0_main.py /tmp/crf-c8-exec-8J0sYD/test_B_S2b_P3_main_isolation.py -c pytest.ini -p no:cacheprovider -q --tb=short --basetemp=/tmp/crf-c8-p3-independent-once-basetemp
```

414 = audited module398 (old214 + new184), frozen nonzero oracles9, WAL/receipt prerequisites5 and zero-isolation2. Pre/post test hash stable, `cmp -n 109725` exit0. No independent coverage/global claim. Test confidence **NO-GO for the full G1–G5 matrix**, with main source cross-check:

1. **HIGH evidence gap — full two-pass drift/final-boundary behavior is incompletely tested.** Test lines3667–3704 count two observer calls but do not vary the second value; lines3708–3732 exercise receipt drift only. Other observer matrices invoke individual validators directly. A second individually valid inventory digest/identity, metadata frame or control frame could expose a missing whole-reopen equality check without failing call-count or unit validator tests. Final-boundary-only config/PID/lock/work/raw-handle drift also lacks the promised whole-reopen behavior evidence. This is missing proof, NOT a confirmed implementation omission; source review found the comparisons present.
2. **HIGH evidence gap — G3 payload preservation is not recursive.** Lines3192–3194 use `snapshot_tree`, whose implementation at `recovery_lifecycle_helpers.py:54–69` snapshots immediate children and records subdirectories as empty bytes. Lines3196–3202 retain protection directories only as existence/inode and `None` content. Nested history originals and files inside protection directories can change in place without those snapshots detecting it. The baseline equality at3224 is BEFORE reopen; it does not fill post-reopen evidence. Main read actual code and the nested fixture in storage helpers confirms this scenario.
3. **MEDIUM evidence gap — direct negative fixtures lack independent consumption/exception-cause assertions.** Several lambda substitutions match generic refusal without external proof the intended malformed DTO was consumed or excluding unintended TypeError/AttributeError. No concrete false pass was established, so do not claim such exceptions actually occurred. Lines4336–4341 also duplicate the page-type input under two case names; parameter count does not prove distinct branch coverage.

Valid positives remain: real acquired lock/epoch/proof/lazy-engine/re-drain checks; real WAL protection/abort/reopen in all three receipt variants without mocked positive verifier; init/healing failers have external assertions; G5 zero-versus-one engine-attempt behavior has real counters. No new placeholder assertions or explicit swallowed TypeError/AttributeError was found.

## Independent source/security review — GO (static only)

Fresh requested native `model=fable` reviewer `a289e00b75a9d33ff` reviewed actual preimage diff and relevant current APIs, made no writes/tests/Git/network calls. Exposed identity/diversity is unverified; agy NOT RUN because prior privacy-safe invocation is unavailable.

No blocking defect found. Review confirms dispatch/zero-route/Q4 preservation, concrete lock registry/config/PID/controller/proof/work/raw-handle gates at both ends, strict S1/I1/I3/I2 ownership/projection, post-abort control observer without restore-owner admission count, exact journal/prefix, unchanged receipt observer, absolute deadline and reverse whole-frame equality sandwich. This is source evidence, not runtime proof or a substitute for missing behavior tests.

Reconciled residuals:
- Tentative-marking fault preserving verified artifact/history is exercised successfully by real G3/M0; the review's untraced intent-versus-verified hypothesis is not an established defect.
- Extra retained rows refuse by approved exact-one metadata contract; not source-selectability/startup readiness.
- Verified all-four-role enforcement relies on accepted pure projection plus strict projection checking; optional independent tightening is not authorized or required as a confirmed defect.
- Chained exception details must not be rendered by later API integration; outward message here remains constant.
- Under-condition-lock hashing/observation blocks competing admission until bounded completion; coordinator/API integration must avoid event-loop blocking. Existing reader boundary budgets are cooperative, not hard I/O cancellation.

## Main full integration / coverage — aggregate FAIL, original exit 1

Background `bjbfbu5ja` completed original aggregate exit **1**, not a timeout. Invocation:

```bash
cd /home/decade/crf-editor-c8-exec && /home/decade/.venvs/crf-editor/bin/python -I /tmp/crf-c8-exec-8J0sYD/B-S2b-P3-main-prepare-gate-v2.py && /home/decade/.venvs/crf-editor/bin/python -I /tmp/crf-c8-exec-8J0sYD/B-S2b-P3-main-verify.py
```

Actual children from `B-S2b-P3-main-check-result.json`:

| Check | Original exit | Actual result |
| --- | --- | --- |
| Recovery/auth/isolation + frozen oracles, eleven-module coverage | 0 | 1415 PASS, no skips, 518.459 s |
| C7 | 1 | 622 PASS / 1 FAIL, 232.193 s |
| C6 | 0 | 463 PASS / 25 existing opt-in measurement skips, 64.352 s |
| Format / F / diff | 0 each | PASS |
| Source/status/oracle input stability | — | PASS |
| Eleven immediate coverage floors / exclusions | — | PASS |

Maintenance **1621/1683 = 96.316102%**, 62 missing, original four excluded lines stable; all new executable lines covered. Every other affected module ≥80% and at least its recorded immediate ratio; no added exclusions. Coverage statements do not close the missing G3/G4 behavioral evidence above. Full module summaries are retained in the result JSON; whole backend/frontend coverage/browser/native/production acceptance remains F / NOT RUN here.

### C7 sole failure — verified existing date-dependent fixture, not repaired

`backend/tests/test_system_backup_jobs.py:814–847::test_worker_tick_retries_after_failed_due_and_submits_retry`, assertion at845: `runner.calls` remains empty. Test line835 fixes injected `now_utc` at **2026-12-20T18:05:00+00:00**, while `ControlStore.transition` (`system_backup_control.py:618–620`) uses its real `_now()` for terminal `completed_at`. Scheduler `_retry_due` (`system_backup_scheduler.py:132–140`) correctly requires `now_utc >= completed_at + backoff`.

Main read ONLY timing fields from this failed test's disposable control DB: the scheduled failed run has `completed_at = 2026-12-21T05:18:56Z`. Thus fixed fixture now is earlier than failure completion and retry is not due. The `...aftercurrent` path is a pytest alias of `...after0`, NOT a second independent case. Both C7 test/source hashes are among unchanged non-owned inputs. This is a source- and actual-fixture-confirmed existing test clock dependency exposed by the current date, not established P3 functional regression. No clock injection/source/test correction, weakening or rerun was performed, and the C7 failure/aggregate exit1 remains a gate failure.

Original result/evidence root: `/tmp/crf-c8-exec-8J0sYD/B-S2b-P3-main-check-*` (C7 XML retains the exact failed assertion). All current product/oracle hashes and dirty-state snapshot remained stable through the complete driver.

## Next / boundaries

Preserve code and all evidence, no automatic fixes or added deliverable tests. Full-gate evidence is complete and original aggregate FAIL is retained. Recommend a bounded P3 test-evidence-only followup (complete second-pass/final-boundary tests, recursive synthetic file byte/identity snapshots, and external fault milestones/cause checks), plus a SEPARATELY explicitly authorized correction of the existing C7 test's mixed clocks if required to clear the unchanged regression gate. Neither is authorized by verification-only consent; do not bundle a C7 product fix or weaken its assertion. Existing historical attempt counters and stops do not reset. No Git commit/merge/push/archive, real configuration/data/credentials/services, dependency/settings/provider/timeout change, cleanup or private transfer occurred during this verification.
