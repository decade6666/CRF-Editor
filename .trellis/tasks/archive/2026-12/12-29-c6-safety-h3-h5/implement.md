# Slices

| Slice | Exclusive files | Depends |
| --- | --- | --- |
| A backend purge + pre-cleanup | `backend/src/services/{project_purge_service,recycle_bin_cleanup_service,recycled_quick_history_service}.py`, `backend/src/routers/{admin,recycled_quick_history,design_baselines}.py`, `backend/src/schemas/{admin,recycled_quick_history}.py`, router registration in `backend/main.py`, cleanup-loop log in `backend/src/background_jobs.py`; `backend/tests/test_project_purge_limit.py`, `test_recycled_quick_history_api.py`, `test_project_purge_measurement.py` (opt-in `CRF_C6_H3_MEASURE=1`), and the approved edit in `test_restore_writer_inventory.py` | — |
| B restore priority | `backend/src/services/{design_baseline_state_service,design_quick_capture_service,design_quick_round_service,design_restore_preview_service,design_restore_apply_service}.py`; `backend/tests/test_design_restore_priority.py`, approved wait-constant edits in the existing slot tests | — |
| C recycle-bin UI | `frontend/src/components/{AdminView,RecycledHistoryCleanupDialog}.vue`, `frontend/src/composables/useRecycledHistoryCleanup.js`; `frontend/tests/component/RecycledHistoryCleanup.spec.js` | contract in design §§1–2 |
| D export + evidence tests | `backend/src/services/database_export_service.py`; `backend/tests/test_database_export_product_copy.py`, `test_design_quick_file_boundary.py`, `test_restore_proposal_cycle.py`, `test_design_quick_age_execution.py` | — |
| Lead | specs, README zh/en, module docs, index, matrix, measurement, browser, integration | A–D |

Implementers run only their own tests, never commit, never edit another slice's files or loosen an existing test. An existing test that breaks is reported to the lead.

# Decisions

| Question | Decision | Decided by |
| --- | --- | --- |
| Restore priority shape | Bounded wait, slot → lease | agy and Fable agree; lead accepted |
| Purge limit | 256 MiB / 5,000 rows, ≤1.0 s | agy asked for a lower limit; lead accepted, measurement decides |
| Planner statistics | Skip the exact three names | agy and Fable agree |
| Outcome lookup while an apply waits for the slot | 409 `BASELINE_BUSY` through a pending marker; not lease → slot again | lead, after the Fable diff review reproduced the fault |
| agy: persistent `purging` state with automatic resume | Not adopted: changes the atomic delete that the user chose in 2026-12 | lead |

# Progress

- 2026-12-29: user approved the full plan (AskUserQuestion), including the four existing-test edits, one confirmation with batched cleanup, and temporary random credentials for an isolated synthetic browser run. No commit, merge or deploy authority.
- 2026-12-29: slices A–D integrated; independent plan review (9 must-fix, all adopted) and diff review (1 must-fix, 4 optional, all fixed). The same reviewer re-checked the fixes and confirmed no remaining defect.

# Results (2026-12-29, committed as `f970f22`, not deployed)

| Acceptance | Result |
| --- | --- |
| A1–A3 | `test_project_purge_limit.py`, `test_recycled_quick_history_api.py` pass |
| A4 | 18 samples, three profiles at the limits, idle WSL2 host: longest write hold 0.714 s, longest competing wait 0.775 s |
| A5 | `test_design_restore_priority.py` passes; also in the browser run |
| A6, A7 | Export, file-boundary, proposal-cycle and age-execution tests pass |
| A8 backend | 8,080 passed, 33 skipped (opt-in or environment). Coverage 33,307/35,259 = 94.46% (baseline 94.43%). Afterwards three `assert` lines became an explicit 404; 86 affected tests rerun, not the full suite |
| A8 frontend | Node 1,287 and Vitest 2,108 passed; 91.29/86.05/92.38/94.59% (baseline 91.17/85.84/92.31/94.48%); build and lint exit 0 |
| A8 static | Ruff format clean; Ruff F 541, same as before; Bandit 1.9.4 on `src`: 57 medium, 49 low, same as before; triage found nothing exploitable; gitleaks clean |
| A9 | Pass, see below |
| A10 | Contract §§11/18, READMEs, module docs and matrix updated |

**Browser run (A9).** Headless Chrome 153, isolated synthetic installation, random credentials kept in the ignored evidence directory.

- 1440 px: a 336 MiB project shows a disabled 彻底删除; a direct API call gets 409. One confirmation, two batches, stops at 240 MiB, then the final delete returns 204. 390 px: the same flow, no page overflow.
- During a real round over 20 projects (about 30 s) preview succeeded on the first click in 1.5 s and apply in 1.0 s; the outcome lookup answered 409 while waiting and 200 with the receipt afterwards. The round completed. Repeated at 390 px from the protection snapshot.
- Found and fixed: opening the dialog for a second project first read the previous one; the action column was too narrow.
- Observed limits: a lookup that reaches the server before the restore request is admitted still answers 404 (documented; receipts are the final record). A restart advances the design revision, so an older preview is refused as stale. Continuous lookups can hold the shared lease at the moment apply needs it; apply then refuses with 409 and commits nothing.

**Failures kept as history.** With the backend suite running at the same time, the frontend suite failed twice with 5 s timeouts (9 and 4 tests, different sets); alone it passed. One backend group failed because the runner reused a directory with unreadable leftovers of a stopped run; a fresh directory fixed it.

**Not run.** Real systemd restart, Windows or UNC host, macOS, native Word/WPS, power loss, separate disks, production scale.
