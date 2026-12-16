# F Initial Static Diagnosis — 2026-12-16

Read-only native worker returned without tests/application/file edits. Requested Sonnet; worker self-reported Sonnet5.5, but parent harness exposes no independently verified resolved identity. No verified model-identity claim is made.

## Findings / Main Verification

- Direct T5 import/mount graph intersects the C7 product diff only in `frontend/src/composables/useApi.js`. `FormDesignerTab.vue`, T5 spec, designServerFixture, shared setup and Vitest config were unchanged in C7. Backup panel/composable are mounted by the admin archive host, not this test's designer graph.
- C7 API addition defines a numeric cap, async streaming function and an additive API method; no new module-initialization timer/listener found. Main inspected relevant initialization/object-method excerpts. No T5 call into the new method established; parse/module-size effect remains a weak hypothesis, not disproven by static evidence.
- Original independent T orchestration was internally serial: main verified `scripts/run-all.sh` invokes backend then frontend. Worker read historical npm test timeout as5157ms, full frontend106.17s; original baseline frontend75.53s, coverage98.81s; isolated T5 later2.95s. Main has not independently recomputed every timing. External host load was not recorded, so no causal inference.
- Original logs show75test files; worker's claim of75spawned workers is **not verified and is not adopted**. Per-file isolation or absence of a leak must not be inferred from file count. Historical coverage report does not supply T5 per-test duration.

## Competing Hypotheses / Next Check

1. Host scheduling/load affects heavy real mount near5s boundary; global timing difference is supporting observation, not root cause.
2. Async/timer/listener/open-handle leak or test-local interaction timing; no concrete leak or deadlock yet established.
3. Additive useApi initialization/parse cost; no new executed T5 behavior found, weak candidate.

Main's unchanged frontend full test and original coverage runs follow backend-pre completion, recording host load/runtime. On recurrence, use approved non-invasive reporter/duration evidence then isolated comparison; only request temporary per-stage T5 instrumentation if discriminating evidence requires it. No timeout/config changes, speculative test correction or false closure from nonreproduction. Historical timeout remains root cause UNRESOLVED.
