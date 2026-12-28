# A1 Consolidated Repair Round 1 — Approved In-Scope Continuation

## Authority / Actual Gate

Formal human implementation/test approvals in `execution-state.md` already cover at most2concentrated in-scope repair rounds and the earlier per-issue two-failure stop. This is ROUND1/2, not a new initial delivery or C7 repair; no reset. Original A1 writer a09887a9c5d30737b and read-only reviewer a586c318dfbe360e1 are host-completed/quiescent. One successor native Sonnet writer in SAME A1 scope only; no simultaneous writer. Main owns integration and this brief, no main product edits.

A1 handback54/120PASS; main180PASS, focused1276/1448=88.12%, predecessor624map unchanged except owned C7 control; exact8file hashes in private `A1-before-main-check.json`. Safety gate FAIL. Main initial counterexamples original1:13protective cases FAIL+5environment guards PASS. Main directly read source and existing full short log: all13 are actual expected guard/assertion failures, no fixture/import issue. These INITIAL REDs are not failed repair rounds.

Classifier history: one readonly parser command blocked pre-execution (no process exit), user formally allowed ONE identical retry; it executed original1, stopping only because a lowercase `assert 1 == 0` wasn't matched by caller classification. Main read the already existing short log and confirmed all13 outcomes, without another retry/rewrap/provider/permission change. Preserve original block and both caller limitations, not a retroactive PASS. Service availability is only observed for that retry, not globally asserted. No need for another model/agy/provider operation.

## Exact Write Scope

SAME8product/test paths as A1: four `backend/src/services/system_recovery_{types,errors,control,generation}.py`, existing `system_backup_control.py`, and `backend/tests/{recovery_control_helpers,test_system_recovery_control,test_system_recovery_generation}.py`. Existing C7 helper delta is behavior-preserving; avoid expanding it unless truly required for a listed fix. No new module/scope, main/database/jobs/conftest/auth/Agent/UI/manifest/other C7 adapter/deps/runner edits. Main's private counterexample module is READ-ONLY to writer; do not rewrite it, add xfails/skips/timeouts, or relax assertions.

Own task artifacts: NEW `research/progress-A1-R1.md` and update `research/A-contract.md` for exact changed signatures/caller obligations. Preserve original progress-A1/RED/GREEN/reviewer history. Main owns every other task/spec/log. No commit/merge/push/cleanup/full-suite/install/app/live-config/DB/credentials/services/8888/systemd or extra agents. Targeted tests only. Synthetic temp operations only, existing venv/proxy wrapper/approved isolation.

## Required Consolidated Corrections

Read actual source and design/activation contract before changing. The reviewer report is not automatic truth: main dispositions below distinguish reproduced protocol failures, documented assumptions and later interfaces.

### R1-A — Fence and request phase are one durable fact (BLOCKING, reproduced)

- Prepare bound to request R requires non-terminal `staged_verified`, matching `('restore',R)` owner, request's admitted generation equal active, both immutable activation plans. No fenced terminal/stale request or plan-only accepted request.
- Complete the exact prepared fence AND set R.phase=`auth_fenced`/journal in ONE transaction. Manual transition cannot invent auth_fenced. The marker-advanced load resolution uses the same commit semantics.
- Any unresolved request-bound prepare or committed fence forbids `aborted_before_switch`/owner release. Fence/no-rename on restart belongs to rollback, never ordinary abort/bootstrap. Do not weaken phase guards to make old test setup work: update fixture setup to exercise real fence with synthetic sentinel/marker.
- RED after actual fence phase must already be auth_fenced; abort-after-fence must refuse; manual no-fence auth_fenced must refuse; prepared-terminal/old actor/lost owner cases must refuse without mutation.

### R1-B — Rollback is exclusive, terminal-stable and finite (BLOCKING, reproduced)

- Begin attempt atomically enters `rolling_back` and records attempt BEFORE work, preserving owner. Ordinary forward/completion transitions cannot escape an existing rollback attempt or overwrite terminal state.
- Finish/fail require the correct current/latest in-progress attempt and rolling_back/non-terminal request. Deadline expiry cannot become verified/rolled_back success. Define caller/boot ownership explicitly and enforce recorded boot binding; B/C must use actual current-process identity, never client fields. Do not claim a caller-supplied test nonce is an OS-level single-process fence (B owns lifecycle lock). Keep public compatibility/defaults where safe and document any required new parameter in A-contract.
- After two interrupted attempts, persist terminal blocked/failed bookkeeping and keep owner BEFORE raising/returning exhaustion; do not rollback that decision by raising inside the transaction. Maxoneperprocess, max2acrossboots unchanged; no immediate retry loop.
- Tests include forward progress refusal with rollback in-flight, completed/rolled_back immutability, stale/wrong attempt/boot/deadline and durable exhausted state. Simulated boot IDs in old tests are fixtures, not permission to weaken actual caller ownership; if stronger identity API requires physical subprocess tests, implement owned synthetic ones and tell main before altering its readonly fixture assumptions.

### R1-C — Generation, initialized DB and paths (reproduced/docs checked)

- Validate current initialized generation BEFORE replay lookup; old-generation actor cannot replay even exact prior body. Keep unknown/lost response semantics and safe current-admin outcome lookup separate.
- Once initialized, losing the previously active business DB cannot load a verified ordinary auth snapshot then bootstrap empty DB. Fail closed; distinguish fresh initialize from initialized load. Update successful load fixtures to create only their owned synthetic DB, never a global bypass/new-empty-live DB.
- Reject marker/DB inside a subtree C will actually switch (`logos`, `organization-logos`, `history/objects`) or the backup/control root. Main reproduced DB `uploads/logos/data/...` + external backup root being accepted. Do containment, not equality-only. Preserve supported default DBparent containing a SEPARATE system_backups child, and marker at an unswitched upload/history parent; do not introduce an unjustified blanket ban on different-device namespaces or all ancestor layouts.
- Remove immutable=1 for a live mutable control probe. Main retrieved SQLite official URI contract: it disables locking/change detection and can give wrong results/corruption if file changes. Use a normal consistent read transaction with safe existing-file checks, NEVER create/reinitialize a missing control or open business DB. No no-lock/immutable fallback to satisfy a clean-tree test. If normal SQLite RO legitimately needs trusted WAL/SHM sidecars, document that precise side effect and adjust only that observation, not data/initializer/no-missing-file safety. B's future external single-process lifecycle lock is REQUIRED and must be explicit; not falsely implemented by per-provider RLock.
- For matching marker-advanced recovery, verify and fsync the marker+directory before committing the advanced control state; I/O failure leaves cache invalid/blocked. Add ordering/fault tests, not a physical power-cut claim.

### R1-D — Bounded, idempotent resources and secret hygiene (reproduced)

- One retained pair per request, idempotent exact retry even after outcome loss; enforce in one writer with unique identity and preserve4paircap. Do not delete/coalesce old artifacts or silently migrate conflicting duplicates; fail closed for incompatible preexisting synthetic schema/data if necessary.
- Release ONLY request-owned source pin on safe terminal completed/aborted_before_switch/rolled_back, in same terminal transaction; keep other pins and source lease semantics. Never release in blocked/pending fence/rollback state. Main RED proves current pre-fence abort leaks its request pin.
- ReviewPublication.token must not appear in repr/log/projection. Hide via dataclass repr metadata; do not remove the one-time return or alter expected token hash binding. Main repro prints generic failure, not token value.

### R1-E — Safe proof admission and journal API guard (structural, must RED first)

- Separate check→verify→record can race; provide atomic persisted attempt reservation/count admission, followed by explicit bounded completion. Count in-flight/lost reservations conservatively until expiry, release successful proof reservation, persist failure; max5actor/20installation/900s remains. D must use that atomic API, not an advisory check as its security gate. Add barrier/two-connection concurrency RED proving no oversubscription. No fake real-password verifier; D still owns it.
- Switch-intent mutation only in appropriate actually-fenced/switch/rollback states, not pre-fence/terminal. Bound rows per request and make exact lost-response retries idempotent or explicitly bind to a fixed step descriptor. Do NOT collapse distinct DB main/WAL/SHM steps just because logical resource/action repeats; actual step identity belongs C's frozen plan. Generic journal append cannot forge fence/terminal authority; only informational events may be caller-appended, dedicated methods own phase/fence facts. Do not introduce arbitrary path/SQL or silently skip required crash evidence.

## Explicit Deferrals / No Scope Creep

- Unknown/stale marker temp artifacts may conservatively block and require separately authorized operator cleanup under the accepted runbook. Do not silently delete old artifacts just to avoid reviewer availability concern. C will own its exact named operation-artifact lifecycle; keep conservative behavior explicit.
- Full protection source registration/reader/format belongs C plus same-owner A2 integration. Current TARGET_KINDS full_set-only is a recorded integration gap before protected-source capability, not permission to fake a normal C7 full run/catalog or drop separately selectable protection. Document required A2 extension; do not add unreviewed artifact formats here.
- No B/C/D startup/auth/workers/UI implementations in this repair. No new hardware/host-wide/multi-instance guarantees. Unrelated old ruff UP findings remain outside source correction.

## Required Evidence / Stop

RED first for each actual changed behavior, then minimal source fixes and meaningful regression. Main immutable temporary13counterexamples at `/tmp/crf-c8-exec-8J0sYD/test_A1_gate_repros.py` must pass under the agreed behavioral/API semantics; if fixture process simulation is legitimately incompatible with a strengthened actual-boot API, report the exact mismatch instead of editing the file or weakening guards. Main owns any fixture correction and preserves original RED evidence.

Run targeted A1 tests+C7control+storage-safety, source-scope F/format, focused new-module coverage. No thresholds/exclusions/timeout/concurrency/runner changes. Coverage88.12% is NOT global nondecrease; seek meaningful guard/fault tests, keep exact floors total20032/21441/src19847/21222 for final integration. Do not fabricate full/runtime/security acceptance.

This is1/2concentrated repairs. If the SAME stable symptom fails two targeted repair+verification rounds, report counts/evidence and STOP, no helpers/agy/identity/provider changes. A hypothesis change doesn't reset counts. Return original commands/exits, tests, all scope/hash changes, exact interface contract, residual/blocked checks, quiescence. Main independently reruns immutable cases, actual-diff/source review and affected verification before A1 acceptance/B start.
