# F final contract triage — main verification (2026-12-15)

## Verdict and boundaries

**BLOCKED / STOP; no automatic round12.** Finisher host-completed/quiescent, returned BLOCKED rather than successful F acceptance. Main verifies findings instead of treating every reported deviation as a defect. No A–E code/tests changed by main or F, no lowering original approved acceptance. F's documented implementation deviations are NOT user approval to waive frozen requirements. Fresh task-wide T, comparable coverage and final audits remain NOT RUN while F/integrated gate is blocked.

Worktree `/home/decade/crf-editor-c7`, task/system-full-backups, HEAD f96a75ad1f7ee6506177b4713e69f9380cc9f090. Finisher `c7F-service-recovery-finish/ac91e55ea6797d611` completed; requested Sonnet, executing identity unexposed. Main70path comparison against `/tmp/c7-F-recovery-finish-before-u21i4514` shows7F-owned doc edits, other63mapped paths unchanged including all54predecessors and both integration tests; no mapped outside scope. Actual7docs include archive (progress said6, final handback7; main uses actual state). Snapshot `/tmp/c7-main-D-recheck-IFWp/F-final-triage-state.json`, status.txt; map419df41ee5c4eec02806b0cb7590c01a6e24fe22c656f2b6f921ce2f2e73b41e, status451080d97df7d6ac4e6682c80f589dfdbdf3b12bdb453af39f0e99fee4927494.

## Verified failures (8 target assertions, grouped causes)

Main temporary script `/tmp/c7-main-D-recheck-IFWp/test_F_contract_triage.py` imports existing hermetic fixtures, uses fresh synthetic SQLite/files only, no production state. All8failures are the intended assertions, no import/setup error.

### D — request/error/selector contract

1. Oversize256KiB+1 JSON body returns413 `SYSTEM_BACKUP_INVALID_INPUT`; frozen `research/multi-task-contracts.md:54` requires413 `SYSTEM_BACKUP_REQUEST_LIMIT`. This is an observable closed-code mismatch (not an acceptance bypass). Source router:74/167; error constant defined but unused.
2. Nonhex32 selector `g*32` passes boundary and returns404 NOT_FOUND instead of400 INVALID_INPUT; `_parse_selector:456–460` checks length only.
3. Nonhex64 report hash `g*64` returns409 RESULT_CHANGED instead of400 INVALID_INPUT; report:498–500 checks length only.
4. Real comparison with valid record IDs and missing form filter returns500 INTERNAL instead of domain422 refusal. Comparison implementation raises `SnapshotError(COMPARISON_FILTER_INVALID,422)`; C7 router catches genericException, not this domain class. Actual real-package request, not comparator mock.
5. A synthetic external report renderer raises the existing `SnapshotError(COMPARISON_LIMIT_EXCEEDED,413)` at the dependency boundary after a real valid comparison/hash; C7 router returns500 INTERNAL instead of preserving safe budget refusal413. This isolates router translation, NOT a measured16MiB report render. Source admin.report_bytes:319–336 calls existing renderer unchanged, router:83–95 lacks translation. Same missing translation also affects existing comparison20k/8MiB caps by source inspection; those large cases NOT run here.

### C — writer limits do not cover sealed output

6. Real zero-active engine with approved test-injectable `BackupLimits(max_manifest_bytes=512)` produces1856byte manifest and publishes `status=complete, usable=True`. Source `_seal:642–664`, manifest builder/to_bytes no byte admission check; read/reconcile uses fixed16MiB. Production16MiB violation was not allocated/measured here; the smaller configured-budget bypass proves missing writer enforcement, source shows no production16MiB guard. A set can therefore be marked usable even when the readers' bound would refuse it at sufficient size.
7. Same real synthetic engine with `max_files=2` publishes4manifest entries (`complete,usable=True`). Inventory checks only copied source files (`system_backup_inventory.py:431–458`); generated/final DB/name-index/sidecars are not checked together before seal. Need final total-file admission, not only captured-files budget. Reported missing separate100000formal-record counter is a static fact, but no independent100001record run was performed and no claim that it is an independently demonstrated bypass: validate its relationship to final entry/count bound instead of inventing scale evidence.

### A — root exclusion omits program source

8. With module `__file__` pointed into a wholly synthetic repo and backup path beneath that repo's backend/src, `backup_root` accepts/creates private backup layout instead of refusing. Only `/tmp` paths created; actual project source untouched. Source storage:150–167 excludes frontend/assets/backend/uploads but not backend/src. Approved design:13 forbids program/source overlap. Arbitrary template/temp exclusion is broader than this demonstrated source-root omission; do not ban all `/tmp` or invent a destination registry. Any required expansion to unavailable runtime-root knowledge must be discussed explicitly.

## Findings not promoted to extra runtime blockers

- C3 report producer limit16MiB (`design_revision_report_service.MAX_REPORT_BYTES`, existing cross-stack§19) vs existing64MiB original/report transport guard are DISTINCT layers. Frozen wording promises use of original download guard and unchanged C3 behavior; do not blindly raise producer limit to64MiB or advertise report support up to64MiB. Clarify the two layers in docs while preserving both protections, no capacity relaxation.
- Two identical `_project_logo_paths` definitions at service:391/400 are statically confirmed redundancy (present before F, task-owned code), not a separately reproduced data-loss/runtime failure. Keep as quality finding, not justification for unrelated refactor or inflated defect count.
- F's full docs/JSON/link checks are self-reported until main final diff/validation; they do not compensate for these contract failures. Existing current5backend integration+42node tests still pass evidence is valid because both test files/predecessors are unchanged by finisher, but those suites do not cover the8new assertions.

## Main command / result

From task backend, installed `/home/decade/.venvs/crf-editor/bin/python`, test-only proxy scrub, explicit PYTHONPATH for tests/backend, private pycache/basetemp:

```bash
python -m pytest -p conftest /tmp/c7-main-D-recheck-IFWp/test_F_contract_triage.py -q --tb=short -p no:cacheprovider --basetemp=/tmp/c7-main-D-recheck-IFWp/F-triage
```

Original exit1: **8failed/34warnings/2.53s**. Log `/tmp/c7-main-D-recheck-IFWp/F-triage.log`. `git diff --check` original0 for tracked diff. No code repair attempted; new initial reproductions are NOT failed repair rounds/two-failure diagnosis trigger. Historical budgets remain; latest granted repair is11, no automatic12. No whole coverage/large-scale/browser/native/production/power-cut evidence. No real DB/config/credentials/uploads/services/Git mutation/dependency/external transfer.

## Proposed consolidated next action — requires explicit user approval

ONE additional round12 with ONE Opus accountable backend writer over EXACT6files:

- A: `backend/src/services/system_backup_storage.py`, `backend/tests/test_system_backup_storage_safety.py` — reject demonstrable program-source overlap without banning valid trusted temporary test/operator directories or weakening approved trusted-UID/static-entry boundary.
- C: `backend/src/services/system_backup_service.py`, `backend/tests/test_system_backup_publication.py` — bounded admission of canonical manifest bytes and final total files/normalized record budget before write/publication; respect injected limits, preserve old usable points and failure outcomes. No capacity increases/memory whole-DB scans or predecessor architecture redesign.
- D: `backend/src/routers/system_backups.py`, `backend/tests/test_system_backup_api.py` — strict lowerhex selectors/hash; REQUEST_LIMIT413 for request/query caps; allowlisted safe SnapshotError translation with explicit documented comparison422/limit413 semantics, no raw values, generic unexpected errors remain safe500/no-store.

Main runs agy minimized dispatch review first per latest repair preference, then fresh Opus writer (previous owners all quiescent), durable RED first, preserved original main probes/8newprobes/affected regressions. No parallel backend writers. Main owns exact frozen error-table clarification: preserve §19 safe comparison codes/statuses by explicit allowlist in C7 (add safe comparison codes if needed), not reinterpret legitimate budget/filter refusal as INTERNAL or rewrite promise to match500. This interface detail must be part of approval, not worker discretion.

After a passing return, main takes F's remaining doc alignment/acceptance ownership within EXISTING F16scope, removes only now-resolved deviation notes/clarifies separate producer-vs-transport limits; no fresh broad F implementation or code rewrite. Then genuine completed integration freeze, NEW Sonnet testing-only T and final agy/Fable-fallback+separateFable audits. Main F ownership transfer,6file writer and additional round require user coverage; this proposal grants none by itself. Existing no real data/services/dependencies/Git/cleanup boundary and all counters persist; no automatic13. Missing needed file/primitive => BLOCKED and ask, not scope drift.
