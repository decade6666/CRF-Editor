---
name: "Trellis: Continue"
description: "继续当前任务"
category: Workflow
tags: [trellis, workflow, continue]
---

# 继续当前任务

Resume work on the current task — pick up at the right phase/step in `.trellis/workflow.md`.

---

## Step 1: Load Current Context

```bash
python3 ./.trellis/scripts/get_context.py
```

Confirms: current task, git state, recent commits.

## Step 2: Load the Phase Index

```bash
python3 ./.trellis/scripts/get_context.py --mode phase
```

Shows the Phase Index (Plan / Execute / Finish) with routing + skill mapping.

## Step 3: Resume From Recorded State

Before routing by status or artifact presence, read the task's recorded operational state:

- recorded authority (task-creation consent and the final initial-plan approval)
- the kickoff-recorded implementation and primary-review choices, any approved second reviewer and the operational reviewer fallback
- the recorded requested-vs-exposed identity of the writer, tester and reviewers, and any reported degraded model diversity
- the fine-grained stage (implementation / independent testing / review / acceptance)
- writer handles, lifecycle and slice ownership
- the logical repair count and acceptance state

`relay-state.md` (written by the main session) and the writer's progress snapshot (`relay-progress.md`) are the usual sources when present; `get_context.py` shows the active task's `status` field. Honor these cautions:

- Artifact presence or an empty diff is not approval, a verified pass, or proof that a writer has ended.
- Never launch a second writer beside a possibly-live one; establish ownership first.
- A recorded approval is reused, not re-asked; do not repeat the kickoff questions unless scope or authority changed.

Then route by `status` + recorded stage + artifact presence. This command replaces the user needing to remember the Trellis flow; it does not itself approve implementation or authorize Git.

- `status=planning` + no `prd.md` → **1.1** (load `trellis-brainstorm`)
- `status=planning` + `prd.md` only → decide whether the task is lightweight or complex. Lightweight can move to **1.4** review; complex returns to **1.1** to add `design.md` + `implement.md`.
- `status=planning` + complex artifacts complete + sub-agent jsonl not curated (only the seed `_example` row) → **1.3**
- `status=planning` + required artifacts complete + required jsonl curated or inline mode → **1.4** (ask for the start review once; a recorded approval is reused; only run `task.py start` after user confirms)
- `status=in_progress` + approved but not started → **2.1**
- `status=in_progress` + writer returned, fresh testing not yet run → dispatch NEW non-forked testing-only agent (see 2.2)
- `status=in_progress` + testing passed, review incomplete → one fresh read-only reviewer, or two concurrent perspectives for impact-qualified complex tasks (2.2)
- `status=in_progress` + blocking findings with repair rounds left → one consolidated in-scope repair to the sole writer, then re-test the affected scope
- `status=in_progress` + repair rounds exhausted or a real stop condition → escalate to the user; do not pick a more agreeable result
- `status=in_progress` + review passed → **2.2** final full-scope check, run as read-only checklist validation (no self-fixing `trellis-check` spawn) → **3.3** (spec update) → **3.4** (commit only after the one-shot confirmation)
- `status=completed` (rare; usually archived immediately) → archive flow

Routine stage completion is a progress notice, not a request to wait. Commit, local merge, push, worktree removal/branch deletion and cleanup each need explicit user coverage; a verified pass or task completion never supplies it.

Phase rules (full detail in `.trellis/workflow.md`):

1. Run steps **in order** within a phase — `[required]` steps must not be skipped
2. `[once]` steps are already done if the required output exists. `prd.md` alone can be enough only for lightweight tasks; complex tasks also need `design.md` and `implement.md`.
3. You may go back to an earlier phase if discoveries require it

## Step 4: Load the Specific Step

Once you know which step to resume at:

```bash
python3 ./.trellis/scripts/get_context.py --mode phase --step <X.X> --platform claude
```

Follow the loaded instructions. After each `[required]` step completes, move to the next.

---

## Reference

Full workflow and detailed phase steps live in `.trellis/workflow.md`. This command is only an entry point — the canonical guidance is there.
