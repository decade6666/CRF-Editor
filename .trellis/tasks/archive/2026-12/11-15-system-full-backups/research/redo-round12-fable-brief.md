# Round12 concentrated backend repair — Fable (2026-12-15)

## Authority / one writer

Human answered the main consolidated round12 approval question with **“这次agy审查然后fable执行”**: approve the proposed bounded6file correction with Fable replacing the proposed Opus implementer, after agy dispatch review. Main also owns frozen error-table clarification and remaining F doc alignment within original F16scope after source quiescence. No other models/roles change; no budget reset/automatic round13. This is ONE additional consolidated delivery, not new rounds per A/C/D defect. All prior writers host-completed/quiescent; none reachable at prelaunch. One fresh Fable accountable writer over all6files, no concurrent backend worker. Main writes metadata only while you implement.

Worktree `/home/decade/crf-editor-c7`, task/system-full-backups, HEAD f96a75ad1f7ee6506177b4713e69f9380cc9f090. Existing parent task in_progress; child jobs-api used as repair context. Do not create/reinitialize task/worktree/branch. All older CURRENT/Opus/D17/round10/round11 ownership statements are history where superseded here. Requested Fable/actual model identity unexposed; no model-diversity claim. Progress exception ONLY parent relay-progress-D.md (same one accountable writer for this combined repair); do not edit A/C/F progress or main relay-state/manifests/docs.

## EXACT6 writable source/test paths

1. backend/src/services/system_backup_storage.py
2. backend/tests/test_system_backup_storage_safety.py
3. backend/src/services/system_backup_service.py
4. backend/tests/test_system_backup_publication.py
5. backend/src/routers/system_backups.py
6. backend/tests/test_system_backup_api.py

Everything else READ-ONLY: other A/B/C/D/E/F source/tests, system_backup_types.py, errors.py, manifest.py, conftest/config/package/build/runner, all task/docs/spec/index/history except own progress. Own unique OUTSIDE-repo `/tmp/c7-round12-Fable-<unique>` synthetic evidence/cache/temp allowed. No seventh source/test or extra copies in repository. If unowned primitive/caller/fixture genuinely required, BLOCKED with exact evidence; no hacks or weakened assertions. No recursive helpers/agy/external source/log transfer, Git mutation/commit/stage/merge/push/reset/clean/branch/worktree or artifact deletion/reversion. No dependency/install/runner/CI/provider/permission/config changes, real DB/config/credentials/uploads/browser/services/8888/systemd or real backup/restore/cleanup. Synthetic hermetic engine/API tests and `.env.example` read-only source are allowed; no new credential generation or token logging. Read-only git diff/status/rev allowed.

## Inputs / established reproduction

Read this brief first, child manifests/PRD/implement, parent `research/F-main-contract-triage.md` and frozen `research/multi-task-contracts.md`; relevant source/spec ranges only. Main ran8synthetic assertions: all8fail intentionally in2.53s without setup errors, exact-source evidence/observed statuses and limits in triage. No need to re-explore architecture, inspect real runtime state or treat F deviation notes as authority to waive requirements. F owns documents only, stopped; current E zero-generation and hex32 fixes, D2 verified protection/pin/warnings, original10probes and218regressions previously PASS. Preserve these.

Main probes `/tmp/c7-main-D-recheck-IFWp/test_F_contract_triage.py` (8), test_boundaries.py (7), test_round9_remaining.py (3), test_policy_generation.mjs, test_incarnations.mjs are READ-ONLY coordinator acceptance; may read, DO NOT run/edit/clean/rewrite expected outcomes. Main reruns after host return. You add durable regression tests in EXACT three owned test files.

## A — exact program-source exclusion, no threat-model change

Known source defect: backup_root excludes repository frontend/assets/backend/uploads but accepts `<synthetic repo>/backend/src/private-backups`. Approved root rules already disallow program/source overlap; this is not a new global path ban.

- Keep existing exclusions and absolute-path normalization/trusted-path checks. Add declared runtime program roots `repo/backend/src` and `repo/agent_bridge` to the same exclusion-overlap policy as existing frontend/assets. `repo` is the existing module-location derived root (`Path(__file__).resolve().parents[3]`). Reject equality, descent AND ancestry (symmetric `_overlaps`) against declared program roots. A root elsewhere in a trusted data directory stays valid; do NOT reject every path under OS `/tmp`, all repository sibling data, or invent a template/temp path registry.
- Preserve current static symlink/nonregular/hardlink/owner/mode/ancestor checks and WAL+FULL; do not normalize a symlink into an accepted root or claim same-uid race-proof SQLite inode binding. Use existing lexical absolute normalization and trusted traversal; comparisons don't replace static validation.
- Synthetic A tests may temporarily patch internal module `storage.__file__` (or an owned private resolver if minimally factored) into a wholly synthetic repo. No public hook/API or actual source-directory writes. Test equal/descendant/ancestor refusal, no layout/control side effects on refusal, existing positive private custom roots, old symlink/FIFO/permissions/collision/durability behavior.

## C — prepublication bounds on EXACT output

Known probes: actual zero-active engine with `max_manifest_bytes=512` publishes1856canonical bytes complete+usable; `max_files=2` publishes4manifest entries. Preserve declared production caps, do not relax readers or increase capacity.

- Count FINAL whole set files: copied owned files + generated originals/assets + every record sidecar + captured project name index + recovery DB + manifest itself. Each distinct physical/logical member once, no recursive source scan. Reject if `len(final_entries)+1 > context.limits.max_files` before writing manifest/publication. No omission/truncation/pre-delete; old usable sets and live source unchanged.
- Measure the EXACT `built.to_bytes()` canonical UTF8 blob that would be written (no added newline unless it is in that actual blob), require bytes <=context.limits.max_manifest_bytes before file write/publication. Enforce equality accepted, +1 refused. Keep existing DB/set/stop/deadline/fsync/transaction/admission/pin/provenance semantics. No whole-DB byte read or MEMORY/OFF changes.
- Normalized record cap100000 includes ALL final formal sidecar descriptors: captured completed formal records (including recycled) + newly generated active-project records, each actual record once; quick/private records remain recoverable inside DB, not counted as normalized formal originals. Enforce before manifest write/usable completion, not only inventory source file count.
- Do NOT add public BackupLimits field or edit types.py. Define a private C-service count validator accepting `(count, *, limit=100000)` or equivalent immutable INTERNAL per-call threshold. Production uses approved100000 default; tests can call its tighter keyword to exercise exact bound and +1 without allocating100001records or monkeypatching global constants. Prove the actual seal path invokes this validator with len(all sidecar descriptors) using a spy that calls through, not replacing the check. No public/config/env threshold changes. `BackupLimits` existing max_files/max_manifest_bytes remain direct immutable injection for actual engine tests.
- Durable tests: real zero-active/tiny synthetic engine refuses injected manifest/file overflow BEFORE manifest/catalog usable publication; equality/positive capture passes; failed attempt keeps prior point. Unit record-count equality/+1 and production-call-through binding, no invented full-scale claim. Do not fix unrelated duplicated helper definitions or refactor whole service to satisfy line counts.

## D — exact boundary rules and CLOSED domain mapping

- Query before_id/after_id EXACT full-string lowerhex32; report result_hash EXACT full-string lowerhex64 (`[0-9a-f]` only). No coercion/strip; reject uppercase/nonhex/leading/trailing whitespace/newline/short/long with400 SYSTEM_BACKUP_INVALID_INPUT. Preserve valid missing record404 and changed well-formed hash409 SYSTEM_BACKUP_RESULT_CHANGED. Positive integer form_id validation consistent between compare/report; unknown/duplicate selectors remain closed.
- Body/query size refusal uses413 SYSTEM_BACKUP_REQUEST_LIMIT (existing defined constant may be imported from read-only errors.py). Malformed/duplicate body400INVALID_INPUT unchanged; caps256KiB, policy64KiB, query4096 unchanged; auth/no-store and safe detail preserved.
- Main owns policy/spec table; writer implements mapping INSIDE owned router only, not errors.py/seventh source. Add catch for existing SnapshotError before generic Exception, based on the following EXACT `(code,status_code)->fixed detail` allowlist. Never echo raw `str(exc)` or arbitrary internal values. For unknown code, unexpected status pairing or unexpected exception preserve fixed generic500 SYSTEM_BACKUP_INTERNAL. Do not translate arbitrary error.status blindly.

| Exact code | HTTP | Exact fixed Chinese detail |
| --- | --- | --- |
| COMPARISON_FILTER_INVALID |422|比较筛选范围无效|
| COMPARISON_PROJECT_MISMATCH |422|仅支持同一项目的历史记录比较|
| COMPARISON_RECORD_INVALID |422|历史记录内容无效，无法比较|
| COMPARISON_RECORD_NOT_FOUND |404|历史记录不存在|
| COMPARISON_LIMIT_EXCEEDED |413|完整差异或修订说明超出处理上限，未返回截断结果|
| SNAPSHOT_SCHEMA_UNSUPPORTED |409|历史记录版本不受支持，请使用兼容版本|
| SNAPSHOT_INVALID |422|历史记录设计数据无效，无法比较|
| SNAPSHOT_LIMIT_EXCEEDED |413|历史记录设计超出处理上限，未执行比较|

These controlled codes are explicitly approved §19-compatible clarification to C7's frozen error allowlist, NOT worker invention or permission to echo arbitrary domain detail. Main updates frozen table before dispatch; all other APIs/JSON envelopes/error behavior unchanged. Additional discovered domain code needing supported semantics => Open Question/BLOCKED, not add arbitrary mapping.

- Tests: real TestClient + valid synthetic sealed package with absent form filter ->422FILTER_INVALID, source-dependent budgets translated to safe413; known renderer-budget SnapshotError at EXTERNAL renderer boundary may be patched to raise (allowed) after real valid comparison/hash. Do NOT mock router validator/mapping logic under test. Assert exact safe fixed messages, no private injected exception text, no-store, correct codes/status, unknown/mismatched code generic500 and preserved auth401/403. Positive comparison/report path remains usable; no changes to C3 services.

## Report cap and deferred quality findings

Report producer16MiB (existing §19/C3 service) and original/report transport64MiB guard are separate protections, preserve both; no64MiB report capacity promise. Duplicate _project_logo_paths is quality-only, not part of this repair. No arbitrary template/temp exclusion expansion or production100001record scale run promised. Main F docs will align after your return; you do not edit them.

## TDD / exact agreed verification / stop boundary

Add and run durable tests for A/C/D before source edits, retain real RED failures/positive controls. Normal in-delivery TDD implementation/test setup/owned formatting correction is allowed. Count targeted issue repairs under existing two-failure rules; second unresolved issue failure => report checkpoint to main and STOP, never dispatch diagnosis. Once completed repair is evaluated by the AGREED integrated command below or coordinator post-handback acceptance and still fails original criteria, this ONE additional consolidated delivery is exhausted: STOP/preserve delta, no blind further repair/new model/round13. Initial RED and setup/invocation-only failures aren't repair rounds. Scope/capability/unowned-fixture failure stops immediately, not permission for hacks.

Installed Python `/home/decade/.venvs/crf-editor/bin/python`; explicit `cd /home/decade/crf-editor-c7/backend` EVERY command; test-only proxy scrub, own unique `/tmp/c7-round12-Fable-*` evidence/pycache/basetemp, `-p no:cacheprovider`. Exact agreed regression (not full suite):

```bash
python -m pytest tests/test_system_backup_storage_safety.py tests/test_system_backup_publication.py tests/test_system_backup_capture.py tests/test_system_backup_manifest.py tests/test_system_backup_reader.py tests/test_system_backup_api.py tests/test_system_backup_jobs.py tests/test_system_backup_retention.py tests/test_system_backup_file_mutations.py tests/test_system_backup_integration.py -q --tb=short -p no:cacheprovider --basetemp=<own-evidence>/agreed-green
python -m ruff check --select F src/services/system_backup_storage.py src/services/system_backup_service.py src/routers/system_backups.py tests/test_system_backup_storage_safety.py tests/test_system_backup_publication.py tests/test_system_backup_api.py
python -m ruff format --check src/services/system_backup_storage.py src/services/system_backup_service.py src/routers/system_backups.py tests/test_system_backup_storage_safety.py tests/test_system_backup_publication.py tests/test_system_backup_api.py
```

Targeted subset RED/implementation checks allowed first. No full backend/frontend/build/coverage/install (fresh T later). Formatter only6owned files if needed. Read-only regressions may run; cannot edit unowned fixture/test to get GREEN. Do not run main-held probes.

## Return

Compact English: exact6path delta/own progress, RED per requirement command/original exits/evidence before source, agreed GREEN commands/exits/counts/logpaths, HEAD/per-file SHA mapping and sorted compact JSON mapping hash/status hash, source/test omissions and no production-scale/browser/native/coverage claims, unresolved BLOCKED/FAIL, quiescent. Main reviews actual diff/security/scope and reruns original probes/fresh8probes, then aligns F docs under separate approved main ownership. Local GREEN is not fresh independent T/final acceptance/model-identity proof. Successful integrated freeze precedes NEW Sonnet testing-only T and primary agy/Fable-fallback + separate Fable readonly final audit. No helper recursion.

## agy predispatch review

Authorized deidentified abstract4848UTF8bytes from existing /tmp, exactly one JSON stdin user event; strict session-only denied file/write/command/browser/network/MCP tools with archived observed denial proof. Requested gemini-4-neon-medium/actual identity unexposed. Original exit0/stderr empty/malformed0/tools0/structured SUCCESS/nonempty **NEEDS_CHANGES**. No source/diffs/logs/private identifiers transferred. All5amendments adopted: closed exact mapping and code-vs-spec ownership; private per-call record-bound injection/counting/canonical-byte definition; symmetric source containment and synthetic module hook; local TDD vs final agreed-delivery failure; strict fullmatch and external-renderer mocking plus exact commands. No second call/reviewer shopping or code-safety PASS.
