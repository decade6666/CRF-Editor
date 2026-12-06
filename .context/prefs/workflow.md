# Development Workflow Rules

> This file defines mandatory rules for the LLM development workflow.
> All LLM tools must follow these rules while executing tasks, and must not skip key validation steps.

## Full Flow (MUST follow, no exceptions)

### feat (new feature)

1. Understand the requirement and impact scope; read the root-level and module-level `CLAUDE.md` first.
2. Search existing implementations and prefer reusing existing router / service / composable / test patterns.
3. Write a failing test first (RED) and confirm the new behavior is not implemented yet.
4. Write the minimal implementation (GREEN), avoiding opportunistic unrelated refactoring.
5. Add necessary regression tests and make them pass together.
6. If the change affects entry points, commands, contracts, or user-visible behavior, update documentation in sync.
7. Add the quality validation and change review the change actually needs: run the affected tests and, where the impact reaches them, lint / type checks / a build. Match depth to impact and risk, not to raw line count.

### fix (bug fix)

1. Reproduce the issue and confirm symptoms and impact scope.
2. Locate the root cause; when needed, inspect along the `router -> service/repository -> model/schema` chain or the `App/component -> composable -> API` chain.
3. Write a failing test first (RED).
4. Fix the code while keeping the change minimal.
5. Run targeted tests and related regressions; confirm they turn green (GREEN).
6. If the fix touches key paths such as authentication, permissions, import/export, column widths, or project isolation, add dedicated regressions.

### refactor

1. Ensure existing tests pass first.
2. Refactor in small steps, and every step should be verifiable.
3. Do not change external behavior or bundle functional changes into the refactor.
4. After refactoring, rerun related tests and check for security or contract regressions.

## Verification Rules

- Backend changes must run at least the corresponding `pytest` cases.
- Frontend changes must run at least the corresponding `node --test` cases; if UI behavior is involved, prefer launching the app and validating the main path manually. When components are touched, also run the vitest component mount tests (`npm run test:component`; `npm test` runs both suites).
- New features / bug fixes target at least 80% coverage.
- Match verification depth to the change's impact and risk, not to its line count. Small low-risk edits need the affected tests plus a diff review; wider or riskier edits also need lint, type checks, and a build where those exist.
- Security-sensitive changes (authentication, authorization, input validation, import/export, secrets, uploads, and similar) require a dedicated security review pass plus targeted regression tests before merge.
- `verification-loop`, `review-code`, and `security-review` are available paths when they fit; they are options, not a mandatory trio for every change.

## Commit Rules

- Updates are committed directly on `main` (user decision 2026-10-08); PRs and the CI merge gate are no longer part of the normal flow.
- Commit messages keep the `<type>(<scope>):` prefix and write the description in Chinese (types: feat/fix/refactor/docs/test/chore/perf/ci; identifiers and paths stay ASCII).
- Code changes are implemented in a dedicated git worktree + task branch, merged locally into `main` after checks pass, then the worktree and the branch are removed — each step only with the explicit authorization in the next bullet.
- Operation-specific authorization: commit, local merge, push, worktree removal/branch deletion, forced removal and cleanup each need explicit coverage in the user's request or separate confirmation. Checks passing, task completion and an approved relay cycle never supply that consent.
- Changes under `.trellis/` (task archives, journal, spec) get standalone commits and are never mixed with project code commits.
- Sub-agent work follows the ownership contract in `.trellis/spec/guides/git-and-tooling-conventions.md` §5; external CLIs (Codex / Antigravity) are not part of the default flow.

## Context Logging (decision records)

When making any of the following decisions, MUST append to `.context/current/branches/<current-branch>/session.log`:

1. **Solution choice**: when choosing A instead of B, record the reason.
2. **Bug discovery and fix**: record symptoms, root cause, fix approach, and lessons learned.
3. **API / architecture decision**: interface design, directory responsibilities, cross-stack contract adjustments.
4. **Rejected approach**: why it was rejected.
5. **Context correction**: when `.context/prefs`, documentation indexes, or project context are found inconsistent with the real code.

Append format:

```
## <ISO-8601 time>
**Decision**: <what you chose>
**Alternatives**: <rejected options>
**Reason**: <why>
**Risk**: <potential risks>
```
