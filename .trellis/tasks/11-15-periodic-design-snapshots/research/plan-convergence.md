# C6 Plan Convergence — Fable Decisions and Verification

## Authority / Ownership

On2026-11-29 the human said to continue with judgments delegated to Fable after main recommended one unified C6 planning-document revision. This authorizes planning artifacts only. C6 remains `planning`; no task creation/start, source/schema/job/restore implementation, live DB/config/private-data/credential access, browser/service/8888, dependency/runner/CI change, publication, Git lifecycle or removal is authorized.

Main alone writes the seven core C6 artifacts (`prd.md`, `design.md`, `implement.md`, both JSONL manifests, `task.json`, `research/current-handoff.md`), this evidence record and the mandatory current-branch decision entry. Fable decides routine details and reviews the frozen actual delta read-only. RWG's tested candidate is uncommitted/unmerged on `task/restore-write-guard`; current main remains `dcccf4f`, clean. Code acceptance is not integration or C6 runtime acceptance. A separately authorized RWG lifecycle/integration and a fresh isolated C6 implementation baseline precede C6 start. Existing `.trellis/` standalone-commit and independent Git-consent boundaries remain.

External before snapshots/manifest: `/tmp/crf-c6-plan-convergence-7XHr6L/before/` and `before.json`. All eight pre-existing write targets were regular, unshared, non-link files. No narrative history was removed; the concise branch decision entry remains below20000 Unicode characters.

## Decision Provenance

Fable delivered F1–F6, F7–F9, withdrew the recycled-cleanup default, then supplied a bounded decision table under the latest human request. Main verified composite constraints/export/purge/reader/admission/host evidence and a pure-memory two-table UNIQUE probe. These are planning/static observations, not C6 execution tests. No high-risk human choice is needed now; only measured failures/cap hits or a future restore-source expansion return to the human.

This revision does not write parent R1–R19. C6-R1–R11/AC1–AC12 owning rows are preserved verbatim against the external pre-convergence copies. Refinements live in design §§1–6 and implementation gates; no new requirement IDs or duplicate normative cross-stack body. Parent HEAD has only R1–R18 (all unchanged); the candidate's prior R19 is not a new change by this slice, and no 19-row pre-convergence parent hash comparison is claimed.

| Finding | Decision owned by design / implementation | Existing obligation |
|---|---|---|
| F1 MEDIUM | S/T/O classification; composite-aware parking; obsolete leaves before replacement inserts; survivor rebinds before old-parent deletion; independent fresh-ID/inverse-map validation and logical re-sort. FKs/triggers stay on, no ORM cascade reliance. Design §§4–5; S3a/S3b. | R8/R9, AC7/AC8/AC11 |
| F2 MEDIUM | In-DB atomic storage stays. Cleanup≤500 rows AND64MiB deleted stored payload per transaction. Explicit hermetic paired export/temp/WAL/RSS/hold/probe scale gate before S2, repeated for maximum apply; no unmeasured latency claim or automatic export/storage rewrite. Design §2; S1a/S2/S3b. | R4/R6/R8, AC3/AC4/AC8/AC10 |
| F3 LOW | Recycled/unowned history has no automatic candidates; show retained bytes/age exclusions and unmet limits. C11 estimate/API unchanged. Active manual admin scope includes owner_id NULL; recycled manual access needs un-recycle under the existing admission, not a new route. Design §§3/5; S1b/S2. | R4/R5/R6/R7, AC3/AC4/AC9 |
| F4 LOW | Deterministic nonpersistent C3 current/planned adapters; compatibility origin/storage fields hidden by C6 role DTO, no persisted enum widening or ephemeral Word report. Logical-plan/contract hash binds review, not C3 display hash. Design §4; S3a. | R1/R2/R7, AC1/AC5/AC6 |
| F5 LOW | Full same-project retirable set, expired included,≤5000; whole-operation413 above cap, never truncation. Recheck count/digest and guarded rowcount; one restore-specific non-cascading audit each; exact applied replay unchanged. Design §§4–5; S3b. | R8/R10, AC6/AC8/AC11 |
| F6 LOW | Nonqueue per-project/preview/apply heavy slot; lease→slot→transaction ordering. DB review pins/latest/lifecycle exclusions plus WAL read snapshots. Definite admission busy409; server commit uncertainty and all host5xx/transport outcomes are lookup-only. Design §§3/5; S2/S3/S4. | R6/R7/R8/R10, AC4/AC6/AC8 |
| F7 LOW | Persistent per-project capture_seq/high-water, no reuse after explicit deletion, latest scheduled only for dedup. Wall clock only for age. Verify latest before unchanged/cleanup; unusable latest causes recapture/cleanup_suspended, no older-anchor deletion or persistent suspension flag. Design §§1–3; S1a/S2. | R3/R4/R6, AC2/AC3/AC8 |
| F8 LOW | Restore resolves only this project's scheduled/protection quick rows. Formal/foreign/ephemeral/missing sources uniformly404; composed formal+quick reader remains list/detail/compare-only. Design §4; S3a. | R7/R10, AC5/AC6/AC7 |
| F9 LOW | Durable project/admin-bound receipt list/lookup, protection linkage, no-store/pagination. Clear sensitive host context normally and rediscover outcome server-side; never retry apply automatically. Design §4; S3b/S4. | R8/R10, AC7/AC8 |

### Corrections incorporated before freeze

- **F2 replaces the withdrawn2× live-DB ratio.** Compare each export with the same product/C2 data but no quick payloads/free-page residue: stop for peak-temp increment>1.5× retained quick-history stored bytes or export wall-time increment≥5s. Keep any export failure or writer hold/probe wait≥5s as a stop. Report absolute peaks/increments/baseline ratios, actual SQLite/PRAGMA settings and peak/residual WAL. Space-skipped profiles do not pass. These are proposed safety gates, not measurements.
- **F7 latest usability:** decode/hash verification occurs before unchanged or cleanup. Do not walk back past an unusable max; attempt a new verified scheduled capture subject only to deterministic current-design failure caching. No deletion while no verified max exists; cleanup can resume once the max verifies, including a successful new capture in that unit. No sequence reuse or persistent suspension flag. Older corrupt rows follow normal eligibility once a newer verified row exists; corrupt restore targets still refuse.
- **F1 tuple detail:** actual `codelist_option` UNIQUE is `(codelist_id,code,decode)`; park code when the whole non-parent tuple changes, even decode-only/swaps. Concrete UUID sentinels are minted/checked under apply; preview validates reserved-prefix absence, legal shape and bounded integer parking space. No invented model UNIQUE is relied on.
- **A1 owner detail:** skipped_unowned is automatic-work eligibility only. Manual current-admin preview/apply binds the exact owner value including NULL; it never requires the administrator to own the project.
- **G6 drift guard:** S1a and S3b enumerate every hermetic table's FK inventory into the nine dependent design tables. The only currently handled private inbound pointer is `agent_operation.definition_id`; new drift fails rather than silently invoking cascades.
- **Audit fields:** main checked `models/agent_access.py:85–102` and owner DTO/list/service references. Audit tool/result fields are bounded strings without closed Literal/CHECK restrictions; the plan uses `shared_change.restore_retire` / existing `rejected`, actor_user_id NULL and compact summary_json. Pin this restore-only contract in §16 at implementation, not an owner DTO expansion.
- **Host outcomes:** every5xx/transport loss is unknown to the host even if the server knows it rolled back; only definite coded4xx is a no-apply result. No automatic retry.

## Entry / Metadata Corrections

- Current C6 artifact branch/worktree and the latest plan-only human authority replace stale references that looked like current `docs/crf-c6-safety-plan` execution. Original branch/main provenance is retained.
- Current §17 already has rotate+advance; the stale counter-only wording is corrected without editing the normative body.
- Both six-entry JSONL manifests and S0 now use C17a1286–1321/8459B +1322–1357/27730B; C17b1358–1497/22585B; C18 1498–1599/20900B; C19 1600–1668/13001B. The old §17b1338–1447 is now37196B and must not be used. Current handoff remains the G0 authority; relocate/remeasure in a future integrated baseline.
- Slice order is S1a storage/codec/exchange/seq/F2 measurements → S1b admin reads/policy/status/preview → S2 jobs → S3a preview → S3b atomic restore/results → S4 host → S5 docs/acceptance. S1a has no routes/job/restore/frontend. No README/spec/index claim is made for an unimplemented C6 feature.

## Verification Board / Results

- [x] Receive human plan-only authorization and bounded Fable judgments, including corrections/withdrawal.
- [x] Preserve requirement/acceptance IDs and put detail in design/slice gates, not new parent scope.
- [x] Main actual-delta, unchanged-owning-rows, G0 bytes, JSON/links/size/diff and no-source-drift checks.
- [x] Freeze seven core artifacts and send one independent Fable actual-delta review.
- [x] Record Fable verdict and binding in-scope clarifications, then deliver bounded planning acceptance.

No C6 pytest, coverage, build/lint, scale profiles, scheduler, migration, service/browser, live data or restore operation was run for this document revision. Prior RWG2944/front-end evidence is prerequisite evidence only. This result/evidence section is outside the frozen seven-artifact core, so reporting a completed review does not mutate the reviewed plan.

### Executed document checks

Working directory for each command: `/home/decade/crf-editor-c6-safety-plan`.

| Command / check actually run | Result |
|---|---|
| `python3 -B ./.trellis/scripts/task.py validate .trellis/tasks/11-15-periodic-design-snapshots` | PASS; implement/check manifests each6/6 existing curated paths. |
| `git diff --check` | PASS; no whitespace errors. |
| `python3 -B /tmp/crf-c6-plan-convergence-7XHr6L/validate_plan.py` | PASS after correcting the temporary check's C17a/C9m suffix parser; full output in `validation-frozen.log`. This is an external read-only document validator, not a project runner or C6 test suite. |
| External before snapshots vs `before.json` |8/8 SHA-256 match; C6 requirements11/11 and acceptance12/12 exact full-row equality. `task.json` differs only in notes and remains planning/unstarted. |
| Current G0 table vs authoritative files |14 cross-stack plus7 DB/state ranges match their exact byte counts, all≤32768B. Historical handoff results are explicitly labeled as a prior checkpoint. |
| References/sizes | Both JSONL files retain the same6 paths; all exist and are below the injection cap. One local Markdown link and31 unique existing future-regression paths resolve. Seven core artifacts and this record remain≤32768B; design32186B. Branch log19993 Unicode chars, insertion-only with no history removal. |
| Accepted-candidate drift guards | Backend source/test/fixture inventory and full SHA-256236/236 unchanged; frontend product frozen SHA-256 prefixes11/11 unchanged. These checks do not rerun the old suites. |
| Branch/main checks | Existing `task/restore-write-guard`; main clean at `dcccf4f`; no start/branch switch, commit, merge, push, archive, removal or runtime action. |
| Parent requirement baseline check | HEAD has18 rows, not19; all18 are byte-identical in the candidate and its only extra ID is the prior R19. Parent is not a write target of this convergence; do not claim a missing19-row before hash. |

**Check-utility corrections, not product fixes:** the first temporary range regex recognized17/21 entries because it omitted letter-suffixed C17a/C17b/C9m keys; that assertion stopped and was corrected before the successful full validation. A separate optional parent check assumed19 HEAD rows and stopped at18/19; inspecting the IDs established the older HEAD baseline and unchanged18 originals. No product/spec/requirement content was changed to make either assertion pass. Initial output is retained in `validation-before-freeze.log`; the parent diagnosis was reported directly and is not a C6 test failure.

### Frozen core for independent review

Manifest: `/tmp/crf-c6-plan-convergence-7XHr6L/core-frozen.json`. Exact before→candidate patches: `frozen-deltas/` in that directory; earlier `deltas/` is superseded. Main inspected the actual patches; the five unaffected patch files remain byte-identical to the inspected version, and the latest implement-board/handoff-only changes were inspected separately. New evidence updates do not change the core hashes.

Paths below are relative to this C6 task directory:

| Core artifact | SHA-256 |
|---|---|
| `prd.md` | `b8dea851a320d0555051bfd4f3a29a6263239d301739e83568a33e085526cf8b` |
| `design.md` | `e01055bce2ad9e678b94a007a342433d5f82fdae36ce8a7f16c6324c981d56e9` |
| `implement.md` | `fded125ea74bc1804a25c0cf63aaddce5443f7dfe9958cff6f921289e8043a9b` |
| `implement.jsonl` | `909638252d5f178f688d5a0cb893b0ffc4a7fede756b75426fbebe008b7b5bce` |
| `check.jsonl` | `4b33f1568b570371cc0a02e58068bd60de3dcbd59855cc7b8df366de00e659e5` |
| `task.json` | `1bf40b38c16f0a8ec913935a5bd7ee2dedcc527dde8441839ce81a5898c84dfc` |
| `research/current-handoff.md` | `f24a7fdb95202f60e9701c10632e0b56f12d58e4ac1678d0f69920d4298c1959` |

### Independent Fable verdict — delivered 2026-11-29

**Planning-ready GO for exactly the seven hashes above. No blocking finding; two LOW wording findings accepted below as binding implementation clarifications.** Main accepts the bounded planning delivery, not C6 runtime behavior. The core was not reopened or edited after review; these notes are part of the implementation handoff, not a claim that future code/tests already satisfy them.

Fable independently read all seven frozen actual patches (design patch in two size-safe chunks), `core-frozen.json` and `before.json`. Their own sha256sum matched7/7; their extraction/diff confirmed C6 requirements11/11 and acceptance12/12 unchanged, task notes-only with planning/null branch, and the existing branch/main baseline. Their parent check found a pre-convergence mtime and RWG-era-only additions, with R1–R18 unchanged. Narrow source checks confirmed recycled-project admission, AgentOperation.project_id and unrestricted bounded audit strings. The reviewer reports no file writes and no pytest/collect-only/build/scale run.

Fable did **not** read or rely on this record, the temporary validator or its logs, and did **not** independently repeat the21 G0 byte counts,31 regression paths,236 backend hashes or11 frontend prefixes. Those are main's executed checks, not independent duplicate test evidence. Their JSONL check only established agreement with the handoff table. Main separately checked the reported design lines before accepting N1/N2. All F1–F9/corrections were confirmed in the frozen actual delta; no high-risk choice or implementation/lifecycle permission is inferred from GO.

### Binding implementation clarifications — do not omit at the owning slice

**N1 LOW — sequence parking union (design.md:68; future assertions at design.md:83; S3a/S3b).**

The phrase "above the scoped maximum" must mean **strictly above max(current ∪ target)** sequence values in the same UNIQUE scope, with distinct positive parking values and int64 capacity checked at preview and rechecked under apply. It must not mean max(current) alone. Example: current survivor visits swap1↔2 while a target-only visit uses3; parking at3/4 would collide with its P3 insert. Another valid shift beyond the current maximum can collide during P4 finalization. That is rollback-safe but incorrectly rejects a valid restore. Add explicit visit and visit-form sequence-shift/swap/target-only cases beyond the current maximum to S3a/S3b tests; prove the P1→P3/P4/P5 ordering succeeds, overflow refuses before mutation, and faults still roll back exactly. This clarifies the existing scoped-maximum bound without changing parking order, schema constraints or the seven core hashes.

**N2 LOW — separate persisted outcomes (design.md:14/42; S1a/S2, with status consumers in S1b/S4).**

Persist **capture outcome and cleanup outcome in two separate status fields**, each drawn from its own subset of the existing closed set. Capture states are `captured|unchanged|checked|skipped_busy|skipped_recycled|skipped_unowned|skipped_changed|deadline_exceeded|failed_limit|failed_invalid|failed_storage|failed_internal`; cleanup states are `cleanup_complete|cleanup_partial|cleanup_suspended|limits_unmet`. Do not implement one column where a successful capture overwrites partial/suspended/unmet cleanup or the reverse. S1a model/status tests and S2 unit/round tests must preserve and expose both results of the same unit, including captured+cleanup_partial and independent reporting of cleanup_suspended/limits_unmet without hiding the capture outcome; phase-not-attempted handling must not misrepresent an old outcome as this unit's success. Keep round status separate, preserve the monotonic high-water guard and last-success/check semantics, and carry the two outcomes through S1b status/preview and S4 host display. This is the implementation reading of truthful closed status, not a runtime/schema/API change made by this document task.

**Disposition:** both findings are carried as binding notes rather than silently changing the reviewed core. They are not presented as code fixes or completed tests. Read these notes before S1a status model authoring and S3a/S3b restoration authoring. The existing handoff and implement board point to this review record; no new requirement ID, task or normative contract edit is introduced.

### Remaining unverified gates / stop boundary

- RWG is verified but uncommitted/unmerged; separately authorized lifecycle/integration and a fresh C6 worktree/baseline precede explicit C6 implementation/start authority.
- S1a still owes RED-first codec/model/exchange/FK-inventory tests, comparable coverage and every F2 scale/export/temp/WAL/RSS/hold/probe profile. Space-skipped evidence is not a pass; measured stops return to the human.
- S2 still owes actual round/deadline/cancellation/drain/retention/corruption evidence. S3b still owes5000-proposal hold/probe and transaction/private-replay/fault tests. S4 mounts and the actual restore→old-page path remain unproved.
- Implementation-owned §16/§17/§18/§19 synchronization, browser/C5/native acceptance, RWG external-caller rollout inventory, real restore and production timing remain separate future work.
- No C6 code tests, coverage, lint/build, performance profiles, browser/service/database or restore operation were run by this planning revision. No commit/merge/push/archive/removal or deployment follows from this planning acceptance.

### Final post-review verification

Main reran the C6 `task.py validate` command (both manifests6/6), the external `validate_plan.py` document checks and `git diff --check` after recording the delivered verdict/N1/N2. All passed; validator output is `/tmp/crf-c6-plan-convergence-7XHr6L/validation-final.log`. A separate read-only SHA-256/assertion check confirmed seven-core hashes still match `core-frozen.json`, all hashes are accurately recorded here, the GO/clarifications are present and this evidence stays below32768B. Main remains clean at `dcccf4f`; no core, business-code or lifecycle action was taken after the independent review. C6 remains planning/unstarted.
