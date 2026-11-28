# C3 Execution Plan — Implementation Authorized 2026-11-28

## Board

- [x] Review parent order, curated manifests, all C3 artifacts, C2 codec/admin/UI contracts and applicable project specs.
- [x] Create isolated `task/crf-c3` worktree from current main; record scope and concrete nonbreaking API/diff/report handoff in `design.md`.
- [x] Start existing C3 task; establish same-configuration test/coverage baselines (backend 2139 passed / 90.391899%; frontend node suite passed, component 1022 passed / lines92.04%, statements88.55%, functions90.16%, branches81.59%).
- [x] RED → GREEN pure comparison and synthetic future-reader cases (81 pure/bounds/Word tests green; API RED recorded separately).
- [x] RED → GREEN administrator comparison/report and integrity/security cases; all111 new backend cases are included in the2250-pass final suite.
- [x] RED → GREEN archive-host comparison UI, filters and lifetime-safe downloads; new53 mount/11 source cases, full1075 mount/1140 node cases pass.
- [x] Review actual diff; independent backend/security review, two defect fixes and independent recheck; nondecreasing coverage, lint/format/build and root/390px/subpath real-browser evidence.
- [x] Synchronize README/module/index/spec, record final evidence in `verification.md`, and stop only authorized task-owned processes; retain temporary files.
- [x] User-requested Fable independent read-only review completed (2026-11-28): one MEDIUM report-scaling defect and three LOW direction/identity/order defects; no project edits by the reviewer. Product source stayed unchanged during review.
- [x] Triage all four Fable findings:10 backend/1 mounted RED regressions preceded minimal repairs; full2260 backend/1140 node/1076 mount tests, nondecreasing coverage, lint/format/build and actual root/390px/subpath reversed Word-download checks passed. Unrelated observations were not fixed.
- [x] Fable limited independent repair recheck confirmed4/4 with no introduced regression; package-part parity,79 backend/54 mount/11 node cases and retained synthetic probes support the result. Nonblocking library grid-lookup cost and optional wording were recorded, not expanded. Implementation-ready handoff is complete without assuming Git authorization.
- [x] Separate AskUserQuestion authorization received for product/Trellis commits, C3 archival/journal and local integration; retain the worktree/branch, do not push/deploy/delete temporary evidence.
- [x] Commit reviewed product source/tests/docs as `9e5ff63` and the standalone Trellis contract/evidence record as `c59402d`; preserve the normal gates and exclude product files from Trellis commits.
- [x] Archive only C3 in `82a4f0e` and record session 42 in the standalone journal commit, preparing the branch for the authorized local merge. The final main/branch Git-state check is reported separately, without changing live build/service state.

## Preconditions

C2 snapshot/list/read contract and C4 state foundation integrated, C1 domain included. Review identity limitations and proposed report/API/UI defaults before starting this child. Use synthetic retained snapshots only unless sanitized real inputs are separately authorized.

Browser authorization (2026-11-28, explicit AskUserQuestion answer: 授权隔离验收): generate task-only random admin/user passwords and auth secret under `/tmp`, start a loopback-only disposable backend and browser, use synthetic projects only, and stop only these task-owned processes after acceptance. No existing credentials, real DB/config, systemd/8888, uploads/publication or unrelated resources. Retain temporary files rather than deleting them without separate authorization.

## Ordered Checklist

1. RED normalized-diff unit cases for every change category, reversed/identical pair, null/blank/rename, shared impact and library/visit-only changes.
2. GREEN pure schema-aware comparison and relative-order logic. Keep same-project matching conservative and display ambiguity/row-key limits instead of introducing an identity migration.
3. RED→GREEN current-admin-only usable-pair API/report, role-loss/non-admin/Agent/no-disclosure, schema/bounds/no-write. Synthetic quick/manual-formal/scheduled-formal/full-set readers cover capabilities independently from origin; no fake missing-original claim for scheduled formal files. Expose pure C6 preview and C7 package-reader interfaces without requiring producers first or adding project extraction.
4. Implement UI selection/summary/filter/detail through `useApi`, with late-response/session isolation; real mounted tests verify visible before/after values and filter counts.
5. Generate independent Word revision summary from the same service result using existing python-docx; test document structure/content, safe downloads/text and unchanged archived originals.
6. Update actual README zh/en/module/index docs. Inspect diff, run security and coverage checks plus affected regressions; C5 captures the full comparison/download acceptance journey.

## Validation Commands and Evidence

Repeat-check entry points are listed below. `verification.md` records the commands actually run, observed results, exact temporary evidence locations, baseline comparisons, corrected RED/harness failures and environment-blocked checks.

```bash
cd backend && <backend-venv-python> -m pytest tests/test_design_comparison.py tests/test_design_comparison_bounds.py tests/test_design_comparison_api.py tests/test_design_revision_report.py tests/test_design_comparison_regression.py -q
cd backend && <backend-venv-python> -m pytest tests/test_field_restore.py tests/test_word_table_parity.py tests/test_export_word_errors.py tests/test_agent_shared_changes.py -q
cd backend && <backend-venv-python> -m pytest --cov=src --cov=main --cov-report=term-missing:skip-covered
cd backend && <backend-venv-python> -m ruff format --check .
cd frontend && npm run test:component
cd frontend && npm test
cd frontend && npm run lint
cd frontend && npm run build
```

Existing regressions alone do not test the new feature: add dedicated diff/API/Word-report and component suites when created, then include their actual paths in the execution report. Verify interpreter/test isolation and coverage baseline (at least 80%, no decrease). Inspect generated Word content in tests; actual Word/WPS rendering is separate from Chrome evidence and must be marked unrun if unavailable.

## Gates / Rollback

G1: matching limitations are explicit, including reused IDs and restore remapping. G2: one insertion is not an edit flood; counts are not duplicated across shared forms. G3: UI/report consume one normalized result; export/current-live mutations are absent. G4: foreign/incomplete/unsupported/oversized pairs fail truthfully and original checksums remain unchanged.

Source rollback must preserve C2 baseline history and files. No DB repair, snapshot rewrite, cross-project import or real-data report generation is part of C3. Temporary synthetic acceptance scripts stay outside the repository and do not become product runners. No commit/merge/deploy without separate authorization.
