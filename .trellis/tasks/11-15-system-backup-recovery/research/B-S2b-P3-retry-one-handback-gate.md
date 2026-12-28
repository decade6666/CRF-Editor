# P3 Limited Retry — Delivered, Acceptance BLOCKED by Execution-Gate Deviations

## Disposition

The human-authorized ONE retry returned and is terminal/quiescent. Main has stopped further product edits, repairs and runtime acceptance pending a specific human decision on the disclosed historical execution deviations. Do not treat worker GREEN, a restored preimage or new slice/model as permission to waive them. P3 and whole C8 are NOT accepted/enabled. Previous timeout and all older delivery/repair history remain intact.

Worktree `/home/decade/crf-editor-c8-exec`, branch `task/system-backup-recovery-exec`; HEAD frozen at `e32c4663fa4a67aa47ffec4a5641d6b1f20d679d`. Worker requested Sonnet `a0f2fed7cd2c625b7`, exposed identity unverified.

## Main-confirmed chronology / violations

Main inspected necessary actual transcript tool calls rather than relying on final report:

- First two timestamped calls read the frozen plan and test module; further reads occurred before the first actual test append at **01:14:09.156Z**, timestamped call 6. Thus the hard plan-Read + at-most-one-narrow-Read → next-tool-test-append checkpoint was **missed**, and the worker did not stop then. Raw event duplication makes aggregate call counts unsuitable as identity/ordering proof; exact ordered timestamped write events are retained in the original transcript.
- Initial one-test full-module RED exists on unchanged product: **1 failed / 214 passed**, `ORIGINAL_MODULE_EXIT=1`, 18.61 s; however the full G1–G5 matrix was not yet present.
- **03:01:31.218Z**: worker command `Apply narrow dispatch and controller method edits` modifies product before complete-matrix RED.
- **03:04:20.268Z**: worker command `Revert product file to accepted preimage and verify SHA` restores the preimage.
- **03:29:50.988Z**: full G1–G5 modified module RED runs against restored preimage, **181 failed / 217 passed**, `ORIGINAL_MODULE_EXIT=1`, 55.24 s. This is genuine old-behavior/API-absence evidence after restoration, NOT proof of full-matrix RED before ANY product edit.
- **03:32:33.280Z**: final product dispatch/method/EOF implementation is applied.

The worker disclosed the transient draft, but restoration cannot erase the earlier product write or retroactively comply with the strict sequence. Both deviations are acceptance-gate failures independent of whether the final implementation is functionally sound. No new diagnosis/repair/worker invocation or settings/provider/timeout change is inferred.

## Initial structural audit — partially verified, checker exit 1

Main command `/home/decade/.venvs/crf-editor/bin/python -I /tmp/crf-c8-exec-8J0sYD/B-S2b-P3-main-audit.py` original exit **1** at the final new-test-node check. Earlier assertions passed: HEAD/branch/status/plan, 655 non-owned source hashes, six C/26 main oracles, allowed existing product AST delta/new private method/EOF nodes, existing controller byte preservation, and old test-byte prefix/AST preservation.

The failing predicate rejects all new top-level test nodes except functions/classes. Actual additional nodes are two literal message constants at appended lines 2829–2830 (`_AUDIT_REFUSAL`, `_AUDIT_DIRECT`). The approved test contract is append-only, without an explicit prohibition on such constants. This is an over-strict checker assumption, NOT independently established product scope expansion. Preserve original checker failure; a future specifically permitted verification may version the checker to allow exactly these two literal constants and rerun it. No source/test change is warranted just to satisfy that checker.

Delivered hashes (worker report, initial audit has read current source):
- maintenance `4804d96e3098ffdf6cb2f3aff2dfe5467173fae8d85f70dc93b2e5bc0d3faf5d`.
- audited test module `a2a31672fd3a72c00e563f2a31ea56ad7f1cfb950c3c086799d30b4661480bdb`.

## Worker runtime artifacts — read by main, NOT independently rerun

Scratch `/tmp/crf-c8-s2b-p3-retry-one-worker/`, retained without cleanup:
- `green-final-module.out`: **398 passed**, one warning, 36.14 s.
- `main-oracles.out`: **9 passed**, 1.28 s.
- `targeted7-final.out`: **623 passed**, three warnings, 43.55 s.
- Worker reports original exit0 for GREEN/oracles/targeted; main has read summary logs but has not independently re-executed these commands or fully reconciled their exit artifacts.
- Worker reports maintenance1683statements/64missing/four historical exclusions/no new missing lines; configured Ruff maintenance16/test3 unchanged. This is NOT main coverage/lint acceptance and NOT global nondecrease proof.

Main full eleven-module/C7/C6, corrected complete structural audit, independent runtime/testing, actual-diff source/security review, configured Ruff delta: **NOT RUN / NOT COMPLETE** for this delivery. No additional product repairs performed by main.

## Recommended specific next decision

Ask the human whether to retain these historical first-write/TDD ordering deviations and authorize **verification only** of the current two-file delivery: corrected checker, independent existing/new oracles, full eleven-module/C7/C6 coverage and fresh read-only source/security/testing reviews. No automatic fix, test weakening, new implementation attempt or whole-C8 acceptance is included. If a concrete defect is found, report under preserved budgets/stops instead of silently repairing. Alternatively keep acceptance BLOCKED and preserve source/evidence. A reviewer cannot grant this user-owned gate exception.
