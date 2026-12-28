# C8 Immediate Pre-change Baselines — Partial

Execution root `/home/decade/crf-editor-c8-exec`, branch `task/system-backup-recovery-exec`, HEAD e32c4663fa4a67aa47ffec4a5641d6b1f20d679d. Formal implementation/isolated-verification authority: `execution-state.md`. Baselines before ANY product writer; existing task/parent docs mutable outside624tracked-code/config source freeze. Source-map SHA2568553c4765d5be1fb7a520fc2f227eb185e812e24e2d6b2e730d53813f77ecc2b; exact suffix/source scope in private `baseline-source-freeze.json`, not the differently scoped C7 map.

Private evidence `/tmp/crf-c8-exec-8J0sYD`; test/runner original commands, PIDs, timeouts/exits and source before/after in JSON/log files. Synthetic tests only; no actual config/database/account/service access. Temp runner is stdlib, outside source/build/test processes; no project runner/collection/dependency/config/timeout/concurrency changes.

## Frontend — PASS (main accepted)

| Method | Original exit | Result |
| --- | --- | --- |
| `npm ci --no-audit --fund=false` |0|6.389s; exact existing lock dependencies, no audit upload or dependency/lockfile edit |
| `npm test` |0|76.928s; node suite then Vitest75files/1750component tests PASS |
| `node_modules/.bin/vitest run --coverage --coverage.reporter=json-summary --coverage.reporter=json --coverage.reportsDirectory=<new-private-run-dir>` |0|104.035s;75files/1750tests PASS, default87imported files only |

| Metric | Baseline exact ratio | Display % |
| --- | --- | --- |
| Lines |9732/10329|94.22|
| Statements |11402/12573|90.68|
| Functions |3059/3323|92.05|
| Branches |8902/10472|85.00|

All >=80%; these are the immediate pre-C8 no-decrease floors for the same default scope. They match the disclosed C7 final fractions, but are independently measured here rather than copied as new results. Full-source coverage is NOT MEASURED. Underlying exact counters in `frontend-summary.json` and coverage-summary/final JSON; source map and HEAD unchanged pre/post, product path git status empty. No lint/build/browser/real-picker/native/security acceptance is inferred from this baseline.

## Backend — PASS (main accepted)

Background `bb46exjic` original exit0/no timeout,1071.642s. Existing hermetic full pytest with `-p no:cacheprovider`, owned `--basetemp`, `--cov=src --cov=main --cov-report=term-missing:skip-covered`, private JSON and JUnit reports.4970collected results=4938passed+32skipped,0failures/errors. Total20032/21441=93.42847814934005%;src19847/21222 (exact ratio retained). Both>=80% and match the current C7 handoff, independently measured here; C7's immediate-pre-product historical decrease remains debt, not a waived C8 gate.

Source map/HEAD unchanged from the624freeze, all tests ran in execution backend cwd with inspected conftest isolation/verified Python3.10.21. Private `backend-summary.json`, backend-baseline log/result/JUnit/coverage JSON retained. These exact immediate pre-C8 fractions, NOT the older pre-C7 floors, bind future no-decrease comparisons.

## Main Baseline Gate

Both frontend and backend baseline commands completed and main accepted the exact coverage scopes and unchanged source/lockfile map. Product writer may now start A1; no writer ran during either baseline. No lint/build/fresh independent testing/browser/native/security acceptance is inferred. C7's accepted comparison defect and exhausted repair history are untouched. A1 remains restricted to its8code/test paths plus two owned report artifacts, targeted tests only; main owns integration/full gates.
