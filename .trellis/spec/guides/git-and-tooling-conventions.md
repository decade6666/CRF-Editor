# Git & Tooling Conventions

> **Purpose**: Project-local rules for commit messages, the direct-to-`main` merge policy, worktree isolation, and model collaboration.
> The 2026-10-08 user decisions below **supersede** the 2026-09-29 PR merge gate (kept at the end as legacy reference).

---

## 1. Commit Messages (Chinese descriptions)

**What**: Keep the Conventional Commits shell, write the description in Chinese:

```text
<type>(<scope>): 中文描述
```

- Types: `feat` / `fix` / `refactor` / `docs` / `test` / `chore` / `perf` / `ci`.
- `type`/`scope`, code identifiers, and paths stay ASCII; the description (and any body) uses Chinese whenever practical.
- No attribution trailers (`Co-Authored-By` etc.), per user rule.

## 2. Direct Commits to `main` (No PR)

**What** (since 2026-10-08): Updates are committed **directly on `main`** — no PR, no CI merge gate.

| Item | Rule |
|------|------|
| Normal path | commit on `main`, or merge a task branch into `main` locally — each only with explicit authorization (§2 Authority) |
| PRs | not opened for routine updates; do not run `gh pr create` / `gh pr merge` |
| Push | push `main` only when pushing is explicitly authorized; commit/merge success never implies it |
| CI | none — GitHub Actions workflows were removed on 2026-10-08; the local pre-commit gate (see §7), once enabled per development machine, checks every commit, and the backend / frontend suites must still be run locally before merging. **Sole exception (2026-10-16)**: the release-only `.github/workflows/weekly-release.yml` + `backend/scripts/weekly_release.py` (default-off, manual-publication gated by `WEEKLY_RELEASE_ENABLED`, never a merge/PR gate — see README「每周 AI 辅助发布」) |

**Why**: single-owner repo; the PR + CI merge workflow added on 2026-09-29 is no longer the required path.

**Authority**: commit, local merge, push, worktree removal/branch deletion, forced removal and cleanup are each operation-specific — each needs explicit coverage in the user's request or separate confirmation. Checks passing, task completion and an approved relay cycle never supply it.

## 3. Worktree Workflow (code changes)

**What**: Any task that writes code or project files runs in a dedicated git worktree + task branch; when done it is merged back into `main`, then the worktree and branch are cleaned up — each of those steps (add/merge/remove/delete) runs only with the explicit authorization described in the Authority line above.

```bash
git worktree add ../crf-editor-<task> -b <task-branch>
# ... implement + commit + checks on <task-branch> ...
git checkout main
git merge <task-branch>            # direct local merge, no PR
git worktree remove ../crf-editor-<task>
git branch -d <task-branch>
```

- Never implement a new code task directly on `main`.
- Merge only after targeted tests / lint / build pass, and only when the local merge is explicitly authorized; push `main` only when pushing is separately authorized.
- Cleanup is part of the finish path, but worktree removal and branch deletion are separate operations that need explicit user coverage — no leftover worktrees or merged branches once authorized.

## 4. Trellis Updates Get Standalone Commits

**What**: Changes under `.trellis/` (task archives, journal, spec guides, runtime state) are committed on their own — never mixed with project code commits.

- Task archival keeps the existing `chore(task): …` commit shape, with a Chinese description where applicable.
- If a task produces both code and `.trellis/` changes, split them into separate commits (code first, then the trellis housekeeping commit).

## 5. Sub-Agent Ownership Contract

**What** (settled 2026-10-13): Model-specific dispatch wording (Opus-led decomposition, per-tier model assignment, Haiku-only frontend review) is no longer part of the project rules; agent work is governed by the provider-neutral contract below.

- Claude (the lead session) keeps orchestration, dispatch, review, acceptance and final decisions. For relay-eligible tasks, the lead may delegate the approved implementation slice, fresh independent testing and fresh read-only review.
- Relay route (project-compatible, before the shared duration table): eligibility follows the canonical process tiers in `~/.claude/rules/agents.md` Process Tiers — Full-tier coding tasks and any task the user explicitly opts into `/trellis-relay` default to it, while Light and Standard tasks (and pure Q&A/report-only work, trivial edits and work needing continuous main-session interactive judgment) keep the main-session path. Implementation, test execution, and ordinary review executors are Claude-native sub-agents for every task duration — one writer per slice, a NEW non-forked testing-only agent after the writer returns, and one fresh read-only reviewer (two concurrent perspectives for impact-qualified complex tasks), with in-scope repair within the central two logical rounds. Retrieval of the kickoff-recorded implementation/review choices, not model names, selects the executors.
- Every write slice has exactly one writer with an explicit, mutually exclusive file scope; no two workers edit the same file concurrently.
- Claude inspects the actual diff after any delegated change; an agent's summary is not acceptance evidence.
- Default routing and Skill/Skill-name loading are execution-method choices only: they grant no write, Git, publication or permission authority.
- External-CLI collaboration (Codex / Antigravity via `codeagent-wrapper`) stays discontinued; use Claude-native sub-agents, and never launch a Channel worker or external-provider CLI to satisfy a shared short-task default.
- **Narrow diagnosis exception:** at the two-failure checkpoint defined in `~/.claude/rules/testing.md`, the lead may request one different available Claude-native model plus agy for bounded, read-only diagnosis under `~/.claude/rules/tool-routing.md`'s shared agy invocation boundary. This permits only the already-authorized nonprivate diagnostic summaries and synthetic reproductions through the existing configured agy workflow; it does not restore external implementation, test execution, ordinary external review, Channel workers, `codeagent-wrapper`, or general Codex/Antigravity collaboration. All scope, privacy, sole-writer, model-identity, no-recursive-dispatch, and repair-budget stop boundaries remain in force; a denied or unavailable consultation never supplies permission to bypass them.

## 6. Change Log Convergence (settled 2026-10-12, task `docs-sync`)

**What**: the project keeps exactly one narrative change log. Three files were converging on the same class of drift the rest of the docs cleanup removes (same task told three ways, each copy independently stale).

| Location | Role | Rule |
|---|---|---|
| `.context/history/archives/claudemd-changelog.md` | **The only narrative store.** | Every task's full entry lands here: root-cause, fix, test and live-verification evidence. |
| `.claude/CLAUDE.md` `## Change Log` | Single-line **index** only (40k-char budget). | One `- <date> (task <slug>): …` line per task, ending with a pointer to the archive. Never expand an entry here. |
| `backend/.claude/CLAUDE.md`, `frontend/.claude/CLAUDE.md` | **No Change Log of their own.** | A pointer paragraph naming the archive. New narratives must not be written into module docs. |

- When a module doc's Change Log is folded into the archive, fold **verbatim** — module prose is independently written, not a copy of the root entry; byte-identical lines are the only ones safe to drop.
- The archive header states provenance, never a hand-maintained entry count (the count is one more thing that goes stale).

## 7. Local Pre-commit Gate

**What** (since 2026-10-08): a versioned `.githooks/pre-commit` hook replaces the deleted CI checks at commit time. Enable it once per development machine:

```bash
git config core.hooksPath .githooks
```

Four gates run on every `git commit` (no test suites, no builds, no npm; a few seconds total, elapsed time printed at the end):

| Gate | Check | Failure behavior |
|------|-------|------------------|
| 1 | gitleaks staged scan: `gitleaks git --staged --config <repo-root>/.gitleaks.toml --exit-code 1 --no-banner --verbose` (`--verbose` required: v8.30.1 prints only a count otherwise, not the RuleID/file/line) | commit blocked; gitleaks missing from PATH or `.gitleaks.toml` missing also blocks (fail closed) with a dedicated Chinese hint |
| 2 | `git diff --cached --check` (whitespace errors, conflict markers) | commit blocked |
| 3 | staged `*.py` files (from `git -c core.quotePath=false diff --cached --name-only --diff-filter=ACMR`; `quotePath=false` keeps non-ASCII filenames literal so the `*.py` match cannot silently skip them): `python3 -m py_compile` per file | commit blocked, failing file named |
| 4 | `ruff format --check --` on staged `*.py` files when `ruff` is on PATH | commit blocked; when ruff is absent, exactly one notice line is printed and the check is skipped. Exit code 1 (would reformat) and any other non-zero (runtime/config error) fail with separate Chinese messages |

- **Worktree semantics**: `core.hooksPath` lives in `.git/config`, which is shared by every worktree of this repository — enabling it in one worktree activates the hook for commits in all worktrees. The script and config are versioned, so each worktree checks out its own copy.
- **gitleaks version facts** (verified 2026-10-08, v8.30.1): staged scanning uses `gitleaks git --staged`; the old `protect` subcommand is deprecated since v8.19.0. The repo-root `.gitleaks.toml` (restored byte-identical from `8ed19cd^`) extends the default rule set and uses the `[[allowlists]]` array-of-tables syntax. Note for fake-key tests: the default rules do not flag the AWS example key (`AKIA…EXAMPLE`) or very short PEM bodies; `ghp_` / `xoxb-` style tokens are detected.
- **`--no-verify` policy**: `git commit --no-verify` exists for emergencies only and must not be used routinely; gitleaks false positives go through the `.gitleaks.toml` allowlist process instead of bypassing the hook.
- **backend-format integration (settled 2026-10-09, ruff 0.16.10)**: Gate 4 runs `ruff format --check -- "$f"`. The `--` end-of-options separator is accepted (a staged clean `-foo.py` passes; without `--` a filename like `-foo.py` hits flag parsing and fails misleadingly). Exit codes are separated: 1 = would reformat → 「ruff format --check 未通过：…」; any other non-zero (missing file, syntax error, invalid config — e.g. an invalid `ruff.toml` yields status 2) → 「ruff format --check 运行出错（状态码 N，详情见上方输出）：…」. Verified in a throwaway `/tmp` repo: clean file commits (rc 0), unformatted file blocked (rc 1, 未通过), invalid `ruff.toml` blocked (rc 1, 运行出错). Activation stays a user choice: Gate 4 only runs when `ruff` is on PATH (ruff is pinned as `ruff==0.16.10` in `backend/requirements-dev.txt`; format-only config lives in `backend/ruff.toml` — no lint rules are enabled).
- **Merging a branch that predates the format commit `fb1ae18`**: the 2026-10-09 one-shot `ruff format` commit rewrote formatting across all of `backend/`; branches opened before it must re-format their own changes while merging, or the merge collapses into wholesale format conflicts:

  ```bash
  git merge <format-commit>^                    # first take everything before the format commit
  (cd backend && python -m ruff format .)       # pinned ruff + backend/ruff.toml
  git add -- <all intended backend paths, including modified, deleted, and new files>
  git commit -m "chore(<scope>): 按 ruff 格式化本分支改动"
  git merge -X ours <format-commit>             # both sides are now formatted; keep the branch's hunks
  (cd backend && python -m ruff format --check .) && <full backend suite>
  ```

  If Gate 2 (`git diff --cached --check`) flags CR bytes as trailing whitespace after formatting, inspect the affected files' bytes. Ruff 0.16.10 may turn legacy CRCRLF into bare CR; normalize affected files to LF, then rerun `ruff format --check`, `git diff --cached --check`, `git diff --check`, AST equivalence, and the full backend suite. Never bypass Gate 2.

  Branches created after the format commit start formatted and merge normally. The format commit is registered in the repo-root `.git-blame-ignore-revs` (enable with `git config blame.ignoreRevsFile .git-blame-ignore-revs`); never rebase, amend, or squash it — its hash must stay stable.

## 8. Task Wrap-up Pipeline (user says 「收尾」; settled 2026-10-15, task `codelist-impact-multiform`)

**Trigger**: the user says 收尾 / 完成收尾工作 after implementation is verified. Run the steps in order for the operations the user has authorized. Do not stop after the code commit and leave explicitly authorized archive/merge/push/cleanup "for later" — but merge, push, worktree removal/branch deletion and cleanup are each separately authorized; a 收尾 request alone does not automatically cover every step, so ask when a step is not clearly covered.

| Step | Commit produced |
|------|-----------------|
| 1. code | `<type>(<scope>): 中文描述` |
| 2. archive | `chore(task): 归档 <task> 任务` |
| 3. journal | `chore: record journal` |
| 4. merge + push | merge commit on `main` + push (each only when separately authorized) |

1. **Reconcile before writing**: in the task worktree, `git status --short` must equal the session's own file inventory (guards against parallel-session injection); re-check `git log --oneline -1 main` and `git worktree list` — a parallel session may have advanced `main` or even merged your branch already.
2. **Code commit** on the task branch: stage explicit paths (never `git add .`); the §7 pre-commit gate runs automatically.
3. **`/trellis:finish-work`**: `get_context.py --mode record` → classify dirty paths → archive → journal.
   - `python3 ./.trellis/scripts/task.py archive <task-name>` — **gotcha**: if the task dir was never committed (planning-only worktree), the auto-commit fails with `pathspec ... did not match any file(s) known to git`; the move itself succeeded, so commit manually: `git add .trellis/tasks/archive/2026-10/<task>/ && git commit -m 'chore(task): 归档 <task> 任务'`.
   - `python3 ./.trellis/scripts/add_session.py --title … --commit <work-hash> --summary …` (work hashes only, never archive hashes) — **gotcha**: `.trellis/workspace` is gitignored, but journal commits are the current convention (precedents `7006212`, `62b1eef`): `git add -f .trellis/workspace/decade/index.md .trellis/workspace/decade/journal-1.md && git commit -m 'chore: record journal'`. Never "fix" this by editing `.gitignore`.
4. **Merge into `main`** from the main checkout (re-verify its tip first), only when the local merge is explicitly authorized: `git merge <task-branch>`. **Gotcha**: parallel sessions finishing near-simultaneously conflict on `.trellis/workspace/decade/index.md` — resolve by union: `Total Sessions` = the larger count, keep BOTH `Session History` rows (higher number on top). `journal-1.md` appends auto-merge cleanly.
5. **Frontend live build**: if any task merged in this round touched `frontend/src`, rebuild from the **main checkout** (`cd frontend && npm run build`) — never keep serving a dist built in a worktree once multiple tasks merged (it misses the others' changes). Verify served == dist: `curl -s --noproxy '*' http://127.0.0.1:8888/ | grep -o 'assets/index-[^"]*\.js'` vs `grep -o 'assets/index-[^"]*\.js' dist/index.html`. Pure-frontend changes need **no backend restart** (static files are read per request; local serve = nohup `main.py` from the main checkout `backend/`, port 8888, db `<root>/crf_editor.db`).
6. **Push** `git push origin main` only when pushing is explicitly authorized.
7. **Cleanup** (explicitly authorized): `git worktree remove <path>` + `git branch -d <task-branch>`, then confirm `git worktree list` shows only `main`. Worktree removal and branch deletion are separate operations from merge/push.

| Condition | Resolution |
|-----------|------------|
| archive auto-commit: `pathspec … did not match` | task dir was untracked → manual `git add` of the new archive path (step 3) |
| `git add .trellis/workspace/…` refused as ignored | `add -f` per convention (step 3); do not touch `.gitignore` |
| `index.md` merge conflict (UU) | union merge: larger session count, both history rows (step 4) |
| `git worktree remove` refuses | real untracked dirt — inventory it first; only then `--force`, and only with separate explicit confirmation |

**Wrong**: stop at the code commit and report done when the user authorized the remaining steps; serve a worktree-built dist after a multi-task merge; rebase/amend the format commit `fb1ae18` during cleanup; run merge/push/removal/`--force` that the user did not explicitly authorize.
**Correct**: run to a clean end state for the authorized operations — rebuilt main-checkout dist, merged/pushed `main` and removed the worktree/branch only where explicitly authorized; report any operation left unauthorized as NOT RUN rather than performing it.

---

## Legacy reference

- **PR merge gate (2026-09-29 → 2026-10-08)**: owner-authored same-repo PRs to `main` were merged by the CI job `merge-owner-pr` in `.github/workflows/ci.yml` after the four CI jobs and the `gitleaks` check passed. The whole mechanism was removed on 2026-10-08: both workflow files (including `gitleaks.yml`), the repo-root `.gitleaks.toml`, and the contract test `backend/tests/test_ci_merge_gate.py` are deleted — local test runs are now the only gate before merging.
- **`codeagent-wrapper` path**: `/usr/bin/codeagent-wrapper` (npm global bin → `/usr/lib/node_modules/@decade666/trellis/bin/codeagent-wrapper.mjs`) remains installed for Trellis platform internals, but is not part of this project's default collaboration flow.
