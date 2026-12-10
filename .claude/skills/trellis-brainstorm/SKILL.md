---
name: trellis-brainstorm
description: "在实现前引导协作式需求探索。创建任务目录、初始化 PRD、按层级分批提出高价值问题（相互独立的决策最多一次四个，有依赖的逐次提出）、研究技术选择，并收敛到 MVP 范围。适用于需求不清晰、存在多种可行方案，或用户描述新功能/复杂任务时。"
---

# Trellis Brainstorm

## Non-Negotiable Interview Contract

Interview me relentlessly about every aspect of this plan until we reach a shared understanding. Walk down each branch of the design tree, resolving dependencies between decisions one-by-one. For each question, provide your recommended answer.

Ask dependent questions one at a time; independent decisions follow the Question Rules below.

## Non-Negotiable Evidence Rule

If a question can be answered by exploring the codebase, explore the codebase instead.

This is mandatory. Before asking the user a question, first check whether the answer is already available in code, tests, configs, docs, existing specs, or task history.

Do not ask the user to confirm facts that the repository can answer. Ask only for product intent, preference, scope, risk tolerance, or decisions that remain ambiguous after inspection.

---

Use this skill during Phase 1 planning to turn the user's request into clear requirements and planning artifacts.

## Preconditions

Use this skill only after task-creation consent has been given and the user is ready to enter Trellis planning.

If no task exists yet, create one:

```bash
TASK_DIR=$(python3 ./.trellis/scripts/task.py create "<short task title>" --slug <slug>)
```

Use a concise title from the user's request. Use a slug without a date prefix. `task.py create` adds the `MM-DD-` directory prefix automatically.

`task.py create` creates the default `prd.md`. Update that file with the current understanding before asking follow-up questions.

## Planning Flow

1. Capture the user's request and initial known facts in `prd.md`.
2. Inspect available evidence before asking questions:
   - code, tests, fixtures, and configs
   - README files, docs, existing specs, and domain notes
   - related Trellis tasks, research files, and session history when present
3. Separate what you found into:
   - confirmed facts
   - product intent still needed from the user
   - scope or risk decisions still needed from the user
   - likely out-of-scope items
4. If a user-owned decision remains, ask the highest-value pending question(s) under the Question Rules below, then stop. Do not perform implementation work in the same turn.
5. Include your recommended answer with each question.
6. After each user answer, update `prd.md` before continuing.
7. For complex tasks, create or update `design.md` and `implement.md` before implementation starts.
8. Before final review or `task.py start`, run the PRD convergence pass below.

## Kickoff and the Single Initial Approval

Capture the process tier in the planning summary using the single canonical definitions in `~/.claude/rules/agents.md` Process Tiers (never restated here). Light and Standard tasks stay on the main-session path, so no relay model kickoff is needed; Standard's one fresh read-only compatibility reviewer inherits the configured/session default unless the user explicitly picks a model, with requested and exposed identity recorded. For a Full-tier task, or any task the user explicitly invokes `/trellis-relay` for, capture the route's execution choices once, before any model-using initial analysis or implementation:

- the implementation choice and the primary-review choice for this task;
- an optional approved second reviewer, used for impact-qualified complex tasks;
- the operational reviewer fallback, used only when the selected reviewer invocation is known to be unsupported/unavailable and its lifecycle is settled (ended or never started). Record the fallback's identity and the degraded diversity, never re-ask the compatibility question, and never route a real FAIL verdict, a denial, or exhausted rounds to it.

Skip any choice that is already explicit in the user's request or in a recorded approved policy; do not ask twice. Record them in the task's operational record (`relay-state.md`), not in project rules, keeping requested and exposed identity separate (`not exposed` when hidden). When identities are unexposed or resolve identically, report independent sessions with unverified/degraded model diversity rather than claiming verified multi-model coverage. Project rules stay model-neutral — no model names or per-tier dispatch tables.

For every task that the `~/.claude/rules/agents.md` Process Tiers Full triggers qualify — whether reached by tier classification or by explicit `/trellis-relay` opt-in — run two concurrent read-only initial-analysis perspectives during planning: one on requirements/authority/compatibility, one on implementation boundaries and verification feasibility. This read-only analysis grants no implementation or write authority.

The user's review and approval of the final planning summary is the **single initial implementation approval**. Activated by `task.py start` at workflow step 1.4, it authorizes that tier's bounded cycle — on the Full tier (or explicit `/trellis-relay`) implementation → fresh independent testing → fresh read-only review → in-scope repair within the central two logical repair rounds; on Light and Standard the main-session path with Standard's single fresh read-only compatibility review. Routine stage completion afterward is a progress notice, not a request to wait. Do not ask for a new approval at each routine stage.

Pure Q&A and report-only requests stay report-only; they do not start this cycle.

Do not invent a project-specific product/spec hierarchy. If the repository already has product, domain, or spec docs, use them. If it does not, proceed with the evidence that exists.

## Question Rules

Dependent decisions are asked one at a time. Up to four mutually independent planning or design decisions may be batched in one structured question call, each answered separately and each still stating the decision, why it matters, the recommendation and the trade-off. Never batch a question whose options depend on another unanswered answer. Safety, permission, write-boundary, data-transfer and Git confirmations are never batched with other questions. Without a structured question tool, ask in text under the same limits. Resolve answers that affect the process tier (`~/.claude/rules/agents.md` Process Tiers) before stating it.

Each question must include:

- the decision needed
- why the answer matters
- your recommended answer
- the trade-off if the user chooses differently

Do not ask process questions such as whether to search, inspect files, or continue brainstorming. Do the evidence work directly. Ask the user only when the remaining issue is a product decision, preference, scope boundary, or risk tolerance choice.

## Thinking Framework: First Principles Analysis

When requirements are vague, solutions feel over-engineered, or you're about to add complexity "because everyone does" — decompose to fundamental truths before reasoning upward.

### Step 1: Restate the Problem

Strip away implementation details to one sentence.

> Bad: "We need to add Redis caching to the user profile endpoint"
> Good: "User profile data takes too long to load"

### Step 2: List Fundamental Truths

What is absolutely true (not opinion or convention)?

| Category | Examples |
|----------|----------|
| **Physical constraints** | Network latency ≥ 0, disk I/O has limits |
| **Business rules** | "Users must see their own data" |
| **Technical invariants** | "Data must be consistent" |
| **User needs** | "The user wants X within Y seconds" |

### Step 3: Challenge Assumptions

For each component of the current plan:

- **Fact or convention?** "We always use REST" — why?
- **What if we removed this?** If nothing breaks, it's unnecessary.
- **Solving the actual problem or a symptom?** Trace the causal chain.
- **Who benefits from this complexity?** If "nobody", simplify.

### Step 4: Build Up from Truths

1. Start with the minimum viable mechanism satisfying all truths
2. Add complexity only when a specific truth demands it
3. Each addition must answer: "Which truth requires this?"

### Step 5: Validate

- Does the solution solve the original problem?
- What assumptions need verification?
- What's the simplest experiment to test this?

## Artifact Rules

`prd.md` records requirements and acceptance:

- goal and user value
- confirmed facts
- requirements
- acceptance criteria
- out of scope
- open questions that still block planning

`design.md` records technical design for complex tasks:

- architecture and boundaries
- data flow and contracts
- compatibility and migration notes
- important trade-offs
- operational or rollback considerations

`implement.md` records execution planning for complex tasks:

- ordered implementation checklist
- validation commands
- risky files or rollback points
- follow-up checks before `task.py start`

Lightweight tasks may have only `prd.md`. Complex tasks must have `prd.md`, `design.md`, and `implement.md` before `task.py start`.

`implement.md` is not a replacement for `implement.jsonl`. On sub-agent-dispatch workflows, `implement.jsonl` and `check.jsonl` must each contain at least one real spec/research entry before `task.py start`; the seed `_example` row does not count. Inline workflows skip this JSONL gate because Phase 2 loads context through `trellis-before-dev`.

## PRD Convergence Pass

Before declaring planning ready or running `task.py start`, rewrite `prd.md` once against the final structure described in the artifact rules above. This is not optional cleanup; it is the final planning gate.

The pass must be lossless:

- Collapse repeated facts into one authoritative section.
- Fold temporary brainstorm sections such as `What I already know`, `Assumptions`, and resolved `Open Questions` into Goal, Background, Requirements, Technical Notes, or Acceptance Criteria.
- Remove resolved open questions instead of leaving empty or already-answered sections.
- Merge parallel bug and requirement lists when they describe the same work; keep each defect's severity, evidence, and file:line anchors on the owning requirement.
- Preserve every file:line anchor, decision, constraint, requirement ID, and acceptance-criteria mapping.
- Keep only genuinely blocking open questions.

After the pass, read `prd.md` top to bottom and verify that no fact is repeated across sections unless the repetition adds new information.

## Quality Bar

Before declaring planning ready:

- `prd.md` contains testable acceptance criteria.
- `prd.md` has passed the PRD convergence pass: no unresolved temporary brainstorm sections, no duplicate facts across sections, and no lost anchors, decisions, or acceptance mappings.
- Repository-answerable questions have already been answered through inspection.
- Remaining open questions are genuinely about user intent or scope.
- Complex tasks have `design.md` and `implement.md`.
- Sub-agent-dispatch tasks have real curated entries in both `implement.jsonl` and `check.jsonl`; seed-only manifests are not ready.
- The process tier and its reason are stated in the planning summary (`~/.claude/rules/agents.md` Process Tiers).
- For Full-tier or explicit `/trellis-relay` tasks, the implementation/primary-review choices (plus any approved second reviewer and operational fallback) are recorded once in the task's operational record; Light and Standard need no relay model kickoff.
- Stored-data or compatibility changes have the five checks from [Stored Data Compatibility](../../../.trellis/spec/guides/stored-data-compatibility.md) reflected in acceptance criteria.
- The user has reviewed the final planning summary or explicitly approved proceeding.

Do not start implementation until the user approves the final plan. That single initial approval is the only per-stage approval for the tier's bounded cycle; material scope or acceptance changes, denied operations and exhausted repair rounds remain stop conditions.
