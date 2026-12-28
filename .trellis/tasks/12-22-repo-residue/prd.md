# 仓库残留文件与旧工作树清理

Former parent: [code-slimming](../archive/2026-12/12-22-code-slimming/prd.md). Independently deferred.

## Goal

New worktrees are about 16 MB smaller, and about 1.5 GB of finished worktrees is freed, with nothing of value lost.

## Requirements

Before any deletion, show the user the exact current list and get confirmation for that list.

1. **Tracked logs:** the 12 `.log` / `.patch` files in `.trellis/tasks/archive/2026-06/06-30-acrf-annotation-drag/` (16 MB). `review-brief.md` there mentions some of them; the text can stay.
2. **Old plans and temp files:** `.claude/plan/` (27 files) and `.claude/tmp/` (2 files).
3. **Local settings:** stop tracking `.claude/settings.local.json` and `frontend/.claude/settings.local.json`, which `.gitignore` already covers. Merging this deletes the files from the main checkout and every worktree that merges it, and the main-checkout copy has local edits. Back up each copy first and restore it afterwards.
4. **Worktrees:** candidates that were clean and fully merged on 2026-12-22:
   `.claude/worktrees/crf-versioned-delivery-plan`, `/home/decade/crf-editor-{c1,c2,c3,c6-s1a,c6-safety-plan,c7-followups,c8-plan}`.
   Re-check each for uncommitted changes, commits missing from `main`, and sessions still using it. `git worktree remove` silently deletes ignored files, so copy any `.context/current/` logs out first. Never use `--force`. Branch deletion is a separate confirmation.

## Disposition — 2026-12-28

Explicitly deferred by the user. Keep all tracked candidates, local settings, branches and worktrees untouched. The criteria below apply only if separately resumed.

## Acceptance criteria

- [ ] Only confirmed items are gone, and `git worktree list` matches the agreed result.
- [ ] Both local settings files still exist with their previous content and are untracked.
- [ ] The pending Trellis migration changes in the main checkout are unchanged (compare `git status --short` before and after).

## Must not touch

- `/home/decade/crf-editor-c8-exec`, `/home/decade/crf-editor-c8`, `/home/decade/crf-editor-word-form-auto-numbering`, `/home/decade/crf-editor-deploy-backups`.
- `.claude/worktrees/{codelist-followups-plan,edit-conflict-followups-plan,remove-help-text}`: they contain untracked files.
- `.agents/`, `.codex/`, `.gemini/`: owned by `12-14-migrate-to-0.6.18-lean.1`.
- Databases, uploads, `.context/history/`.

## Handoff — inventory only (2026-12-28)

No removal authority. 12 archived logs/patches (16,821,725 bytes; historical references remain), 27 plans, 2 temporary files, 2 tracked local settings paths. Do not read or back up sensitive settings. The frontend ignore is machine-local. The old c8-plan worktree is already absent. Seven other candidates were merged and clean but all have ignored session records and six have uploads directories. No worktree, file, branch or setting changed. Re-confirm current ownership, exact list and safe preservation before any action.

### Tracked candidates at 6ff452c (not authorized for deletion)

- `.claude/plan/admin-user-badge-and-actions.md`
- `.claude/plan/archive/2026-03-15-unified-config.md`
- `.claude/plan/auth-expiry-inline-toggle.md`
- `.claude/plan/copy-buttons.md`
- `.claude/plan/fix-order-service-null-healing.md`
- `.claude/plan/form-designer-add-codelist-dialog-align.md`
- `.claude/plan/form-designer-auto-fit-columns.md`
- `.claude/plan/form-designer-codelist-icon-buttons.md`
- `.claude/plan/form-designer-compact-preview-fix.md`
- `.claude/plan/form-designer-fullscreen-live-preview.md`
- `.claude/plan/form-designer-label-default-sync.md`
- `.claude/plan/form-designer-live-preview-full-card.md`
- `.claude/plan/form-designer-preview-drift-fix.md`
- `.claude/plan/form-designer-right-panel-preview-stack.md`
- `.claude/plan/form-designer-unit-clear-fix.md`
- `.claude/plan/form-preview-gray-style-fix.md`
- `.claude/plan/main-theme-light-blue.md`
- `.claude/plan/notes-height-default.md`
- `.claude/plan/notes-height-v2.md`
- `.claude/plan/order-index-review-fixes.md`
- `.claude/plan/plan-copy-option-and-project.md`
- `.claude/plan/proposal_temp.md`
- `.claude/plan/public-deployment-security-hardening.md`
- `.claude/plan/review-fix-visits-preview.md`
- `.claude/plan/ui-search-and-fixes.md`
- `.claude/plan/ui-settings-tabs-codelist-polish.md`
- `.claude/plan/visits-preview-and-header-buttons.md`
- `.claude/tmp/codex-changes.diff`
- `.claude/tmp/codex-exec-visits-fix.md`
- `.trellis/tasks/archive/2026-06/06-30-acrf-annotation-drag/agy-review-run.log`
- `.trellis/tasks/archive/2026-06/06-30-acrf-annotation-drag/codex-pr1-run.log`
- `.trellis/tasks/archive/2026-06/06-30-acrf-annotation-drag/codex-pr2-run.log`
- `.trellis/tasks/archive/2026-06/06-30-acrf-annotation-drag/codex-pr3-run.log`
- `.trellis/tasks/archive/2026-06/06-30-acrf-annotation-drag/codex-review-run.log`
- `.trellis/tasks/archive/2026-06/06-30-acrf-annotation-drag/final-backend-test.log`
- `.trellis/tasks/archive/2026-06/06-30-acrf-annotation-drag/finish-fe-test.log`
- `.trellis/tasks/archive/2026-06/06-30-acrf-annotation-drag/pr1-fulltest.log`
- `.trellis/tasks/archive/2026-06/06-30-acrf-annotation-drag/pr2-backend-test.log`
- `.trellis/tasks/archive/2026-06/06-30-acrf-annotation-drag/pr2-frontend-test.log`
- `.trellis/tasks/archive/2026-06/06-30-acrf-annotation-drag/pr3-frontend-test.log`
- `.trellis/tasks/archive/2026-06/06-30-acrf-annotation-drag/review-scope.patch`
