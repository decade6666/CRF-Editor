# A3a R1 — Single-Module Test Evidence and Configured-Lint Correction

## Authority / prerequisites

First main-reviewed A3a evidence/lint correction within the authorized implementation goal. Product static source/security GO, main full1540recovery/623C7/463C6PASS25oldSKIP/driver0/all11floorsheld, independent129PASS, but new test confidence/lint delta FAIL. No new product feature/contract or test weakening, no historical count reset. Requested-Fable read-only planner aceed9bc recommends the concrete mechanics below; main adopts with explicit assertion-equivalence clarifications. Agy NOT RUN prior privacy-safe invocation unavailable; native alias is not exposed identity proof.

ONE requested-Sonnet sole writer; ONLY `backend/tests/test_system_recovery_full_set_admission.py` writable. ALL product, prior fixture adaptations, old tests, private independent oracles, schemas/settings/dependencies/taskrecords READONLY to worker. No recursive helpers/Git/network/install/build/fullsuite/live/config/credentials/cleanup/deletion/provider/timeout/hook/permission changes. Product defect exposed by valid stronger test => stop/report, do not fix product or weaken expectation. Fixture/harness errors are not product findings; correct narrowly and retain failures under existing two-failure rules.

Candidate freeze `/tmp/crf-c8-exec-8J0sYD/A3a-R1-main-source-before.json`:658sourceinputs/six C/31mainoracles+records, one test preimage; all current product unchanged. Control39dd2e99… remains frozen. Main supplemental realACK/latepin probes2PASS already establish those product behaviors independently.

## Exact existing edits / appends

- Header: stdlib import cleanup ONLY: Iterator from collections.abc, Any from typing; add ThreadPoolExecutor if used; remove time only if no remaining use. No new dependencies/noqa/skips/exclusions.
- Modify ONLY these existing functions, preserving IDs/decorators/parameters and substantive assertions except the explicitly equivalent threading mechanism replacement below:
  1. `test_should_roll_back_acceptance_when_write_faults_after_admission`
  2. `test_should_preserve_persisted_acceptance_after_lost_commit_ack_while_replay_stays_exact`
  3. `test_should_not_unpin_other_set_when_pin_update_set_id_predicate_mismatches`
  4. `test_should_serialize_real_two_connection_writer_until_admission_transaction_commits`
- APPEND new private file-local helpers and focused tests at EOF. Do not edit other90-case input matrices, assertions, helpers, fixture rows or product calls. Main audit checks old-node preservation and precise allowed imports.

## 1. Exact SQL write-fault attribution and complete rollback

Keep all five existing operation/table parameters and real SQLite ABORT triggers. Add a nontransactional UDF milestone before `RAISE(ABORT,'synthetic')`, unique `table:operation` string. Use instance control._connect wrapper on real connection (local monkeypatch.context), not global sqlite3.connect. Register UDF, trace statements, then yield SAME product connection; no mocked admission/writer/COMMIT.

Assert exact STORAGE_INVALID500 (synthetic text contains neither busy nor locked), milestone exactly once, actual admission catalog SELECT precedes target statement, and complete before/after rows unchanged. Snapshot all existing metadata PLUS ordered full recovery_review/recovery_request/owner/pin/recovery_journal rows; include old review bytes/fields and journal, not just counts. Keep original state/pin/request assertions, drop own SQL trigger after verification using existing test cleanup mechanism, then successful accept. Test-created trigger drop is existing test resource lifecycle, NOT permission for filesystem cleanup or deleting unrelated test artifacts.

## 2. Accurate precommit case plus new genuine committed-ACK-loss case

Keep the existing long test ID and all current assertions; add a clear docstring that its first fault is BEFORE COMMIT and it is NOT evidence of persisted first acceptance. Record fail_commit called exactly once, first failure leaves no request/owner/journal, old review/pin retained.

Append genuine ACKloss test: real_commit(connection) returns, record milestone, then raise sqlite3.OperationalError; exact OUTCOME_UNKNOWN500. After restore normal commit and fresh read require durable state(0reviews,1request,1owner,1pin), exact accepted request, matching restore owner/pinpurpose/reviewdeletion/one accepted journal. Then make source catalog unusable; exact retry is replayed=True/same persisted request and full state unchanged by replay. No fresh destructive acceptance or source revalidation before replay. Do not claim the old precommit test closes this new scenario.

## 3. Isolate late guarded pin UPDATE

Preserve old before-accept corruption test as precheck behavior. Strengthen it with trace proof that it NEVER reaches purpose UPDATE; keep original failure/state assertions.

Append late-drift test based on main supplemental probe (copy mechanics, DO NOT import a test module): real AFTER INSERT ON recovery_request trigger calls external milestone and changes ONLY own pin.set_id to OTHER_TARGET while purpose remains recovery_review. This occurs after read precheck but before guarded UPDATE. Assert exact REVIEW_MISMATCH409, trigger milestone once, trace request INSERT then purpose UPDATE with `AND set_id =`, no later review delete or journal insert, and complete full-state rollback (own pin restored to original source/purpose; no owner/request/journal). Drop own trigger, successful accept proves harness is not vacuous. Existing product checks untouched.

## 4. Real two-connection contention and deterministic lifetime closure

Replace sleep/is_alive-only evidence and broad thread exception capture with two futures on ONE ThreadPoolExecutor; future.result(timeout) propagates worker errors. No bare except broad capture/no unusednoqa. The existing rollback-and-reraise cleanup may remain if needed by SQLite transaction semantics.

A holds actual BEGIN IMMEDIATE before existing paused generation check; B uses real separate connection with busy_timeout. B's SQLite trace callback records `B-begin-start` at the actual BEGIN IMMEDIATE statement and sets event, then B records `B-begin-returned` after execute returns and `B-committed` after real COMMIT. Wrap A's actual _commit to record `A-commit-enter` before real commit, without changing behavior.

Main test waits Aentered, submits B, waits B-begin-start, confirms B-begin-returned.wait(0.5) is False WHILE A holds transaction, then releases A, obtains both futures. Exact milestone order `B-begin-start < A-commit-enter < B-begin-returned < B-committed`. Shared event log protected by lock; callbacks have no assertions that could fabricate a refusal. Keep semantic original checks: B not finished before release, both operations complete without errors, B committed, catalog unusable, exact review pin preserved, fresh accept REVIEW_MISMATCH409, unchanged durable review/request/owner/pin counts. Replace obsolete Thread.is_alive/publish_holder catches only with stronger future states/results and external transaction milestones; this is explicit assertion-equivalence, NOT removing meaningful checks.

Finally always set proceed then shutdown(wait=True) after submitted futures, so neither A nor B survives test exit; no join on unstarted thread. Existing bounded SQLite busy_timeout/paused waits ensure ordinary failure paths terminate; if this harness hangs, report no process-kill/timeout-settings workaround.

## Verification / honest RED distinction

No product edit permitted, so new stronger behavior tests may PASS immediately on already-correct product. Do not manufacture RED or rewrite historical TDD. Before fixing imports run configuredRuff on newmodule and capture current4newdiagnostics (baseline existingmodulehas4), then minimal header/exceptionmechanicfix→zero NEW diagnostics relative ORIGINAL empty-module baseline (absolute newmodulemustclean). Do not just compare against4 and call debt nondecrease success.

Test-only edit after this plan + at most two necessary narrow source/test reads, first actual edit header/one scoped function; no long config/history reconnaissance. Target new module, main20+2fault probes and versioned I3/B_S1, explicit backendcd/env/wrapper/-c pytest.ini/-p no:cacheprovider with unique NEVERREUSEbasetemp. Python/home/decade/.venvs/crf-editor/bin/python; scratchnew `/tmp/crf-c8-a3a-r1-worker`, preserve all intermediates/no cleanup. Save originalexit unmasked, no pipelines disguising failures.

Worker runs targeted only plus format/F/configuredRuff; main exactscope/allproduct658hashfreeze/fresh actualtestdiff+independenttesting and full recovery/C7/C6 elevenfloors after handoff. Stronger current control floor1461/1627, no new source exclusions/gaps; original four maintenance exclusions only. Original driverPASS and separatequalityFAIL retained. If test-only R1 fails sameissue twice apply preserved checkpoint, never dispatch helpers recursively. Main owns acceptance/records, no selfadvance.
