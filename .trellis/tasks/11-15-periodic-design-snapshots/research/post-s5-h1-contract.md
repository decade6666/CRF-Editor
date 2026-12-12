# H1 Private Accounting / Migration — Approved Execution Contract

## 1. Scope, Direction and Authority

**Human-approved H1 only (2026-12-06).** AskUserQuestion returned **批准并实施H1（推荐）**, adopting this contract and authorizing its private schema/startup backfill/guards, necessary tests/docs/spec sync and existing disposable test-auth fixtures only in isolated test DBs. No H2–H5, production threshold, new stress measurement, real-data/credential access, service/browser launch, deployment, Git or task/worktree/branch lifecycle. Existing C6 task/worktree remain `in_progress`; no duplicate task/start. Product behavior outside this H1 contract and the original normative requirements stay unchanged.

Project direction: parent `prd.md:7,32–43` keeps this a CRF-design tool with durable mistake recovery, existing editor/Agent boundaries and administrator-only history control. Four human choices in `post-s5-risk-decision.md` prioritize repair, preserve retained/protected history, block oversized final purge and pause new history/restore until budgets are configured. H1 supplies exact private accounting without inventing production quotas or broadening normal-editor permissions.

**H1 is an intermediate, non-deployable slice.** Existing capture/apply behavior remains unchanged in H1; NULL budgets do not yet pause it. H2 must implement the approved admission/default/UI behavior before non-test rollout. No merge/restart/upgrade authorization is supplied by passing H1 tests. H3 purge/pre-cleanup and H4 manual-interest scheduling remain separate.

## 2. Signatures / Schema Proposal

Reuse `initialize_design_quick_history(engine: Engine) -> None` in `backend/src/services/design_quick_state_service.py` as the online-only entry from `database.init_db():1007–1009`. Keep existing storage function signatures and public APIs unchanged. Extend existing model/service files where responsibilities fit; no dependency, runner, queue, migration framework or architecture replacement.

New private table `design_quick_safety_state` (`DesignQuickSafetyState`):

| Column | Proposed constraint / meaning |
| --- | --- |
| `id` | Integer PK, fixed1; no Project/User FK; survives one-project purge |
| `accounting_version` | Strict integer1, immutable after initialization; not a design/schema-payload version |
| `scheduled_limit_bytes`, `protection_limit_bytes` | Both NULL initially or both stored integer values1..9007199254740991; H1 never configures them. H2's strict DTO must reject string/float/zero inputs; SQLite affinity may normalize numeric inputs, so storage CHECKs alone are not claimed to validate original wire types |
| `scheduled_stored_bytes`, `protection_stored_bytes` | Strict integer0..9007199254740991; exact compressed immutable metadata totals |
| `scheduled_snapshot_count`, `protection_snapshot_count` | Strict integer0..9007199254740991; exact snapshot counts |

Add those four usage/count columns to `design_quick_status`, each strict nonnegative integer/default0. The global `round` row must keep all four zero; project rows hold only their project's origin totals. Preserve current key/project CHECK, mutable progress, immutable binding and deletion-independent `last_capture_seq`. Do not invent `key='global'`, rebuild status merely for style, reset highwater, or turn status into design state.

All lifecycle states count: active/recycled/unowned/latest/pinned/protection. Formal artifacts, reviews/receipt bytes and filesystem/WAL overhead are outside this logical payload-byte ledger. H3 must separately bound review/receipt work, using their existing project indexes; the ledger is not a physical-disk capacity claim.

Add the singleton to `HISTORY_PRIVATE_TABLES` under the existing history trigger prefix, not Agent inventory. No new table/column enters design capture/projection, browser revisions or Agent fingerprint inputs. H1 adds no HTTP route, frontend setting, status code, quota or quiet-window value.

## 3. Initialization, Integrity and Transaction Contract

1. Detect supported schema state before publishing counters. Distinguish an old/uninitialized schema from an installed H1 schema with missing row/table/columns/guards. Presence/version/body checks of the exact H1 delta guards on existing snapshot/status tables are part of the installed-state evidence; do not infer “fresh install” from a missing singleton alone.
2. Use one **physical `BEGIN IMMEDIATE`** for H1 column/backfill/version/guard publication, commit once or roll back. `engine.begin()`/SQLAlchemy logical transactions alone do not establish that SQLite DDL is inside the required writer. Fail startup on unsupported/partial/inconsistent state; do not catch-and-continue into the background job or rebuild installed accounting silently.
3. `Base.metadata.create_all()` already precedes this entry (`database.py:934`) and may have created an empty table on fresh/upgrade startup. That empty catalogue is not initialized accounting. Do not claim H1 rolls back prior canonical startup migrations or every prior `create_all` effect; it atomically publishes its own usable version/data/guards, with no partially usable H1 state.
4. First backfill aggregates immutable `project_id/origin/stored_bytes` metadata only, including all retained lifecycle rows, under the same writer. Never fetch/decode/hash BLOB payloads or materialize retained designs. Check integer range before publication; no silent clamp, float sum, truncation or eviction. Create missing per-project status only if this is a supported legacy bootstrap and preserve any existing higher highwater; never reconstruct sequence authority from retained rows on an installed database.
5. Snapshot INSERT/DELETE delta guards maintain global and project totals in the same caller transaction. Reject missing singleton/version/project projection on an ordinary live-project mutation, underflow, overflow or invalid round projection. Existing immutable/sequence/pin/review/receipt guards stay active. A project cascade always decrements the global ledger even if its project-status child was already removed; never depend on undocumented sibling cascade/trigger order. Other projects and the singleton remain intact.
6. Replace/install only the exact versioned C6 guard definitions needed; verify installed definitions, not only `CREATE TRIGGER IF NOT EXISTS`. Do not disable FK checks or add any new suspension of design-revision/formal/Agent guards. Existing `init_db():936–948` independently suspends design triggers for older canonical startup migrations; do not extend/rewrite that pre-existing mechanism. H1's own entry must leave revision/fingerprint unchanged; that is not a claim the whole legacy `init_db` never advances revision.
7. On an already installed supported version, perform metadata reconciliation and definition validation at startup; mismatch aborts rather than auto-repairing counters/reinstalling unknown guards. No full-history SUM under each capture/apply/delete or per project per round. With an audited initial state, supported immutable-row delta guards preserve exactness inductively. This is not a claim that application checks can detect arbitrary concurrent out-of-band SQLite-file tampering without a scan; such corruption requires stop/review, never a public repair bypass. Application code/DTOs must expose no direct counter mutation path.
8. All detected missing/inconsistent/overflow states reject ledger-affecting writes, including retention/explicit delete/project cascades and future budget PUT; no “delete can repair it” escape. H1's guards cover current mutation paths; fixed API error translation/admission UX belongs to H2. Safe reads/committed-receipt replay are not made new-budget operations. No receipt, review, payload, sequence or design rewrite is an accounting fix.
9. Product full/user/project exports drop the singleton and C6 guards from the disposable copy before pruning/VACUUM; imports/merge/clone neither copy source limits nor initialize/mutate the external source. Faithful SQLite images preserve exact state/guards. Use existing strip/copy paths and extend their tests, not a new export system. Full C7 acceptance remains with C7.

Rollback guarantee is scoped to the new H1 transaction and tested failure injection; no automatic downgrade/backup restore or live repair procedure is authorized. Startup metadata aggregation adds cost not represented by the old purge/slot baseline; do not call it production-measured. No new covering index or global engine authorizer is selected speculatively; if required for correctness or bounded startup behavior, return the concrete scope change before implementing it.

## 4. Validation / Error Matrix

| Input / state | Required H1 outcome |
| --- | --- |
| Empty online DB or supported legacy bootstrap | Exact zero/backfilled totals, NULL budgets, version1 and complete guards; no capture invoked by initialization |
| Repeated supported initialization | Same rows/limits/highwater and guard definitions; no duplicate/delta/reset; audit only |
| Installed row/table/guard missing, wrong version/body or totals drift | Startup fails closed, no implicit backfill/guard repair; no jobs start from a caught failure |
| Snapshot insert/delete or final project cascade | Exact global/project deltas, caller owns commit; no payload materialization/file work |
| Failure after any DDL/backfill/guard/DML step | Whole H1/current writer rolls back; no half-published accounting or partial deletion |
| Underflow/overflow, direct binding/version/delete/replacement attempt | Refuse; do not convert to zero/unlimited or reset durable identity |
| Product exchange / faithful image | Opposite privacy contracts retained; original source and other projects unchanged |
| Routine app budget NULL | H1 maintains counters only; no claim paused admission exists before H2 |

Any proposed error string is internal until H2 chooses the closed API codes. Preserve existing pin/sequence/receipt refusal behavior; do not label raw SQL errors new public contracts.

## 5. Good / Base / Bad and Wrong vs Correct

- Good: backfill active+recycled+unowned scheduled/protection rows, insert/delete through current services, audit exact totals after rollback and both purge callers; an empty project does not erase its highwater.
- Base: empty fresh DB gets one unconfigured singleton and zero project projections; no API, job or restore is invoked by that entry.
- Bad: interpret missing installed state as first migration, repair a drift by recomputing on every write, decode all BLOBs during startup, tie the singleton to a Project FK, or deploy H1 assuming NULL pauses current capture.
- Wrong: “the old33+3 samples prove H1 trigger/migration capacity and64 MiB is a safe production purge limit.”
- Correct: prior samples describe unchanged pre-H1 code; future guard overhead/receipt-heavy work and H3 thresholds need their own final-code evidence and unchanged5-second stops. No new stress measurements follow from routine test permission.

## 6. RED-First Tests / Verification and File Scope

Ordinary hermetic pytest only after H1 implementation approval; no calibration/stress profile, real-data migration, service/browser or production operation. Existing isolated pytest fixtures may generate disposable test accounts/JWT secrets only if the formal H1 authorization explicitly includes that test material; no real credentials are read or displayed. Keep existing venv/test isolation and global cleanup rule (recoverable trash; one newest test DB). No dependency/build-script/CI/test-entry change.

Required behavior tests, reusing/adding focused files in `backend/tests/`:

1. Empty and populated legacy migration (all lifecycle/origin cases), preserved highwater/progress, equality at integer bounds; reentry/idempotency and absent installed-state refusal. Build a genuine pre-H1 schema, not `create_all` on the new model masquerading as legacy.
2. Physical writer proof and injected failure at column/backfill/version/trigger installation; verify schema/data/guard publication rollback within H1 scope. Unknown prior version/definition is a refusal, not a guessed upgrade.
3. Current storage helpers, retention/explicit delete, both final-purge callers, multi-project cascade ordering and commit failure; exact counters equal metadata aggregates after each case, no file/receipt/sequence loss.
4. Missing ledger/project projection, invalid round counters, underflow/overflow and forbidden identity replacement/deletion; detected corruption remains fail-closed. Drift injection before reinitialization must stop, never auto-reconcile it as normal migration.
5. Preserve original C2/Agent/RWG assertions, revisions/fingerprints, replay/pins and all three product exports plus faithful-image/import/merge/clone privacy. No BLOB loads by the new accounting SQL.
6. A regression specifically asserts H1 does not implement/configure budgets, pause current capture or expose new endpoints. Mark release blocked until H2; ordinary tests do not waive later full/final acceptance.

Expected implementation scope: `backend/src/models/design_quick.py`, `backend/src/services/design_quick_state_service.py`, `backend/src/services/design_baseline_state_service.py`, minimal necessary startup/storage/test-helper wiring, focused test files and the mandated docs/spec/index synchronization. Any other dependency file must be directly justified, not an unrelated refactor. No frontend/runtime quota/purge/fairness implementation in H1.

Commands after approval: focused pytest with new migration/accounting cases + affected quick/exchange/purge/C2/Agent/RWG regressions; full comparable backend coverage (`--cov=src --cov=main --cov-report=term-missing:skip-covered`), Ruff format check, actual-diff/security review. ≥80% and nondecreasing raw coverage. Full suites/new stress/browser acceptance are not claimed by this plan. If an actual measured C6 writer/probe reaches5s, stop under the existing gate; routine pytest is not substitute capacity evidence.

## 7. Decision Gate / Board

- [x] Revalidate existing C6 task and baseline-record boundaries; no duplicate task.
- [x] Read parent confirmed direction, governing child requirements, safety draft and concrete model/guard/startup/exchange anchors.
- [x] Prepare this H1 contract with non-deployable intermediate state and explicit corruption/atomicity/cascade limits.
- [x] Bounded independent Opus advisory review (five Read calls, no execution/writes/tests/actual-diff check): zero evidence-backed new must-fix findings. Main accepts the planning boundary, not implementation acceptance; cascade/highwater/drift/rollback guarantees still require real tests. Main additionally clarified that stored integer CHECKs do not replace H2 strict wire-type validation.
- [x] Document-only path/JSON/state/size/whitespace/hash-scope checks and actual-diff review passed; `git diff --check` passed. No code tests or new measurements run in this planning phase. Final secret-scan command `python3 -I /tmp/crf-c6-s5-secret-scan.py h1planfinal1`; actual exit/file hashes are external at `/tmp/crf-c6-s5-scan-h1planfinal1-manifest.json`, not presumed from this invocation text.
- [x] Human adopted this contract and selected **批准并实施H1（推荐）**; scope/credential/testing/lifecycle exclusions above apply. Completion of implementation/tests is tracked separately below.
- [x] RED migration/accounting tests confirmed14 failures/1 existing invariant pass before implementation; additional budget/column-definition defects also reproduced RED before fixes.
- [x] Minimal implementation and focused GREEN/related regressions; corrected focused139 passed, model/state252/252 statements covered.
- [x] Main actual final-diff review plus independent Opus security/code review and correction recheck; full backend4207 passed/32 skipped, raw coverage overall15315/16504 and src15132/16287, nondecreasing from S5. Ruff formatting passed for296 files; F-only checks passed for the four H1 source files and new safety test, not whole-backend lint. Bandit environment-blocked (module/CLI absent), not claimed as a pass.
- [x] Necessary docs/spec/index synchronization and recoverable cleanup completed:1512 older primary paths+55 sidecars moved; one newest test DB retained. Current evidence and final secret-scan outcome are tracked at `research/h1-progress.md`; command presence alone is not a scan result.

The human's approval covers only H1's new private schema/migration/guards and its necessary tests/docs. H2 API/admission/UI, H3 purge/pre-cleanup thresholds, H4 quiet-window duration and H5 final acceptance remain independently gated; no built-in capacity number, deployment, real migration, Git lifecycle or new measurement is approved by inference.
