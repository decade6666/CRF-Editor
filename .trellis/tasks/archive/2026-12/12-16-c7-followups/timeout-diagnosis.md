# Bounded Timeout Diagnosis — 2026-12-16

## Authority / Limits

After round2 full coverage failure, user explicitly approved **at most3non-invasive diagnostic runs** via structured question. No third repair round, test/source/setup/timeout/concurrency edits, dependencies, external transfer or Git/real-data operations authorized. Existing task inputs frozen in round2-stop-freeze.json; runner checks every frozen hash before/after each run. Each numbered run is one-shot and cannot silently retry. No helpers are dispatched.

Consulted current Vitest5.0.3 docs through Context7: CLI JSON reporter/outputFile and worker execArgv support `--cpu-prof` / `--cpu-prof-dir`. We use CLI-only profiler/reporter flags; default pool/isolation/workers/timeouts unchanged. Docs' example disables parallelism, but this diagnosis deliberately does not. Reports/profiles stay under task evidence root `/tmp/crf-c7-followups-we1Nez`. Profiling overhead is a confounder; these are diagnostic variants, not original-command acceptance.

## Three-run Design / State

1. Isolated T5 with original coverage plus worker CPU sampling + JSON reporter: COMPLETED original exit0. JSON test duration1416.675112ms; one CPU profile (3673.237ms process span/3283samples). Profile hot frames include filesystem/module loading, Vue Test Utils component-name traversal and garbage collection. No deadlock/root cause established. No input mismatch reported.
2. Full component suite with original coverage plus same CPU sampling/reporter flags: COMPLETED exit0,99.63s wrapper; T5 passed4052.100811ms.48CPU profiles produced, T5 worker identified; do not infer complete75worker profiling. T5 process profile6741.886ms/4615samples,14sample gaps>10ms/max22.468ms; top frames module compilation, GC324.703sampled-ms, Vue Test Utils component-name traversal. These are sampled intervals, not proven CPU-exclusive times. No input mismatches.
3. Full component suite with original coverage + JSON reporter, **without CPU profiling**: COMPLETED exit0,88.64s wrapper; T5 passed3779.535714ms; zero input mismatches. All3authorized diagnostic runs are exhausted; no automatic fourth run or repair.

Both full diagnostic runs produced identical87imported-file coverage: lines9658/10251=94.21%,statements11310/12474=90.66%,functions3042/3306=92.01%,branches8818/10379=84.96%. Each >=80% and exact no-decrease against original pre-C7 AND fresh prechange fractions; comparison JSON retained. These diagnostic variants provide real measured coverage, but do not retroactively pass the failed original command or meet the agreed consecutive-original-command requirement. All1740component tests passed in each full diagnostic run.

Installed VTU excerpt (`vue-test-utils.cjs.js:1331–1352`) shows component-name resolution scans instance.setupState keys; this corroborates profile frame meaning, not a newly introduced C7 call or proof of a fix. T5 helper-stack inclusive sampled intervals increased (mountEditor130.235ms→338.964ms), but most async continuation stacks lack originating helpers, so no precise stage attribution is claimed. Isolated/full GC83.09ms→324.703ms observations are confounded by workload/profile timing. Keep load sensitivity as a supported hypothesis, not a complete root cause.

Main records command/original exit/start-end/load/input hashes and parses JSON per-test durations plus CPU samples (not source-bearing raw dumps). Compare T5 exclusive path/profile hot frames, sample gaps and observed load between isolated/full; source profiling cannot by itself prove scheduler contention or assign wall-clock time to exact test stages. Historical old timeout and new full coverage failure remain preserved, not waived by isolated success.

## Conclusion / Stop

All3settled with original exits0 and no active diagnostic processes/source/test changes. The measured isolated→full increase and GC/VTU traversal samples support workload/scheduling-sensitive duration, but do not isolate a necessary/sufficient cause; no confirmed functional deadlock, leaked handle or new-C7 executed-path regression is established. Root cause remains UNRESOLVED. Ambient load averages and profiler sample gaps are not proof of CPU contention, and success on rereuns is not a fix.

Do not spend more identical full reruns without a discriminating check. The smallest next diagnostic would be **separately authorized temporary stage timing inside only the T5 spec** (mount, initial reads/open, copy, held write, A→B→A, released write, final conflict assertion), at most2full diagnostic runs, preserving all actions/assertions/config and restoring the original hash afterward. This was NOT part of the three no-test-edit runs and is not currently authorized. An alternative is an explicit human acceptance change allowing the known intermittent timing risk while continuing remaining verification; that would be a risk acceptance, not a root-cause repair or PASS for old failures.

Remaining full backend verification, independent T, final audits, lint/build remain NOT RUN. Technical acceptance stays FAIL/partial pending human direction; no third repair round/extra diagnostics/source edits are inferred from these results.
