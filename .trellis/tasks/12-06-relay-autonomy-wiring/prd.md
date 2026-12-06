# 中继自治：应用提示词与流程接线 (Relay Autonomy — Application Wiring Continuation)

## Origin and Authority (continuation, not new planning)

- Logical task: `12-06-relay-autonomy-planning` in the rules repository worktree `/home/decade/ClaudeCode.md/.claude/worktrees/prompt-relay-autonomy-plan` (branch `worktree-prompt-relay-autonomy-plan`). This application task is its Phase B deliverable. The relationship is recorded as cross-repository notes; there is no native Trellis parent link.
- Existing approval: on 2026-12-06 the user approved the final plan ("按此方案实施") for shared maintained sources **plus** application-local wiring. In this application-local session (2026-12-06) the user reaffirmed: continue the not-yet-implemented wiring, reuse the approved requirements/design/model choices, do not ask again or wait for approval at routine stages; requested execution with `sonnet` ("使用sonnet执行").
- Authoritative upstream artifacts (read-only, rules worktree task dir): `prd.md`, `design.md` (§§5–10), `implement.md` (Phase B/C), `research/source-acceptance.md`, `research/acceptance-controls.md`, `research/application-handoff.md`, `research/initial-instruction-audit.md` (F1–F8), `research/independent-analysis.md` (I1–I8).
- Shared sources are ACCEPTED at fingerprint `742539580ec964e0ae7a5e1877ff7def1357967171bf830892cee6cc69bbd041`; A recomputed the same value in this session before dispatch. Installed `~/.claude/` is NOT synced; already-injected instructions and the installed relay are not updated.
- These records carry existing scope only. They grant no commit, merge, push, archive, deletion, publication, deployment or rollout authority.

## Goal

Align this application's own prompt/workflow surfaces with the accepted shared contract: one final initial-plan approval authorizes a bounded cycle of implementation → NEW non-forked testing → fresh independent review → in-scope repair within the central two-round cap, with routine stage completion reported as progress rather than a request to wait. Preserve every permission/Git boundary and the application's native-only collaboration policy.

## Approved Write Surface (B, exclusive)

Only these 11 files, and only the directly relevant passages: `.trellis/workflow.md`; `.claude/commands/trellis/continue.md`; `.claude/skills/trellis-brainstorm/SKILL.md`; `.claude/skills/trellis-check/SKILL.md`; `.claude/agents/trellis-implement.md`; `.claude/agents/trellis-check.md`; `.trellis/agents/implement.md`; `.trellis/agents/check.md`; `.claude/CLAUDE.md`; `.context/prefs/workflow.md`; `.trellis/spec/guides/git-and-tooling-conventions.md`. B's only task-artifact write is `relay-progress.md` in this task directory.

## Requirements

- **W1 — Bounded continuation (R1):** Keep task-creation consent and the single final initial-plan approval before `task.py start`. After that approval, routine implementation/testing/review/in-scope-repair transitions proceed automatically; progress notices are not approval requests. Replace unbounded "until green" loops with the central two-round cap. Standalone report-only/Q&A requests stop after their report.
- **W2 — Default route with exceptions (R2):** Approved non-trivial coding tasks default to the relay route; trivial edits, pure Q&A/report-only work and work needing continuous main-session interactive judgment keep the non-relay path. Routing/Skill loading is not implementation, Git or publication consent.
- **W3 — Project-compatible native backend:** In this project, relay B/T/R run as Claude-native sub-agents for every task duration; no Channel worker or external-provider CLI is launched to satisfy the shared short-task Channel default. This narrow project route precedes the shared duration table without changing it for other projects.
- **W4 — Kickoff policy reuse (R2/R4):** Implementation/review choices, any approved second reviewer and the operational reviewer fallback are captured once at kickoff in the task's operational record and reused across stages/resumes. Project rules stay model-neutral: no model names or per-tier dispatch tables (user decision 2026-10-13).
- **W5 — Independent testing (R3):** After the sole writer returns and writes quiesce, the main session dispatches a NEW non-forked testing-only agent (generic read-capable agent with a testing-only brief, using the implementation selection where supported). T does not edit code/tests/expectations, self-fix, install/configure, or dispatch agents. Self-fixing `trellis-check` is writer-owned work, never independent testing/review.
- **W6 — Independent review (R4):** Every eligible relay task gets one fresh read-only primary reviewer regardless of `design.md`; impact-qualified complex tasks get two fresh concurrent non-duplicative read-only perspectives (max two) at initial analysis and final audit, against a quiescent identifiable state including untracked in-scope files. Unavailable diversity is disclosed; real FAIL verdicts, denials and exhausted rounds are never routed to a more agreeable result.
- **W7 — Resume safety:** `continue` reads recorded authority, model policy, fine-grained stage, writer handles/lifecycle/ownership, repair count and acceptance before routing. Artifact presence or an empty diff is not approval, a verified pass, or proof that a writer has ended; never launch a second writer beside a possibly-live one.
- **W8 — Honest evidence:** Role cards and check guidance report exact commands, original exit statuses, revision/dirty-state identity, scope, thresholds and NOT RUN/BLOCKED/NOT APPLICABLE items; a bare lint/type-check PASS does not imply tests, coverage or browser validation.
- **W9 — Operation-specific Git/finish consent:** Commit, local merge, push, worktree removal/branch deletion, forced removal and cleanup each require explicit coverage in the user's request or separate confirmation; check success, task completion and relay continuation never supply it. Historical automatic push/cleanup wording is reconciled, not deleted; narrative history/provenance is preserved.

## Acceptance Criteria

- [ ] AC-W1: Only the 11 approved paths plus A-owned task records and B's progress file changed; no commits; base `ef40884` unchanged; no hooks/settings/MCP/scripts/template-hash/business/dependency/CI/release/other-platform/README edits.
- [ ] AC-W2: Phase Index summary, detailed phase steps, all `[workflow-state:*]` blocks, `continue.md`, brainstorm/check Skills and role cards agree on W1–W9; every `[required · once]` step keeps an enforcement line in its phase block; every block still parses with the hook's exact regex.
- [ ] AC-W3: Static controls A01–A22 and application analogues C07–C12 (defined in `design.md` §4) are STATIC MATCH or documented NOT APPLICABLE with file:line evidence; no live-behavior claim.
- [ ] AC-W4: NEW non-forked T (requested `sonnet`) reports per-check evidence; two fresh concurrent read-only reviewers (requested `opus` + inherited main model) report on the same frozen state; before/after state checks show no T/R writes.
- [ ] AC-W5: Final report separates shared-source acceptance, application wiring status, and installed rollout (NOT AUTHORIZED / NOT RUN); code tests, coverage, browser and paid model evaluation are NOT RUN / NOT APPLICABLE.

## Repair Budget and Stop Rules

The central logical repair count is **2 of 2 used** (inherited from the rules-task source slice) and is not reset by this session, task, worktree or handle. Initial implementation of this not-yet-implemented deliverable is authorized and consumes no round; completing an unfinished original assignment is not a repair. Any blocking defect found by A, T or R after handback is reported to the user with evidence; no third round starts automatically. Nonblocking findings are reported, not silently fixed. Permission denials, isolation refusals, scope/acceptance changes and ownership uncertainty stop and are reported without proxy or rewrite.

Authorization addendum (2026-12-06): the preceding **2 of 2** is the inherited exhausted cap, not the current total. The user separately authorized round 3 (completed), and then selected option `b` for one round-4 B1/F1 repair in `.trellis/workflow.md`, `.claude/commands/trellis/continue.md` and `.claude/skills/trellis-check/SKILL.md`, plus B's progress record. No optional nonblocking fixes were selected. After round 4, run a NEW non-forked tester and two NEW concurrent read-only reviewers automatically; any remaining blocker is reported without a fifth round. The cap is not reset; `relay-state.md` records consumption and evidence. All original scope, no-Git-delivery, no-sync and no-bypass boundaries remain.

## Out of Scope

Business code; Python hooks/parsers; settings/MCP; dependencies/runners; provider/model mappings; CI/build/release; Trellis scripts, template hashes or `trellis update`; `.agents/`, `.codex/`, `.gemini/`, `AGENTS.md`, READMEs and unrelated docs; installed `~/.claude/` sync; staging/commit/merge/push/archive/publication; removal of any worktree, branch, stash or snapshot; paid behavior experiments.
