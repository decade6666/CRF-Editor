# Round10 D2 main return gate / F-ready handoff (2026-12-15)

## Result

**PASS — bounded local D gate only.** Opus-requested D2 writer host-completed/quiescent; actual model identity unexposed. Main verified EXACT2owned file changes against `/tmp/c7-round10-before-rnjuku3h`; other52mapped source paths unchanged. Source after SHA256 `b6b7614d5b439ecbc4d228d44f2bc63b0807c27530e9e737d3fbecf672fabb53`, test after `a8fa7e00af636b331fa3c977727a192bb9f30f2700fc342a627f4e215db6968e`; compact2path mapping hash `bd44945a98185ec87ed8e0bcb86422cd47111bbfbd53d92bf8bccc56e825ab88`. Worktree `/home/decade/crf-editor-c7`, task/system-full-backups, HEAD f96a75ad1f7ee6506177b4713e69f9380cc9f090 unchanged. No main production/test edits.

Main read actual production delta and behavioral test changes. Confirmed shared no-safe-point refusal for explicit/normal/automatic; actual corrupt IDs mark in-memory candidates unusable/protected without catalog mutation; existing warning envelopes preserve safe reasons; own durable pin/read lease preserved without releasing a foreign pin. Existing unexpected-tree test changed from late exception to stronger early exclusion+warning+zero deletion+catalog retention, not relaxed removal safety. Synthetic tiny sets prove member integrity/routing, not native restore acceptance. Required security-sensitive local diff review PASS for these three fixes, not whole-task independent security acceptance.

## Main verification

Use `/home/decade/.venvs/crf-editor/bin/python`, explicit backend cwd, test-only proxy scrub, private pycache/basetemp and `-p no:cacheprovider`.

- **PASS original0:10passed/78warnings/.29s** — `PYTHONPATH=<task>/backend/tests:<task>/backend python -m pytest -p conftest /tmp/c7-main-D-recheck-IFWp/test_boundaries.py /tmp/c7-main-D-recheck-IFWp/test_round9_remaining.py -q --tb=short -p no:cacheprovider --basetemp=/tmp/c7-main-D-recheck-IFWp/round10-probes`; main probes unchanged. Evidence `round10-probes.log` there. Original7 and remaining3 now pass.
- **PASS original0:218passed/108warnings/19.32s** — `python -m pytest tests/test_system_backup_api.py tests/test_system_backup_jobs.py tests/test_system_backup_scheduler.py tests/test_system_backup_retention.py tests/test_system_backup_transport.py tests/test_restore_writer_inventory.py tests/test_background_jobs_flag.py tests/test_quick_history_loop.py tests/test_docx_temp_isolation.py tests/test_system_backup_file_mutations.py -q --tb=short -p no:cacheprovider --basetemp=/tmp/c7-round10-main-D-m4KTBm/pytest`; log `assigned.log` there.
- **PASS original0** — `python -m ruff check --select F src/services/system_backup_retention.py tests/test_system_backup_retention.py`; analogous `ruff format --check` (2files already formatted); `git diff --check`0.
- E local gate remains PASS (actual hex32 project/detail, node32/component22) and frontend unchanged by Opus.

Worker RED includes initial test-invocation errors, retained honestly; corrected behavioral RED ran BEFORE source edits, then targeted101pass. These self-checks are provisional, not independent T. Historical original failures and counter/extra-round approvals retained; verified D2 resolution ends its unresolved failure count, not the global repair history. No automatic round11 for a different/integrated finding.

## Ready downstream

All A–E approved slices now host-returned/quiescent and main local scope/consumed-contract gates PASS. No predecessor writer remains. F may launch under original six-slice approval with original Sonnet selection; the user's Opus override was for round10 correction only. F owns original16integration/docs paths and own progress-F, cannot repair predecessors. All F writes must quiesce before the NEW Sonnet testing-only T and final primary agy/Fable-fallback plus separate Fable read-only audit stages. Do not reduce those explicit task gates to current simplified relay defaults.

Full task tests/build/comparable coverage (>=80% and exact nondecrease), independent testing/final review, C5 browser, native Windows/Word/WPS/macOS, power-cut/production/scale acceptance: NOT RUN. No real DB/config/credentials/uploads, production/services/8888/systemd, dependency/runner/CI changes or Git lifecycle. No publication/commit/merge/push/archive/removal authority.
