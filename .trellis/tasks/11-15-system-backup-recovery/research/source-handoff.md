# C8 Source Handoff and Dependency Stop

Research started 2026-12-15; handoff recorded 2026-12-16. Base `3662170`, isolated branch `task/system-backup-recovery`. No product writes, application imports, tests, services, actual DB/config/credential inspection, backup or recovery were performed. Two native Explore workers returned source research; this is not fresh plan review, security acceptance or runtime proof. Model aliases were not overridden for research, and actual worker model identities were not exposed.

## 1. Confirmed C7 Prerequisite Failure

Main directly read the archived C7 `relay-state.md:3–28`, in addition to the C7 research worker's report. Administrative completion/archival was explicitly accepted with **technical acceptance FAIL** and without another repair or deployment authority.

- Backend full tests: 4793 passed, 32 skipped, exit 0. No-decrease coverage FAIL: total 19629/21358 = 91.904673%, baseline 15718/16913 = 92.934429%; src 19444/21139 = 91.981645%, baseline 15535/16696 = 93.046239%.
- Frontend full tests: node 1284 passed; vitest 1680 passed, 1 failed at `DeferredResponseIdentityT5.spec.js:61` (5000 ms timeout), exit 1. Coverage run also failed and reports were absent. Isolated rerun PASS did not establish root cause or replace full-suite failure.
- Lint/build passed in that historical run. Bandit unavailable; final two fresh independent audits and real-browser/native/production recovery checks NOT RUN.
- C7 explicitly stopped without automatic round 13. C8 does not reset these counters or authorize repair. Human direction is required for a bounded prerequisite follow-up versus C8 design-only continuation. Neither route waives coverage/security gates or authorizes production.

## 2. C7 Source Research — Reusable Contracts

These are worker-reported source findings with original source anchors; implementation must re-read exact affected ranges and verify interfaces.

- Final set has `database/main.sqlite3`, project and organization Logos, retained `history/objects/<storage_key>/...`, generated formal metadata and package browsing indices. C7 inserts new formal rows in the staged recovery DB, not live DB; restoring it with canonical history objects must not re-import records a second time (`system_backup_inventory.py:300–424`, `system_backup_pairs.py:153–254`, `system_backup_service.py:366–451`).
- Fixed logical destination mapping is needed. Never replace the whole uploads directory or DB parent: those can include excluded temp/template/control content. Extra current managed files require an explicit retained-old-generation strategy, not unreviewed removal.
- `open_package` is content verification plus a reader lease, not restore-compatibility or DB integrity/FK proof. Preserve the SQL-free reader; C8 verifies an isolated staged candidate (`system_backup_reader.py:396–537`, `system_backup_service.py:455–472`).
- External `control.sqlite3`, policies, due/request identities, catalog/pins/tombstones remain current. Owner supports `full`/`restore`, but C8 recovery journal/phases/auth generation are new contracts (`system_backup_control.py:37–127,477–552,748–777`).
- Owner acquisition and managed-removal capture guard do not drain HTTP work or the preceding worker's post-run retention (`system_backup_guard.py:1–28,68–135`, `system_backup_worker.py:335–375`). Source pins and in-process leases solve different lifetime problems; both must bind to the recovery journal.
- Current full-set top-level origin is manual/scheduled. A render-free pre-restore protection copy cannot masquerade as a normal full run or recurse into fresh Word generation. Define a separate versioned protection format/reader and explicit library/retention/storage-accounting treatment before implementation (`system_backup_manifest.py:25–27,230–241`; C8 R3/AC7).
- C7 app/schema provenance is not a tested compatibility matrix. No separate SQLite runtime/platform provenance exists in current v1; do not silently add unknown v1 fields. Require an explicit same-app/schema/runtime capability policy, including unavailable-version handling.
- C7 limits are finite but not a C8 peak-space or maintenance budget: DB 8 GiB, set 16 GiB, 100000 files, 16 MiB manifest; C8 must separately budget current protection + target stage + retained old generation per device and define bounded drain/copy/verify/switch deadlines.
- Current C6 YAML policy is excluded configuration, while quick/H2 safety state is inside the backed-up DB. Recovery readiness must disclose and validate this distinction rather than assert all policies are external.

## 3. Startup / Authentication / Quiescence Research

Worker-reported anchors, not executed runtime conclusions:

- Normal startup calls mutating `init_db` before jobs; it migrates, changes design revisions and heals the reserved admin (`main.py:135–151`, `database.py:930–1009`). A recovery fence must resolve journal state before ordinary bootstrap. Configuration validation also occurs at import time (`main.py:178`); blocked startup behavior needs an explicit design.
- No global maintenance admission/work registry exists. C7 guard only protects managed removals (`main.py:308–317`, `system_backup_guard.py:1–28`). Track requests through dependency teardown, streaming and background response cleanup, plus detached child work and raw Sessions. Do not release tickets when merely returning a response object.
- Recycle/temp loops use cancellable `to_thread` without an independent retained drain future, whereas C6/C7 have stronger owned-future patterns (`background_jobs.py:41–128,178–203`). Cancelled coroutine is not proof of finished thread. C7 shutdown warning-and-continue cannot authorize switching.
- Screenshot tasks detach daemon threads without join handles; COM work has no proven bounded drain (`docx_screenshot_service.py:131–170,242–353`). Maintenance must refuse/abort switching if work cannot be drained, not silently continue.
- Browser dependencies, design routes, profile services, Agent tool/owner APIs and exports own different Session/thread/file lifetimes (`database.py:1012–1036`, `design_dependencies.py:116–243`, `agent_tools.py:94–205,267–305`, `agent_access.py:94–185`, `project_profile_service.py:54–139`). A request/session/child coverage matrix is a required first slice.
- Engine disposal alone does not close checked-out connections. Main independently checked current SQLAlchemy 2 documentation (served rel_2_0_55); all checked-out handles must first be returned/closed. No new library API code was written.
- JWT currently uses sub/username/ver/exp without an external recovery generation (`auth_service.py:73–99`). Proposed non-rewound generation must cover issue/decode/refresh and C7 external Principal/replay/preview identities, not only browser routes.
- Legacy JWT upgrade behavior is a product/security decision: explicit first-upgrade sign-out or a bounded generation-zero legacy baseline; never map a missing claim to the current generation after recovery.
- Agent authentication is separate. Proposed minimal transform soft-revokes restored credential rows on every recovery/rollback activation while preserving historical credential/operation/result/audit rows and exact payloads (`agent_access_service.py:46–108,152–190`). New credentials require explicit owner issuance; current revoked-name uniqueness must be disclosed, not bypassed by deleting history.
- Existence of an admin row/hash does not prove knowledge of backup-era credentials. Define a valid restored-admin proof/confirmation without exposing hashes, inspecting real credentials or silently invoking bootstrap password repair.
- Maintenance status authorization must resolve the main-DB-unavailable/old-JWT-invalidated boundary without an unauthenticated recovery-detail endpoint or generic operator bypass.
- App session restoration currently resets state on any loadMe failure, so maintenance 503 is not yet draft-preserving (`App.vue:70–179`). Preserve existing token-scoped late-response/401 guards (`useApi.js:50–141`); define maintenance versus actual fresh-login behavior and isolated old draft handling explicitly.

## 4. Candidate Execution Shape — NOT Approved

1. Bounded prerequisite verification/remediation plan for C7 if selected; do not edit archived C7 source/tests under this C8 continuation without new scope/approval.
2. C8 contract/control/preflight: fixed mappings, separate protection format, review/request identity and external journal/auth provider interfaces; finite limits and exact rejection rules.
3. Lifecycle admission/drain: one exclusive writer for main/database/jobs/screenshot/session/thread integration and a complete coverage matrix; gate acceptance on real close/drain tests.
4. Protection/staging/switch/startup: one sequential owner, durable per-boundary intent, retained generations, compatibility/reference proof, injected process death and deterministic rollback/blocked behavior before bootstrap.
5. Authentication: sequential ownership transfer for shared files; non-rewound JWT generation, Agent soft revocation, admin login path and external control identity binding. Specify rollback security transforms separately from byte-faithful source capture.
6. API/UI: closed admin DTOs, preflight and explicit confirm, one POST with durable outcome lookup, maintenance/unknown/blocked/fresh-login states, no automatic replay; preserve subpath and stale-response guards.
7. Independent testing and actual-diff/security review; main full suites/build/exact comparable coverage, meaningful boundary tests, C5 B16 handoff. No test/threshold/timeout weakening to claim success.

Exact disjoint file ownership, concurrent capacity, platform/layout capability contract and maintenance budgets remain to be finalized and independently reviewed before presenting implementation approval. Default loaded relay requests Sonnet implementer and Fable plan reviewer; neither has been dispatched for implementation/review. Single-process/no-reload and proven local filesystem primitives are a proposed initial boundary, not a silently accepted loss of desktop support. No daemon/deployment/dependency/CI restructuring is authorized.

## 5. Evidence / Stop

Current continuation is planning-only; product tests, coverage, builds, independent plan/code/security acceptance, browser and real recovery are NOT RUN. Official C8 and parent context-manifest validation passed; large injected spec warnings require original-section reads, not hook changes. `git diff --check` passed for tracked planning edits. Main checkout migration remains untouched. No task start, Git commit/merge/push, artifact deletion or cleanup occurred.
