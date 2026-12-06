# Accepted Shared-Source Contract — Read-only Design Context

These maintained sources are accepted design context for the application wiring. They are NOT the installed `~/.claude/` state; nothing here claims the installed relay or already-injected instructions changed. Read them with Read/grep only; never edit, stage or run Git commands in the rules repository from this application task.

## Identity

- Rules worktree: `/home/decade/ClaudeCode.md/.claude/worktrees/prompt-relay-autonomy-plan` (branch `worktree-prompt-relay-autonomy-plan`, base/HEAD `a5697ae9a0694a3e33daffa4dcb657e3e9a219d3`).
- Accepted 15-file fingerprint (relative paths, `sha256sum | sort | sha256sum`): `742539580ec964e0ae7a5e1877ff7def1357967171bf830892cee6cc69bbd041`. A recomputed the identical value on 2026-12-06 in this application session (exit 0) before creating this task.
- Primary files (Linux English canonical; Windows mirror and Chinese derivation are equivalent):
  - `/home/decade/ClaudeCode.md/.claude/worktrees/prompt-relay-autonomy-plan/claude_md_Linux/skills/trellis-relay/SKILL.md` (428 lines; key sections: When to Trigger 25, Entry Guards 40, State Detection 55, Phase 1 85, Durable State 119, Dispatch 162, Shared brief 190, Independent Testing 257, Review 277, Fix Rounds 284, Independent Review 300, Output Boundary 397)
  - `.../claude_md_Linux/rules/skill-routing.md` (default relay entry and routing ≠ authority: lines 10-12, 31-33)
  - `.../claude_md_Linux/rules/workflow.md` (report/plan stop vs approved continuation: lines 7-8)
  - `.../claude_md_Linux/rules/agents.md` (main-only dispatch, kickoff roles, complex review)
  - `.../claude_md_Linux/rules/testing.md` (coverage, documentation-only substitution, fresh-agent testing handoff)

## Accepted Contract (summary of upstream `research/source-acceptance.md`)

1. Appropriate non-trivial Trellis work defaults to relay; routing/Skill loading grants no implementation consent. Report-only, trivial and continuous-main-judgment exceptions remain.
2. Kickoff asks unresolved implementation/primary-review choices once, reuses explicit/approved choices, records approved fallback and requested/exposed identity separately. No future hardcoded tiers are silently selected.
3. One final initial approval authorizes bounded implementation → NEW non-forked testing → fresh independent review → in-scope repair, without routine stage approval questions.
4. T uses the implementation selection where supported, does not edit source/tests/expectations or self-fix, and reports state-bound evidence. Self-fixing check is not independent testing/review.
5. Every eligible ordinary relay requires one fresh primary R regardless of `design.md`; complex initial/final stages require two fresh concurrent non-duplicative perspectives, maximum two.
6. Operational reviewer unavailability may use the approved fresh main-model fallback after lifecycle checks; actual FAIL, test failures, denials and exhausted rounds cannot be rerouted.
7. Ownership/resume checks, the initial approval, the two-round cap, final full-scope validation, stale-evidence invalidation, coverage/browser/security duties, Git/destructive/external-action gates and source/runtime distinctions remain.

## Application-specific Adjustment (upstream design §6)

The shared relay routes reliably short tasks to a Channel worker. This application keeps its native-only collaboration policy: relay B/T/R run as Claude-native sub-agents for every duration, added as a narrow project route before the shared duration table. Do not relax the external-CLI restriction or change provider/model mappings.
