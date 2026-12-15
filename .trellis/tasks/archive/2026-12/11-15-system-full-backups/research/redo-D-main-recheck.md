# D return gate — main-session recheck (2026-12-13)

## Verdict and authority

**FAIL / STOP.** D's initial native writer has host-completed and is quiescent; no replacement writer was launched. Its own GREEN is not acceptance. Main reproduced seven D failures and one E cross-stack defect (two validators). F, fresh task-wide T, coverage comparison and final independent audits remain NOT RUN. Original repair counters and all explicit extra allowances remain unchanged: round8 is the latest allowance; **no automatic round9**.

No D/E functional source/test fixes were made by main. Main performed only the separately approved ongoing reconciliation of `backend/tests/test_system_backup_file_mutations.py`: ten exact D sinks, no wildcard exclusions or weakened AST assertions. Required security-sensitive return review is FAIL; unsafe retention/publication is not enabled on any real data or service.

## Lifecycle / state evidence

- Worktree `/home/decade/crf-editor-c7`, branch `task/system-full-backups`, HEAD `f96a75ad1f7ee6506177b4713e69f9380cc9f090`.
- D requested Sonnet; exposed actual model identity unavailable. Native handle `c7D-jobs-api/a9a13cea2acacf6bf` host-completed; no reachable C7 agent in current host listing. This is main-session checking, **not fresh independent testing or independent review**.
- Before D: `/tmp/c7-waveD-before-a160eevr/manifest.json`; 17 assigned paths, six existed. After: 16/17 changed (background-jobs flag test unchanged), all 17 present. C's accepted round8 eleven-file hash map is unchanged.
- Main test-source snapshot: `/tmp/c7-main-D-recheck-IFWp/review-state.json` and `review-status.txt`; status SHA256 `fffd8c1ba36bbe0d33513921bc9a9e08d228ed03fcc994e84dc5b82e10739a19`, dirty tracked/untracked file-map SHA256 `eff42b2175c98440d23948caeae79b7f77e81c99f37bca09140362ace964a842`. These precede this report/relay-state documentation-only edits. Do not infer fresh A/B/E byte comparisons from the narrower C map.
- Evidence root `/tmp/c7-main-D-recheck-IFWp`. Temporary reproductions use existing hermetic conftest and synthetic fixtures only. Tiny hand-built set fixtures exercise member verification/retention/transport routing; they are not faithful-database restoration acceptance.

## Confirmed defects

| ID | Failure and evidence | Source anchor | Acceptance |
| --- | --- | --- | --- |
| D1 | A delete preview submitted with requested target B reaches A's `_unlink_exact` boundary. A fault spy raises BEFORE unlink; no member deletion performed. `target_set_id` argument is ignored in favor of stored target. | `backend/src/services/system_backup_retention.py:654–678` | Frozen delete preview binding; R3/R7 |
| D2 | With two newer catalog-usable synthetic sets' DB members corrupted, the only content-intact old point remains eligible. Protection uses catalog latest/usable flags, not a verified/pinned last-good point; execute does not establish one either. Probe checks preview eligibility, not actual destruction. | `backend/src/services/system_backup_retention.py:214–238,393–418,685–700` | Design:93, AC6; corruption/unknown must not sacrifice last good point |
| D3 | With synthetic valid C6 protection headroom 2000 bytes on the same device, fake free space `1GiB + payload + 100` admits ZIP spooling, despite required additional 4000-byte reserve. Both checks use only floor+payload; no reserve/device/accounting validation. | `backend/src/services/system_backup_admin.py:395–431` | Design:75–77,97; AC6/7 |
| D4 | Public manual POST with unavailable host returns409 yet leaves durable run `accepted`; claim occurs before availability/submission and no terminalization/release follows the refusal. | `backend/src/routers/system_backups.py:245–255` | R3, bounded single-owner admission; replay-first is not new-run admission without capability |
| D5 | On startup, a publishing manual run reaches the supplied reconciliation boundary and is promoted, while the current-actor validator (injected revoked result) is never called: authorize0/promote1. This is a worker gate test with a recording reconciler, not an end-to-end restored-user test. | `backend/src/services/system_backup_worker.py:119–158` | Design:47,59; revoked/removed/demoted actors must not obtain new usable manual publication |
| D6 | Public policy-preview HTTP request containing duplicate JSON object keys returns200, not required400. Closed Pydantic fields do not reject duplicates already collapsed during JSON parsing. | `backend/src/routers/system_backups.py:68–119`; frozen `multi-task-contracts.md:26` | Strict unknown/duplicate query AND body contract |
| D7 | An actual scheduled host cycle completes its injected backup engine and durable due/run state, yet none of the existing retention planner/selector/executor paths is invoked. Whole worker/scheduler/background call-chain inspection confirms no automatic retention wiring. | `backend/src/services/system_backup_worker.py:162–205,257–291`; `backend/src/background_jobs.py:226–249` | R7; automatic scheduled-group age/size retention |
| E1 | Direct import of actual frontend validator: hex32 project/detail incarnations both false; changing only incarnation to integer makes both true. D/C correctly preserve real hex32 strings. | `frontend/src/composables/useSystemBackups.js:156–164,189–198` | R3/AC7; retain actual identity, never fabricate integer incarnation |

Further suspicions (ZIP64, preview catalog-generation semantics, byte-cap arithmetic, transport reauthorization/cleanup, connection lifetime) are **not promoted to verified findings here**. No blind fixes or scope expansion are authorized by this list.

## Verification results

All commands run from the task worktree; Python interpreter `/home/decade/.venvs/crf-editor/bin/python`. Test processes unset only proxy variables, use task-owned `PYTHONPYCACHEPREFIX`/`--basetemp`, and disable pytest cache. No real config/credentials/DB/uploads were opened; no real backups/restores/cleanup, production service/8888/systemd, dependency or Git lifecycle operations.

### Assigned D and integration checks — PASS

From `backend/`:

```bash
python -m pytest tests/test_system_backup_api.py tests/test_system_backup_jobs.py tests/test_system_backup_scheduler.py tests/test_system_backup_retention.py tests/test_system_backup_transport.py tests/test_restore_writer_inventory.py tests/test_background_jobs_flag.py tests/test_quick_history_loop.py tests/test_docx_temp_isolation.py -q --tb=short -p no:cacheprovider --basetemp=/tmp/c7-main-D-recheck-IFWp/pytest
```

Original exit0: **148 passed /99 warnings /11.02s**. Log `pytest.log`. No coverage measured; no floor/no-decrease claim.

### Supplemental D boundary checks — FAIL

From `backend/`, set `PYTHONPATH` to task `backend/tests:backend`, then:

```bash
python -m pytest -p conftest /tmp/c7-main-D-recheck-IFWp/test_boundaries.py -q --tb=short -p no:cacheprovider --basetemp=/tmp/c7-main-D-recheck-IFWp/extra-pytest
```

Original exit1: **7 failed /47 warnings /1.40s**. Every failure is the targeted assertion (no setup/import errors). Log `extra-tests.log`; temporary script `test_boundaries.py`. This is initial reproduction, not a failed implementation repair round.

### Frontend seam — FAIL

From `frontend/`, `node --input-type=module -e` imports actual `isSetProject/isRecordDetail` and tests synthetic valid-shaped payloads, changing only incarnation type as a control. Exact same probe is retained as `/tmp/c7-main-D-recheck-IFWp/test_incarnations.mjs` and rerun with `node /tmp/c7-main-D-recheck-IFWp/test_incarnations.mjs`; both original exits1:

```json
{"project_hex":false,"project_integer":true,"detail_hex":false,"detail_integer":true}
```

No frontend source was edited.

### Main-owned exact mutation inventory — RED then PASS

```bash
python -m pytest tests/test_system_backup_file_mutations.py -q --tb=short -p no:cacheprovider --basetemp=/tmp/c7-main-D-recheck-IFWp/inventory-green
python -m ruff check --select F tests/test_system_backup_file_mutations.py
python -m ruff format --check tests/test_system_backup_file_mutations.py
```

Before reconciliation original exit1:1failed/5passed, exactly ten new D keys (`inventory-red.log`). After ten explicit entries original exit0: **6 passed /1 warning /4.68s**; RuffF/format original0. Eight private spool sinks classified `temp`; two retained-set unlink/rmdir sinks have explicit `retained_set_removal` classification under matching set-removal lease, NOT B's live-file removal gate. Classification explicitly does not certify retention/authorization safety.

D17 formatting original0 (`17 files already formatted`); RuffF on15 original0. The two omitted existing test files have writer-reported pre-existing F errors; main did not independently verify that pre-existing attribution, so no all17 lint PASS claim. `git diff --check` original0. Main inspected actual tracked D wiring diff and new D source rather than accepting worker summary.

### NOT RUN / remaining gates

Fresh task-wide T, full backend/frontend rerun and exact comparable coverage, integrated F tests/docs, final independent two-perspective/security acceptance, C5 real-browser flows, native Windows/Word/WPS/macOS, power-cut/production/large-data acceptance: **NOT RUN**. F is still unlaunched and D gate failed.

## Proposed next bounded action — requires human approval

One explicit additional consolidated round9 covering the seven D issues within original D17 scope plus E1 within original E scope (likely composable and the two corresponding node/component fixture tests), with named non-overlapping ownership and preserved counters. Reproduce in durable regression tests first; use truthful string identities; preserve approved HTTP, C6 reserve/accounting, A/C integrity/lease and durability boundaries. No predecessor architecture redesign, dependencies, real data/service operations or Git lifecycle changes. Only after successful return/recheck may F proceed, followed by fresh T and final audits. This proposal is not new implementation authority or a reset of either repair budget.
