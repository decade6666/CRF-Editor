# Execution Plan — Application Wiring (Relay Continuation)

Status: approved continuation of rules-task Phase B/C. Activation uses the existing 2026-12-06 approval reaffirmed in this session; no new plan approval or routine stage approval is requested.

## Identity, Backend and Model Policy

- Task: `.trellis/tasks/12-06-relay-autonomy-wiring`; worktree `/home/decade/CRF-Editor/.claude/worktrees/relay-autonomy-wiring`; branch `docs/relay-autonomy-wiring`; base `ef40884` (local `main`, 8 commits ahead of `origin/main`; preserved, never reset to remote).
- Backend: Claude-native background sub-agents in this worktree only (project native-only policy). No Channel worker, external-provider CLI, settings, provider or alias change.
- Executor duration estimate: `unknown` — semantic multi-file prompt editing plus host latency is not reliably predictable; native background execution keeps A responsive without a survival guarantee.
- Kickoff model policy (reused, not re-asked): B requests `sonnet`; NEW T requests `sonnet`; primary R requests `opus`; complex final peer is a NEW agent inheriting the main-session model; maximum two concurrent reviewers. Operational reviewer fallback: one fresh main-model native sub-agent if a selected reviewer is unsupported/unavailable and the failed invocation's lifecycle is settled — never for real FAIL verdicts, denials or exhausted rounds. Requested labels and exposed identities are recorded separately; unexposed identity is `not exposed/not verified`.
- Resume identifiers: B `relay-wiring-implement` (`trellis-implement` type); T `relay-wiring-test` (generic agent, testing-only brief); R `relay-wiring-r-contracts` and `relay-wiring-r-safety` (generic agents, read-only briefs). Returned handles are recorded in `relay-state.md`. Handles are session-local.

## Write Scopes and Owners

- **B (sole writer):** the 11 approved files listed in `prd.md`, plus its progress snapshot `.trellis/tasks/12-06-relay-autonomy-wiring/relay-progress.md`. Everything else, including all other task artifacts, is read-only to B.
- **A:** `task.json`, `prd.md`, `design.md`, `implement.md`, `relay-state.md`, `implement.jsonl`, `check.jsonl`, `research/**`, and the ignored branch decision log `.context/current/branches/docs/relay-autonomy-wiring/session.log`.
- **T / R:** no repository writes. T may create isolated temporary scripts/outputs only under `/tmp`.

## Ordered Steps

1. [A] Recheck application state, create the worktree from local `main`, create/curate task records, validate, `task.py start`, record base/pre-dispatch state and an outside-repository snapshot.
2. [B] Load task context (injected or `implement.jsonl` → `prd.md` → `design.md` → `implement.md`), then the accepted shared sources (read-only, absolute paths in `research/source-contract.md`).
3. [B] Read each of the 11 target files fully before editing; edit only passages mapped in `design.md` §§2–3.
4. [B] `.trellis/workflow.md` — summary, blocks and detailed steps in one consistent pass.
5. [B] `.claude/commands/trellis/continue.md`.
6. [B] Brainstorm and check Skills; native and Channel implement/check cards.
7. [B] Narrow `.claude/CLAUDE.md`, `.context/prefs/workflow.md`, `.trellis/spec/guides/git-and-tooling-conventions.md` reconciliation.
8. [B] Run V1–V12 as development checks; update progress snapshot; hand back in the brief format.
9. [A] Confirm runtime return/quiescence, inspect status/log against the pre-dispatch record, read the actual diff, rerun the mechanical checks.
10. [A→T] Dispatch NEW non-forked testing-only T automatically: V1–V13 with original exit statuses and state identity.
11. [A] Freeze state (checksums of all changed/untracked in-scope files, HEAD, status), dispatch the two concurrent fresh read-only reviewers on that state, verify state unchanged after both reports.
12. [A] Adjudicate findings. Blocking findings → report to the user with evidence (central repair count already 2/2; no automatic third round). Otherwise accept the wiring slice and record evidence; no Git/rollout actions.

## Validation Commands (repository root = worktree)

| ID | Command / method | Expected |
| --- | --- | --- |
| V1 | `git status --short --untracked-files=all` | only approved paths, B progress file, A task records |
| V2 | `git diff --check` | exit 0 |
| V3 | `git diff --stat` | only approved tracked files |
| V4 | `git log --oneline ef40884..HEAD` | empty |
| V5 | `/tmp` Python script applying the hook regex from `.claude/hooks/inject-workflow-state.py:204-207` to `.trellis/workflow.md` | statuses `no_task`, `task_error`, `planning`, `planning-inline`, `in_progress`, `in_progress-inline`, `completed` (plus pre-existing example `my-status`), all non-empty |
| V6 | `grep -c '^\[workflow-state:' .trellis/workflow.md` vs `grep -c '^\[/workflow-state:' .trellis/workflow.md` | equal counts |
| V7 | `python3 ./.trellis/scripts/get_context.py --mode phase`; `... --mode phase --step <1.4, 2.1, 2.2, 3.4> --platform claude` | exit 0, non-empty, edited text present |
| V8 | `python3 ./.trellis/scripts/task.py validate .trellis/tasks/12-06-relay-autonomy-wiring` | exit 0 |
| V9 | `git diff -U0` added lines scanned for model names (`opus|sonnet|haiku|fable|gpt-N|gemini|codex`) | no new model names; any hit justified |
| V10 | `git status --short --untracked-files=all -- .claude/hooks .claude/settings.json .claude/settings.local.json .trellis/.template-hashes.json .trellis/scripts backend frontend agent_bridge .github deploy .agents .codex .gemini AGENTS.md README.md README.en.md` | empty |
| V11 | Python character count of `.claude/CLAUDE.md` | < 40000 |
| V12 | Newly cited repo-relative paths in added lines exist (script or manual) | all exist or are explicit placeholders |
| V13 | Static walkthrough A01–A22 and C07–C12 per `design.md` §4 (T/R only) | STATIC MATCH / NOT APPLICABLE with file:line |

Avoid heredocs and compound `cd` commands where the host permission layer may refuse them; write temporary scripts under `/tmp` and run them with `python3 /tmp/<name>.py`. A refused method is BLOCKED/NOT RUN with no invented exit status; never retry it through another agent or CLI. Backend/frontend suites, coverage, lint/build, browser checks and paid model evaluation are NOT RUN / NOT APPLICABLE for this documentation-only slice.

## B Handback Format

English, at most 25 lines: `## Files Modified` (path — one line), `## Verification Results` (command → pass|fail|not-run — one line), `## Open Questions` (omit if none). No diffs or full logs.

## Stop Conditions

Permission/isolation denial; ownership uncertainty or a possibly-live writer; a write outside the approved paths; required scope/acceptance change; unavailable required capability; any blocking finding after handback (repair budget exhausted at 2/2). Each is reported to the user with evidence; none is bypassed.
