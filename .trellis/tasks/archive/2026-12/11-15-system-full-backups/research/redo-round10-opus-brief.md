# Round10 D2-only repair — reviewed dispatch for Opus (2026-12-15)

## Current authority / ownership / history

User explicitly instructed: “agy审查派发内容，然后派发给opus执行修复” after main proposed a two-file repair for the three remaining D2 defects. This grants ONE additional consolidated round10 and one fresh Opus-requested writer for that exact scope, conditional on predispatch agy review and local adoption of in-scope corrections. It does not change the implementation model for other slices or fresh T, the final-review policy, existing repair/issue counters, or any safety/Git/data boundary. No automatic round11.

D round9 and E writers host-completed and are quiescent; latest host lists no reachable agents. Work only in existing `/home/decade/crf-editor-c7`, branch `task/system-full-backups`, HEAD `f96a75ad1f7ee6506177b4713e69f9380cc9f090`. One D2 writer; main owns every other file, task metadata and acceptance. Current A/B/C, D1/D3–D7 and E1 passed local main checks, but D gate failed; F/T/final audits remain NOT RUN. Historical scopes/failures and E incident remain intact. Main will record exact prelaunch snapshot/handle in relay-state; do not reinitialize task or create worktree/branch.

## EXACT writable files

1. `backend/src/services/system_backup_retention.py`
2. `backend/tests/test_system_backup_retention.py`

Only task-artifact exception: `.trellis/tasks/11-15-system-full-backups/relay-progress-D.md` (compact English status snapshot). Temporary synthetic test inputs, command evidence, pycache and pytest basetemp may be written under your unique OUTSIDE-repository `/tmp/c7-round10-D-<unique>` directory. No other project source/test/task/config/runner/lockfile writes, new source/test files, copies into repository, cleanup/removal/reset/reversion of original/source artifacts, Git mutation, recursive dispatch or agy calls. Read-only `git status`, `git diff`, `git rev-parse`, source/hash inspection are permitted. No commit/add/merge/push/reset/clean/worktree/branch lifecycle.

All API/jobs/transport/inventory tests and all other production callers are READ-ONLY. A necessary fixture correction is allowed ONLY inside owned retention test file and only with a concrete reason preserving actual stronger requirements; no weakened assertions. If a caller outside the2files strips warnings or a read-only test has an incompatible fixture, report FAIL/BLOCKED with evidence and STOP; never edit a third file or add compatibility hacks to this service. Source architecture/dependencies/HTTP envelopes remain unchanged.

## Read inputs

Read this brief FIRST, child implement/check manifests and child PRD/implement; parent `research/redo-round9-main-result.md`, `research/multi-task-contracts.md`, parent design retention/safety sections and relevant backend specs. Earlier round9 `CURRENT`/17file/model authority is superseded ONLY by this scoped round10; do not use older broad scopes as write permission. Reuse current reader/control/storage primitives read-only. Main original probes `/tmp/c7-main-D-recheck-IFWp/test_boundaries.py`, `test_round9_remaining.py`, `test_incarnations.mjs` are main-owned READ-ONLY evidence; do not modify, run, remove or rewrite their expected outcomes. Main rechecks them after return.

## Stable defects / acceptance mapping

### A — no safe point means no destructive action in EVERY path

Round9 main repro: valid explicit-delete preview, then every set DB member is corrupted; `_hold_last_good` yields None but explicit-delete continues to target tombstone and `_unlink_exact`. Main intercepted BEFORE actual unlink. Close this omission without bypassing any identity/admission check.

- Explicit delete, normal cleanup and automatic retention all establish/protect an actually content-verified last-good point before destructive work. No catalog-only proof; hold correct reader lease and own durable pin across deletion. Never release another operation's pin.
- For a known target with valid binding, loss of ALL safe points (including after preview) causes NO target tombstone/unlink and returns existing cleanup result envelope: `removed_ids:[]`, `residual_bytes:0`, `cleanup_complete:false`, existing `SYSTEM_BACKUP_NO_SAFE_POINT` warning. Normal/automatic cleanup use the equivalent outcome and warning; no false applied/complete success for an unsafe refusal. Preview shows no eligible deletion candidates when no safe point can be proved.
- Preserve current ordering of invalid/expired/actor/hash/operation/policy/target mismatch checks (e.g. mismatched target409 `SYSTEM_BACKUP_PREVIEW_MISMATCH`) BEFORE retention side effects. Unknown explicit target remains404 `SYSTEM_BACKUP_NOT_FOUND`, even with empty store; empty-catalog no-op applies ONLY to normal/automatic cleanup and remains a successful empty no-op, not an unknown-target success. With verified safe point present, latest/pinned/unverified target refusal keeps409 `SYSTEM_BACKUP_PROTECTED` as already supported.

### B — verification failures must not remain usable deletion candidates

Round9 main repro: corrupt40day-old catalog-usable set + newer intact sets; actual verification identifies corrupt ID but `build_verified_candidates` discards it, so the old set remains age-eligible.

- Carry verified/unverifiable findings into in-memory candidate usability and existing protection reasons for preview AND execution. Corrupt/missing/unknown-format points cannot remain deletion candidates simply because catalog `usable` was once true.
- Corrupt/unknown-format sets are protected across ALL paths: explicit deletion as well as normal/automatic cleanup. With another valid safe point, return existing protected behavior on explicit corrupt target, not unlink. With no safe point, follow A's safe refusal/warning. Do not alter persistent catalog usability or business DB merely to make display/tests pass; actual retention eligibility must be truthful, and no unverified set may be destroyed by these paths.
- Keep manual/latest/active/read/restore pins protected, preserve original snapshot identity/case/free text. Reuse shared verified eligibility/safe-point helpers rather than adding three unrelated partial guards; do not redesign or change read-only predecessors. Public fast informational catalog display is not proof of destructive eligibility; if correct destruction needs changes outside these2files, STOP and report.

### C — preserve and surface warning through all existing envelopes

Round9 main repro: preview valid cleanup, then all sets corrupt; execution refuses deletion but returns `warnings:[]`. `_cleanup_result` drops warnings and execution discards verification warnings.

- Return actual bounded safe verification/no-safe-point warnings via preview, cleanup result and `AutomaticRetentionOutcome`; no paths/raw exceptions/private values in warning detail. Use existing warning/error vocabulary where possible, no public schema additions.
- `_cleanup_result` must accept/forward warnings without mutable-default/shared-state hazards; leave successful normal result semantics intact. A no-safe-point refusal is incomplete, not silent success.
- Confirmed current route contract: both ordinary cleanup and explicit DELETE directly return `retention.cleanup`'s `{cleanup_complete,removed_ids,residual_bytes,warnings}`; `CleanupPreview` already contains `warnings` and `protected`; `AutomaticRetentionOutcome` already contains `warnings`. Thus no router/DTO/frontend changes are needed merely to propagate existing fields. If actual caller requirements nevertheless force another file, BLOCKED, not an envelope change.
- Preserve completed backup outcome when automatic cleanup fails; do not relabel a complete sealed backup as failed. Preserve exact request-target/actor/hash/TTL refusal and scheduled-only automatic eviction.

## Tests first / bounded implementation

Add durable tests in owned test file for A/B/C and RUN RED BEFORE source edits; report original failures and map each to A/B/C. Existing7probe behavior and3remaining probes are main acceptance and remain unchanged. Extend positive/negative coverage: explicit/normal/automatic, corruption before versus after preview, all-corrupt/no-good, corrupt old + newer good, all catalog-unusable, empty catalog/unknown target precedence, successful exact-target deletion, pins/read-removal race and warning preservation. Use real synthetic sealed-member fixtures with hashes; mock only external/fault boundaries, not the retention policy under test. Instrument and assert zero target tombstone/unlink on refusal. Tiny sealed fixtures prove member-integrity/control-flow, not full SQLite restore acceptance. If test requires full valid snapshot fixture, create it synthetically within assigned test file/temp root; no real runtime input.

One additional consolidated repair delivery is authorized. Normal RED-first incremental implementation and pre-delivery local test/lint correction remain in scope, but after a completed targeted repair is evaluated against the agreed verification below and still misses original A/B/C criteria, report failure/BLOCKED and STOP—do not repeat blind production repairs, reset counters, switch model, edit held-back probes or wait until a polished final report to conceal failed verification. Expected TDD RED and setup/invocation-only errors are not failed repair rounds. This does not authorize a second consolidated delivery or bypass the same-issue checkpoint. On second unresolved issue failure main alone owns independent diagnosis; worker must pause, not launch peers/agy.

## Exact validation / evidence

Use `/home/decade/.venvs/crf-editor/bin/python`; every Bash call explicitly `cd /home/decade/crf-editor-c7/backend`. Unique `tempfile.mkdtemp(prefix='c7-round10-D-')` OUTSIDE repo for evidence. Scrub proxy variables ONLY for backend test processes; preserve normal CLI environment otherwise. Per-root `PYTHONPYCACHEPREFIX`, pytest basetemp and `-p no:cacheprovider`. Existing hermetic conftest only; no edits to conftest/config/environment/private values. No full suite/build/install/coverage while implementing.

RED: run newly added owned cases before source edit, exact method/test IDs and original exit in report. GREEN agreed targeted regression:

```bash
python -m pytest tests/test_system_backup_retention.py tests/test_system_backup_api.py tests/test_system_backup_jobs.py tests/test_system_backup_file_mutations.py -q --tb=short -p no:cacheprovider --basetemp=<own-evidence>/green
python -m ruff check --select F src/services/system_backup_retention.py tests/test_system_backup_retention.py
python -m ruff format --check src/services/system_backup_retention.py tests/test_system_backup_retention.py
```

Formatting correction with existing formatter ONLY on2owned files is permitted; no global formatter or out-of-scope fixes. Any read-only regression fixture/caller failure is STOP, report rather than adding hacks/loosening assertions. Main after return runs immutable original7 +3remaining probes, affected D/inventory regression and actual scope/diff/security review. Worker must not run main probes. No full integration/F while return gate fails.

For deterministic before/after owned hash: mapping `{repo_relative_path: sha256(file_bytes).hexdigest()}` for these EXACT2paths; serialize `json.dumps(mapping,sort_keys=True,separators=(',',':')).encode()` and SHA256 that value. Record each hash + mapping hash + HEAD + `git status --porcelain --untracked-files=all` SHA256; status content must not dump secrets. Main retains broader54source predecessor snapshot for scope detection. Read-only Git inspection allowed; no state-mutating Git.

## Safety and return

No real DB/config/credentials/uploads inspection, real backup/restore/cleanup, services/8888/systemd, external code/diff/log transfer, dependencies/runners/CI changes. All behavior tests use newly created synthetic tmp inputs. Preserve evidence and deltas on FAIL/BLOCKED; no cleanup/delete/revert without user permission. Required capability/ownership expansion means report exact need and STOP.

Compact English report: Files Modified (2paths only), RED command/tests/original exit/log, GREEN commands/original exits/counts, owned-file hashes/mapping hash/HEAD/status hash, warnings/remaining doubts, omissions (full coverage/browser/native NOT RUN), quiescent. Own `relay-progress-D.md` only task write. Local green is not independent testing/final acceptance. Successful main gate allows already-approved F; fresh Sonnet task-wide testing-only T and final agy/Fable-fallback plus separate Fable audits remain required. No verified identity/diversity claims.

## Predispatch agy review / dispositions

Bounded authorized abstract review: payload5203UTF8bytes, existing `/tmp` context, exactly one JSON stdin user event, strict session-only denied file/write/command/network/MCP tools, archived observed read-denial capability proof. Requested `gemini-4-neon-medium`; actual identity unexposed. Original exit0, stderr empty, malformed0, tool events0, structured SUCCESS/nonempty response, content **NEEDS_CHANGES**. Not a code review or acceptance. No real source/diffs/logs/paths/data sent; real identifiers expanded only locally.

Six amendments adopted locally: (1) fixture edits only owned test file, read-only regression/caller failures stop; (2) corrupt protected on all paths and unknown-target/empty precedence; (3) existing envelopes confirmed above, no schema invention; (4) explicit own temp/evidence/cache exception; (5) deterministic owned hash and read-only Git allowance; (6) RED mapping A/B/C and bounded local TDD versus completed failed repair distinction, no expanded rounds. No second reviewer-shopping call or new authority.
