# Relay board — 2026-12-28

Base 6ff452c, task/code-slimming. One shared dedicated tree; lead owns all task records, shared documentation and integrated checks. No code commit, merge, deletion of files, publication or live service changes. Workers use targeted checks only. Never edit another slice, install, build, stage, reset or run global fixes. Use the existing backend venv. Report findings to lead, no recursive dispatch.

Plan review requested Fable (alias only). B1–6 resolved in PRDs and dispatch: generation mock change explicitly approved without assertion changes; preserve frozen failures, AST inventory sink locations and permission calls; keep C8 live symbols; delete only five approved frontend names and corresponding test portions, preserve live behavior coverage. Subsequent review: user requests agy first, Fable fallback on unavailability/unresolved analysis, not denials. Implementation requested Sonnet (alias only).

- [ ] Export: service, rendering, width, frozen service, export router, new export tests and approved mock only. Preserve numbering edits elsewhere.
- [ ] Assets: main.py asset handler/helper, nginx example, new asset tests.
- [ ] Backend: PRD named files including schemas/__init__.py, new cleanup tests. Keep import cleanup in each endpoint.
- [ ] Frontend: PRD named styles, helpers and corresponding tests, not recovery composable.
- [ ] Residue: inventory only, no removals before explicit approval.
- [ ] Post-C8: database.py, routers/agent_access.py and import_docx.py, services/system_backup_inventory.py; test-only table is read-only.
- [ ] Integration: full checks on task tree before any separately authorized main merge. Compare again on main after authorized merge.
