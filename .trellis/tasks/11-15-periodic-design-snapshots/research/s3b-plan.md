# C6 S3b Plan — Restore Apply, Expired-Proposal Retirement, Outcome Lookup

> Status: Opus approach review returned 2026-12-03 (advisory): GO-with-changes for S3b-1, no BLOCKER. Dispositions are recorded below; lead decision: S3b-1 GO with D1 as amended. Lead: main session, sole writer, in `/home/decade/crf-editor-c6-s1a` on `task/periodic-design-snapshots`. Authority: the human's standing delegation (2026-12-01/02: the lead decides routine approach questions, Opus reviews are advisory, risky choices return to the human) and the 2026-12-03 decision for an audited retirement of long-expired proposals. No commit, merge, deployment, real data, threshold, PRD or AC change.

## Inputs (anchors verified by the lead)

- **Design.** `design.md` §5 steps 1–8 (lines 60–77), the S3a/S3b gate (line 83), the F2 stop rules (lines 28–32: any C6 writer hold or competing-probe wait of 5 s or more stops acceptance and returns to the human; S3b repeats the maximum-scale measurements with 5000 retirable proposals), the receipt list and lookup (line 52), and the review binding (line 58). `implement.md:30` (S3b row) and `:60` (G4).
- **Existing primitives:**
  - admission: `project_history_removal(project_id)` (exclusive) and `c6_heavy_slot()` (`design_baseline_state_service.py:52/65`);
  - identity: `rotate_project_design_identity(session, project_id)` (`design_revision_service.py:85`), which mints a fresh incarnation and advances the revision. The caller owns review, graph, lease and commit;
  - receipt: `DesignRestoreRequest` (`models/design_quick.py:129-159`). It is unique on (project, actor, request_id) and has 32-hex ids, a target origin CHECK, `retired_proposals` 0..5000, `receipt_json` ≤ 4096 B, the input/target/protection hashes, `resulting_revision` and `actor_username`. It is immutable through `design_quick_state_service._receipt_guards`;
  - history: `DesignQuickSnapshot`, whose origin CHECK admits `restore_protection`, the per-project monotonic `design_quick_status.last_capture_seq`, the codec `encode_quick_design`/`decode_quick_design`, and `capture_project_design`;
  - planner (S3a-1): `build_restore_plan` (needs an open read transaction), `validate_id_map` (the pre-insert half), `inverse_mapped_payload`, `logical_result_hash`, `APPLY_PHASES`, `PROPOSAL_RETIREMENT` and the parking plan;
  - preview (S3a-2): `resolve_quick_target`, `retirable_proposal_ids`, `proposal_set_digest`, the review row and the SQLite-time live predicate;
  - Agent:
    - `AgentOperation`:
      - `approval_state` is pending, approved or rejected; it also has `after_fingerprint`;
      - `definition_id` is an FK to `field_definition` with ON DELETE CASCADE;
      - `expires_at` is a naive local `datetime.now()+10 min`;
      - `created_at` is a SQLite UTC server default;
    - `AgentAuditEvent` allows a NULL actor and has `tool_name` ≤ 64 and `result_code` ≤ 32;
    - `decide_change` refuses a non-pending proposal with 409 `APPROVAL_REJECTED` before its expiry check, and shared apply refuses a rejected one the same way. A rejected proposal is therefore final regardless of the clock.

## Slices

1. **S3b-1 — Expired-proposal retirement** (the human's 2026-12-03 decision). It is small and independent. It removes the >5000 lockout before apply exists.
2. **S3b-2 — Apply engine.** This is the service only: design §5 steps 1–8 under one writer, with fault injection after every phase. It starts with a maximum-scale spike measurement, because the F2 stop is the largest risk.
3. **S3b-3 — Route, replay, receipt lookup and list, contract and docs, final measurement** with 5000 retirable proposals.

Each slice follows the S3a pattern: RED first, GREEN, focused and full regression with coverage, mutation probes, a lead diff and security review, an Opus delta review, then acceptance. README stays untouched until S4 (D13).

## Decisions

> D1 is amended in place. The approach-review dispositions (section below) amend D2–D9 and the S3b-2/3 test lists; where they conflict with the draft text they win, and they are folded into the D text when S3b-2 starts.

- **D1 Retirement step (S3b-1; amended by A-L1, A-L2, A-L3, A-L4, A-L7 and A-J).**
  - **Route.** `POST /api/admin/projects/{project_id}/quick-history/proposal-retirement`, with a closed empty body (`ClosedModel`, refused like the preview's) and no query keys (`_history_query(request, set())`). `BaselineRoute` treats the suffix as a control path, so the body cap is 64 KiB: one byte more is 413 `BASELINE_LIMIT_EXCEEDED` (A-L3). Every success and coded refusal is no-store.
  - **Admission.**
    - Preflight authentication, the preview's shape: read, then roll back.
    - Then the shared `project_history_access(project_id)` lease, with no heavy slot (A-L7, plus a lead refinement). `design.md:42` reserves the exclusive removal lease for apply and explicit deletion. As a result, captures (with their 30 s cooperative unit deadline), previews and reads never make this step busy; only an exclusive holder does.
    - Then `BEGIN IMMEDIATE`. Busy at the lease or at BEGIN is a write-free 409 `BASELINE_BUSY`. A non-busy writer-start failure is the coded 500 `PROPOSAL_RETIREMENT_FAILED`: nothing was written. (Reconciled at S3b-1 acceptance with the code, contract and test; the draft said "generic 500".)
    - Then reauthorize the current admin and the active project under the writer: 403/404, as for the preview.
  - **Set.** The S3a-2 retirement clauses (the SQL form of `PROPOSAL_RETIREMENT`) for the project, AND long-expired: `expires_at IS NULL OR expires_at <= cutoff`.
    - `cutoff = datetime.now() - 2 h`. This is the Agent module's own naive local clock: `agent_access_service.py:234` and `agent_shared_change_service.py:308` both treat NULL or `expires_at <= now` as expired.
    - The comparison is a typed Core column comparison, never a raw `text()` bind (A-J).
  - **Margin: 2 h (A-L2c).**
    - Rejection is terminal. Owner decide refuses a non-pending proposal before its expiry check (`agent_access_service.py:232-233`), and shared apply refuses a rejected one before its own (`agent_shared_change_service.py:305-306`). Owner decide is the only writer of `approval_state`, and only from pending (`:245`).
    - So the margin only has to exceed realistic clock corrections: DST is 1 h, NTP steps are seconds.
    - With 2 h, a proposal flood locks restore out for about 2 h 10 min rather than about a day.
    - A host time-zone change shifts the Agent module's own expiry decisions in the same direction, so the step adds no new disagreement.
    - `expires_at` stays the basis. The `created_at` alternative is withdrawn: same margin, more conversions.
  - **Batch.**
    - Select up to 5000 `(id, credential_id)` in id order, oldest first.
    - One set-based guarded `UPDATE … SET approval_state='rejected', updated_at=CURRENT_TIMESTAMP WHERE <project and set predicate> AND id <= :last_selected` must affect exactly the selected count. Otherwise it rolls back with 500 `PROPOSAL_RETIREMENT_FAILED` and no partial effect.
    - `updated_at` is set explicitly (A-L1), in the format of the ORM `onupdate=func.now()`.
    - Status, result, input, digests, `approved_by`, `approved_at`, `after_fingerprint` and `expires_at` stay unchanged.
  - **Audit.** One `AgentAuditEvent` per retired row, through one Core executemany:
    - the row's credential, project and operation ids;
    - `actor_user_id` NULL;
    - `tool_name` `shared_change.expired_retire`, `result_code` `rejected`;
    - `summary_json` `{"reason":"expired_retire","admin_id":…,"admin_username":…}`. These are scalars with no user FK, so deleting the administrator keeps the audit.
  - **No-op (A-L2a).** When nothing matches, the step issues no UPDATE or INSERT and still answers 200 with its counts.
  - **Effects.** No design write, revision or incarnation change; Agent fingerprints are unchanged. A live review becomes stale through its proposal-set digest (the S3a-2 recheck), so the operator order is retire, then preview, then apply.
  - **Response (A-L2b).** `{retired, remaining, proposal_count}`, all read under the same writer:
    - `retired`: 0..5000;
    - `remaining`: long-expired rows still matching after the batch;
    - `proposal_count`: the restore's retirement-set size, i.e. the S3a-2 set, unexpired rows included;
    - both counts go through `LIMIT 5001`, so 5001 reads "more than 5000".
    - Logs carry the project id, actor id and counts only.
  - **Failures.** A DBAPI failure, or an exception from COMMIT, is 500 `PROPOSAL_RETIREMENT_FAILED` ("not completed or not confirmed"). The step is monotone, so calling again resolves either case, and it needs no request id or receipt.
  - **Contract (A-L2d, A-L4).**
    - `design.md:58`'s "never … retire a subset" binds the restore itself. This is recorded as a design delta: the separate administrator step retires only long-expired proposals.
    - §16 gains the C6-only audit tool names: `shared_change.expired_retire` now, `shared_change.restore_retire` in S3b-2.
    - §16 discloses that owners and agents see a retired proposal as an ordinary rejection: owner decide says "该提案已被处理", agent apply says "提案已被属主驳回", both `APPROVAL_REJECTED`. S4 copy may clarify.
    - Owner DTOs and the Agent wire are unchanged.
- **D2 Apply route and request identity (S3b-3).**
  - **Route.** `POST /api/admin/projects/{project_id}/quick-history/{snapshot_id}/restore` with a closed body `{review_id: 32 hex, token: 64 hex, request_id: 32 hex}`, the 64 KiB cap and no-store.
  - **Input hash.** `input_hash` = SHA-256 over canonical `{project_id, snapshot_id, review_id, token_sha256}`. The token itself is never stored.
  - **Order.** Preflight, then the removal lease, then the slot, then `BEGIN IMMEDIATE` (busy gives a write-free 409), then reauthorize.
  - **Replay.** A receipt with the same (project, actor, request_id) returns the stored receipt if `input_hash` matches, else 409 `RESTORE_REQUEST_CONFLICT`. Replay never re-applies.
  - **Review.** Then look up the review by id, project, actor and `token_hash`:
    - missing, foreign, or another actor's review: 404 `RESTORE_REVIEW_NOT_FOUND`;
    - consumed or expired, under the same SQLite-time predicate: 409 `RESTORE_REVIEW_UNUSABLE`;
    - neither case ever applies.
- **D3 Plan preparation and recheck (S3b-2).**
  - **Read phase, outside the writer** (reusing the S3a-2 read shape). Capture current, decode the target, build the plan, encode the protection record and compute the ID map inputs.
  - **Under the writer:**
    - reread the schema inventory and require the review's contract digest;
    - require the revision tag (incarnation and counter), the owner, the target `(origin, content_hash)` and the proposal-id tuple to equal the review;
    - require the read-phase current hash to equal the review's `current_hash`.
  - **Why this suffices.** The 30 revision triggers fire on every design-table write, and the reread inventory proves they are installed byte-exactly. An unchanged revision therefore implies an unchanged graph. That makes the read-phase plan and protection authoritative for the locked state (§5.2: "plan preparation may happen outside the lock"). The authoritative reconstruction is the DML plus the in-lock recapture (D5).
  - **Open point.** Whether §5.4 "re-derive S/T/O … under the lock" needs a literal recomputation. It would roughly double the hold (D8).
- **D4 Protection (S3b-2).**
  - Insert one `restore_protection` snapshot under the writer, with `capture_seq = last_capture_seq + 1` (status row updated in the same transaction) and the reviewed current hash.
  - It is immutable, linked to the receipt only by scalar `protection_id`/`protection_hash`, and evicts nothing (no retention inside apply).
  - Space: preflight the database's free bytes against the encoded size, as S2a does, without eviction.
- **D5 Graph phases (S3b-2), following `design.md` §5.4–7:**
  - **ID map.** Allocate T ids under the writer in logical-key order above max(live same-table max id, max target key), within int64. Then run `validate_id_map` (pre-insert).
  - **Statements.** P1–P7 with Core statements only (`INSERT OR ABORT`, `UPDATE OR ABORT`, `DELETE`). Use no_autoflush, FKs ON, triggers ON, and no deferral.
  - **Inbound references.** Before each O non-leaf delete, count inbound references from the live `PRAGMA foreign_key_list` inventory. A nonzero count refuses with 500 `RESTORE_APPLY_INVALID`, so CASCADE/SET NULL never cleans up survivors.
  - **Agent pointers (step 5).** A foreign-project `agent_operation.definition_id` pointer into a removed definition refuses. Same-project pointers are set to NULL immediately before the definition removal.
  - **Retirement (step 6).** A guarded `UPDATE … SET approval_state='rejected'` over the reviewed ids must affect exactly the reviewed count, with one `shared_change.restore_retire` audit row per proposal.
  - **Verification (step 7).**
    - Recapture in the transaction. `inverse_mapped_payload` must reproduce the reviewed `logical_result_hash`.
    - Then the post-insert map half: unmapped final rows are exactly the reviewed survivors, and the map range equals the inserted rows.
    - Then `rotate_project_design_identity`.
  - **Outcome (step 8).** Consume the review: `UPDATE … SET consumed_at=CURRENT_TIMESTAMP WHERE id=? AND consumed_at IS NULL AND expires_at>CURRENT_TIMESTAMP` must change exactly one row. Insert the receipt (≤ 4096 B JSON) and COMMIT once.
  - **Failures:**
    - any refusal rolls everything back;
    - a DBAPI failure after BEGIN is 500 `RESTORE_APPLY_FAILED` with no receipt;
    - a COMMIT failure is an unknown outcome that only lookup resolves.
- **D6 Outcome lookup and list (S3b-3).**
  - `GET …/restore-requests/{request_id}` is actor-bound (the current admin's own request ids). It returns the immutable receipt, 404 `RESTORE_REQUEST_NOT_FOUND` when not committed, or 409 `BASELINE_BUSY` while the exclusive apply holds the lease.
  - `GET …/restore-requests` lists the project's receipts for current admins with the `design.md:52` fields and keyset pages.
  - Protection details link their receipt through the scalar ids.
- **D7 Error codes.** All are new unless noted, with fixed messages and no echoed values:
  - 404: `RESTORE_REVIEW_NOT_FOUND`, `RESTORE_REQUEST_NOT_FOUND`;
  - 409: `RESTORE_REVIEW_UNUSABLE`, `RESTORE_REQUEST_CONFLICT`, `RESTORE_REVIEW_STALE` (reused), `BASELINE_BUSY` (reused);
  - 413: `RESTORE_PROPOSAL_LIMIT_EXCEEDED` (reused; an apply recheck can still hit it);
  - 500: `RESTORE_APPLY_INVALID`, `RESTORE_APPLY_FAILED`, `RESTORE_MAP_INVALID` (reused), `RESTORE_SCHEMA_UNSUPPORTED` (reused).
- **D8 Measurement first (S3b-2 start).**
  - Before the engine is complete, build a hermetic, opt-in spike with the S3a measurement fixtures and the production pragmas. Measure the writer hold and a competing writer's wait for a near-maximum replacement (49,900 rows, every row rebound), with 5000 proposals. It covers recapture, about 100k statements with their revision-trigger executions, the protection insert and the receipt.
  - A hold or wait of 5 s or more is STOP. It returns the measured trade-off to the human before more code is built. Options would include a lower supported restore size, deferring the recapture proof, or a different hold budget, and none of them is applied automatically.
- **D9 FK inventory.** Rerun the S1a `PRAGMA foreign_key_list` enumeration in S3b-2. Private, non-schema FKs into the nine dependent design tables must equal the handled `agent_operation.definition_id` set. New drift fails.
- **D10 Out of scope.** UI (S4), README, retention cleanup inside apply, any change to S3a-2 preview behaviour except the shared helpers, Windows/desktop packaging, and production or real data.

### S3b-2 Execution Spec (folded 2026-12-03; supersedes D3, D5 and D8 where they conflict)

Sources: the approach-review dispositions below (A-H3, A-M1–M7, A-L1, A-L5, A-L6), the D8 results, the r2 advisory findings (M-2, M-3, M-4, LOW-6) and the human's 2026-12-03 decisions (`design.md` §5). S3b-2 is split into two accepted sub-slices.

- **S3b-2a: schema prerequisites.**
  - **Migration.** The lightweight migration in `database.py` adds five plain non-unique indexes, idempotently (`IF NOT EXISTS`), following the existing performance-index naming: `agent_operation(definition_id)`, `visit_form(form_id)`, `field(form_id)`, `field(codelist_id)`, `field(unit_id)`.
  - **Tests (RED first):**
    - a fresh `init_db()` and a rerun both have exactly these indexes, all non-unique and non-partial;
    - `read_schema_inventory` still accepts the schema, and its index DDL includes the four design-table indexes;
    - a preview pinned before the migration reads as stale afterwards (digest drift, a test-only check);
    - product copies carry the four design-table indexes and skip the agent one, with export baselines updated;
    - D9: `PRAGMA foreign_key_list` over every table. The private FKs into the nine dependent design tables equal `{agent_operation.definition_id}`, and new drift fails.
- **S3b-2b: apply engine service** (`design_restore_apply_service.py`; no route, which is S3b-3).
  1. **Read phase** (A-M1/A-H3).
     - Order: the caller holds the removal lease, then the slot, then a deferred `BEGIN`.
     - Inside it, in order:
       - reauthorize;
       - receipt replay by (project, actor, request_id). A hit skips all plan work;
       - review gate (A-M2). The lookup is by id, project, actor and `token_hash`, and `target_id` must equal the path id. A missing review is 404 `RESTORE_REVIEW_NOT_FOUND`; a consumed or expired one is 409 `RESTORE_REVIEW_UNUSABLE`;
       - compare the revision, owner (NULL included), target `(origin, content_hash)`, proposal digest and count, and the contract digest against the review. Any drift is 409 `RESTORE_REVIEW_STALE`;
       - capture, decode, `build_restore_plan`, then require `logical_result_hash == review.result_hash` (A-M6);
       - encode the protection record;
       - prepare the parking values, the changed S columns and the T rows.
  2. **Writer.**
     - `BEGIN IMMEDIATE` (busy gives a write-free 409).
     - Reauthorize, replay, then the review gate again.
     - Reread the inventory and require the reviewed contract digest. Recheck the revision, owner, target and proposal set.
     - In-lock protection capture: its `content_hash` must equal `review.current_hash`. This is the hash-bound reuse proof.
     - Insert the protection through `insert_quick_snapshot(…, "restore_protection")` (A-L6).
  3. **ID space and map** (M-2).
     - `_check_id_space` reruns under the lock: its 422 `RESTORE_PLAN_INVALID` is preserved.
     - Allocate T ids in logical-key order above max(live, target keys).
     - Then `validate_id_map`.
  4. **Inbound inventory** (M-4/A-M4/D9).
     - The live `PRAGMA foreign_key_list` gives the inbound FKs of each non-leaf.
     - P6: a foreign-project `agent_operation` pointer into an O definition refuses with 500 `RESTORE_APPLY_INVALID`. The check is set-based, one statement per FK.
  5. **Trigger suspension** (human decision; M-3).
     - Only after steps 2–4, drop exactly the 30 fixed triggers, without `IF EXISTS` (the inventory has just proved them byte-exact).
     - Then P1 park; P2 delete O leaves; P3 insert T non-leaves; P4 finalize S and the Project allowlist; P5 insert T leaves; step 5, detach same-project pointers with explicit `updated_at`; P7, the set-based inbound asserts and then the O non-leaf deletes.
     - All DML is Core with `OR ABORT`, FKs on, no deferral.
  6. **Retirement** (step 6). A guarded set UPDATE over the reviewed ids must affect exactly `review.proposal_count`. It writes one `shared_change.restore_retire` audit row each, sets `updated_at` explicitly (A-L1), and records the restore reason and request identity in `summary_json`.
  7. **Proof** (step 7).
     - Lean recapture (graph read, no codec encode).
     - Inverse map, then the logical hash must equal the reviewed hash.
     - Post-insert map checks: the unmapped final rows are exactly the survivors, and the map range equals the inserted rows.
     - Legacy CHECK values and annotations come from the shadow-validated plan.
  8. **Resume triggers.** Reinstall and check with `_check_triggers`, then `rotate_project_design_identity` (even for a no-op).
  9. **Outcome** (step 8 and A-M7).
     - Guarded review consumption (exactly one row).
     - A closed receipt schema of at most 4096 B.
     - One COMMIT.
     - Codes (A-M3): a failure before COMMIT is 500 `RESTORE_APPLY_FAILED`; a COMMIT exception is 500 `RESTORE_OUTCOME_UNKNOWN`. Refusals keep their coded status. Every path rolls back completely.
  - **Tests (RED first, on `init_db()` schemas)**, the S3b-2 list plus:
    - the four replay cases (A-H3);
    - per-table stale writes between the phases (A-M6);
    - role loss or recycle between the phases, re-added instances, legacy CHECK values and annotations, a protection snapshot as the source, administrator deletion and A→B→A (A-M5);
    - the detached-pointer list/detail/replay regressions, with the §16 restore-only exception;
    - fault injection after each phase, after the trigger drop, after the reinstall, on a `_check_triggers` mismatch and at COMMIT. Each asserts exact rollback and all 30 triggers installed;
    - two-connection races.
  - **Docs.** `design_revision_service.py:3`, contract §17 (suspension) and §16 (restore-only pointer exception plus audit names) change with the code.

## Tests (per slice; assertion points)

- **S3b-1 (amended with D1):**
  - **Gates.** Authorization comes before disclosure: anonymous and agent callers get 401, a non-admin owner 403. A missing or recycled project is 404. Every response is no-store.
  - **Request shape.** Only a closed empty body and no query keys are accepted (422 shapes). The 64 KiB control cap passes exactly 64 KiB and refuses one byte more with 413.
  - **Admission.**
    - An exclusive removal lease gives a write-free 409 `BASELINE_BUSY`.
    - A held heavy slot or a shared reader does not block.
    - Busy at `BEGIN IMMEDIATE` is a write-free 409.
    - A non-busy writer-start failure is the coded 500 `PROPOSAL_RETIREMENT_FAILED`, never 409.
    - The writer reauthorizes: an admin demoted, or a project recycled, between preflight and writer gives 403/404 with nothing written.
  - **Predicate and cutoff.**
    - Each column is checked. Another kind, a rejected or other state, a set `after_fingerprint`, or another project leaves the row untouched; a NULL expiry is retired.
    - The cutoff boundary uses a frozen clock: exactly the cutoff is retired, one microsecond later is not.
  - **Batch.**
    - 5001 matching rows retire the 5000 lowest ids with `remaining` 1, and a second call retires the last.
    - `proposal_count` includes unexpired live proposals.
    - Both counts cap at 5001.
  - **Exact effects.** Only `approval_state` and `updated_at` change; every other column stays. There is one audit row per retired proposal, with exact fields.
  - **No-op.** It writes nothing: no UPDATE or INSERT statement runs, and the rows stay byte-identical.
  - **Faults mid-batch roll everything back.** A guarded-count mismatch, an audit-insert failure and a COMMIT failure each give 500 `PROPOSAL_RETIREMENT_FAILED`, with no retired row and no audit row.
  - **Isolation from design state.** Revision, design hash, fingerprint and quick history are unchanged. A pinned review's proposal digest no longer matches afterwards.
  - **Terminal rejection.** Owner decide and agent apply on a retired proposal give 409 `APPROVAL_REJECTED`, even with their clock moved back before the expiry.
  - **Logs.** They carry ids and counts only.
- **S3b-2 (`design.md:83`):**
  - every recheck drift (owner NULL included, target, revision, proposal set, contract digest, review consumed or expired);
  - protection equal to current and immutable;
  - the ID map and its exhaustion;
  - parking for scalar and tuple swaps, including decode-only option swaps;
  - nullable definition parking and visit-form rebinding;
  - inbound-reference refusals; foreign Agent pointer refusal and same-project detach;
  - exact retirement with audit rows;
  - inverse-map and logical-sort recapture equality; forged-map refusals;
  - rotate+advance even for a no-op graph;
  - review consumption; receipt fields and size;
  - fault injection after each phase and at COMMIT, with an exact rollback (graph, protection, private rows, receipt, review, status seq);
  - no file calls and no retention cleanup;
  - real two-connection races (writer busy, preview during apply, apply during preview).
- **S3b-3:**
  - route gates and closed schemas;
  - replay of a committed request; input-hash conflict; no automatic re-apply after an unknown outcome;
  - actor-bound lookup and list fields; busy during apply;
  - old-browser guards: the frozen seeds refuse after restore, and core editors reach `TARGET_CHANGED` (RWG §17 integration);
  - the final measurement with 5000 proposals at maximum scale.

## Risks

- **R1 (highest): the maximum-scale writer hold.** In S3a D14, current capture took about 2 s at 49,900 rows. In-lock recapture costs about the same, plus about 100k DML statements, each firing a revision trigger. A ≥ 5 s STOP is plausible, so D8 runs first.
- **R2: retirement semantics.** The local-time expiry clock and the margin choice (2 h, D1). No product path moves a proposal out of `rejected`: owner decide refuses non-pending proposals and shared apply refuses rejected ones, both before their expiry checks.
- **R3: Agent pointers.** The foreign-project definition-pointer refusal can block a restore. It is surfaced as 500 `RESTORE_APPLY_INVALID` without values.
- **R4: unknown outcomes.** A COMMIT failure leaves the outcome unknown. Only lookup resolves it, and the UI (S4) must never auto-retry.

## S3b Approach Review — Dispositions (2026-12-03)

**Review.** Opus `s3b-approach-review` (advisory, read-only) returned GO-with-changes for S3b-1 and no BLOCKER. Its probes are in `/tmp/crf-c6-s3b-review/`, retained. An addendum raised part of MEDIUM-1 to HIGH-3 and added probe J. The lead verified every cited anchor before deciding.

| ID | Finding (lead-verified) | Disposition |
| --- | --- | --- |
| A-H1 | **Unrepresentative fixtures.** `make_quick_db` uses `create_all` plus the initializers (`tests/quick_capture_helpers.py:119-128`). It therefore lacks the five migration-only order_index unique scopes (`database.py:260-276`) and the performance FK indexes (`database.py:837-849`). D8/S3b-3 shapes built on it are unrepresentative. | **Adopt; D8 is rewritten below.** Use `init_db()` schemas, as `test_design_restore_plan.py:41-46` does, with shapes (a)–(e), per-phase timers, WAL size and RSS. |
| A-H2 | **Cost is in unindexed FK child scans.** The unindexed children are `agent_operation.definition_id`, `visit_form.form_id` (not leading), and `field.form_id`, `codelist_id` and `unit_id`. Probes B–D: 0.78–5.72 ms per definition delete, 1.28 ms per form delete, 0.75–1.31 ms per option insert; triggers cost about 1 s per 100k statements. Separately, "defer recapture" contradicts `design.md:76`, whose step 7 recaptures inside the transaction. | **Adopt; D8.** Measure with and without the five child-column indexes. The index option goes to the human only together with the numbers, because it is a schema migration. Index DDL is part of the restore inventory (`design_restore_plan.py:241-259`), so `visit_form`/`field` indexes change the contract digest and make live reviews stale; `agent_operation` is outside the inventory. A lean in-lock recapture (graph read plus logical hash, no codec encode) replaces "defer recapture". |
| A-H3 | **A replay can be told "not applied".** The S3a-2 read shape (`design_restore_preview_service.py:177-192`) resolves the target (404) and counts proposals (413) before any receipt check. After a commit the review is consumed, so `snapshot_pin` (`design_quick_state_service.py:30-35`) no longer protects the target. Explicit DELETE or retention (`design_quick_retention.py:82-88`) can then remove it. The replay would get a permanent definite 4xx, which `design.md:42` defines as "not applied". | **Adopt in the S3b-2 service, not S3b-3; amends D2/D3.** Look up the receipt by (project, actor, request_id) right after authorize in the read phase, before the target, proposals, decode or capture. On a hit, skip all plan work and go to the writer. The writer reruns authorize, then replay, then the review gate, and returns the receipt (or 409 `RESTORE_REQUEST_CONFLICT`). Tests: a replay returns the stored receipt, never 404 or 413, in four cases: after an explicit DELETE of the target, after retention eviction, after the protection payload is deleted, and with more than 5000 retirable proposals. |
| A-M1 | **Read-phase order.** | **Adopt; D2/D3.** Preflight, then removal lease, then slot, then a deferred `BEGIN` read phase. Inside it, in order: reauthorize, receipt replay (A-H3), review gate, then the revision/owner/proposal/target comparison; only after that capture, plan and encode. The writer reruns the cheap checks. Replay and the receipt insert move into S3b-2. |
| A-M2 | **Review binding.** | **Adopt; D2/D3.** `review.target_id` must equal the path `snapshot_id`, else 404 `RESTORE_REVIEW_NOT_FOUND`. The target origin comes from the pinned row. Compare `proposal_digest` and `proposal_count`; the review stores no tuple, so the draft's "proposal-id tuple" is corrected. |
| A-M3 | **Outcome codes.** | **Adopt; D5/D7.** 500 `RESTORE_OUTCOME_UNKNOWN` when COMMIT itself raises (`design.md:42`); 500 `RESTORE_APPLY_FAILED` for failures before the commit. |
| A-M4 | **Per-row inbound counts.** They cost rows × FKs. | **Adopt; D5.** Set-based inbound-reference and pointer checks: one statement per inbound FK, using `json_each` over the obsolete ids or one `IN` subquery. |
| A-M5 | **Test gaps.** | **Adopt; S3b-2/3 tests, all on `init_db()` schemas:**<br>- an O-1 property test;<br>- role loss or recycle between phases;<br>- re-added instances;<br>- legacy CHECK values and annotations through apply;<br>- a `restore_protection` snapshot as the source;<br>- administrator deletion, and A→B→A;<br>- detached-pointer regressions for list, detail and replay. The owner detail builds `definition_id` raw (`routers/agent_access.py:319`), against `AgentChangeProposalDetail.definition_id: int` (`schemas/agent_access.py:55`), while the list uses `or 0` (`:276`). The fix ships with the §16 restore-only exception;<br>- a drain measurement. |
| A-M6 | **Is D3 sufficient?** | **Adopt.** D3 is recorded as a design delta: an unchanged revision implies an unchanged graph, because the reread inventory proves the 30 triggers byte-exact. The §5.4 "re-derive under the lock" is met by the in-lock rechecks plus the recapture proof. Also add per-table stale tests between the read phase and the writer (a write to each of the ten tables gives 409), and an early read-phase check `plan.logical_result_hash == review.result_hash`. The optional non-BINARY collation guard is declined for now. Column collations would need DDL parsing, and the shadow replay plus the recapture hash already fail closed (a refusal, not corruption). Revisit if S3b-2 adds SQL value predicates. |
| A-M7 | **Receipt and list.** | **Adopt; D6.** A closed, bounded `receipt_json` schema with a maximum-size test. The list is ordered by receipt id descending, which is commit order. That equals `design.md:52`'s protection-sequence order while the protection exists, and stays defined after it is deleted (a recorded delta). Naming follows `design.md:52`: `GET …/quick-history/restores` and `…/restores/{request_id}`. The draft's `/restore-requests` is withdrawn. |
| A-L1 | **`updated_at`.** | **Adopt; D1, and D5 for the restore retirement.** Set it explicitly. |
| A-L2 | **Five retirement details:** (a) no-op writes; (b) the meaning of `remaining`, plus a total; (c) the "never revives" wording and the margin; (d) the `design.md:58` amendment; (e) the cutoff binding. | **Adopt all; D1.**<br>(a) Nothing matching writes nothing.<br>(b) 5001 reads ">5000", and `proposal_count` reports the restore set.<br>(c) The claim narrows to "no product path moves a proposal out of `rejected`", with a 2 h margin.<br>(d) Recorded as a design delta.<br>(e) A typed Core comparison (see also A-J). |
| A-L3 | **Control cap for the new POSTs.** | **Adopt; D1/D2.** The `BaselineRoute` control suffixes cover the retirement path (S3b-1) and the apply path (S3b-2/3), each with a 64 KiB + 1 test. |
| A-L4 | **Agent and owner wording.** | **Adopt; the D1 contract.** §16 discloses that a retired proposal reads as an ordinary rejection. No wire change. |
| A-L5 | **Hex validation.** | **Adopt; D2.** Lowercase hex by schema pattern: 32 characters for `review_id` and `request_id`, 64 for `token`. |
| A-L6 | **Protection write.** | **Adopt; D4.** Use `insert_quick_snapshot(…, "restore_protection")` (`design_quick_storage_service.py:52`). Its `snapshot_advance` trigger moves `last_capture_seq`, so there is no separate status UPDATE. `protection_hash` is the canonical content hash. The space preflight allows for WAL growth. |
| A-L7 | **Retirement admission.** | **Adopt, with a lead refinement; D1.** No heavy slot. The step also uses the shared lease instead of the draft's exclusive one. Measure one 5000-row retirement hold. |
| A-J | **Probe J: the raw-bind boundary.** A raw `text()` bind of a whole-second datetime stores `…10:00:00`, while the ORM stores `…10:00:00.000000`, so `expires_at <= :cutoff` missed the equal boundary. | **Adopt; D1.** Typed Core column comparisons, for the cutoff and in the boundary tests. |
| A-W | **D8 wording.** "Every row rebound" cannot be built for the five non-leaf tables under the plan's rebound definition (`design_restore_plan.py:290-312`). | **Adopt; D8.** The worst legal cases are a disjoint T+O replacement and all-S swaps. |

**How these amend the plan.** The dispositions amend D2–D9 and the S3b-2/3 test lists. Where they conflict with the draft text, they win, and they are folded into the D text when S3b-2 starts. D1 is amended in place.

**Answers recorded.**
- D3 is sound once recorded as a delta (A-M6).
- D1 keeps `expires_at`.
- D8 floor (the reviewer's advisory estimate, still to be measured): about 2.4–3.1 s with the indexes and the lean recapture, and about 3.8–4.5 s with a full capture. Without the indexes, STOP.
- D9: the reviewer found that of the 11 inbound FKs, the only private one is `agent_operation.definition_id`. S3b-2 reruns the enumeration.
- The micro-spike runs right after S3b-1, and S3b-1's tests inject faults mid-batch.

**D8 (rewritten; replaces the draft text).**
- **When and where.** Right after S3b-1 acceptance, as a hermetic opt-in micro-spike on `init_db()` schemas.
- **Shapes:**
  - (a) a disjoint T+O replacement near 49.9k rows, with 5000 proposals pointing at obsolete definitions, multi-KB `result_json`, and other projects' rows present;
  - (b) many obsolete forms, with a large global `visit_form` and legacy `field`;
  - (c) option inserts and parks on a widely used codelist;
  - (d) all-survivor tuple swaps;
  - (e) a no-op restore.
- **Measurements per shape:**
  - per-phase writer timers: inventory, rechecks, protection, ID map, P1–P7, pointer detach, retirement, lean recapture, rotate, receipt, COMMIT;
  - a competing writer's wait;
  - WAL size and RSS;
  - each with and without the five child-column indexes.
- **STOP rule.** A hold or wait of 5 s or more is STOP. It returns the measured trade-off to the human: indexes as a schema migration, a lower supported size, or a different hold budget. Nothing is applied automatically.

**D8 spike method (lead, 2026-12-03, fixed before the first run).**
- **Where.** A throwaway copy of `backend/` under `/tmp/crf-c6-d8-spike/` (no `*.db`, `.env*`, caches or config), with an env-gated module `tests/test_d8_apply_spike.py` (`CRF_C6_D8_SPIKE=1`), so the backend conftest isolation applies. Nothing is added to the worktree. S3b-2 implements and tests the real engine; S3b-3 remeasures it.
- **Database.** One file-backed WAL database per run, built by `database.init_db()` (as `plan_engine` does), with the production pragmas (busy 5000 ms, WAL, `synchronous=NORMAL`, foreign keys on). Seeding runs with the design triggers dropped, then reinstalls them, as startup does. The indexed variant adds `agent_operation(definition_id)`, `visit_form(form_id)`, `field(form_id)`, `field(codelist_id)` and `field(unit_id)`.
- **Prototype apply.** The real `build_restore_plan` output drives generic raw-SQL DML inside one `BEGIN IMMEDIATE`, in `APPLY_PHASES` order:
  - park (distinct values derived from `_parking_value`);
  - delete O leaves;
  - insert T non-leaves under a fresh map that passes `validate_id_map`;
  - finalize changed S rows and the project row;
  - insert T leaves;
  - detach `agent_operation.definition_id` from O definitions;
  - delete O non-leaves, `field_definition` first.

  Then come retirement of the reviewed set (≤ 5000, with audit rows), a lean recapture, rotate, receipt and COMMIT. The lean recapture is the graph capture plus the inverse map, and its `logical_result_hash` must equal the plan's: this is the prototype's self-check. The read phase (capture, plan, protection encode) is timed separately, outside the writer.
- **Shapes** (project 11 is restored; project 12 carries a similar background design and 5000 Agent rows in every shape; project-11 proposals carry 4 KB `result_json`):
  - (a) a near-50k current design replaced by the same content under disjoint ids (every row O or T; the planner parks colliding O non-leaf uniques), with 5000 proposals pointing at O definitions;
  - (b) about 3000 obsolete forms with their leaves, against large global `visit_form` and legacy `field` tables;
  - (c) one codelist used by about 10k definitions and legacy fields: its options reversed (parks) plus about 2000 inserted;
  - (d) the near-50k design with every ordered scope reversed (all S, parked and finalized);
  - (e) a no-op (target equals current).
- **Per run:** read-phase timers; writer timers for inventory, rechecks, protection, ID map, each phase, retirement, lean recapture, rotate, receipt and COMMIT; the total writer hold; `_WriterProbe`'s longest wait and its errors; WAL bytes; RSS. Results are `C6_D8_RESULT=` lines kept in `/tmp/crf-c6-d8-spike/`.
- **Decision.** Any hold or wait of 5 s or more, in either variant, is STOP and goes to the human with both variants' numbers. A pass only without the indexes still needs no migration. A pass that needs the indexes is the human's schema-migration choice.

**Lead decision.** S3b-1 GO with D1 as amended. S3b-2 starts with the D8 micro-spike, after its D text absorbs these dispositions.

## S3b-1 Progress (2026-12-03)

**Result: accepted by the lead.** The step is implemented as D1 (amended) and contract §18 "C6 S3b-1 Expired-Proposal Retirement".

- **Code.**
  - New `services/design_proposal_retirement_service.py`, the route `POST /api/admin/projects/{project_id}/quick-history/proposal-retirement`, and the DTOs `ProposalRetirementRequest`/`ProposalRetirementResponse`.
  - The router's control suffixes moved into `CONTROL_REFUSALS`, and `restore_preview_scope` became the shared `control_scope`.
  - The preview service exposes `retirement_clauses()` and `begin_writer(session, busy)` in place of their private forms.
- **TDD.** RED was the missing module at collection. GREEN: 41 cases in `test_design_proposal_retirement_api.py`.
- **Regressions.**
  - Neighbour suites: 549 passed.
  - Full backend r1, r2 and r3 (r3 after the review-driven test tightening): 3937 passed, 11 skipped, exit 0 each; r3 took 628.99 s.
  - Coverage 92.4885% all / 92.6018% src, above the S3a-2 baseline of 92.4440% / 92.5573%. The new service, the preview service and the DTO module are at 100%. The router's uncovered lines 136, 137, 139, 216 and 283 predate S3b-1.
- **F2 timing** (opt-in, synthetic, file-backed WAL). A 5000-row retirement held the writer for about 0.136 s, and a competing writer waited at most 0.111 s over 11 samples. No STOP (the gate is 5 s).
- **Mutation probes** (temp harness `/tmp/crf-c6-s3b1-mutants/`, `S3B1_MUTANT`):
  - r0: `guard_removed` survived the first guard-fault data, because the fabricated id 10**6 hit the audit foreign key and produced the same 500. The fault test now uses a real live row and asserts each exact ERROR line.
  - r1: 41 of 42 caught.
  - r2, after the Opus delta review: five new mutants (one credential for every audit row, a Python-side local or UTC `updated_at`, COMMIT before the counts, COMMIT on a no-op) survived the then-current tests and are caught after tightening. The complete round catches 46 of 47.
  - The one survivor, `updated_at_omitted`, is equivalent: the column's `onupdate=func.now()` renders the same `CURRENT_TIMESTAMP`.
- **Lead diff and security review.**
  - Preflight authentication, then reauthorization under the writer; a closed body and query; typed binds only; logs carry ids and counts only.
  - The audit row's administrator username has no reader in `backend/src`, and exports strip the table.
  - The lead corrected the contract's auth-order row. FastAPI decodes JSON (`fastapi/routing.py:233-249`) before it resolves dependencies (`:269`), so the body cap and invalid JSON may precede auth, as in S1b/S3a.
- **Opus delta review** (advisory, static only): no CRITICAL, HIGH or MEDIUM. Adopted after verification:
  - LOW-1, a per-row audit credential test; LOW-2, a raw `updated_at` text test;
  - LOW-3 wording: the count caps in `backend/.claude/CLAUDE.md`, contract rule 6 (an in-flight preview versus a pinned review), rule 7 (the ERROR line content), and D1's "generic 500" reconciled to the coded 500;
  - optional: both counts before the one COMMIT and no COMMIT on a no-op; a `design.md:58` pointer to the human's 2026-12-03 decision; this writer added to S3a rule 12.
- The approach reviewer later confirmed it has no objection to the two lead refinements: the shared lease without the heavy slot, and the 2 h margin.
- **Temp artifacts** awaiting the human's cleanup decision: `/tmp/crf-c6-s3b1-mutants/`, `/tmp/crf-c6-s3b1-measure-20261203.log`, `/tmp/crf-c6-s2a-full-*-s3b1-r1*`, `-r2*`, `-r3*`, and the approach reviewer's `/tmp/crf-c6-s3b-review/`.

## D8 Results (2026-12-03)

**Result: STOP, on reachable shapes.** The numbers go to the human; nothing is applied. S3b-2 RED waits for the human's decisions.

- **r1** (`run-matrix-r1.log`, test backup `test_d8_apply_spike.r1.py`) is an upper bound only. The reviewer's HIGH-1, verified by the lead: shapes (a)–(d) exceed the C3 preview caps (`design_comparison_service.py:21-22`). The preview runs C3 before `_publish` (`design_restore_preview_service.py:378-385`), so such restores can never be pinned or applied.
- **r2** (`run-matrix-r2.log`: 22 passed, 7 deselected, 786.57 s) is decisive.
  - It adds the review's required in-lock work:
    - authorization and rechecks;
    - inventory plus contract digest;
    - the protection capture under the lock, with hash equality (`design.md:65`);
    - the protection insert;
    - `validate_id_map`;
    - P6 foreign-pointer refusal;
    - P7 inbound asserts before each delete (the 11 inbound FKs);
    - retirement with audit rows;
    - lean recapture with its logical-hash self-check;
    - rotate and receipt.
  - The database file pages are evicted before the writer starts (cold cache), and each shape records its C3 reachability.
  - Calibration against the 8 MiB byte cap gave `REPLACED=4400` and `KEPT_B2=1500`.
  - Variant `suspend` = the five indexes plus design triggers dropped inside the restore transaction, then reinstalled and checked with `_check_triggers` before rotate.
- **Shapes** (49.9k rows; e_heavy and d2_heavy pad to a 28.9 MiB design):
  - d2: renumber every ordered scope.
  - c: hot codelist reversed plus 2000 inserted options.
  - c2: hot codelist, 4000 options renumbered; about 10k definitions and 4000 legacy fields use it.
  - a2: 4400 definitions re-keyed.
  - b2: 1800 forms removed.
  - 5000 proposals with 4 KB `result_json` in every shape.

| Shape | C3 items / bytes / reachable | plain | indexed | suspend |
|---|---|---|---|---|
| e (no-op) | 0 / 18576 / yes | 2.31 | 2.24 | 2.41 |
| d2 | 0 / 18576 / yes | **19.51** | 3.42 | 2.53 |
| c | refused (`COMPARISON_LIMIT_EXCEEDED`) / no | **31.64** | **30.07** | 2.17 |
| c2 | 0 / 18576 / yes | **79.99** | **74.98** | 2.13 |
| a2 | 13200 / 8025981 / yes | **43.09** | 2.56 | 2.51 |
| b2 | 13840 / 8241054 / yes | **5.14** | 2.31 | 2.10 |
| e_heavy | 0 / 18576 / yes | — | 3.02 | 3.02 |
| d2_heavy | 0 / 18576 / yes | — | 4.15 | 3.14 |

Values are the writer hold in seconds. Bold means the hold or the probe wait reached 5 s or more. The competing writer's longest wait tracks the hold; it is capped at 30 s, and failures are recorded as `OperationalError` at about 30–31 s. WAL ranges from 23.6 to 62.9 MiB (d2_heavy). Peak RSS is about 0.84 GiB on the heavy shapes.

- **Where the time goes:**
  - **c2.** Every codelist_option write walks every consumer of the codelist, for OLD and NEW: the definitions, their form_field→form, and the legacy field→form. That is 384M walk-rows at about 190 ns each. Indexed: park 36.4 s plus finalize 36.4 s. Suspended: 0.01 s each.
  - **a2 plain.** Deleting O non-leaves takes 40.47 s, because the unindexed `agent_operation.definition_id` child scan sits behind the 4 KB `result_json`. With the indexes it takes 0.03 s. This cost is unrelated to the triggers, so suspension alone cannot fix it.
  - **b2 plain.** Non-leaf deletes take 2.21 s plus park 0.78 s.
  - **d2 plain.** Park 7.88 s plus finalize 9.22 s, from trigger walks over the unindexed `field` columns.
  - **Fixed in-lock costs.** Protection capture: 1.37–1.92 s. Lean recapture: 0.32–0.78 s.
  - **Outside the lock.** `read_plan_s` (`build_restore_plan` only) is 1.47–2.49 s.
- **Literal in-lock re-derivation** (`design.md:67`). The projection is the hold plus `read_plan_s`, reusing the in-lock capture and the pinned target decode. Results: d2 indexed 5.61, e_heavy 5.50–5.51, d2_heavy 6.50 indexed and 5.63 suspended. That is STOP even with suspension.
  - `build_restore_plan` (`design_restore_plan.py:597-622`) reads the database only through `read_schema_inventory`, which the contract digest pins, and `_check_id_space` (`max(id)`). The rest is pure over (current, target).
  - The preview binds `current_hash = current.content_hash` (`design_restore_preview_service.py:196-197`). The in-lock capture compares against it, and that hash covers physical ids.
- **Decisions for the human (none applied):**
  1. **Trigger fan-out.** Options: transaction-scoped suspension (changes `design.md:62`), a preview-time cost guard, or accepting long holds.
  2. **The five child-column indexes** as a lightweight migration. Per A-H2, the `visit_form`/`field` indexes change the contract digest, so any review that is live across the upgrade goes stale.
  3. **In-lock verification.** Options: literal re-derivation, or reuse of the hash-bound reviewed plan with the state-dependent checks rerun under the lock.
- **Pre-existing risk (report only, no fix).** Normal editing pays the same trigger fan-out when a hot dictionary's options are bulk-reordered.
- **r3** (`run-matrix-r3-suspend-agent.log`: 7 passed, 175.87 s; test backup `test_d8_apply_spike.r2.py`) measured review finding 5's unmeasured cell. Variant `suspend_agent` is suspension plus only `agent_operation(definition_id)`, an index outside the restore inventory. It also reruns `_check_id_space` under the lock (finding 2).

  | Shape | e | d2 | c2 | a2 | b2 | e_heavy | d2_heavy |
  |---|---|---|---|---|---|---|---|
  | hold (s) | 2.47 | 2.40 | 2.14 | 2.57 | 3.92 | 3.04 | 3.19 |
  | + literal re-derivation (projected) | 4.53 | 4.44 | 4.14 | 4.65 | **5.34** | **5.67** | **5.57** |

  - All seven passed their checks: no FK violations, other projects unchanged, rotated.
  - b2's 1.77 s of non-leaf deletes is the unindexed `visit_form.form_id` and `field.form_id` FK child scans.
  - Bulk codelist or unit deletions would scan the global `field.codelist_id`/`unit_id` columns per delete. They are unmeasured, so this bundle's margin is thinner than with the five indexes (worst 3.14 s).
- **Opus r2 advisory check** (d8-spike-review, static, nothing rerun). C1 holds, C2 and C3 hold with conditions, C4 is incomplete. Dispositions after lead verification:
  - **HIGH-1 (governance).** Adopted. Suspension contradicts `design.md:62` and `design_revision_service.py:3` ("Only init_db installs this schema/triggers"), and §17 needs amending. Hash-bound plan reuse is the A-M6 delta from `design.md:67`. All of these are human decisions, put to the human with the numbers.
  - **M-2.** Adopted. Reuse is equivalent only if `_check_id_space` reruns under the lock (otherwise exhaustion becomes a 500 `RESTORE_MAP_INVALID` instead of a 422). Rerun in r3 at no measurable cost; S3b-2 must keep it.
  - **M-3.** Adopted for S3b-2 if suspension is chosen. The drop must follow the in-lock capture (reverse-link check) and the P6/P7 checks, so the triggers' reference set is exactly {project}. Fault tests after the drop, after the reinstall, on a `_check_triggers` mismatch and at COMMIT must each assert that all 30 triggers survive.
  - **M-4.** Adopted for S3b-2. The P7 inbound set must come from the live `PRAGMA foreign_key_list` (D5/D9). The spike's model-metadata set is prototype-only.
  - **M-5.** Adopted.
    - A GO needs a bundle: suspension, the indexes and the reuse policy together.
    - The unmeasured cell is now measured (r3).
    - The c2 limit without suspension is moved options × consumers of about 3–4M, the basis of a preview cost-guard alternative.
    - The margins come from single WSL runs, so S3b-3's final measurement repeats each cell at least 3 times.
    - d2 and a2, not b2's 5.14 s, are the decisive plain failures.
  - **LOW-6.** Adopted.
    - Export copies design-table indexes into product copies (`database_export_service.py:106-122`), so export baselines shift. The agent index is skipped with its table.
    - The indexes must be plain non-unique: a unique or partial-unique index makes every plan refuse (`design_restore_plan.py:182-187`).
    - Building them at startup holds the writer once.
    - C6 restore is unreleased, so no live review can go stale across the digest change.
- **Human decisions (2026-12-03, AskUserQuestion; recorded in `design.md` §5).** The human chose all three recommended options:
  - 恢复事务内暂停（推荐）: transaction-scoped trigger suspension.
  - 加全部 5 个索引（推荐）: the five-index migration.
  - 哈希校验后复用计划（推荐）: hash-bound plan reuse.

  This bundle measured 2.10–3.14 s across every reachable shape. S3b-2 folds the decisions and findings M-2/M-3/M-4/LOW-6 into its D text. S3b-3 repeats each shape at least 3 times on the real engine.
- **Temp artifacts** awaiting the human's cleanup decision: `/tmp/crf-c6-d8-spike/`. It holds the backend copy, only the latest test database under `basetemp/` (per the human's keep-one rule), the logs and the r1 backup.

## S3b-2a Progress (2026-12-03; accepted 2026-12-04)

- **Delivered.**
  - In `database.py`: `_RESTORE_CHILD_FK_INDEXES` and `_migrate_add_restore_child_fk_indexes`, called by `init_db()` right after the performance indexes.
  - Tests: `test_restore_child_indexes.py` and the parametrized export test.
  - Docs: the contract section "C6 S3b-2a Restore Child-Column Indexes", the module docs and `index.json`.
- **Verified before the review:**
  - focused 194 passed;
  - full backend 3944 passed, 11 skipped;
  - coverage 92.4913% all / 92.6047% src;
  - mutants 5 of 5 killed.
- **Opus delta review (advisory, static): GO.** It raised three LOW findings and two optional items. The lead verified each and adopted all five:
  - **L1.** The rerun test's duplicate query could never fail, because SQLite index names are unique. It now asserts that exactly one index leads each of the five columns.
  - **L2.** The digest-drift test required by line 136 was missing. It now replays the schema just before this migration, then checks that the restore contract digest changes. S3b-2b's contract-drift test pins the resulting 409. The lead chose this test over a waiver and over an end-to-end review test, which would couple the S3b-2a file to the apply engine.
  - **L3.** The contract and the `database.py` docstring said any unique index on a design table is refused. Only a single-column or a partial unique is. A composite unique that holds the scope column passes (`_unique_scope`).
  - **O1.** The export test now shows that the source held all five indexes before asserting that the copy drops the Agent one. It also compares the four design indexes' DDL.
  - **O2.** A property test asserts that every FK into the nine dependent tables leads at least one index. A future FK, or a rebuild after the migration, can then no longer bring D8's scans back unnoticed.
  - **Pre-existing note.** The export fixture uses `create_all`. "Export baselines updated" (line 137) therefore had no golden file to change.
- **Rerun after the review (2026-12-04):**
  - `ruff format --check .` is clean.
  - Focused: `test_restore_child_indexes.py` 6 passed, `test_database_export_product_copy.py` 45 passed.
  - Mutation r2 (`/tmp/crf-c6-s3b2a-mutants/r2`): the baseline was green and all 7 mutants were killed. Each new probe dies on the test written for it:
    - `duplicate` dies on the rerun leading-index test;
    - `drop_perf_unit` dies on the FK-coverage test;
    - `noop` dies on all 8 tests, the digest-drift test among them.
- **Accepted 2026-12-04** by the lead, together with S3b-2b, on the shared full regression r2 (see "S3b-2b Progress", "Verification r2").

## S3b-2b Progress (2026-12-03; accepted 2026-12-04)

**Status: accepted 2026-12-04.** The engine follows the "S3b-2 Execution Spec" above and contract §18 "C6 S3b-2b Restore Apply"; §16 and §17 changed with it.

- **Code.**
  - New `services/design_restore_apply_service.py` with `apply_restore`: read phase, writer, P1–P7, retirement, proof and receipt.
  - `design_revision_service.suspend_design_triggers` (a plain `DROP TRIGGER`) and the line-3 docstring.
  - `design_snapshot_service.read_project_design_payload`, the lean recapture for the proof.
  - In `routers/agent_access.py`, the owner change detail now returns `definition_id or 0`.
  - After the first coverage run, the rowcount check after `INSERT OR ABORT` was removed. That statement inserts every row or raises, so the check was dead code.
  - After the Opus delta review (see below):
    - `design_snapshot_service.check_design_links` checks the forward FK closure of a raw payload, and `_prove` now calls it;
    - `_inbound_references` filters on the literal prefix with `substr(lower(name), 1, 7) <> 'sqlite_'`;
    - `apply_restore` logs one ERROR line for each coded refusal at 500 or above.
- **TDD.**
  - RED: 108 tests (`test_design_restore_apply.py` 69, `_graph.py` 36, `_concurrency.py` 3) failed only on the stub, through `NotImplementedError` or a missing step name.
  - GREEN: all 108 passed on the first implementation run.
- **Regression r1** (before the guard tests).
  - Full backend: 4052 passed, 11 skipped, exit 0, 887.22 s (`/tmp/crf-c6-s3b2b-full-r1.log`).
  - Coverage: 92.6081% all / 92.7202% src, up from S3b-2a's 92.4913% / 92.6047%.
  - New module: 97.19%. Its 11 uncovered lines are guards unreachable by construction and in-transaction races.
- **Mutation r1** (temp harness `/tmp/crf-c6-s3b2b-mutants/`, 33 mutants, focused suites with `-x`). The baseline was green; 28 were killed and 5 survived:
  - `replay_before_auth`, `writer_no_replay` and `consume_unguarded` are targeted by the new guard tests, which have not run yet.
  - `digest_unchecked` was a real gap: no test swapped the proposal set at the same size. A test was added.
  - `no_foreign_refusal` gives the same outcome as P7's inbound assert. The foreign-pointer test now also pins that P6 refuses before any trigger suspension.
- **Added after r1, not yet run.**
  - `test_design_restore_apply_guards.py`:
    - a read-phase silent change refused before any writer;
    - a rebuilt-plan mismatch (×2);
    - a same-size proposal swap;
    - schema drift after the reinstall;
    - a review used up at consume;
    - a replay and a conflict at writer time;
    - reauthorization before a replay;
    - a non-limit proposal error passing through;
    - four exact-rowcount guards.
  - The shared `drifted_review` and `silent_form_rename` helpers.
  - The P6 timing spy.
  - From the delta review:
    - `_graph.py` went from 36 to 40 tests: the reused-id H1 test, the timestamp test, the `sqliteaudit` case and the composite inbound case.
    - `_guards.py` went from 14 to 23 tests: target drift (×2), writer reauthorization, suspension with a missing trigger, and five log tests.
- **Opus delta review (advisory, static).** It found no CRITICAL or HIGH defect. It raised one MEDIUM hardening item (H1), three LOW items, seven test gaps and one nit. The lead checked each against the code.
  - **H1: adopted.**
    - The gap: the proof compared only the inverse-mapped hash and the id sets. Design tables have no AUTOINCREMENT, so a deleted max id is reused by the next insert in any project. An unmapped FK whose logical key equals another project's reused live id would pass both checks. It would commit a cross-project link, and every later capture of both projects would then fail. Today's writers cannot reach this; it takes an engine bug.
    - The fix: `_prove` now also runs `check_design_links` on the recapture. This is the forward closure from `_validate_links`. A closure failure maps to 500 `RESTORE_APPLY_INVALID`.
  - **L1: adopted.**
    - The gap: coded refusals at 500 or above left no server log line.
    - The fix: `apply_restore` now logs `Restore refused project_id=… actor_user_id=… code=…` once at ERROR, with no values. `RESTORE_OUTCOME_UNKNOWN` is excluded because `_write_phase` already logs it, and 4xx refusals stay below ERROR.
    - Not adopted yet: the optional per-guard label (p6, inbound, rowcount, proof). The four `RESTORE_APPLY_INVALID` causes still share one code in the log, so this stays a follow-up.
  - **L2: adopted.**
    - The gap: `LIKE 'sqlite_%'` treats `_` as a wildcard and ignores case, so it also hid legal tables such as `sqliteaudit`.
    - The fix: both places now use `substr(lower(name), 1, 7) <> 'sqlite_'`. These are the engine's inbound inventory and the D9 and FK guards in `test_restore_child_indexes.py`.
  - **L3: wording adopted, reorder declined.**
    - §16 now says "before any graph DML" and that the earlier protection snapshot rolls back with the transaction.
    - The reorder is declined. Moving the read-only in-lock refusals ahead of `insert_quick_snapshot` would change the verified §18 order. The outcome is already atomic, and only the rare refusals would save the WAL pages.
  - **Test gaps 1–7: adopted.** The new tests cover:
    1. writer reauthorization before the replay;
    2. target drift behind the guard triggers:
       - a rehash is 409 `RESTORE_REVIEW_STALE`;
       - a deletion is 404 `RESTORE_REVIEW_NOT_FOUND`, because the review's `(project_id, target_id)` FK cascade removes the review with its target;
    3. the plain `DROP TRIGGER` aborting when a trigger is missing;
    4. five log assertions: replay INFO, an uncoded failure, an unknown outcome logged once, a coded refusal, and no ERROR for a 409;
    5. survivor timestamps left untouched;
    6. the composite inbound FK;
    7. the H1 scenario.
  - **Rule 8, insert half: no separate test.** It holds by construction: `_DESIGN_COLUMNS` (`design_snapshot_service.py:46-120`) carries no timestamps, and `_insert_rows` names only payload keys (`design_restore_apply_service.py:488-496`).
  - **Nit: declined.** `read_project_design_payload` has no open-transaction guard, unlike `capture_project_design`.
    - That guard only starts a `BEGIN` when no transaction is open (`design_snapshot_service.py:380-381`).
    - The payload reader's only caller is `_prove`, which always runs inside the writer's open `BEGIN IMMEDIATE`. The guard would never fire there.
    - The reader's docstring already limits it to the caller's open transaction.
  - **Pre-existing, reported only:**
    - `routers/design_baselines.py:107-108` turns a `SnapshotError` into JSON without logging. Since the L1 fix, restore refusals no longer depend on the router for a log line.
    - The reviewer also notes that the removal lease and the heavy slot are per process. With several workers, correctness still holds through the BEGIN IMMEDIATE rechecks and the rotation.
- **Blocked, then resumed.** On 2026-12-03 the auto-mode classifier refused the Bash test runs. The refusal was tied to earlier conversation content, not to the command, and it later refused a read-only Bash grep as well. Nothing was retried or worked around. On 2026-12-04 Bash ran again after the human's "继续".
- **Verification r2 (2026-12-04):**
  - **Format.** `ruff format` changed only `test_design_restore_apply_guards.py`; `ruff format --check .` is clean. `ruff check` is not a project gate (the pre-commit hook runs only the format check), and its findings follow existing patterns.
  - **First RED run: 4 failures, one more than expected.** The extra failure was a mistake in the new test, not in the engine.
    - The `deleted` target-drift case expected 409. The review's composite FK cascades, so the writer's review gate answers 404 `RESTORE_REVIEW_NOT_FOUND` before the binding recheck runs.
    - That case failed the same way on the current code.
    - Fix: the test now expects 404 for a deletion and 409 for a rehash; both still assert a write-free state. Contract §18 step 5 now records the cascade, and treats `target is None` as a defensive branch only.
  - **RED rerun: exactly 3 failed, 132 passed** on the pre-fix backups: H1, the `sqliteaudit` case and the coded-refusal log test.
  - **Focused on the current code: 135 passed** (69 + 40 + 3 + 23). With the S3b-2a files the total is 186 passed.
  - **Mutation r2:** the baseline was green and all 42 mutants were killed (`/tmp/crf-c6-s3b2b-mutants/r2/summary.txt`).
    - Each of the nine new mutants dies on the test written for it.
    - r1's survivors are now killed: `digest_unchecked`, `replay_before_auth`, `writer_no_replay` and `consume_unguarded` by the guard tests, and `no_foreign_refusal` by the P6 timing test.
  - **Diff and security review of this round** (the closure check, the refusal log, the prefix filter and the test changes):
    - The SQL is static and the log lines carry only ids and codes.
    - No other ERROR log sits on the apply path, so nothing is logged twice.
    - The closure check is linear in the rows, the same order as the existing capture validation.
    - No issue was found.
  - **Full regression r2 with coverage** (`/tmp/crf-c6-s3b2b-full-r2.log`):
    - 4081 passed, 11 skipped, exit 0, 658.24 s;
    - coverage 92.6795% overall and 92.7925% for `src`, up from r1's 92.6081% and 92.7202%.
  - **Whole-engine lead review.** All of `design_restore_apply_service.py` was read, plus the tracked hunks: `suspend_design_triggers`, `read_project_design_payload` and `check_design_links`.
    - Every identifier in SQL comes from fixed schema constants or from `sqlite_master`, through `_quote`. All values are bound.
    - Reauthorization precedes replay in both phases.
    - Logs and the receipt carry only ids, hashes and counts.
    - One transaction covers everything up to COMMIT.
    - No defect was found. One disposition text was corrected: the nit's reason.
- **Accepted 2026-12-04** by the lead.
- **Housekeeping, done 2026-12-04 once Bash ran again:**
  - The old pytest directories were removed, keeping only the newest run and its `pytest-current` link.
  - The `task.json` notes were updated after a `/tmp` backup and pass JSON validation.
  - Pre-existing, reported only: about 728 stray `/tmp/tmp*.db`, `.docx` and `.md` files have accumulated since 2026-11-27, in batches per test run. Several tests create them with `delete=False` and never remove them; this task's own export oracle `_legacy_full_copy` is one of them. They were not deleted, because their provenance is not proven file by file. The human decides.
- **Temp artifacts** awaiting the human's cleanup decision: `/tmp/crf-c6-s3b2b-full-r1.log`, `/tmp/crf-c6-s3b2b-mutants/` and `/tmp/crf-c6-s3b2b-review-red/`.

## S3b-3 Progress (2026-12-04; accepted 2026-12-04)

**Status: accepted 2026-12-04 by the lead.** The focused rerun, the mutation probes, the final measurement and a second full regression all passed (below). This completes S3b. Next is the rest of S4 (UI; README is written in S5, corrected at S4a-2 as F-3 in `s4-plan.md`), which needs its own approach review first.

The engine is unchanged. Contract §18 "C6 S3b-3 Restore Route, Receipt Lookup and List" holds the rules.

- **Code.**
  - New `services/design_restore_receipt_service.py`:
    - `receipt_view` and `request_statement`, moved unchanged from the engine; the engine's replay and receipt read-back now import them;
    - `find_receipt`, `list_receipts` and `protection_receipt`.
  - `routers/design_baselines.py`:
    - `POST .../quick-history/{snapshot_id}/restore`: `control_scope`, the closed `RestoreApplyRequest`, the 64 KiB control cap through `CONTROL_REFUSALS`, and no query;
    - `GET .../quick-history/restores` (`limit` 1–100, default 20; `before`) and `GET .../quick-history/restores/{request_id}`, both under `archive_scope`.
  - `schemas/design_quick_restore.py`:
    - `RestoreApplyRequest`; `RestoreReceipt` with a closed `ReceiptDetail`; `RestoreReceiptItem`; `RestoreReceiptList`;
    - the `ReviewToken` and `RestoreOrigin` aliases, shared with the preview DTOs.
  - `QuickHistoryDetail.restore_receipt` links a protection to its apply. It is null for any other snapshot.
  - No frontend change. The RWG code already handles the 409s, and the API test pins the stale tags on the backend side.
- **Lead decisions** (within D2, D6 as amended by A-M7, and D7):
  - **Status and header.** Apply and replay both answer 200 with the same receipt. No route sets the revision header: the new tag is `resulting_revision` inside the receipt, so old tags fail under §17.
  - **Lookup binding.** Lookup shares `request_statement` with the engine's replay, so their (project, actor, request_id) binding cannot drift apart. Another admin's request gives the same 404 as one that never committed.
  - **List.** It pages by keyset on the receipt id, which is commit order because writers are serialized, and returns `total` and `next_before`. Items omit `detail`. `protection.retained` comes from a correlated EXISTS on the quick table.
  - **Snapshot path.** It stays a bounded `str` (1–64), as for the preview. Every non-quick reference therefore reaches the review gate's one 404.
- **TDD.**
  - RED: the 65 new API tests failed only on the missing routes (404/405).
  - GREEN: 65 passed. The 16 neighbouring suites, the new file included, passed 602.
- **Regression r1** (`/tmp/crf-c6-s3b3-full-r1.log`):
  - 4146 passed, 32 skipped, exit 0, 702.79 s. The skips are the earlier 11 plus the 21 opt-in measurement cases.
  - Coverage: 92.7318% all and 92.8448% `src`, up from S3b-2b r2's 92.6795% and 92.7925%.
- **Opus delta review** (advisory, static).
  - The classifier blocked its Bash, git and SendMessage. It read the files directly and returned its report as its final answer.
  - It found no CRITICAL, HIGH or MEDIUM defect. The lead verified every item against the code:
  - **LOW-1: adopted.**
    - The gap: the synthetic receipts made the id, `committed_at` and the request id rise together. Three mutants would survive: ordering by the clock, a `>=` page probe, and an uncorrelated `retained`.
    - The fix: the request ids are now `index ^ 2`, and the clock steps back on even rows. There is an exactly full page, and an A→B→A run deletes the first protection before listing.
  - **LOW-2: adopted.** The rule-7 test now reloads after the restore and compares the tag with `resulting_revision`. The core writer also accepts the fresh tag, and the management writer accepts it afterwards because it compares identity only.
  - **LOW-3: adopted.** New locks cover:
    - an over-long query on apply and on lookup;
    - no-store on the apply's 413 and on the unknown-outcome 500;
    - rule 8: no log line from the router or the receipt reader, exactly one engine line, and the token in no log record or response.
  - **LOW-4: adopted.** The measurement now records `cold` and fails any run whose eviction is not verified. A warm writer could report a false GO.
  - **LOW-5: adopted as a reading rule.**
    - `hold_s` spans the whole COMMIT call, including SQLite's passive auto-checkpoint after the lock is released, so it is an upper bound. `probe_longest_s` is the contention figure.
    - A STOP from `hold_s` alone can be false, but never a false GO.
    - Both figures still go to the human, and no threshold changes.
  - **LOW-6: pre-existing, reported only.** `BaselineRoute` converts only coded, HTTP and validation exceptions. Two new paths would bypass it, though neither is reachable today: a malformed stored `receipt_json`, and a response-model failure after a committed apply.
  - **Note: reported only.**
    - `user.id` has no AUTOINCREMENT, so a new account can reuse a deleted newest admin's id and then look up that admin's receipts.
    - The impact is low: nothing can be reapplied without the token, and the list already shows every admin these rows.
    - The S3b-2b replay binding shares this identity model.
  - **Optional items, adopted as text.**
    - The contract now says that later versions must keep reading version-1 receipts, since `ReceiptDetail` is `Literal[1]`.
    - Full runs now skip 32 tests rather than 11.
- **Blocked, then resumed.**
  - On 2026-12-04 the auto-mode classifier refused the measurement run three times. It was then intermittently unavailable (timeouts) for Bash and for some edits.
  - The refused run was not retried until the human's "继续", and nothing was worked around. Timed-out calls were retried later, as the tool advised.
  - After the human's "继续", every run went through.
- **Focused rerun after the review fixes.** `test_design_restore_apply_api.py`: 68 passed. `ruff format --check .` is clean.
- **Mutation r1** (`/tmp/crf-c6-s3b3-mutants/r1/summary.txt`). The focused suites were `test_design_restore_apply_api.py`, `test_design_quick_history_api.py` and `test_design_restore_apply.py`, run with `-x`.
  - The baseline was green (207 passed), and all 27 mutants were killed, each by the test written for it.
  - The four review-driven probes (`list_by_clock`, `next_before_ge`, `retained_uncorrelated` and `route_logs`) each die on their LOW-1 or LOW-3 test.
- **Final measurement** (`/tmp/crf-c6-s3b3-measure-r1.log`): 21 passed in 661.46 s.
  - Setup: Python 3.10.21, SQLite 3.53.1, WAL, busy 5000 ms, synchronous NORMAL, on a WSL2 guest with synthetic data.
  - The classifier allowed the run after the human's "继续".
  - A smoke run first showed that `wal_bytes` was read after the last connection closed, so it was always 0. It is now taken right after COMMIT; nothing else changed.

  | Shape | Rows after | Writer hold (s), r1 / r2 / r3 | Longest probe wait (s) | WAL (MiB) | Preview (s) | Read phase (s) | Peak RSS (MiB) |
  |---|---|---|---|---|---|---|---|
  | e | 49,930 | 2.48 / 2.44 / 2.64 | 2.67 | 23.9 | 8.8–9.0 | 7.9–8.2 | 446 |
  | d2 | 49,930 | 2.64 / 2.63 / 2.54 | 2.67 | 27.1 | 8.7–8.9 | 7.9–8.2 | 458 |
  | c2 | 47,828 | 2.24 / 2.26 / 2.32 | 2.28 | 24.0 | 8.0 | 7.3–7.4 | 458 |
  | a2 | 49,930 | 2.50 / 2.55 / 2.57 | 2.57 | 25.5 | 10.4–10.5 | 7.8 | 505 |
  | b2 | 36,090 | 2.19 / 2.15 / 2.16 | 2.18 | 24.3 | 9.2–9.4 | 6.5–6.8 | 505 |
  | e_heavy | 49,930 | 3.12 / 3.11 / 3.20 | 3.18 | 38.2 | 10.7–10.8 | 11.1 | 798 |
  | d2_heavy | 49,930 | 3.30 / 3.32 / 3.36 | 3.29 | 63.1 | 10.5–10.8 | 11.0–11.1 | 802 |

  The probe column is the longest wait over the three runs. Peak RSS is per process and rises across the session.

  - **No STOP.** The worst writer hold is 3.36 s and the worst competing-writer wait is 3.29 s, against the 5 s stop. No probe attempt failed.
  - **Outcomes.** Every run:
    - was verified cold (eviction `valid`, 0 resident pages);
    - retired exactly 5000 proposals;
    - left `foreign_key_check` clean and the other project's design and state unchanged;
    - rotated the identity and ended with the planned row count.
  - **Checkpoint effect.** COMMIT took 0.05–0.15 s, so the passive checkpoint inside it inflates `hold_s` only slightly. The holds match the D8 r3 bundle (2.10–3.14 s) within about 0.2 s.
  - **Outside the writer lock.** The read phase (6.5–11.1 s) and the preview (8.0–10.8 s) run outside the SQLite writer lock.
    - During the read phase, only C6 history work is busy: the exclusive lease covers this project's history routes, previews, retirement and captures, and the global heavy slot makes captures and previews elsewhere answer busy.
    - Ordinary editing takes neither.
  - **Scope.** This is synthetic, single-host WSL2 evidence, not production acceptance.
- **Regression r2** (`/tmp/crf-c6-s3b3-full-r2.log`):
  - 4149 passed, 32 skipped, exit 0, 645.70 s. The 3 tests beyond r1 are the review additions to the API file (65 → 68).
  - Coverage: 92.7318% all and 92.8448% `src`, the same as r1 and up from S3b-2b r2's 92.6795% and 92.7925%.
  - `design_restore_receipt_service.py`, `schemas/design_quick_restore.py` and `design_quick_reader.py` are at 100%. The router file is at 97.97%, with 5 missed lines. They are not itemized: the auto-mode safety check blocked the command that lists them, and it was not retried.
- **Cleanup** (the human's standing rule). The older pytest directories were removed, keeping only r2's, the newest. The mutation directory, the r1/r2 and measurement logs and the earlier stray `/tmp/tmp*` files are kept and await the human's decision.
- **Acceptance.** The lead accepted S3b-3 on 2026-12-04.
  - The fix round was mutation-verified but not independently re-reviewed.
  - LOW-6 and the id-reuse note stay reported only.

## Board

- [x] Opus advisory approach review of this draft; dispositions recorded; lead decision (S3b-1 GO), 2026-12-03.
- [x] S3b-1: RED, GREEN, focused/full regression with coverage, mutation probes, contract/docs, diff/security review, Opus delta review, acceptance (2026-12-03; "S3b-1 Progress" above).
- [x] S3b-2: the human's D8 decisions are folded into the execution spec above.
  - S3b-2a was accepted 2026-12-04 ("S3b-2a Progress" above): the Opus delta review returned GO, all its findings were adopted, and mutation r2 killed 7 of 7.
  - S3b-2b was accepted 2026-12-04 ("S3b-2b Progress" above): the Opus delta review found no CRITICAL or HIGH defects and its dispositions are recorded; the RED rerun failed exactly 3 tests; mutation r2 killed 42 of 42; the full r2 run had 4081 passed and 11 skipped, with coverage 92.6795% / 92.7925%.
- [x] S3b-3 was accepted 2026-12-04 ("S3b-3 Progress" above):
  - the Opus delta review found nothing above LOW; LOW-1 to LOW-5 were adopted after verification, and LOW-6 and the id-reuse note are reported only;
  - RED failed only on the missing routes, and mutation r1 killed 27 of 27;
  - the final measurement had no STOP: the worst writer hold was 3.36 s, the worst competing wait 3.29 s, and every run was verified cold;
  - the full r2 run had 4149 passed and 32 skipped, with coverage 92.7318% / 92.8448%.
  - This completes S3b. Next is the rest of S4, after its own approach review.
- [ ] Task records synchronized at each acceptance.
