# 仓库残留文件与旧工作树清理

Parent: `12-22-code-slimming` (ownership map and session rules).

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

## Acceptance criteria

- [ ] Only confirmed items are gone, and `git worktree list` matches the agreed result.
- [ ] Both local settings files still exist with their previous content and are untracked.
- [ ] The pending Trellis migration changes in the main checkout are unchanged (compare `git status --short` before and after).

## Must not touch

- `/home/decade/crf-editor-c8-exec`, `/home/decade/crf-editor-c8`, `/home/decade/crf-editor-word-form-auto-numbering`, `/home/decade/crf-editor-deploy-backups`.
- `.claude/worktrees/{codelist-followups-plan,edit-conflict-followups-plan,remove-help-text}`: they contain untracked files.
- `.agents/`, `.codex/`, `.gemini/`: owned by `12-14-migrate-to-0.6.18-lean.1`.
- Databases, uploads, `.context/history/`.

## Handoff
