# C6 S1b — Read-Chain Execution

Current implementation/verification board: `s1b-read-progress.md`. This file retains the approach reviews, accepted contract and pre-code backup; its older pending checkpoints are historical. S2 remains closed.

## Current Scope / Authority

The human's latest `继续` resumes the existing review-gated C6 task under the earlier request `fable审阅后执行，直到当前子任务全部完成`. It does not waive the later diagnostic-only/no-S2 choice. The existing task remains in_progress in `/home/decade/crf-editor-c6-s1a`, branch `task/periodic-design-snapshots`, base `ef40884`; main is sole writer. Do not create/start another task or advance C7.

The diagnostic phase remains closed in `wsl-cold-diagnostic.md`. Its single-attempt STOP (+5.120219s paired export increment at the clock-uncertain 5-second boundary) is final, not INVALID or a pass. The qualifying cold/production-like gate is unsatisfied. No new measurement, clock investigation, threshold/limit/timeout change, export/storage rewrite or S2 follows.

This board now owns **S1b-1 read-chain implementation** after main accepted Fable's source/spec review and narrow D1/D4 supplement below. Authority remains the human's existing review-gated C6 continuation and latest `继续`, not a peer message or diagnostic pass. Main is the sole code writer. S1b-2 cleanup preview waits for S1b-1 verification/review; S1b-3 real policy save is excluded from this first implementation. Any new high-impact choice returns to the human.

## Boundary Review Received (2026-12-01)

Fable's independent artifact-only review supports a bounded S1b approach review: the cold gate is explicitly before S2 in `prd.md:46`, `design.md:30` and `implement.md:28`, whereas S1b precedes S2 and has its own gate in `implement.md:27`. Diagnostic closure does not itself authorize S1b. This routing relies on the human's review-gated continuation and latest `继续`, not on passing or weakening F2.

The reviewer did not inspect source, run tests/scans, verify working-tree integrity or grant code-start authority. Their conditional GO covers approach review only. Whether the proposed interfaces can remain independent of capture/cleanup/apply must be verified from source next.

## Review Scope / Deliverable

- Inspect the existing S1a models/codec/storage and C2/C3 reader, comparison, access-admission, administrator-route and test patterns. Follow only their direct security/configuration dependencies and relevant normative sections.
- Produce a concrete file scope, reuse plan, closed API/error/capability boundaries, RED-first behavior tests, validation/coverage commands and GO/conditional-GO/NO-GO. Do not write implementation or run tests during this review.
- Distinguish read-only list/detail/comparison/status/policy-read/cleanup-preview from **policy save**, which writes isolated configuration. Do not label all S1b behavior read-only. Decide the first bounded implementation scope explicitly; no actual deletion is included by default.
- Preserve current-admin authorization independent of ownership, fresh project/lifecycle authorization before disclosure, foreign/NULL-owner/recycled handling, corrupt/unsupported payload rejection, formal exact-original behavior and truthful data-only capabilities.
- Preserve verified-latest, pin, lifecycle and row/byte-budget exclusions in cleanup preview. It must never delete, capture, pin a review, or imply automatic history is running. Do not change C11 size estimation or invent runtime success.
- No scheduler/capture, retention execution, restore/review-token creation, frontend, new dependencies/runners/CI, production/config/credential/service/8888 access, Git lifecycle, old evidence/database access or removal. Four frozen measurement tools and all safety limits stay unchanged.

## Board / Entry Checks

- [x] Confirm existing task/worktree/base and inventory: 36 existing working-tree entries, main clean at ef40884; no product write in this phase.
- [x] Receive the independent post-STOP boundary review; document its interpretation and limitations rather than treating it as implementation approval.
- [x] Point the closed diagnostic phase and task description here without altering private sealed evidence or original diagnostic results.
- [x] Fable read the relevant existing source/spec/test ranges and returned conditional GO for S1b-1 reads, then S1b-2 preview; not an unconditional implementation GO. D1/D4 contract clarification below remains pending.
- [x] Main accepted the bounded source proposal and D1/D4 supplement under existing human authority; selected the grouped composed list, existing router, consistent stored-ID collision failure, strict numeric file-only defaults and truthful unrecorded status. No new high-impact deviation adopted.
- [x] Freeze the current uncommitted S1a inventory/diff/hashes in a new task-scoped private small-file backup outside the repository (details below); preserve prior backups and exclude raw databases/config/credentials/runtime data. This is recovery evidence, not implementation or F2 acceptance.
- [x] Before implementation main rechecked writers/status and all captured product/test hashes. Expected archive/task-board additions were main-owned; subsequent board/log text is outside the immutable capture. Source hashes establish identity, not coverage.
- [ ] Only after the applicable GO: RED-first tests, minimal implementation, actual-diff/security review and comparable coverage >=80% and nondecreasing (prior src 12770/13986=91.3056%). No scale run is part of S1b validation.

## Source Approach Review — Conditional, Not Code Start

Fable's source/spec review reports no production quick-history producer/job or route, reusable C2 fresh-admin/shared-read admission and C3 captured-record comparison, and no need to modify the seven accepted S1a production files or four measurement tools. Their proposed non-destructive implementation order is reads/status/default-policy view, then cleanup preview, with real policy save reviewed separately last. Actual deletion, review/pin creation, restore, jobs, frontend, export/report changes and a heavy slot remain excluded.

Proposed product scope uses the existing `routers/design_baselines.py` rather than adding a router module that would change RWG's fixed domain/exemption inventory. New domain services/closed DTOs/tests would be feature-local (`design_quick_reader.py`, `design_quick_retention.py`, `schemas/design_quick_history.py`, corresponding reader/retention/API suites). These are proposed paths, not claimed existing implementation. Preserve original C2/C3 handlers and exact formal-original verification; quick records have no original/layout/asset capability. Read routes must make no DML, use metadata-only quick lists, close query keys/limits and return no-store even on handled errors.

Main checked the directly relevant existing surfaces: `design_history_reader.py:35-38,65-134`; `design_baseline_access_service.py:137-205`; `routers/design_baselines.py:90-124`; `config.py:164-214`; cross-stack §18 rules/admission and §19 reader/capability boundaries. These support reuse, not an already passing C6 implementation.

### Decisions / Open Conditions

- **D1 — Preserve the approved composed goal.** `implement.md:27` explicitly includes composed formal+quick list/detail/compare, and `design.md:48` includes all three. Main does not accept silently reducing this to separate lists with only comparison composed. Fable is asked for a minimal additive composed-list/detail contract with deterministic pagination, metadata-only rows, collision rejection and truthful provenance. Display ordering must never replace capture_seq as quick latest/oldest authority, especially under equal/backward clocks. If a real product choice is unavoidable, return it to the human rather than invent a complex ordering scheme. **Pending.**
- **D2 — Reuse the existing router module.** Append thin new routes with static paths before dynamic IDs; do not modify old C2/C3 handler semantics or the RWG router inventory. No `main.py` registration change needed.
- **D3 — Reuse established errors and exact-original boundary.** Current-admin401/403 before lease disclosure; missing/recycled project404; project-scoped composed IDs/collisions rejected; quick corruption/schema/limits preserve the codec's safe422/409/413; formal corruption remains BASELINE_INTEGRITY_FAILED. Quick read must never touch retained-original storage. Existing formal-only comparison/report routes are not broadened.
- **D4 — Do not invent retention capacity limits.** Default age7 days/on, sizeoff, fixed300 seconds/file-only remain as approved. Strict age `< cutoff` and reporting limits unmet when exclusions prevent compliance are the proposed interpretation, to be checked in the narrow clarification. Numeric domains must be justified as safe representation, not arbitrary100MB/count/retention caps or codec-limit changes. Separate age/statistics/quota/candidate pools explicitly. **Pending.**
- **Policy save deferred from the first implementation.** It writes configuration and needs its own later entry review, isolated config tests, full validation before atomic save, safe error translation and no environment-secret serialization. The shared update helper writes before final reload; do not call that safe merely because a new DTO exists. No actual deployment config is accessed.

The narrow D1/D4 supplement is received and accepted for S1b-1 as follows; earlier pending/recommended alternatives above are historical, not competing implementation choices. E3 was already completed by main; its review-pending statement described an older checkpoint.

### Accepted D1–D4 / S1b-1 Contract (2026-12-01)

- **D1:** Add `/api/admin/projects/{project_id}/design-history` list/detail and `/comparison` routes; preserve all old formal endpoints. One grouped list: formal first by C2 created_at DESC/id DESC, quick second by capture_seq DESC. Default20/max100, offset0..2**63-1; return items,total,formal_total,quick_total,limit,offset. A request's counts/page share a protected read snapshot; offset drift across requests remains possible, not a cursor guarantee. No mixed-time timeline is promised. Formal queries defer snapshot_json/layout_json with raiseload, quick lists never select BLOB. Item/detail DTOs discriminate formal_pair/data_only. Existing formal detail shape remains exact; only comparison's formal reader verifies retained originals. Quick detail verifies codec and payload-project identity without asset/original calls. Same-project cross-table ID collision fails list/detail/compare with500 BASELINE_INTEGRITY_FAILED; cross-project same IDs remain scoped, missing details use indistinguishable404 and comparison uses COMPARISON_RECORD_NOT_FOUND.
- **D2/D3:** Use the existing router/admission and pure C3 service unchanged. Close new query keys/duplicates and4096-byte query budgets; keep current-admin checks before disclosure, shared lease/fresh read snapshot, no DML and no-store. Old formal comparison/report stay formal-only. No quick report/original/restore endpoint is added.
- **D4:** File-only closed config models, default age.enabled=true/days7 and size.enabled=false/bytes=null; interval is not configurable, only a readonly300-second response. Strict bool/integer values; days and any bytes value range1..2**53-1 solely for exact browser-JSON integer representation, not capacity. Disabled size may retain a valid inactive value. Unknown keys reject; no env overrides. Strict UTC age `< cutoff`; underflow means no possible expired row, not a crash or truncation. No current config file is written. Future preview keeps statistics(all quick), quota(scheduled stored including exclusions), age(expired scheduled), candidates(scheduled minus verified newest/pins; lifecycle exclusions) distinct; snapshot-error latest suspends without fallback, other faults remain errors. Full-plan unmet flags remain separate from batch partial status; these preview semantics still need their own RED implementation/review later.
- **Status:** New global metadata GET plus separate policy GET use fresh admin reads. No round row means status=null/recorded=false, never fabricated disabled/success; automatic_capture_available=false. Persisted capture/cleanup/round codes and timestamps remain independent. Include recycled/unowned retained metadata, never their payload or a false cleanup capability.

Pre-code checks: main/branch both ef40884, main clean; expected archive+task-board additions reconciled with own inventory; all18 backed-up product/test files unchanged. Only main writes, the Fable Plan reviewer is read-only. Source plan and supplement were static; no code tests/coverage/runtime outcome is inferred. S1b-1 now starts RED-first under existing human authority, not S2.

### Required RED / Validation Plan (Future)

Use unit reader/planner tests and hermetic real-SQLite/API fixtures with quick guards. Cover anonymous/Agent/ordinary-owner refusal; current admin reading another owner's and NULL-owner projects; preflight-to-lease role/auth-version/recycle changes; owner transfer without falsely using ownership for admin auth; coherent BEGIN before auth; unauthorized-before-busy; no leaked lease; bounded paging/no quick BLOB; corruption/foreign IDs/collisions; formal↔quick comparisons with exact formal originals and no quick file calls; old formal endpoints unchanged; no synthetic success when round/capture/cleanup records do not exist; recycled/unowned retained capacity; all GETs zero-DML/no-store. Preview later covers verified-latest/no-fallback, pins/lifecycle exclusions, seq oldest-first and exact500-row/64MiB limits without executing cleanup.

After actual code exists: project-venv pytest for the new suites, S1a ordinary regressions (not scale), affected C2/C3/config/permission/isolation/RWG-inventory suites, comparable full `--cov=src --cov=main --cov-report=term-missing:skip-covered`, and `ruff format --check .`; use the established proxy-scrubbing wrapper and no F2 opt-in. Preserve src>=80% and >=91.3056%, plus actual-diff/security and independent Fable review. No proposed command or reviewed test case is a test result.

### Review Limits

Fable ran no tests/scans/service/Windows query and wrote no files. They read the S1a/reader/access/router/schema/config/dependency/isolation sources and specified normative/test ranges, but only located the formal service's ID generation and did not read the full comparison-API/S1a test bodies. Their claims about runtime and coverage remain unmeasured. Main's own targeted reads and unchanged-source checks are separate from independent review.

## Pre-S1b Small Baseline Backup

Main captured 39 source/task/log files plus `working-tree.patch` and `inventory.json` at `~/.local/state/crf-editor/c6-s1b-baseline-evidence/2026-12-01-v1/`: 41 payloads / 757172 bytes, plus manifest SHA256 `0ee4eb8c53cede8a590f0a91b6dabdb71682bb02633dde38d27167206e366835`. Every source/copy hash matched; files0600, new directories0700, exclusive creation and file/directory fsync verified. Worktree source/status and main remained unchanged during capture. No database, real config/credential, raw coverage/runtime log or prior evidence was copied. This local private backup is not off-host recovery, a secret scan, a code test or an independent review. Later task-board edits are not retroactively included.

The prior 19,905-character branch session log was first preserved byte-for-byte at `.context/history/archives/c6-session-through-wsl-2026-11-30.log` (SHA256 `48fa079195b45b8b7c7a5cc777a125866bdff881e76953febeb1e033864a05e2`); the active log now retains an archive pointer and this review-routing decision. No narrative/evidence was deleted or task archived.

## Persistent Stops

S2 still requires qualifying human-accepted evidence under unchanged F2 stops, a human decision on the measured STOP trade-off, Fable's S2 approach review, and recorded human confirmation covering S2 start. None is supplied here. Later ordered restore/UI/acceptance slices do not bypass S2. Completing any S1b portion is not C6 completion or authorization to commit, merge, deploy, archive, delete or clean up.

## Verification / Not Run

Main ran `git diff --check`, explicit `git diff --no-index --check /dev/null <board>` for both untracked phase boards, and `python3 .trellis/scripts/task.py validate .trellis/tasks/11-15-periodic-design-snapshots`: passed; implement/check manifests each6/6. A bounded Python check confirmed23 unchanged PRD rows, task in_progress/no commit/completion, all41 backup bindings/modes, all captured product/test hashes unchanged and main clean. Only subsequent plan-board/session-log text differed from the immutable capture at that checkpoint. Those checks are document/recovery verification, not code acceptance.

No code tests, performance run, browser acceptance, scanner, Windows query or production action had run at that documentation checkpoint. The source/spec review and D1/D4 supplement are now accepted for S1b-1; RED/GREEN and implementation acceptance are still pending.

S1 phase G0 reads: current-handoff41–81; C11 894–936; C18 1498–1509,1510–1541,1542–1599; C19 1600–1633,1634–1668; DB1 1–230,DB2 568–649, C6 storage651–700. Every newly measured chunk<=32768 UTF8 bytes. Also loaded backend index/module/auth/error/quality-hermetic and relevant directory/logging/reuse/cross-layer/prefs sections. No frontend/S2/S3 dependency is modified or claimed implemented. One discovery command named a nonexistent type-safety.md and exited2; it was corrected to the actual index paths, and the skipped status/baseline checks were run separately and passed.
