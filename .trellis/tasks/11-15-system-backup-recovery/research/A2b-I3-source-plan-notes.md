# A2b-I3 Successor Source Notes — NOT a Frozen Writer Plan

## CURRENT — exact I3 plan reviewed/frozen; sole writer active

Main accepted I2/R1 through its full gate. Source facts below informed `A2b-I3-plan.md`, subsequently reviewed GO with main source-reconciled clarifications and frozen SHAbf792ae7ddb2b3f8502da0fb16985d9b58bbb38f1dbe4d9a41d633ac7e06f419. Exact bundle/globalpendingrefusal/newreader100-row historysubset/one-transaction extraction contract is now in that plan, not the earlier open options below. Sole requested-Sonnet aaa1bec8ec5313539 ACTIVE exact3paths; this note itself still grants no implementation permission or B/readiness/cleanup authority. Currentboard/plan own execution.

## Earlier source recommendation (historical options, not current open choices)

While R1 main runtime/diff gates run, disjoint read-only local requested-Fable planner af86942d2375adc6b examined only allowed A/B seams and returned recommendations. It did not read current projection/tests, write, run tests or touch real data/config. Agy NOT RUN because prior privacy-safe invocation unavailable. Its output is advice/source excerpts, not permission, independent runtime proof or reviewer identity/diversity evidence. Main source reads below independently confirm the immediate coherence prerequisite. I2/R1 must be ACCEPTED before any successor writer.

## Confirmed source facts

- `system_recovery_control.py:644-648`: constructor stores config/clock/root/closed state; does not initialize schema.
- `:666-704`: each `_connect(write=False)` pins existing control with create=False, connects, issues existing WAL/synchronous/FK/busy-timeout PRAGMAs, begins a read transaction, commits/closes. It is NOT pure/no-filesystem-I/O; no new-CRUD/no-schema semantics must not be mislabeled zero writes to SQLite sidecars.
- Public `get_request_fence:1201-1253`, `list_retained_pairs:1980-1992`, `list_protection_artifacts:2259-2271` each open a separate transaction. Merely composing them does not establish one SQLite snapshot; read-twice/compare has no monotonic cross-field transaction proof and is not selected.
- `_validated_install_generation_in:1280-1312` validates install identity/state and generation/prepared tuple, but only lower-bounds active_counter. Do not assume it independently enforces the projection's upper counter bound.
- `_protection_registry_in:2012-2031` enforces artifact+pair cap4 when the protection table is present and decodes artifact links through request+pair. Table absent returns(False,()) before that count check, so a future collector must cap/validate pairs independently even then.
- `_pair_from_row:1904-1913` only builds a DTO; do not call it a validated pair-binding guard. `_request_row:727-731` raises not_found for missing request; collector must consciously distinguish corruption of a retained link from a normal lookup miss.
- `get_request_fence` verifies request phase, journal and historical immutable evidence; successful None is explicit pre-fence after those checks. A pending prepared fence for that request raises outcome_unknown; it must never become confirmed None.
- `_journal_entries_in:1314-1328` fetches the complete request history with no LIMIT. Reusing it does not by itself prove bounded collector work. An explicit bounded-work policy (including legitimate history/repeated events) must be settled before freezing the next plan; do not silently alter existing getter semantics.
- Generation `_inspect_anchors:493-500` blocks recognized artifacts without a pending request and omits a snapshot in that blocked return. No anchor-only public authority independent of TOTAL was proved by the current planner. The existing I1 inventory has NO anchor/generation field, per its accepted DTOs; it cannot supply that missing authority.
- B's two maintenance and two bootstrap zero-TOTAL consumers remain unchanged/fail-closed. `_DrainProof` records snapshot/request phases/journal totals, not live content/auth baselines. C abort may leave verified protection and may fail authoritative receipt marking (return receipt None). Some terminal aborts with retained files can therefore remain blocked; avoid the planner's overbroad claim that every conceivable pre-activation abort is stranded.

## Main disposition of alternatives

1. **Do not adopt I2 directly in B now.** Coherence, marker/anchor evidence, complete artifact horizon, unchanged live DB/files/auth and actual drain proofs are separate; zero unknown labels do not prove any of them. Do not change legacy TOTAL or subtract retained counts.
2. **Prefer a small A-owned coherent control-metadata collector first.** One existing `_connect(write=False)` for snapshot, registry presence/page, bounded pair page and successful own-fence observations. Reuse existing exact fence validation through a connection-scoped helper rather than reopen public getter connections or copy/relax historical proof. No new schema/initialization/healing/API wire/caller/ready/cleanup behavior. This is within the original A/B prerequisite path, not a full readiness solution.
3. **Output shape NOT frozen yet.** Existing I2 DTO inputs can represent the individual pieces, but do not provide a top-level control-frame DTO or a registry-presence flag. Compare an appended frozen metadata-bundle DTO against a narrow control method that returns an existing projection over supplied inventory; prefer clear horizon/no premature I/O/pure-layer coupling. Exact name/fields and any types append must be reviewed before writer dispatch, not guessed by an implementer.

## Corrections / open technical choices before writer

- Observe fence requests for the UNION of protection AND retained-pair request IDs, not only protection owners. Orphan pairs/zero-filesystem occupancy remain observable, omitted is not None; missing linked requests need a deliberate fail-closed error contract.
- A per-request validated None does not establish no globally pending generation for another request or a legacy prepared tuple with no request_id. The collector must expose or conservatively refuse global pending state; exact contract pending. It does not inspect marker/live DB/files.
- Enforce cap4 for both tables even on absent registry; no silent truncation. Preserve absent-versus-present-empty explicitly. Preserve all safe evidence/occupancy rather than dropping inconvenient rows.
- Set a defensible journal-work bound without weakening current getter validation or inventing a permissive arbitrary cap. Small metadata pages alone do not bound histories read by fence validation. New behavior affecting existing getters is outside the intended minimal extraction.
- Reuse exact public `get_request_fence` argument validation/error/order and old tests. Extraction must have an AST/body-equivalence proof; no alteration of unrelated control/schema/mutation behavior.
- One-transaction tests need real two-connection WAL concurrency with an interleaved writer, not only a spy proving one call. Must test closed/missing-control refusal without create/heal, absent/present-empty, overcap both tables, dangling links, own successful None/post-fence evidence/pending outcome_unknown, deterministic bounded returned DTOs, no legacy B/generation changes. All current source/coverage ratios remain floors.

## Deferred, NOT collector acceptance

Anchor-only inspection, startup/in-process audited reopening order, authoritative abort-receipt proof, unchanged live DB/files/auth baselines, stage/old/marker-temp positive provenance, backup-root scratch/plan/receipt coverage and finite retained-slot exhaustion remain separate original-scope dependencies. No automatic cleanup, retroactive intent, self-hash ownership or offline repair is proposed. A future audit cannot replace missing evidence with 'pre-fence implies safe' or a ready boolean. Any material change of accepted behavior/risk or real-data/Git/settings/dependency action remains human-owned.

## Next action

Finish R1 main gates and acceptance first. Then settle the collector's exact shape/coherence/pending/orphan/history bounds through read-only technical review, freeze a small source-grounded plan and sole-writer resources, prepare independent negative tests, and only then dispatch requested Sonnet. No implementation is authorized by this research note; no new task/worktree/start/Git/cleanup/live/config/private-transfer action.
