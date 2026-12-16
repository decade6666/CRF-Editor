# Final Read-only Audit Brief (Dispatch Only After Independent T Completes)

## Scope / Authority

Review current integrated C7 feature (`efba6ab^..efba6ab`, contract/spec commit `411770a`) and follow-up uncommitted TEST-ONLY delta at worktreeHEAD3662170 on task/c7-followups. Parent requirements and task acceptance apply. Do not audit unrelated project features, read actual config/DB/uploads/credentials, execute app/tests/cleanup, write any files, dispatch helpers, use external services, or mutate Git. Review source in excerpts, actual diffs and relevant existing tests/contracts, not just summaries. Return source-backed findings with trigger/state, file-line, consequence and minimal proposed correction; no fixes. Request identity vs actual exposed identity separately. An alias/self-report is not proof.

Main user-approved deviation: ONLY the single T5 real-mount test has15000ms instead of default5000ms, based on measured CPU/render-heavy phases; all assertions/actions/mocks/global runner/concurrency remain unchanged. This is explicitly an execution-budget change, not performance/root-cause fix. Historical old failures,2exhausted repair rounds and additional authorized round3 remain recorded. No automatic further repair, production/shared-fixture/config writes or Git/deploy operations.

C7 accepted threat model: trusted service-owned private directories, static/access-time symlink/FIFO/hardlink/owner checks, WAL+FULL control durability; concurrent malicious same-UID/root content/namespace tampering excluded. Do not refile that deliberately excluded stronger threat as a new regression. Do not expand report producer16MiB to64MiB transport guard. Native OS/Word/WPS/macOS/browser/C5/scale/powercut/realbackuprestore/C8 remain omissions, not unit-test acceptance claims.

## Evidence

Task prd.md/current progress.md; evidence `/tmp/crf-c7-followups-we1Nez/round3-freeze.json`635source/test hashes, exact command results and coverage JSON. Main full gates passed with all inputs unchanged; independent testing result must be read only after its real completion and verified, not predicted here. Bandit1.9.4scan completed exit1,48MEDIUM30LOW/noHIGH/no scan errors;5C7added-line candidates (B608 control607/service224 fixed SQL fragments with bound data, B101worker137/162/328 config-initialization asserts). Main disposition is not independent acceptance: verify relevant safety if reviewing that area.73others are outside C7added lines, not blanket classified harmless. No scanner suppressions/source changes. agy call was generic abstract method advice only, containment proof partial; not a source/code review and not a substitute for native audits.

## Perspective A — Correctness / Storage / Security

Prioritize actual source security/data integrity and meaningful regression tests: private control/root and source capture anchoring, manifest/final inventory/seal/durable publication, reader/stream/pin/remove TOCTOU within accepted boundary, current-admin/role-generation/replay/no-store, policy/retention/last-good/reserve and failed-work old-point preservation. Review feature source plus relevant new tests; flag tests mocking the behavior under test, tautologies, lost safety observables or spec-contrary expected behavior. Distinguish confirmed bug from unsupported threat expansion or pre-existing outside-scope issue. Report no findings if none verified; do not invent work.

## Perspective B — Jobs / Frontend / Protocol / Evidence

Prioritize worker scheduling/shutdown/drain/retries, frontend stale/auth/session/context lifetimes, policy/manual/cleanup/delete known-vs-unknown outcome/no retry, original/report/full transport and user-sink cancellation, strict DTO matching, host integration, full acceptance coverage/freeze/command scope and explicitly accepted T5 budget. Source files SystemBackupsPanel.vue/useSystemBackups.js/useApi.js/archive host + C7router/DTO where needed, actual existing/new test diffs and §20. Check that added tests prove behavior rather than inflate metrics or assert a known defect. Do not equate imported-file Vitest coverage with all-source or component tests with browser/native acceptance.

## Reporting / Stop

Compact <=30lines per audit, severity-ranked CONFIRMED findings only with source anchor/input/consequence, then any genuine limitations. Unproven observations clearly labeled, not a blocker invented from absent evidence. Reviewers do not self-fix or launch diagnostics. Main independently verifies each surviving finding; any needed production/config/scope/budget change stops for human authorization. If clean, main can report technical outcome with accepted limitations but does not commit/archive/merge/push/deploy/remove without separate consent.
