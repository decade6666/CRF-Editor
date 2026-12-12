# C6 S3a Plan — Restore Preview (Logical Plan, Full Diff, Review Pin)

> Status: approach review done (Opus, advisory); dispositions and lead decision below. S3a-1 and S3a-2 accepted 2026-12-03 (see "S3a-1 Progress" and "S3a-2 Progress"), which completes S3a; on 2026-12-03 the human chose an audited retirement of long-expired proposals for the lockout, and S3b planning is next. Lead: main session, sole writer.

## Authority / Scope

- Authority: the human's 2026-12-02 delegation ("后面的任务由你fable主导，需要审阅的交给opus，opus给出的意见仅作为参考") plus the standing C6 continuation. S2 was accepted on 2026-12-02 (see [s2-plan.md](./s2-plan.md)).
- Normative inputs, read before drafting:
  - design §4 (`design.md:46-58`) and §5 (`design.md:60-77`);
  - the `implement.md:29` S3a row and gates G1/G4 (`implement.md:57,60`);
  - PRD C6-R7/R9/R10 (`prd.md:21,23,24`) and C6-AC6/AC11 (`prd.md:36,41`).
- In scope: backend preview only.
  - Pure plan derivation and validation.
  - The quick-only resolver.
  - The read-phase C3 diff with the C6 role wrapper.
  - The retirable-proposal set.
  - The short IMMEDIATE recheck and review pin.
  - The contract/docs sync for the new endpoint.
- Out of scope:
  - apply/restore DML, protection capture, receipts and the restores list/lookup (S3b);
  - any frontend (S4);
  - README restore chapter (S4/S5, once a UI exists);
  - commit, merge, deploy or real data.
  - M4 stays with the human.

## Building Blocks (verified anchors)

- Snapshot graph:
  - ten tables in `design_snapshot_service._MODELS` (`design_snapshot_service.py:34-45`);
  - parent scopes for `codelist_option|form_field|field|visit_form` (`:131-135`);
  - project design columns (`:47-60`), with `company_logo_path` kept as asset provenance;
  - `FrozenProjectDesign(payload_json, content_hash)` (`:149-161`).
- Codec: `restorable_design_hash` drops only `project.order_index` and `asset_references` (`design_quick_codec.py:56-72`).
- C3:
  - `compare_design_records(before, after)` already allows a C6 ephemeral current record (`design_comparison_service.py:504-511`);
  - 20,000 items / 8 MiB give `COMPARISON_LIMIT_EXCEEDED` 413 (`:21-22,130`);
  - `make_captured_record(...)` (`design_history_reader.py:65-77`).
- Admission:
  - `project_history_access`/`project_history_removal` (`design_baseline_state_service.py:34-61`);
  - `c6_heavy_slot` never waits and gives `BASELINE_BUSY` 409 (`:30-31,64-72`);
  - `archive_scope` picks the transaction by HTTP method (`routers/design_baselines.py:109-143`), so the preview needs its own scope.
- Pin table: `DesignQuickReview` (`models/design_quick.py:88-126`). It binds actor, project, owner (nullable), target id/hash, source revision, current/result/contract hashes, proposal digest/count (0–5000), expiry and consumption. The receipt table `DesignRestoreRequest` (`:129-159`) belongs to S3b.
- Proposals: `AgentOperation.approval_state` / `status` / `after_fingerprint` (`models/agent_access.py:45-84`); pending is created at `agent_shared_change_service.py:244`.
- Annotation parsing: `schemas/form.py:35-66` (`parse_annotation_positions` at `:53`).
- Unique scopes:
  - ORM: form (project,name)/(project,code); field_definition (project,variable_name); codelist (project,code); codelist_option (codelist,code,decode); unit (project,code); visit (project,sequence)/(project,name)/(project,code); visit_form (visit,form)/(visit,sequence); form_field (form,field_definition).
  - Migration-only unique indexes: `idx_*_order` on unit/field_definition/form/codelist/codelist_option `order_index` (`database.py:165,260-276`).
  - Most `code`/`order_index` columns are nullable, so SQLite treats NULLs as distinct.

## Sub-slices

- **S3a-1 (pure, no route):** new `backend/src/services/design_restore_plan.py`. It computes:
  - the effective planned graph and S/T/O classification;
  - planned-graph validation and parking feasibility;
  - the logical result hash and the restore-contract digest.
  - S3b's apply must re-derive with the same function.
- **S3a-2 (route):**
  - new `backend/src/services/design_restore_preview_service.py`, DTOs in `backend/src/schemas/design_quick_restore.py` and the route plus scope in `routers/design_baselines.py`;
  - contract: a new "C6 S3a Restore Preview" subsection and the §19 adapter-boundary record required by `design.md:54`;
  - `backend/.claude/CLAUDE.md` and `.claude/index.json`.
- Each sub-slice: RED, then GREEN, focused and full regression with coverage, a lead diff/security review, an Opus delta review, then acceptance.

## Decisions (draft; for review)

- **D1 Route.** `POST /api/admin/projects/{project_id}/quick-history/{snapshot_id}/restore-preview`. Body `{}` with a closed schema; responses are no-store.
  - `snapshot_id` is a bounded `str` (1–64 characters), not `OpaqueId`. Nonhex or ephemeral references such as `c6-current` then reach the resolver after authorization and return 404 `QUICK_SNAPSHOT_NOT_FOUND`, as `design.md:48` requires.
  - Over-long values return 422, which discloses nothing.
- **D2 Scope and transactions** (a new dependency; `archive_scope` is unchanged):
  1. Preflight read, authenticate and `require_admin`, then rollback.
  2. Take `project_history_access(project_id)`, then `c6_heavy_slot()`.
  3. Open a read `BEGIN`, call `scope.authorize`, then compute (D3–D10), then rollback.
  4. `BEGIN IMMEDIATE`, reauthorize, recheck (D11), insert the pin, commit.
  5. Release slot and lease in reverse order on every path.
  - C3 never runs under a writer. Busy admission gives 409 `BASELINE_BUSY` with no pin.
- **D3 Quick resolver.** Project-scoped. Only a `design_quick_snapshot` row with this `project_id` and origin `scheduled|restore_protection` is eligible. Formal, foreign, ephemeral, manual and missing references give 404 `QUICK_SNAPSHOT_NOT_FOUND` after authorization.
  - Decoding uses the S1a bounded codec.
  - A same-project formal+quick ID collision keeps S1b's 500 `BASELINE_INTEGRITY_FAILED`.
  - A corrupt or unsupported target maps to S1b's existing invalid-record error; RED pins the exact code.
- **D4 Effective planned graph.**
  - Start from the target payload.
  - Take project `id` and `order_index`, plus `asset_references`, from the current coherent capture.
  - Take the §5.3 project allowlist (`name … data_management_unit`) from the target.
  - Owner, created/deleted, files and online state are not in the payload and stay untouched.
- **D5 S/T/O** (logical keys are the target's snapshot IDs):
  - S: same table and id in the current project and, for the four child tables, the same parent id.
  - T: every other target row.
  - O: every current row that is not S.
  - A `visit_form` with a changed `form_id` is O+T.
  - A `form_field` S row may change `field_definition_id`, recorded for NULL parking.
  - S children always have S parents, which a test pins.
- **D6 Planned-graph validation** (before any pin; apply re-derives it):
  - (a) C2 schema1 decode and link closure, as already enforced.
  - (b) Shadow check.
    - Replay the live `sqlite_master` DDL of the ten tables and their indexes, without triggers, into a private `:memory:` SQLite.
    - Insert the planned rows under logical IDs with `foreign_keys=OFF`, then run `PRAGMA foreign_key_check`.
    - The shadow project row uses `owner_id=NULL`; owner is retained outside replacement.
    - This gives exact SQLite semantics for every UNIQUE (NULL-distinct), CHECK, NOT NULL and FK constraint, including future migration indexes.
  - (c) `parse_annotation_positions` on each planned form, keeping the stored strings byte-exact.
  - (d) Legacy `field` CHECK values are covered by (b).
  - Any failure gives 422 `RESTORE_PLAN_INVALID` with a fixed message and no detail (no table, column or value), and no pin. Amended at S3a-1 acceptance (delta review L-4a): one fixed refusal leaks nothing, and an administrator cannot edit a stored target anyway. A safe table/constraint hint can be added later as an additive field.
  - Alternative considered: a Python constraint registry with a completeness test against `PRAGMA index_list`. It is more code, and CHECK semantics would be duplicated.
- **D7 Parking feasibility** (a pure function shared with S3b):
  - For each UNIQUE scope, compare the whole non-parent tuple, and list the S rows whose tuple changes and the O non-leaf scalar uniques.
  - Options park `code` on any `(code,decode)` change.
  - `form_field` definition swaps park `field_definition_id=NULL`; the column is nullable.
  - Preview verifies:
    - the reserved prefix `__crf_c6_park_` is absent from every current and target value in parked columns;
    - the sentinel shape (`__crf_c6_park_<32hex>_<id>`) passes the shadow DDL's CHECK and NOT NULL on a probe row;
    - integer parking fits int64: `order_index` below min(current, target, 0), and sequences above the scoped maximum.
  - The plan carries only requirements. Actual sentinel values are minted at apply.
- **D8 Hashes and contract.**
  - `RESTORE_CONTRACT_VERSION = 1`.
  - Contract digest: sha256 of a canonical descriptor holding the version, the project allowlist and retained columns, the table/apply order, the parking rules and the proposal-retirement predicate. It is stored in `contract_hash`.
  - Logical result hash: sha256 of canonical `{restore_contract_version, design: effective planned payload}`, with rows sorted by logical id (`design.md:56`). It is stored in `result_hash`.
  - A test proves that inverse-mapping a synthetic fresh-ID graph and re-sorting reproduces the same hash.
  - Pin `target_hash` is the target `content_hash`; `current_hash` is the current capture's `content_hash`.
- **D9 C3 diff and role wrapper.** Compare current to planned via `make_captured_record`:
  - IDs `c6-current`/`c6-planned`, fixed labels, `created_at=""`, `kind=data_only`, `origin=scheduled`, `storage_source=live_history`, no widths/asset/artifacts.
  - The C6 DTO drops C3 before/after metadata and exposes:
    - roles `current`/`planned`;
    - real target metadata (id, origin, capture_seq, created_at, source_revision);
    - per-table S/T/O counts and a bounded list of rebound logical keys (same id, different parent, or a changed visit-form);
    - the retirement count;
    - fixed exclusion codes (list position, Logo/files, owner/lifecycle, browser-local layout/drafts, online state).
  - A C3 413 passes through, with no pin and no truncation.
  - The display `result_hash` is never bound.
- **D10 Retirable proposals.**
  - The set: same-project `AgentOperation` with `approval_state IN ('pending','approved') AND after_fingerprint IS NULL`. It includes expired rows and `status='done'` previews.
  - Read with `ORDER BY id LIMIT 5001`. More than 5000 gives 413 `RESTORE_PROPOSAL_LIMIT_EXCEEDED` with no pin.
  - Digest: sha256 of the canonical sorted ID list. Count and digest go into the pin.
  - RED confirms that no non-proposal row carries `approval_state`.
- **D11 Pin writer** (short IMMEDIATE):
  - Reauthorize admin and active project; `owner_id` must equal the read phase value, NULL included.
  - Target row unchanged (id, project, origin, content hash).
  - `read_design_revision` unchanged. With the RWG writer classification, revision equality implies the reviewed canonical hash still holds, and apply re-verifies by actual capture.
  - The proposal set is recomputed to the same digest and count.
  - Any mismatch gives 409 `RESTORE_REVIEW_STALE` (a hard refusal, never a warning) with no pin. Role loss gives 403.
  - Insert `DesignQuickReview`:
    - `id=uuid4().hex`;
    - `token=secrets.token_hex(32)`, returned once, with `token_hash=sha256(token)`;
    - `expires_at=now+600 s`.
  - Bookkeeping: delete this project's expired review rows, bounded to 100 per call. No other mutation.
- **D12 Error matrix.**
  - 401 / 403 (non-admin, role loss).
  - Existing project 404, or the active-project refusal.
  - 404 `QUICK_SNAPSHOT_NOT_FOUND`.
  - 409 `BASELINE_BUSY`.
  - 422 `RESTORE_PLAN_INVALID`.
  - 413 `COMPARISON_LIMIT_EXCEEDED` / `RESTORE_PROPOSAL_LIMIT_EXCEEDED`.
  - 409 `RESTORE_REVIEW_STALE`.
  - S1b's invalid-record and integrity codes.
  - Every refusal leaves design, history, pins and inputs unchanged.
- **D13 Docs.**
  - Contract subsection with the 7 sections and the §19 adapter boundary.
  - `backend/.claude/CLAUDE.md` and `.claude/index.json`.
  - README waits for the S4 UI. No README claim of a restore feature before apply exists.
- **D14 Measurement.** Opt-in `CRF_C6_S3A_MEASURE=1`, hermetic `tmp_path`. A near-max design preview records the read-phase time, the shadow-validation time and the writer hold. It is recorded once, with no threshold change.

## RED-first Test Plan

### S3a-1 — `backend/tests/test_design_restore_plan.py` (pure, real SQLite for the shadow)

1. Identical graphs give all S and no T/O. Target-only rows give T; current-only rows give O.
2. A child with a changed parent is O+T, for each of the four child tables. A visit-form `form_id` change is O+T. A form-field S definition change is flagged for NULL parking.
3. S children have S parents (property over generated graphs).
4. The effective graph takes the project allowlist from the target, and id/order_index/asset references from the current graph.
5. Logical hash:
   - independent of row order;
   - changes with the contract version;
   - reproduced after inverse-mapping a fresh-ID graph and re-sorting;
   - a forged map (non-injective, wrong domain or colliding range) is rejected by the map validator stub that S3b extends.
6. Shadow validation:
   - a valid graph passes;
   - a duplicate form name, unit code or visit sequence is invalid;
   - duplicate NULL codes or order indexes are valid;
   - out-of-range digits and visit sequence 0 are invalid;
   - a legacy field CHECK violation is invalid;
   - a dangling FK is invalid;
   - an extra unique index created on the test DB is enforced, proving live-schema replay;
   - error detail carries no values.
7. Parking:
   - a name swap between two S forms parks that scope;
   - an option decode-only change parks `code`;
   - a form-field definition swap uses NULL parking;
   - a visit-form form swap is O+T without parking;
   - the reserved prefix present in a current or target value is invalid;
   - int64 edge order indexes and sequences are invalid;
   - a re-added link (O and T with the same tuple) is valid.
8. Annotation positions: valid stored strings are preserved byte-exact; unparseable ones are invalid.

### S3a-2 — `backend/tests/test_design_restore_preview_api.py` (+ a concurrency module if needed)

1. Unauthenticated 401, non-admin 403, missing project 404, recycled project refused. A nonhex ID from a non-admin gets 403, never 404.
2. Formal ID, foreign-project quick ID, manual origin, missing ID and `c6-current` all give 404 after authorization.
3. A corrupt target gives the invalid-record code with no pin.
4. Success:
   - the DTO shape has roles, no C3 record metadata, target metadata, counts, retirement count, exclusions, and review id/token/expiry;
   - one pin row with every bound field (NULL owner included), `token_hash=sha256(token)` and a 10-minute expiry;
   - design revision and hash are unchanged; snapshot rows are unchanged.
5. A C3 limit (monkeypatched small) gives 413 with no pin. 5001 proposals give 413 `RESTORE_PROPOSAL_LIMIT_EXCEEDED`; 5000 is accepted.
6. Proposal membership:
   - included: pending and approved with NULL `after_fingerprint`, expired, and done previews;
   - excluded: applied, rejected, and other projects.
7. Stale between read and pin (hook after compute): a committed design write, a proposal-set change, an owner change, or a target deletion gives 409 `RESTORE_REVIEW_STALE` with no pin. Role loss gives 403.
8. No C3 under a writer: a second connection takes `BEGIN IMMEDIATE` while the compare runs.
9. Busy: a held slot or a removal lease gives 409 `BASELINE_BUSY` with no pin.
10. An active pin keeps its old scheduled target through an S2 cleanup unit (integration with S2a retention).
11. Expired-review bookkeeping is bounded and project-scoped.
12. The opt-in D14 measurement is skipped by default.

## S3a Approach Review — Dispositions (Opus `s3a-approach-review`, advisory; lead-verified 2026-12-02)

- **Verdict:** GO with changes. No BLOCKER; 1 HIGH, 4 MEDIUM, 9 LOW.
  - The reviewer ran seven hermetic probes (R1–R7) under `/tmp/crf-c6-s3a-review/`. They are reviewer-reported and were not rerun by the lead.
  - The lead re-read every anchor below before deciding.
- **HIGH-1 adopted (D11 amended).** `design.md:26` sets the budgets: one unexpired review per (admin, project), at most 100 live reviews per project, and control requests of at most 64 KiB. The pin writer now runs three steps in order:
  1. Delete the actor's unexpired, unconsumed reviews for this project. This supersedes them: the old token stops working and its target pin is released.
  2. If 100 or more live reviews remain, refuse with 409 `RESTORE_REVIEW_LIMIT_EXCEEDED`.
  3. Insert the new review.
  - Expired-row bookkeeping stays bounded at 100 rows per call.
  - Live pins block retention and explicit deletion through the `snapshot_pin` trigger (`design_quick_state_service.py:30-35`).
  - Tests: the old review row is gone, the old target becomes deletable, and the cap refuses.
- **MEDIUM-1 adopted (D2/D12).** `design.md:42` requires a write-free busy refusal. Contract `:1627` keeps `archive_scope`'s busy→500 path and leaves the conversion to S2/S3a.
  - SQLite busy at the pin's `BEGIN IMMEDIATE` gives a write-free 409 `BASELINE_BUSY`.
  - It reuses the existing busy markers (`design_quick_capture_service.py:52,157-169`) through one shared helper, not a copy.
  - A COMMIT failure on the pin gives a coded 500 `RESTORE_REVIEW_FAILED` and returns no token.
  - `archive_scope` is unchanged.
  - Test: a real second connection holds IMMEDIATE.
- **MEDIUM-2 adopted (D11).** The guard and the reader compare `expires_at` with SQLite's UTC `CURRENT_TIMESTAMP` (`design_quick_state_service.py:33`, `design_quick_reader.py:350-356`). Agent code uses local time (`agent_shared_change_service.py:227`).
  - The pin uses naive `datetime.utcnow()`.
  - The test runs under a far non-UTC `TZ` and checks the exact guard SQL now and at +601 s.
- **MEDIUM-3 adopted (tests).** The default `engine` fixture runs only `create_all` plus the revision triggers (`conftest.py:110-127`), so the five migration order uniques (`database.py:260-278`) are missing.
  - Schema-sensitive S3a tests use an `init_db()` engine, as `test_design_quick_guards.py:34-39` does.
  - Added cases: a duplicate non-NULL `order_index` is invalid; an S `order_index` swap and an S sequence swap both park.
- **MEDIUM-4 adopted (D7/D8).** Parking scopes come from the live schema (`PRAGMA index_list/index_info` on the ten tables), the same source as the shadow. The preview fails closed with 500 `RESTORE_SCHEMA_UNSUPPORTED` on:
  - a unique index that is partial, an expression, or not scoped by `project_id` or the parent column;
  - an FK shape outside the snapshot registry plus `project.owner_id`;
  - any trigger on the ten tables other than the `crf_design_v1_*` revision triggers.
  - The canonical schema inventory, `SNAPSHOT_SCHEMA_VERSION`, the codec id and `snapshot_column_roles()` go into the contract digest, so drift between preview and apply reads as stale.
- **LOW, adopted:**
  - L1: the rebound list is complete. The whole C6 DTO counts against 20,000 items / 8 MiB (413 `COMPARISON_LIMIT_EXCEEDED`) and is never truncated.
  - L2: D12 adds current-capture failures (`SNAPSHOT_LIMIT_EXCEEDED`, `SNAPSHOT_INVALID`, `SNAPSHOT_SCHEMA_UNSUPPORTED`). The effective graph is re-validated through `decode_project_design` before hashing (32 MiB / 50,000 rows).
  - L3: the C6 call site maps `ValueError`/`TypeError`/`RecursionError` from `parse_annotation_positions` to 422 `RESTORE_PLAN_INVALID`; the parser itself catches only `JSONDecodeError` (`schemas/form.py:59-62`). The shared parser is unchanged, and its behavior on the authoring path is recorded as pre-existing.
  - L4: D11 cites the DB triggers (`design_revision_service.py:36-37,166-184`) as the guarantee. Every payload column bumps the revision except `created_at`/`updated_at`, and `owner_id`/`deleted_at` on project; owner and lifecycle keep their own rechecks. Tests: a list-position-only write and a Logo-only write between read and pin each give 409.
  - L5: the preview body is capped at 64 KiB (`design.md:26`). `BaselineRoute` gives POST 256 KiB today (`routers/design_baselines.py:58-69`), so the preview route uses the 64 KiB control cap.
  - L6: quick rows cannot be `manual` (`models/design_quick.py:53-55`). Test 2's manual case becomes the formal-baseline ID.
  - L7: preview reports a duplicate active project name (`design.md:66`) as an advisory.
    - T-ID space is not an advisory: when max(live same-table IDs, target keys) plus the T count exceeds int64 (`design.md:67,83`), the preview refuses with 422 `RESTORE_PLAN_INVALID`. IDs only grow, so such a plan cannot become feasible later. Amended at S3a-1 acceptance (delta review L-4b).
    - S3b re-checks ID space under the lock. A foreign-project `AgentOperation` pointer to an O definition stays an S3b apply refusal (§5 P6).
  - L8: the DTO names the bound hash `logical_result_hash`. C3's display `result_hash` is dropped, and C3's data-snapshot warning (`design_comparison_service.py:25,535-539`) is replaced by C6 exclusion codes.
  - L9: D14 also records peak RSS and the pin-writer hold with 5000 proposals.
- **Answers adopted:**
  - (2) The bounded `str` path param is kept. A nonhex ID short-circuits to 404 after authorization, without SQL. The divergence from S1b DELETE's 422 (`test_design_quick_delete_api.py:379-382`) is recorded in the contract.
  - (9) The predicate adds `change_kind='shared_definition'` (`agent_shared_change_service.py:236`), matching `design.md:75`.
  - (10) The test plan adds:
    - busy at `BEGIN IMMEDIATE`;
    - supersede and cap;
    - UTC expiry;
    - recycle between read and pin;
    - owner NULL→X and X→NULL;
    - a proposal-set change with the revision asserted unchanged;
    - a re-added form_field instance and a two-row visit_form form swap;
    - current-capture failure;
    - the body cap and closed schema;
    - unchanged Agent fingerprint and quick status.
- **Not verified (recorded):** file-backed WAL timing and RSS at 32 MiB, multi-process races, S2a pin integration, shadow replay on legacy-upgraded DBs with rebuilt tables, Windows.
- **Lead decision (2026-12-02, under the delegation):** S3a start GO for S3a-1 with the amended decisions. S3a-2 follows after S3a-1 is accepted.

## S3a-1 Progress (accepted 2026-12-03)

- **Deliverables.** Uncommitted, in worktree `/home/decade/crf-editor-c6-s1a` on `task/periodic-design-snapshots` (base `ef40884`).
  - `backend/src/services/design_restore_plan.py` (new; 610 lines; sha256 `f90c33a49d2a9885…`). A pure module with no route and no writes. Public API:
    - `read_schema_inventory`, `effective_planned_design`, `classify`, `plan_parking`, `check_parking`;
    - `logical_result_hash`, `restore_contract_digest`, `build_restore_plan`;
    - `validate_id_map` and `inverse_mapped_payload`, the map-validator stub that S3b extends.
  - `backend/tests/test_design_restore_plan.py` (new; 1179 lines; 116 tests; sha256 `b585bd40c35b2594…`).
  - `backend/src/services/design_revision_service.py` (+7/−3; sha256 `775d7eef0d8efc36…`). New `design_trigger_statements()` returns the 30 fixed trigger statements in install order, and `reinstall_design_triggers` now iterates over it. The statements and their order are unchanged; the re-check (Q4) confirmed this is a pure refactor.
- **Design deltas decided during S3a-1:**
  - **Live-schema inventory.** It fails closed with 500 `RESTORE_SCHEMA_UNSUPPORTED` unless all of these hold:
    - each of the ten tables has exactly the registry columns, with no hidden or generated column;
    - the primary key is `id` alone and is an INTEGER rowid alias. Any pk-origin index means it is not, so WITHOUT ROWID, non-INTEGER, column-level DESC and composite keys are all refused;
    - every unique index is non-partial, covers design columns only, is scoped and can be parked;
    - the FKs equal the registry and are single-column;
    - the triggers on the ten tables plus `project_design_state`, matched by table name case-insensitively, are byte-exactly the 30 `design_trigger_statements()`;
    - the TEMP schema is empty;
    - the table and index DDL replays in a bare private connection.
  - **Inserts.** Shadow and parking-probe inserts use `INSERT OR ABORT`. This overrides any table-level `ON CONFLICT` clause and keeps the probe savepoint.
  - **Digest.** The contract digest also binds the trigger SQL (through `canonical()`) and `parking_choices` entries of the form `[table, columns, parking column]`.
  - **`validate_id_map`:**
    - keys must be exactly `int` (`type(key) is int`, so bools are refused), and their domain must equal the T keys. Non-positive logical IDs are allowed;
    - values must be positive int64, injective, and absent from live rows and from target keys;
    - live lookups are chunked at 500.
  - **Refusals.** The codes are 422 `RESTORE_PLAN_INVALID`, 500 `RESTORE_SCHEMA_UNSUPPORTED` and 500 `RESTORE_MAP_INVALID`. Messages are fixed text, raised outside `except` blocks, so `__cause__` and `__context__` are None. D6 and L7 are amended above.
- **RED→GREEN history:**
  1. **First pass.** 13 test groups were written and RED was confirmed: the module did not exist yet, so the import failed. Then GREEN.
     - Several branch tests were added after implementation as coverage additions, not RED-first. Mutation rounds 1–2 prove each one.
     - The map-validator stub with inverse mapping, the generated-graph property test and the dangling-FK refusal were missing from the first RED pass. They were added RED-first.
  2. **Delta-review fixes.** RED was confirmed: the new `design_trigger_statements` import failed, and 8 further cases failed as expected. Then the fixes. The focused suite went from 90 to 110 tests.
  3. **Re-check fixes.** Failing tests were written first, then the fixes. The suite went from 110 to 116 tests.
- **Verification (run):**
  - **Final full backend regression** (`bash /tmp/crf-c6-s2a-run-full.sh`, hermetic): 3826 passed, 6 skipped, exit 0, 571.94 s.
    - Coverage: 92.3137% all / 92.4271% `src`. The S2b baseline was 92.1171% / 92.2303%.
    - Log: `/tmp/crf-c6-s2a-full-backend-20261202-s3a1-r5.log` (`1e4d46460c0444dd…`).
    - Coverage JSON: `/tmp/crf-c6-s2a-full-coverage-20261202-s3a1-r5.json` (`49796fbbb352099c…`).
    - Earlier full runs on intermediate code passed 3800, 3811 and 3820 tests.
  - **Module and format.** Module coverage is 100% (347 statements, 110 branches). The focused suite has 116 tests. `ruff format --check` on the three files passed.
  - **Mutation testing:**
    - Rounds 1–2: 63 killed, plus 1 equivalent survivor, `shadow_no_fk_check`. It is kept per D6(b): unreachable under the accepted inventory, but the guard that fires under conflict-clause definitions, and the reviewer agreed.
    - Rounds 3–4: 24 of 24 killed.
    - Round 5, on the final code:
      - the baseline and 8 replica controls passed 116/116, and 17 of 17 mutants were killed;
      - after a harness fix, the trigger replica control passed again and 3 of 3 trigger mutants were killed.
    - Evidence is in `/tmp/crf-c6-s3a1-mutants/`. The round-5 file is `mutants-20261203-r5.txt` (`90901828f60f7ffe…`).
  - **Harness-bug disclosure.** The first round-5 harness evaluated trigger names eagerly, so the replica control falsely failed 3 tests. The harness was fixed with lazy name comparison; the product code did not change. Its 4 bad lines were removed from the evidence file and replaced by a `-- rerun after harness fix (lazy name comparison) --` section.
- **Security pass (lead, 2026-12-03): no findings.**
  - Every SQL site with interpolation uses `_quote(...)` identifiers or `?` placeholders, so values are always bound.
  - Refusals carry fixed text with no table, column or value, and no exception chain. The module neither logs nor prints.
  - The module never writes. The no-write test checks `total_changes` and the main and temp `schema_version`.
- **Opus delta review (`s3a1-delta-review`, advisory).** No CRITICAL, HIGH or MEDIUM findings. There were 6 LOW items, 2 pre-existing notes and 8 optional improvements.
  - **Probes P1–P7 (run by the reviewer, not rerun by the lead):**
    - P1: 0/800 failures with parking; 85–91% of pairs fail without it;
    - legacy rebuilds are accepted;
    - about 1.2 s at 48k rows / 12 MiB (0.82 s of it the re-decode), with a peak of about 174 MiB.
  - **Fixed:**
    - L-1: `INSERT OR ABORT`;
    - L-2: the key is `id` alone and is a rowid alias;
    - L-3: exactly the 30 trigger statements, bound in the digest;
    - L-5: key typing;
    - L-6: hidden columns are refused and replay failures give `RESTORE_SCHEMA_UNSUPPORTED`. The non-integer `id` case is covered by L-2.
  - **Plan text amended:** L-4a (D6) and L-4b (L7). L-4c, the duplicate-name advisory field, moves to S3a-2.
  - **Adopted:** O-2 (parking choices in the digest) and O-7 (a no-write test), plus tests for the registry table set and for the reserved prefix in a column that is not parked.
  - **Deferred:**
    - to S3b: O-1 (a sufficiency property test replaying with FKs on) and O-8 (list inbound FKs from other tables under the lock);
    - to S3a-2: O-3 (assert a driver transaction, so all reads come from one snapshot), O-4 (derive the proposal query from `PROPOSAL_RETIREMENT`) and O-6 (separate the planned-graph size limit from the current-capture limit);
    - to the D14 measurement: O-5 (repeated parses).
  - **Recorded only:** P-1 and P-2, both pre-existing.
- **Opus re-check (same agent, advisory).** No regression and no false refusal of an `init_db()` schema.
  - The 30 trigger statements are byte-equal on SQLite 3.45.1 and 3.53.1, including after a legacy upgrade.
  - 10 of 10 targeted mutants were killed. There were 5 LOW items.
  - **LOW-1 fixed.**
    - Triggers are selected by `lower(tbl_name)` over the ten tables plus `project_design_state`.
    - Any TEMP object causes a refusal.
    - The table and index entries query is also lower-cased; a mixed-case table replay test covers it.
  - **LOW-4 fixed.** Parkability is checked inside `read_schema_inventory`, so the digest cannot raise on an accepted inventory.
  - **LOW-5b and LOW-5c fixed.** An IGNORE case was added, and the no-write test now covers the temp schema version.
  - **LOW-5a accepted as is.** The unclassified-column case still isolates the column-set check.
  - **LOW-2 declined.** An app-registered function in an omitted column's DEFAULT gives 422 instead of 500. The app registers no SQLite functions, and the refusal still fails closed.
  - **LOW-3 handed off.** S3b apply DML must use `OR ABORT`. This goes into the S3b spec and the S3a-2 contract.
  - **Not independently reviewed.** The final small delta (the LOW-1, LOW-4 and LOW-5 fixes) was self-reviewed by the lead and verified by mutation round 5, but no independent reviewer checked it again.
- **Not verified:**
  - file-backed WAL databases, and the 32 MiB / 50,000-row maximum;
  - real legacy production databases (only synthetic legacy shapes were tested);
  - SQLite below 3.45.1, and the packaged Windows/desktop build;
  - planner reads running concurrently with `init_db`;
  - performance after the fixes (P6/P7 were not re-measured; D14 belongs to S3a-2);
  - any S3a-2 or S3b code.
- **Handoffs:**
  - **S3a-2:**
    - L-4c, O-3, O-4 and O-6;
    - a contract subsection recording the inventory rules, the `OR ABORT` rule (LOW-3) and the fixed-message refusals;
    - the D14 measurement, including O-5.
  - **S3b:**
    - O-1, O-8, and LOW-3 (`OR ABORT` on all apply DML);
    - the ID-space re-check under the lock and the `AgentOperation` pointer refusal;
    - the post-insert half of `validate_id_map`.
- **Lead decision (2026-12-03, under the delegation):** S3a-1 is accepted. S3a-2 is next, under the same decisions. Nothing has been committed.

## S3a-2 Progress (accepted 2026-12-03)

- **Deliverables.** Uncommitted, in worktree `/home/decade/crf-editor-c6-s1a` on `task/periodic-design-snapshots` (base `ef40884`).
  - `backend/src/services/design_restore_preview_service.py` (new; 386 lines; sha256 `d1201e67f140df05…`). It holds the admission, the coherent read phase, the C3 view and the review writer. Public API: `preview_restore`, `resolve_quick_target`, `retirable_proposal_ids` and `proposal_set_digest`.
  - `backend/src/schemas/design_quick_restore.py` (new; 91 lines; `a154eb13b7281730…`): the closed `RestorePreviewRequest` and the `RestorePreviewResponse` DTO.
  - `backend/src/routers/design_baselines.py` (412 lines; `80a1301fcd069f64…`): the `restore_preview_scope` dependency, which only authenticates, and the `quick_restore_preview` POST with the 64 KiB control-body cap.
  - `backend/src/services/design_restore_plan.py` (610 → 622 lines; `1a1652312f3d9840…`):
    - O-3: `build_restore_plan` raises RuntimeError unless the driver connection is inside a transaction;
    - O-6: a planned graph that the retained provenance pushes over a codec limit is 422 `RESTORE_PLAN_INVALID`, never the current-capture code.
  - `backend/src/services/design_quick_capture_service.py` (564 lines; `b98948a3e997ea2a…`): `is_sqlite_busy` is now the one public busy/locked classifier, shared by S2a and the review writer. `_failure_code` behaves as before.
  - Tests:
    - `backend/tests/test_design_restore_preview_api.py` (new; 988 lines; 65 tests; `b57799352598b7c4…`);
    - `backend/tests/test_design_restore_preview_concurrency.py` (new; 115 lines; 3 file-backed WAL tests; `5fc27f20248d764b…`);
    - `backend/tests/test_design_restore_preview_measurement.py` (new; 313 lines; 4 opt-in tests, skipped by default; `4618a84a15ee73e7…`);
    - `backend/tests/test_design_restore_plan.py` (1179 → 1204 lines; 116 → 118 tests; `c6c8f4c23ca34417…`).
  - Docs:
    - `.trellis/spec/guides/cross-stack-contracts.md`: the new "C6 S3a Restore Plan and Preview" subsection with all seven sections, the C6 adapter-boundary sentence in §19 contract 2, and the S1b-4 busy line;
    - `.claude/index.json`, the root `.claude/CLAUDE.md` and `backend/.claude/CLAUDE.md`;
    - README stays unchanged until S4 (D13).
- **S3a-1 handoffs closed:**
  - L-4c: the `duplicate_project_name` advisory, which never renames;
  - O-3 and O-6, as above;
  - O-4: the proposal SQL is generated from `PROPOSAL_RETIREMENT`, the descriptor the digest binds;
  - the contract subsection, which records the inventory rules, `OR ABORT` (LOW-3) and the fixed-message refusals;
  - D14 with O-5 (below).
- **Design deltas decided during S3a-2.** They refine `design.md`, whose text is unchanged:
  - **One live review per actor and project.** `design.md:26` says "one unexpired review". The supersede deletes only the actor's live review (unconsumed and unexpired), so a consumed own review coexists with the new one until the expired sweep removes it.
  - **The pure diff runs with no transaction open.** `design.md:48` computes "under an explicit read BEGIN". Every input is derived under that BEGIN, which rolls back before the pure in-memory diff. This is stricter, follows plan D2, and a test pins it.
  - **Busy is converted only at each C6 writer's own `BEGIN IMMEDIATE`.** `archive_scope` is unchanged, so busy there remains the S1b generic 500.
  - **Nonhex references get 404**, unlike the S1b-4 DELETE's 422 ID validation; every non-quick reference shares one 404 (design §4).
  - **A non-busy failure while starting the writer** is a write-free generic 500. Only failures after `BEGIN IMMEDIATE` give 500 `RESTORE_REVIEW_FAILED`.
  - **The item cap is inclusive.** Changes plus rebound keys may equal 20,000. Both budgets deliberately reuse C3's 413 `COMPARISON_LIMIT_EXCEEDED`.
- **RED→GREEN history:**
  1. **First pass.** RED was confirmed: the API and concurrency modules failed at collection (`ImportError`; the service did not exist yet), and the O-3 and O-6 planner tests failed. Then GREEN.
  2. **Mutation round 1** (47 mutants, 15 controls): 43 killed.
     - Three survivors exposed test gaps and got new tests: `recheck_target_presence_only` (a target replaced under the same id between the phases), `supersede_any_state` (a consumed own review survives the supersede) and `sweep_any_project` (the foreign rows now expire first).
     - `origin_unfiltered` is equivalent: the table's CHECK admits only the two quick origins.
  3. **Round 2:** the three were killed; the baseline passed 180 tests.
  4. **Lead review.** A non-busy writer-start failure must not read as busy. The code was already right, but line 280 was uncovered. The new test is a coverage addition, and round 3 killed `begin_any_error_busy` (baseline 181).
  5. **Opus LOW-1.** The reviewer's three surviving mutants plus probes P2 and P5 became five mutants: `item_cap_exclusive`, `sweep_latest_first`, `supersede_expired_too`, `supersede_committed_before_cap` and `view_under_read`. RED was confirmed in round 4: all five survived while the replicas passed. Five tests or parametrizations were then added (baseline 186).
  6. **Opus re-check LOW-1.** The sweep test could not tell expiry order from id or insertion order. RED was confirmed in round 5: the new `sweep_by_id` and `sweep_unordered` mutants survived while `replica_room` passed. The test now inserts the later expiry first, with the smallest id, and both mutants plus `sweep_latest_first` are killed.
- **Verification (run):**
  - **Final full backend regression** (`bash /tmp/crf-c6-s2a-run-full.sh -s3a2-r3`, hermetic, on the final tests): 3896 passed, 10 skipped, exit 0, 588.47 s.
    - Coverage: 92.4440% all / 92.5573% `src`. The S3a-1 baseline was 92.3137% / 92.4271%.
    - Log: `/tmp/crf-c6-s2a-full-backend-20261202-s3a2-r3.log` (`363418a9754f9002…`).
    - Coverage JSON: `/tmp/crf-c6-s2a-full-coverage-20261202-s3a2-r3.json` (`142b543f8ea3ef6c…`).
    - Earlier full runs:
      - r1, before the post-review tests (`…20261202s3a2-r1.*`): 3890 passed (92.4313% / 92.5444%);
      - r2, before the re-check fixes (`…-s3a2-r2.*`, log `ea4f651509171017…`): 3896 passed with the same coverage as r3.
  - **Module coverage (r3, identical to r2).**
    - The preview service, the schema and the planner are at 100%.
    - The router is at 97.75%. Its missing lines 121, 122, 124, 201 and 268 are the same pre-existing lines as at S3a-1.
    - The capture service is at 99.43%, with the pre-existing lines 144 and 146.
  - **Focused and format.** The focused suites pass 186 tests; the 4 measurement tests are skipped by default. `ruff format --check` passed on the nine files; the project enables no ruff lint rules.
  - **Neighbours.** Right after GREEN, an intermediate run of the neighbouring design-baseline, comparison and quick-history suites passed 946 tests with 6 skipped.
  - **Mutation testing, final complete round** (before the re-check fixes).
    - 15 of 15 controls passed: the 186-test baseline, 68 tests for each of the 12 API replicas and 118 for each of the 2 planner replicas.
    - 52 of 53 mutants were killed, including all six added after review. Only the equivalent `origin_unfiltered` survived.
    - File: `/tmp/crf-c6-s3a2-mutants/mutants-20261203-final.txt` (`30c89cab82bd0022…`).
  - **Mutation round 5, on the re-check fixes** (the sweep, pin and far-timezone tests):
    - RED: `sweep_by_id` and `sweep_unordered` survived; `replica_room` passed (`mutants-20261203-r5-red.txt`, `fe0a07b09b955936…`).
    - GREEN: 3 of 3 controls passed (the 186-test baseline, `replica_room` and `replica_pin`). 6 of 6 mutants were killed: `sweep_by_id`, `sweep_unordered`, `sweep_latest_first`, `sweep_any_project`, `local_clock` and `expiry_601` (`mutants-20261203-r5-green.txt`, `3b6618a06817a20c…`).
- **D14 measurement.** Opt-in `CRF_C6_S3A_MEASURE=1`, one synthetic run on WSL (Python 3.10.21) against a file-backed WAL database with a 5 s busy timeout and synchronous=NORMAL.
  - Log: `/tmp/crf-c6-s3a2-measure-20261203.log` (`78b536605a11880a…`).
  - The run (01:54) measured the final product code. The only later service edits changed the docstring; every other product file was last modified before the run.
  - No threshold applies, and no scenario raised STOP (a hold or wait of 5 s or more).

| Scenario | Design | Read phase | View | Writer (upper bound on hold) | Total | Competing-writer max wait | Heap peak | DTO |
|---|---|---|---|---|---|---|---|---|
| Near-max bytes | 33,488,899 B, 8 rows | 2.548 s | 0.495 s | 0.035 s | 3.088 s | 0.056 s | 503.4 MiB | 2,355 B |
| Near-max rows | 49,900 rows, 14,298,753 B | 6.676 s | 3.246 s | 0.008 s | 9.943 s | 0.089 s | 329.6 MiB | 2,363 B |
| Near-max rows, 19,000 relabels | 49,900 rows | 6.527 s | 5.120 s | 0.008 s | 11.666 s | 0.076 s | 343.7 MiB | 7,851,103 B (19,001 changes) |
| 5000 retirable proposals | 8 rows | 0.023 s | 0.001 s | 0.013 s | 0.052 s | 0.019 s | 1.2 MiB | 1,992 B |

- **D14 notes.**
  - Peak process RSS reached 688,604 KiB. The relabel DTO stays under the 8 MiB cap.
  - O-5: `make_captured_record` re-parses the designs for C3. That costs 2.81–2.87 s of the view at 49,900 rows. Reusing the parsed payloads is optional future work, since no threshold applies.
- **Security pass (lead, 2026-12-03): no findings.**
  - The route is admin-only. The scope authenticates before any path or body validation, and both phases reauthorize the current administrator and the project.
  - Input is closed: an empty body, no query keys, a path of at most 64 characters and the 64 KiB cap. A nonhex reference never reaches SQL.
  - The token is 256-bit (`secrets.token_hex(32)`). It is returned once, after a confirmed COMMIT, and stored only as its SHA-256. Logs carry IDs and the exception type only.
  - The service builds SQL only through SQLAlchemy Core with bound values.
  - Resource use is bounded by the heavy slot (one per process), the item and byte caps, the 5000-proposal cap and the 100-live-review cap.
- **Opus delta review (`s3a2-delta-review`, advisory).** No CRITICAL or HIGH findings. There were one design-level MEDIUM, two LOW items, one pre-existing LOW, six optional improvements and four doc points.
  - **Probes P1–P7** were run by the reviewer in a private copy and not rerun by the lead.
    - P4 showed read-phase coherence on file-backed WAL: a rename committed just before the capture, or just before the revision read, gives 409 stale.
    - P7 showed that large non-proposal Agent histories do not inflate the proposal scan (1.7 ms against 1.5 ms over about 100 MB).
  - **Fixed:**
    - LOW-1 (test gaps: three mutants plus P2 and P5), with the five tests above;
    - LOW-2 and D1: the no-store sentence now covers successes and coded refusals only. Probe P1 showed that the generic 500 carries no Cache-Control and no data;
    - D4: the matrix row for the target-side 413 `SNAPSHOT_LIMIT_EXCEEDED`.
  - **Recorded as design deltas rather than design.md edits:** D2 (one live review) and D3 (the diff after rollback).
  - **Adopted:**
    - O5: the harness docstring now calls `writer_s` an upper bound on the hold and `large_dumps` a lower bound;
    - O6: the far-timezone check uses 590 s, while the pin test still pins exactly 600 s.
  - **Declined:**
    - O1 (pre-check the review cap in the read phase): a project at 100 live reviews is rare, and the writer must recheck anyway;
    - O2 (the advisory's extra parse): it belongs to the optional O-5 work;
    - O3 (the private `comparison._limit_error()` call): a deliberate reuse of the C3 error;
    - O4 (type-guard the descriptor values): the descriptor is a module constant bound in the digest, so other types cannot occur.
  - **Not fixed (pre-existing):** `_path_project_id` accepts `int()` spellings such as "+11", "1_1" or fullwidth digits. It is identical to HEAD and shared with `archive_scope`, and authorization is unaffected.
  - **Handed to S3b:** receipts, not review rows, for replay and unknown-outcome lookup; the target origin read from the pinned target; the same SQLite-time live predicate.
- **Opus re-check (same agent, advisory).** No CRITICAL, HIGH or MEDIUM findings.
  - In fresh private copies, each earlier gap (m1, m2, m3, m7, P2 and P5) is killed only by its intended test.
  - The new tests passed on the unmodified code three times in a row, once in reverse order, and each alone.
  - It found 3 LOW items; the lead verified each against the code:
    - **LOW-1 fixed:** the sweep test now separates expiry order from id and insertion order (history item 6).
    - **LOW-2 fixed:** the host wall clock steps back (the reviewer saw negative pytest durations).
      - The far-timezone release bound is now +610 s, mirroring +590 s. The pin test allows 5 s of skew around its bracket.
      - The exact 600 s stays pinned by the row equality, and `local_clock` and `expiry_601` are still killed.
    - **LOW-3 fixed:** contract 8 and the decision text below no longer say proposals are deleted "only by project purge".
      - Rows also vanish as FK side effects of deleting an unplaced field definition (`agent_operation.definition_id` cascades), or of deleting the user who issued the credential or approved the proposal.
      - None of these is an operator remedy, so the lockout conclusion stands.
  - **Optional, declined:** (a) route tests for the stored target's 409/413. They pass through the codec's own tested refusals exactly like the covered 422.
  - **Recorded only:** (b) the app-level ValueError handler would also skip no-store, but no plain ValueError is reachable in the preview path.
  - **Not independently re-reviewed:** this last delta.
    - The LOW-1 test and the +610 s bound are the reviewer's probe-verified fixes.
    - The 5 s bracket skew and the contract wording follow its suggestions.
    - The lead mutation-verified all of them (round 5).
- **Not verified:**
  - real production or legacy databases, SQLite below 3.45.1, and Windows or the packaged desktop build;
  - multi-process deployment: the heavy slot is per process, and races were probed only with second connections;
  - D14 beyond one synthetic run;
  - any S3b apply, receipt or UI code; nothing consumes a review yet.
- **Handoffs to S3b:**
  - from S3a-1: O-1, O-8, `OR ABORT` on all apply DML (LOW-3), the ID-space recheck under the lock, the `AgentOperation` pointer refusal and the post-insert half of `validate_id_map`;
  - from S3a-2: receipts for replay and lookup, the target origin from the pinned target, the same live predicate, and busy converted at the apply writer (contract 12);
  - the maximum-scale measurement with 5000 retirable proposals before restore acceptance (`design.md:32`).
- **Open human decision (blocks S3b planning): the >5000 retirable-proposal lockout.**
  - In practice the set only grows:
    - `design.md:58` includes expired proposals and refuses above 5000;
    - an expired proposal can be neither decided nor applied (410), so no product path retires it;
    - rows disappear only as foreign-key side effects: project purge, deleting the proposal's unplaced field definition, or deleting the user who issued its credential or approved it. None of these is an operator remedy (re-check LOW-3 corrected the earlier "purge only" wording).
  - One owner-issued read_write credential can add 60 proposals a minute in production, and a project may hold 20 credentials. Past 5000, the project can never be previewed or restored. The only remedies today are database surgery or purge.
  - Options:
    - an audited, bounded retirement of long-expired proposals before restore. The rows stay, and they are rejected with audit events like the restore retirement (`design.md:75`);
    - a higher cap;
    - accept it as a known limitation for S4 operator text.
  - Lead recommendation: the first option, designed in S3b planning. It keeps the PRD rule that old content cannot revive proposals, deletes nothing, and keeps `request_id` replay rows.
- **Lead decision (2026-12-03, under the delegation):** S3a-2 is accepted, which completes S3a. S3b planning waits for the human's lockout decision. Nothing has been committed.
- **Human decision (2026-12-03, AskUserQuestion):** the human chose the first option, 恢复前分批作废过期提案（推荐）.
  - An administrator-only, bounded, audited step rejects long-expired proposals before restore. Rows stay, and `request_id` replay is unaffected.
  - S3b planning designs it. That includes amending `design.md:58` ("never … retire a subset" binds the restore itself, not this separate step), a §16 audit reason, and a margin for the Agent module's local-time expiry clock.
  - S3b planning is next.

## Board

- [x] Opus advisory approach review of this draft; dispositions recorded; lead decision (S3a-1 GO).
- [x] S3a-1: RED, then GREEN, focused/full regression with coverage, diff/security review, Opus delta review, acceptance (2026-12-03; see "S3a-1 Progress").
- [x] S3a-2: RED, then GREEN, focused/full regression with coverage, contract/docs, measurement, diff/security review, Opus delta review and re-check, acceptance (2026-12-03; see "S3a-2 Progress").
- [x] Human decision on the >5000 retirable-proposal lockout: audited, bounded retirement of long-expired proposals before restore (2026-12-03; designed in S3b planning).
- [ ] Task records (task.json, post-s1b-continuation.md, session.log) synchronized at each acceptance.
