# C8 Dependency Handoff — C7 Follow-up

## User decision and authority — 2026-12-16

After being shown the remaining stale-comparison defect and backend coverage decrease, the user selected the current state for commit, local merge and administrative closeout: “这样就行了，我的目的是满足C8执行的条件，合并提交收尾吧”. Deliver this C7 state to C8 **with the known limits below**. This is acceptance of the current handoff, not a fabricated technical PASS, another C7 repair round, a production approval or C8 implementation consent. C8 retains its own reviewed-plan/implementation authorization and recovery safety gates.

## Available C7 dependency

- Existing sealed `system-full-v1` sets, verified local reader and external control/catalog/policy protocol remain available. No schema migration, wire DTO or manifest/member format change in this follow-up. ZIP wrapper headers now support streamed ZIP64; sealed member bytes/hashes are unchanged.
- Storage rejects static nonregular/symlink/multilink manifests before opening, bounds reads and preserves safe reconciliation I/O errors. Startup/reader regressions exercise FIFO refusal without touching real data.
- Status tolerates a publishing/failed/interrupted run whose set ID has no catalog row, preserving its actual error and unknown project total.
- Residual accounting includes positive tombstones separately from NULL pending work, avoids double counting across sampled states, and exposes unknown measurement as a warned known lower bound.
- C7 UI binds per-row actions to the installed selection, guards pending reads, retains picker-before-await, displays preview warnings and distinguishes confirmed deletion, no-op, partial, protected and unknown outcomes.
- C8 must independently verify its selected local set/control source and bind its own restore review/confirmation. A C7 history-comparison display/hash is not restore authorization.

## Current evidence

Source freeze:635inputs, map `77710d11a133a4eaacb5433046d3460098d06c1e631a15288b77197d15411ca7`; branch `task/c7-followups`, pre-commit baseline3662170. Product source unchanged during closeout; documentation and task records may change separately. Work commits are recorded in the archived task metadata and journal after Git operations actually complete.

| Check | Result |
| --- | --- |
| Full backend pytest/cov | exit0;4938PASS/32skip/3933warnings; total20032/21441=93.428478%,src19847/21222=93.520875% |
| Original pre-C7/fresh prechange coverage floors | PASS for both current backend ratios and frontend metrics |
| Immediate pre-product backend nondecrease | FAIL: prior19971/21358=93.505946%,src19786/21139=93.599508%; both current ratios remain>=80% |
| Full frontend | npmtest exit0,1284node+1750components; coverage exit0,87imported files:94.22/90.68/92.05/85.00% lines/statements/functions/branches; not all-source |
| Lint/build/Python | original exits0; frontend0errors/3184existingwarnings; tempbuild;17changed Pythonfiles RuffF/format; diff whitespace |
| Narrow real browser |13PASS with throwaway app/DB/accounts/owned browser: two real zero-active-project sets, row/pending guards, real ZIPnetworkstream into synthetic writable sink, no-op/refusal/deletion; native filepicker NOT RUN |
| Bandit1.9.4 | exit1WITH FINDINGS,48MEDIUM30LOW/noHIGH/0scanerrors;78warning fingerprints unchanged from pre-product scan; not cleanPASS or review of every finding |
| Fresh post-product independent T/two final audits | NOT RUN after the repair-budget stop; older round3independent passes/audits do not accept changed source |

## Accepted remaining limits

1. **Stale comparison after selection change:** compare A/project1, hold reply, install B/project2, release Aresult; the real composable republishes A's hash under B. `useSystemBackups.js:805–828` checks panel/session lifetime but not comparison-selection ownership after await. Temporary real-Vue reproduction exited1at the expected discard assertion. No further fix attempted after the approved initial product correction+one repair budget was consumed. Do not reuse this callback lifecycle for C8.
2. **Backend coverage decrease:** current backend ratios pass the original pre-C7/fresh floors but fall below the immediate pre-product ratios above. No lowered threshold, exclusion, skipped behavior or invented independent acceptance.
3. T5's explicitly approved single-case15000ms budget remains; assertions/actions/mocks/global runner/concurrency are unchanged. This is a measured execution-budget adjustment, not a performance/root-cause fix. Original failures and agy containment-proof limitation remain in consultation-diagnosis.md.
4. C5-wide/native Word/WPS/macOS/filepicker/production-scale/power-cut/C8actual recovery remain unaccepted here. Narrow browser evidence uses zero active projects and a synthetic writable sink.

Evidence: verification.md and retained private `/tmp/crf-c7-followups-we1Nez/`, including product-stop-evidence.json, backend/frontend-product-final results, stale-comparison-reproduction.log and isolated-runtime-mk44vcu2/browser-result.json. All4app+4browserPIDs were absent on final check. Runtime directories include temporary login state and are retained pending separate cleanup permission. No real config/database/credentials/8888/systemd operation, push, deployment or branch/worktree removal was authorized by this handoff.
