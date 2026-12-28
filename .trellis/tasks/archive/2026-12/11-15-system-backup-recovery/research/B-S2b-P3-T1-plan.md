# P3 T1 — Test Evidence Completion / Separately Authorized C7 Clock Case

## Authority and gate

Formal human choices `授权测试补证（推荐）` and `授权单例时钟修正（推荐）` authorize ONE bounded P3 TEST-ONLY round and separately this one existing C7 clock fixture correction. ALL PRODUCT FILES READONLY. Historical execution/TDD/delivery failures and consumed budgets remain; this is not a retry reset or product-fix permission. Stronger tests exposing an actual product defect => STOP/report, do not change product/expectations. No Git/live/config/services/credentials/dependencies/settings/provider/timeout/hook/cleanup/private-transfer actions.

Main independently reproduced unchanged C7 case RED **1 FAIL / original exit1 / 0.24s**; exact failure still retry-not-submitted. Freeze `/tmp/crf-c8-exec-8J0sYD/B-S2b-P3-T1-main-source-before.json` holds657sources/six C/26mainoracles/HEAD/dirtysnapshot and two testpreimages. Product maintenance must remain SHA256 `4804d96e3098ffdf6cb2f3aff2dfe5467173fae8d85f70dc93b2e5bc0d3faf5d` throughout. No other writer active.

Fresh requested-native-Fable plan reviewer a60314708 returned GO/minimal amendments. Main confirms metadata validator permits legitimate alternate artifact.created_at; InstallationInspection has no independently valid distinct S1 frame under fixed proof/count, so S1 second-pass invalid-state refusal is the truthful fallback, not a claimed valid-variant equality test. Reviewer identities exposed unverified, agy NOT RUN because prior privacy-safe invocation unavailable.

## Sole writer: EXACT TWO existing test paths

1. `backend/tests/test_system_recovery_lifecycle_audited_reopen.py`:
   - Modify ONLY existing P3 `test_real_wal_protection_abort_variant_should_reopen_without_init_or_mutation` (G3 snapshot/preconditions) and the following P3 direct-negative tests (external consumption/milestones/exact cause, no lost cases):
     `test_audit_boundary_predicate_should_refuse_each_drift`,
     `test_audit_reopen_owner_should_refuse_proof_shape_and_prefix_drift`,
     `test_audit_artifact_metadata_should_refuse_each_row_pair_fence_snapshot_drift`,
     `test_audit_project_metadata_should_refuse_classification_and_role_drift`,
     `test_audit_post_abort_control_should_refuse_page_and_history_drift`,
     `test_audit_observe_anchor_should_refuse_state_count_and_snapshot_drift`,
     `test_audit_observe_inventory_should_refuse_role_entry_and_shape_drift`,
     `test_audit_observe_receipt_should_refuse_present_intent_and_allow_absent`.
   - APPEND new private test helpers / behavioral tests at EOF only. No top-level imports or mutable state; use local imports. Preserve all other existing nodes/bytes, particularly pre-P3 109725-byte prefix. Keep every old parameter ID/behavior/assertion; exact duplicate `type`/`page_type` may be disambiguated below, not removed.
2. `backend/tests/test_system_backup_jobs.py`: ONLY `test_worker_tick_retries_after_failed_due_and_submits_retry`: add monkeypatch fixture parameter and a test-local control clock patch before `_store`/claim. No other functions/imports/helpers/assertions/fixtures change.

All other paths including product/C7 source, public test helpers, independent oracles and task records are READONLY to worker. Main owns records/oracles/audits/full integration/review. No recursive helpers. Tool denial/block => STOP affected action, no retry/rewrite/reroute.

## G3: recursive, no-follow payload evidence

Append `_p3_tree_state(root)` recording root and ALL descendants by relative path, `(kind, content, inode, nlink, mode)`; no atime. Missing root represented explicitly. lstat entries; regular content via O_NOFOLLOW fd reads with finally close; symlink only readlink, never target; do not recurse symlink directories. os.walk(followlinks=False) is acceptable after checking root/each entry; synthetic fixture only, no new framework. Keep existing snapshot_tree unchanged.

G3 payload_state adds recursive snapshots of three live managed roots plus protection directories paths[5:8], retaining all existing byte/identity checks. Preconditions: every existing seeded managed/protection namespace has at least one actual regular file (depth>=1); live history and history protection specifically have nested files at depth>=2. Logos are root-level and MUST NOT be falsely required nested. Assert preconditions BEFORE abort/reopen so tests cannot be vacuous. Keep after_abort tree==before_abort tree and full payload_state equality AFTER real reopen for all three receipt variants.

Append a synthetic self-test: nested root/d/f rewritten in-place with same inode gives unchanged old snapshot_tree but changed recursive result; symlink external target content mutation leaves recursive snapshot unchanged, changing the link text changes it. This reproduces and closes the OLD TEST blindspot, not a fabricated product RED. Save original exits and observed assertions; do not claim historical TDD compliance.

## G4: whole-reopen second-pass and final-boundary faults

Use real `_p3_drained`/intent/abort flow and original observers. Wrappers call original; on pass2 scoped underlying source mutation must survive the actual individual observer and record an external `validated-pass2` milestone BEFORE whole-reopen equality refuses. Never replace the whole verifier/return malformed DTO that fails before the target check.

- Inventory: valid alternate digest and valid changed entry inode, through underlying inventory_recovery_artifacts. Expected immediate wrapper cause `nonzero reopen artifact inventory changed`.
- Metadata: underlying read_artifact_metadata returns same valid frame except artifact.created_at changes to another valid UTC timestamp; all IDs/state/anchors preserved. Main checked created_at not constrained by individual metadata observer. Expected `nonzero reopen artifact metadata changed`.
- Control: list_requests returns same legitimate owner except updated_at changed, other fields intact, real post-abort observer completes; expected `nonzero reopen control history changed`.
- S1: because all InstallationInspection fields are constrained, change pass2 anchor to invalid presence/state, prove pass1 accepted and pass2 source consumed; expected anchor-binding refusal. Document this is second-pass validation evidence, equality check defense-in-depth; do not claim distinct-valid S1 frame coverage.
- Include inert wrapper positive full reopen to prove harness itself does not refuse.

Assert external ordered events/exact two calls where appropriate, exact `MaintenanceStateError` wrapper and immediate chained `MaintenanceStateError` cause/message; engine-reopen attempts ZERO on refusal, epoch unchanged, gates closed, engine None. Any get_engine sentinel/trigger assertions outside catch. All descriptor/ticket/registry mutations restored safely in finally, no hidden cleanup of unrelated artifacts.

Final-boundary fault AFTER anchor2 successfully returns: config object replacement, actual controller PID field (read exact existing field; no invented attr), acquired-lock registry removal/restoration under registry lock, ordinary work/ticket and worker/child using existing owned test mechanisms, real raw SQLite handle kept open. Prove two successful anchors and exact fault milestone, expected final eligibility cause, no engine calls/serving/epoch change. Also exercise same hooks without mutation as positive. Do not mock raw counter to invent actual handle evidence.

## Direct negatives: prove intended input consumption

For changed direct-negative functions preserve all old cases/values/assertions; lambda replacements become closures recording inputs/calls then returning candidate DTO. Assert milestones outside generic raises. Check exact exception type/message and no unintended TypeError/AttributeError anywhere in causal chain; for expected malformed-type rejection use the correct explicit boundary refusal, not accidental field access. Predicates with no mock need real entry/fault milestone and intended specific refusal, not a false consumed requirement on a function correctly rejected before source lookup.

Disambiguate post-abort control `type` vs `page_type`: keep both parameter IDs, use invalid candidate_status=0 for `type`, leaving page_type malformedpage. Do not count identical values as separate proven branches. If case targets cannot be distinguished without product change, STOP/report evidence rather than rewrite expectation to green.

## C7 exact clock correction / sequence

Read exact case and control `_now`/worker injected clock before edit. Main source verified control terminal timestamps use module `_now`, and worker uses explicitly injected `_now_utc`; worker's separate default `_utc_now` exists but is not used by this case, so no blanket 'no other UTC helper' assumption. No real-time stale-lease comparator was found in this case path.

Add monkeypatch fixture; before `_store`/claim:
`monkeypatch.setattr(control, '_now', lambda: '2026-12-20T17:00:00Z')`.
This creates completion65minutes before existing injected18:05Z (backoff satisfied). Keep existing local_date, hostclock/now_utc/grace, runner and BOTH retry assertions unchanged. Main old-case RED already recorded; minimal patch -> same case GREEN. No global fixture, productclock, realhostclock or schedulerchange.

## Execution / acceptance

First necessary test edit: after reading this plan plus at most TWO narrow ranges, perform C7 test-only patch and run its case GREEN using known mainRED. If required prerequisite missing, report promptly instead of reconnaissance loop. Then remaining test-only strengthening; record snapshot blindspot/negative milestones and actual exits. New correct-behavior negatives may pass immediately on frozen correct product; never manufactureRED by product edits or weakened checks. No productdrafts or restorations.

Use explicit backendcd / wrapper / CRF_DISABLE_BACKGROUND_JOBS=1 PYTHONDONTWRITEBYTECODE=1 / -c pytest.ini -p no:cacheprovider, NEW unique basetemps. Scratch unique `/tmp/crf-c8-p3-t1-worker`, no cleanup/reuse. Worker targeted auditedmodule+C7case+frozen9/M0/isolation only, no fullsuite/build/install. Main full eleven-module/C7/C6 and independent review/testing after solewriter quiesces. Product/source/oracle hashes exact; old allowed tests AST/bytes restrictions checked. Format/F/diff0, configured Ruff no new diagnostics versus T1preimages; no noqa/skips/exclusions/deps. All11ratios≥immediateP3baseline (maintenance1621/1683 and≥80%,<=62missing/fouroriginalexcluded), no new missing executable lines. Global/backend/frontend/browser/native/production/later C8 stages remain open. Two-failure checkpoint and all stop/budget history preserved; any actual product defect STOP/no fix under this test-only authorization.
