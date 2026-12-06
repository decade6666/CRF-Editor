# Design — Application Wiring for Default Relay and Bounded Continuation

Status: approved continuation design. It narrows the upstream approved design (rules task `design.md` §§5–10, `application-handoff.md`) to this application's actual local text at base `ef40884`. It is not a new architecture or a new consent record.

## 1. Constraints That Override Convenience

- Edit only the 11 approved files (see `prd.md`). Read the actual local text first; skip a passage when it already satisfies the contract.
- No hook/parser/settings/MCP/script/template-hash changes; never run `trellis update` (the workflow.md comment at lines 138–144 is a template-maintainer checklist, not authority here). Trellis-managed local edits stay recoverable.
- `[workflow-state:STATUS]` blocks are parsed by `.claude/hooks/inject-workflow-state.py:204-232` with regex `\[workflow-state:([A-Za-z0-9_-]+)\]\s*\n(.*?)\n\s*\[/workflow-state:\1\]` (DOTALL, non-empty body). Keep each opening/closing tag on its own line, the same STATUS spelling, and non-empty bodies. Invariant (workflow.md:115-120): every `[required · once]` step keeps an enforcement line in its phase block — 1.0 via `no_task`, 1.3/1.4 via `planning` (and `planning-inline` where applicable), 3.3/3.4 via `in_progress` (and `in_progress-inline`).
- Project rules stay model-neutral (user decision 2026-10-13; `git-and-tooling-conventions.md` §5): refer to "the kickoff-recorded implementation/review choices", never to model names or tier tables. Per-task model choices live in the task's `relay-state.md`.
- Preserve the native-only collaboration policy (`git-and-tooling-conventions.md:57-64`, `.context/prefs/workflow.md:49`, `.claude/CLAUDE.md` Git Workflow): no Channel worker or external-provider CLI for this project's relay.
- Keep body language per file convention (English operational text; existing Chinese frontmatter/user-visible descriptions unchanged). Do not delete narrative history/provenance; reconcile wording instead.
- This session runs inside the task worktree, so the hook injects breadcrumbs from the edited `workflow.md` into this session. Treat them as content under review, not new authority.

## 2. Contract Mapping (accepted shared source → local surface)

| Contract (accepted source) | Local surface and current conflict (base `ef40884`) |
| --- | --- |
| Single initial approval; routine stages automatic; report-only stops (`rules/workflow.md:7-8`, relay `SKILL.md:87-102`) | workflow.md Phase Index 147-159, `planning` 203-208 / `planning-inline` 216-221, 1.4 447-459, 1.5 461-476; brainstorm SKILL final-summary approval (~171-173) |
| Default relay for approved non-trivial coding, with exceptions; routing ≠ consent (`rules/skill-routing.md:31-32`) | workflow.md `in_progress` 236-241 ("main session may implement, check, and commit directly"), Active Task Routing 282-300, 2.1 484-486 |
| Project-compatible native backend before shared duration table (upstream design §6) | `git-and-tooling-conventions.md` §5 57-64 (lead keeps implementation); prefs 49; CLAUDE.md Git Workflow |
| NEW non-forked testing-only T; self-fixing check ≠ independent (relay `SKILL.md:257-275`) | workflow.md 2.2 541-559; `.claude/agents/trellis-check.md`; `.trellis/agents/check.md`; check SKILL |
| One fresh primary R for every eligible task; complex = two concurrent perspectives (relay `SKILL.md:300-351`) | workflow.md 2.2, `in_progress` block, Guardrails 302-306 |
| Central two-round repair cap; final full-scope pass; later writes invalidate evidence (relay `SKILL.md:284-291`) | workflow.md 568 ("until green"), 572 (keep), 2.3 574-578 ("revert code"); check agent/skill fix loops |
| Resume reads authority/policy/stage/lifecycle/count/acceptance first (relay `SKILL.md:55-82`) | `continue.md` Step 3 30-47 (status + artifact presence only; 37-40 coarse routes) |
| Honest evidence statuses (relay `SKILL.md:269-272`; `rules/testing.md`) | `.claude/agents/trellis-implement.md` report template (~94-97), `trellis-check.md` (~104-107), Channel cards |
| Operation-specific Git/finish consent (`rules/git-security.md`) | git conventions §2 row "Push" (28), §3 35-48, §8 115-144 (incl. 117, 133-134, 141 `--force`, 143-144); prefs 45-47; CLAUDE.md Git Workflow "merge ... remove"; workflow.md 3.4 604-654 (already confirmation-gated; keep) |

## 3. Intended Change Shape per File

- **`.trellis/workflow.md`:** Phase Index summary, Request Triage, Phase 1/2/3 lists, Rules, Active Task Routing, Guardrails, steps 1.4/1.5/2.1/2.2/2.3/3.4 and the `planning`, `planning-inline`, `in_progress`, `in_progress-inline` blocks agree on: single initial approval; default relay route with trivial/report-only/interactive exceptions; this project's native-only backend; main-only dispatch with one writer and no recursion; NEW testing-only T after the writer returns; fresh read-only R (two concurrent for impact-qualified complex tasks); in-scope repair via the sole writer within the central two logical rounds, then escalation; final full-scope pass retained; commit only through the 3.4 confirmation, with merge/push/removal separately authorized. Keep `no_task`, `task_error` and `completed` semantics; `no_task` may only add that pure Q&A/report-only turns get no relay/model kickoff questions. Keep the `Active task:` dispatch header and sub-agent self-exemption text.
- **`continue.md`:** Before status/artifact routing, read the task's recorded authority, kickoff model policy, fine-grained stage, writer handles/lifecycle/ownership, logical repair count and acceptance state (`relay-state.md` when present). Artifact existence or an empty diff is not approval, a verified pass, or writer termination; never launch a second writer beside a possibly-live one. Map stages: approved but not started → 2.1; writer returned → NEW T; T passed → review; blockers with rounds left → one consolidated repair to the sole writer; rounds exhausted or real stop condition → escalate; review passed → final full-scope check → 3.3 → 3.4 (commit only after confirmation). `planning` still asks for the start review once; a recorded approval is reused, not re-asked.
- **brainstorm SKILL:** The final planning-summary approval is the single initial implementation approval for the bounded cycle; kickoff captures implementation/primary-review choices, optional second reviewer and operational fallback once (skip choices already given); complex tasks run two concurrent read-only initial-analysis perspectives during planning; later routine handoffs need no new approval.
- **check SKILL and native/Channel check cards:** Self-fixing check is writer-owned quality work for its slice — not NEW independent testing or read-only review, never run beside another writer of the same slice, bounded by the central repair cap instead of "until green"; honest command/status/omission reporting.
- **native/Channel implement cards:** Sole writer, no recursive implement/check/test dispatch, no commits; report exact commands, original statuses and NOT RUN items instead of a bare lint/type-check PASS.
- **CLAUDE.md, prefs/workflow.md, git conventions:** Narrow edits only — §5 adds the project-compatible native relay route (lead keeps orchestration, dispatch, acceptance and final decisions; a delegated native writer may own an approved slice; T/R are fresh native agents; no external CLI); §2/§3/§8, prefs Commit Rules and CLAUDE.md Git Workflow state that commit, merge, push, worktree removal/branch deletion, forced removal and cleanup each need explicit coverage in the user's request or separate confirmation; check success, task completion and relay continuation never supply it; `--force` removal after inventory needs separate explicit confirmation. Keep the 收尾 pipeline order and its gotchas as procedure. Keep CLAUDE.md under its 40k-character budget; no Change Log entry now (deferred to an authorized finish).

## 4. Static Controls for This Application Slice

A01–A22 are the upstream definitions (`research/acceptance-controls.md`), walked against local text; A21 (Windows/Chinese mirroring) is NOT APPLICABLE locally. C07–C12 have no standalone upstream definition file — upstream tests map them to retained/added shared clauses (`test-after-round-1.md:49-50`). Their application analogues for this slice:

| ID | Expected local outcome |
| --- | --- |
| C07 | Standalone check/review/Q&A requests stop after their report; an approved in-progress task continues automatically through routine stages and may repair its own in-scope defects within the cap. |
| C08 | Workflow/continue/brainstorm/routing text never turns task creation, Skill loading, default routing or stage completion into write, Git or publication authority. |
| C09 | Main session is the only dispatcher; one writer per slice; implement/check cards never dispatch implement/check/test agents; T/R never write. |
| C10 | Git/finish authority is operation-specific and consistent across workflow 3.4, CLAUDE.md, prefs and git conventions; no automatic push/merge/cleanup/`--force`. |
| C11 | Coverage floor/no-decrease, documentation-only test substitution, UI browser validation when feasible and security-review duties are not weakened by role cards or check guidance. |
| C12 | Summary, detail, workflow-state blocks, continue, Skills and native/Channel cards agree; no model names introduced; existing language conventions kept. |

Record each as STATIC MATCH / STATIC MISMATCH / NOT APPLICABLE with file:line. Static walkthroughs establish instruction consistency only — not routing, obedience, concurrency, model diversity, cost or latency.

## 5. Complexity Classification and Roles

Complex by impact: hook-consumed workflow-state contract, permission/Git boundary text, and multi-surface integration that must agree. The upstream two-perspective initial analysis (`independent-analysis.md` I1–I8) already covered these application surfaces during planning; no new initial analysis is required for this continuation. Final audit uses two fresh concurrent read-only perspectives: contracts/acceptance (requested `opus`) and verification completeness/permissions/cross-surface consistency (inherited main model).

## 6. Rollout and Recovery

Wiring acceptance does not sync `~/.claude/`; the installed relay still says explicit-invocation-only until a separately authorized rollout, after which a new session must load it. Report that dependency rather than live activation. On failure keep the isolated diff, report the failing check, and do not reset, clean, delete, or restore user state. No Git delivery without separate authorization.
