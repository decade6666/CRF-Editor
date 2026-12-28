# 代码精简与提速 (parent)

## Goal

Make Word export and page loads faster, and remove code and files that have no effect, without changing what users see or weakening any safety check. The parent owns the ownership map, shared docs, integration and final acceptance; it has no code of its own.

## Confirmed facts (measured 2026-12-22 on main `5ef0335`)

- Word export, 60 forms / 1500 fields / 15 visits: 17.2 s; a prototype that caches table cells took 4.9 s with byte-identical document parts. Excludes LibreOffice page numbers.
- First page load transfers 1705 KB uncompressed (495 KB gzipped). An unchanged asset is re-sent in full on revalidation (200, 904 KB).
- 19 backend definitions have no reference anywhere (~222 lines); 26 more are referenced only by tests (~299 lines).
- C8 is being written in `/home/decade/crf-editor-c8-exec` (uncommitted). It modifies the files listed under "C8 files" below.

## Children and file ownership

Each file has exactly one writer. A child that needs a file outside its row stops and reports it.

| Child | Owns | Can start |
|---|---|---|
| `12-22-export-speedup` | `services/export_service.py`, `field_rendering.py`, `width_planning.py`, `frozen_render_service.py`, `routers/export.py`; `tests/test_export_*.py` | now |
| `12-22-asset-delivery` | `backend/main.py` (`serve_asset` only), `deploy/nginx/crf-editor.conf.example`; `tests/test_utils.py`, `tests/test_app_security.py` | now |
| `12-22-backend-cleanup` | remaining `backend/src` files named in its PRD, and their tests | now |
| `12-22-frontend-cleanup` | `frontend/src`, `frontend/tests` | now |
| `12-22-repo-residue` | tracked logs, plans, temp files, local settings, old worktrees; no source code | now; every deletion needs the user's confirmation |
| `12-22-post-c8-cleanup` | C8 files and all `system_backup_*` files | only after C8 is merged into `main` |

**C8 files, off limits to the first five** (except `serve_asset`): `main.py`, `background_jobs.py`, `database.py`, `dependencies.py`, `routers/{agent_access,agent_tools,auth,import_docx}.py`, `services/{auth_service,await_drain,design_revision_service,docx_screenshot_service,project_profile_service,system_backup_*}.py`, and the tests C8 has modified.

**Shared docs belong to the parent:** `README.md`, `README.en.md`, all `.claude/CLAUDE.md`, `.claude/index.json`, `.trellis/spec/`, `.context/history/`. Children write the needed wording under "Handoff" in their own PRD instead.

## Rules for every child session

- These task directories are untracked in the main checkout, so a new worktree will not contain them. Read and update them at `/home/decade/CRF-Editor/.trellis/tasks/<child>/`, and run `task.py start <child>` from the main checkout. The active-task pointer is per session, so parallel sessions do not clash.
- Code work happens in its own worktree and branch from `main`. Never edit source in the main checkout: it holds unrelated uncommitted Trellis migration changes.
- Use `~/.venvs/crf-editor/bin/python`. Fresh frontend worktrees need `npm ci`.
- Do not touch: permission checks, revision preconditions, backup integrity checks, transaction rollback, database migrations.
- Commit, merge, push, worktree removal and file deletion each need the user's explicit authorization in that session.

## Integration (parent session)

Merge in any order among the first five; re-check `main` before each merge. After the last one: full backend and frontend suites, coverage not below baseline and at least 80%, `ruff format --check`, frontend lint and build, `research/export_check.py` against the pre-change baseline, then the shared docs and one change-log entry.

## Acceptance criteria

- [ ] Every child is accepted, or explicitly deferred by the user.
- [ ] On the integrated `main`, both eCRF and aCRF exports match the baseline part for part and take at most half the baseline time on the same machine.
- [ ] A second page load does not re-download hashed assets.
- [ ] Full suites, coverage, format, lint and build pass on the integrated `main`.

## Out of scope

- Splitting `FormDesignerTab.vue`; replacing the full Element Plus bundle or `vuedraggable`.
- Removing `import/project-db` and `import/database-merge`: the frontend does not call them, but external callers cannot be ruled out.
- Rewriting git history to reclaim repository size.
