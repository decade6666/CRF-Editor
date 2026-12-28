# S1 — Main Evidence and Acceptance Gate (NO-GO; R1 PLAN UNDER REVIEW)

## Review blockers and independent reproduction (2026-12-22)

Source/security a0f137bf9fc8b184d returned **NO-GO**: both receipt validators accept non-exact `str` subtypes because `is_hex_id` uses `isinstance`; a `str` subtype with custom comparison methods can affect the genuine-left field equality result. Main real-control probe confirms the consequence: a receipt carrying non-exact `str` subtype values in `target_id`/hash opens and returns a different sealed set that is not catalog-registered and not pinned, while a genuine request proof is held. Direct expected-read and staged publication also accept such subtype receipt values. `S1-R1-main-RED2-result.json`: **original exit1, 3 behavioral FAIL / 5 isolation PASS / 0 errors**, product and test handoff hashes unchanged. Source returned/alternate opened/open count1/no error observed, then owned source closed and lease free. Initial probe original exit1 retained in `S1-R1-main-RED-result.json`: resolver setup assertion failed because default shared helper adds a pin; only temporary probe changed to register=False. That initial resolver failure is NOT behavioral RED, and neither probe is a failed product repair round.

Test-evidence a4f20433866a80017 returned **NO-GO**: (B1) contention hook is only at transition, not final authoritative recomputation, and recorded connection id is unused; (B2) precommit fault does not prove staged phase/journal writes were visible in that writer before rollback. Require actual recomputation milestone, timeout0 competitor lock there, same connection object through transition, and precommit same-writer phase/new-journal assertions plus a reached flag before throwing. Existing tests remain byte-identical; append stronger evidence only.

Bounded `S1-R1-repair-plan.md` names only control receipt validator, verify receipt/independent-snapshot validators and EOF test append. Requested-Fable Plan a9ebd765f094674f3 RUNNING; no product writer or acceptance. Agy NOT RUN under retained unavailable permitted privacy-safe invocation. All string fields must be exact str; global is_hex_id/API/schema/storage/service unchanged. Missing-column IndexError and direct expected.root_path ordering advisories deferred; trusted in-process control:Any and same-UID limits disclosed, not claimed hardened. Prior full gate below remains historical green runtime evidence, not acceptance of S1 with the open receipt-validation defect.

## Current handoff checks (2026-12-22)

Worker a5216252a8fb40f5d terminal/quiescent; no product writer. Main scope audit **PASS, original exit0** (`S1-main-audit.py`): exact six paths, **653** nonowned inputs unchanged (worker's657 claim is not adopted), six C oracles/35 main records unchanged, HEAD/branch/plan/status match permitted delta. Types old14,222-byte prefix and shared helper old17,204-byte prefix byte-identical, old tests untouched. Only class/functions named in audit changed; extra private validation/root helpers are within the six-file receipt/reproof implementation, not unrelated features. Import/extraction semantics still require actual review. Exact hashes in `S1-main-handoff-audit.json`, 659 post-handoff inputs frozen in `S1-main-acceptance-before.json`.

Main configured Ruff delta **PASS, driver exit0**, identical stdin filename/config/no-cache: types0→0, control3→3, verify4→4, service21→21, helper3→3, NEW test EMPTY0→0. Old-debt underlying exits1 retained; no absolute lint-clean claim. `S1-main-ruff-result.json` and individual diagnostics retain commands/exits.

Main full twelve-module recovery/C7/C6 gate **b5w3hk6sc runtime children PASS**: recovery1676 PASS, C7 663 PASS, C6 463 PASS+25 existing opt-in SKIP, format/F/diff all original exits0/no timeouts, source/status/oracles stable. **Original aggregate exit1 retained**, solely because the new-line analyzer left inherited service raise826 unmatched. Main exact same-class/same-function provider_snapshot branch AST is identical to old branch at825, and both baseline/current coverage list it missing. `S1-main-coverage-reconcile.py` original exit0 records that sole inherited mapping and rechecks all sources/status/oracles/plan/child exits and twelve module floors. Versioned `S1-main-check-result-v2.json` passes all twelve immediate ratio≥80/nondecrease/no new exclusions and zero genuinely new executable gaps, with original result SHA/exit1 retained. No product/test edit, new exclusion, threshold reduction, dropped runtime check or fabricated suite rerun.

Current measured changed modules: types376/376, control1554/1718, verify444/526, service1638/1999 (accepted prior1635/1996; comparable full ratio held). Reader372/378 unchanged. Named extraction mapping records all inherited missing-line provenance, not a blanket moved-code waiver. Fresh source/security **a0f137bf9fc8b184d NO-GO**, test-evidence **a4f20433866a80017 NO-GO**; S1 remains NOT ACCEPTED with exact blockers and main reproduction recorded above.

## Actual worker chronology and deviations

`S1-main-worker-chronology.json` preserves actual tool calls and result tails. First real test Write call41, after more than two source reads: early-write checkpoint MISSED. Full initial matrix contained fixture defects; do not call those valid behavior RED. Final valid unchanged-product RED call128: **37 FAIL / 1 PASS / 0 errors / printed ORIGINAL_EXIT:1**; all four product preimages matched at that point, shared test helper already appended by design. First product edit call133. No product draft/revert observed. The38-case valid RED is NOT the final40-case matrix: two cases were added post-GREEN and are separately characterized.

First implementation run call140 **2 FAIL / 36 PASS / original exit1**: incomplete resolver phase-shape validation and post-open close-error suppression. Forward product repair call142 added REQUEST_PHASES membership and direct owned source.close propagation; **38 PASS / original exit0**, later40-case/495-dependent worker results remain self-reported until main gates. This was one repair round resolving those two symptoms, not two rounds inferred from the failure count. Expected RED/fixture setup errors are not counted as product repairs; no historical budgets reset.

Worker disclosed bytecode creation via py_compile despite no-bytecode instructions. Ignored .coverage/pyc scratch retained, no cleanup or retroactive approval. First-write miss/initial malformed test setup/pipeline-only early runs remain disclosed; original-exit-certified final RED and GREEN are retained distinctly. Scratch `/tmp/crf-s1-worker/` and `/tmp/crf-s1-red-*` retained. No commit/push/cleanup from handoff.

## Reviewed plan and dispatch history

Fresh requested-Fable a478c9751e40960fb returned GO+A1–A9; main applied same-scope amendments, independently corrected mutable-root fixture access to config.storage.system_backup_path (computed system_backup_root has no setter), and froze plan SHA256 **cfbe901fd163df092c56572d3d770db18685464ccfe2322ced1b234c0ae6405e** in `S1-main-before.json`. Sole requested-Sonnet writer **a5216252a8fb40f5d** returned/quiescent, exactly five existing paths plus one new test; helper EOF append only, all other tests/records/oracles frozen. Main never supplies new user permission from reviewer GO. Source/package directory is frozen once and carried with internal `(source, package.directory)` pair for actual request path/file reproof; legacy callers keep their source-only contract.

Original C8 continuation is active; no new permission. Exact reviewed plan `S1-request-source-plan.md` is frozen and dispatched as above, not accepted implementation. Earlier Fable recommendations a5b30344/a582add0 are advice only; main source-checked pin INTEGER, registry reads, transaction/hook boundaries, preview/source lifetimes and phase publication before synthesis. Agy NOT RUN under retained unavailable permitted privacy-safe invocation. No source transfer or authenticated model identity claim.

## Actual main unchanged-product RED

`/tmp/crf-c8-exec-8J0sYD/test_S1_main_consumption.py` composes real synthetic current/source databases, a real catalog/review/request, real lifecycle and render-free protection; it imports ONLY shared non-test helper modules and actual services. It uses no real config/data/service/credential and cleans up only owned session/control handles, not files. Pre-run field lookup corrected publication token field to the actual dataclass attribute BEFORE execution; not a failed runtime round.

Executed hermetic wrapper with explicit backend cwd, background jobs disabled, bytecode disabled, cache provider disabled and a fresh basetemp; exact argv and artifacts in `S1-main-RED-result.json`:
- original process exit **1**;
- **2 expected FAIL / 5 PASS / 0 errors**;
- missing-own-pin case: actual accepted request pin deleted, an independent orphan pin still exists; desired refusal did not occur (**DID NOT RAISE**), proving any-pin substitution in the real stage consumer;
- single-open case: actual stage succeeds but observed **2 package opens**, strict desired1 assertion fails;
- five environment-isolation guards pass, no fixture/setup errors.

Run directory `/tmp/crf-c8-exec-8J0sYD/S1-main-RED-kce86rlr/` preserves log, XML and original.exit. This is expected TDD RED, not an incurred repair round. Product remains unchanged; full new worker matrix must also establish valid RED BEFORE any product edit. No draft/revert sequencing allowed.

## Proposed choices, still pending exact review

- Dedicated atomic staged publication sharing existing transition body, not a conditional public guard or separate precommit read; old generic edge retained internally for unchanged fixtures, not content authority.
- Internal immutable request/selector/hash/exact-pin/snapshot/root identity receipt, re-read before AND after package open; dataclass construction alone is not permission.
- Same actual leased source borrowed by preview and used for copies, with original close/cache/ACK-unknown ordering retained; no new stage cleanup or Q4 waiver.
- Existing C7 pinned identity primitives used only through C8 connection-owner extraction, preserving old `_connect(*,write)` hook signature. No C7 facade/storage/schema/enum/API changes.
- Six explicit proposed paths, including one append-only shared fixture helper and one new test module. No existing test rewrite or cross-test-module import.

Main control/source/staging root access checks cover supported physical identity bracketing, not simultaneous same-UID directory substitution outside the supported model or a new reader fd-root API. Broader root/readiness obligations remain open, not waived. Final plan review/source-oracle-absence freeze and sole-writer dispatch completed as above; worker complete valid RED before any product edit, handoff audit, fresh independent source/security/test evidence and full twelve-module/C7/C6 acceptance remain REQUIRED. Immediate prior comparable coverage is `Rg1-R1-main-check-result.json`; source equality to that baseline was verified at freeze.
