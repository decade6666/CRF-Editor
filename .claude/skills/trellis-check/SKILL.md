---
name: trellis-check
description: "进行综合质量验证：规格符合性、lint、类型检查、测试、跨层数据流、代码复用和一致性检查。适用于代码写完后需要质量验证、提交前检查，或长会话中捕获上下文漂移。"
---

# Code Quality Check

Comprehensive quality verification for recently written code. Combines spec compliance, cross-layer safety, and pre-commit checks.

This is writer-owned self-checking for a slice on the non-relay path. It is **not** NEW independent testing or read-only review: a fresh non-forked testing-only agent and a fresh read-only reviewer cover those duties on the relay route. Never run this self-fixing check beside another writer of the same slice, and never spawn it on a relay task — including the final full-scope 2.2, which is read-only checklist validation; there, blocking findings go back to the sole writer as one counted repair.

---

## Step 1: Identify What Changed

```bash
git diff --name-only HEAD
git status
```

## Step 2: Read Task Artifacts and Applicable Specs

Reuse the current task artifacts already in context (`prd.md`, `design.md` if
present, `implement.md` if present); read them only if they were not loaded,
were truncated, or changed since.

```bash
python3 ./.trellis/scripts/get_context.py --mode packages
```

For each changed package/layer, read the spec index and follow its **Quality Check** section:

```bash
cat .trellis/spec/<package>/<layer>/index.md
```

Read the specific guideline files referenced — the index is a pointer, not the
goal. For a long index or guideline file, locate the target heading and read
that range; a skipped section is never acceptable when the change touches it.

## Step 3: Run Project Checks

Run the project's lint, type-check, and test commands. Fix any failures before proceeding.

## Step 4: Review Against Checklist

### Code Quality

- [ ] Linter passes?
- [ ] Type checker passes (if applicable)?
- [ ] Tests pass?
- [ ] No debug logging left in?
- [ ] No suppressed warnings or type-safety bypasses?

### Test Coverage

- [ ] New function → unit test added?
- [ ] Bug fix → regression test added?
- [ ] Changed behavior → existing tests updated?

### Spec Sync

- [ ] Does `.trellis/spec/` need updates? (new patterns, conventions, lessons learned)

> "If I fixed a bug or discovered something non-obvious, should I document it so future me won't hit the same issue?" → If YES, update the relevant spec doc.

## Step 5: Cross-Layer Dimensions (if applicable)

Skip this step if your change is confined to a single layer.

### A. Data Flow (changes touch 3+ layers)

- [ ] Read flow traces correctly: Storage → Service → API → UI
- [ ] Write flow traces correctly: UI → API → Service → Storage
- [ ] Types/schemas correctly passed between layers?
- [ ] Errors properly propagated to caller?

### B. Code Reuse (modifying constants, creating utilities)

- [ ] Searched for existing similar code before creating new?
  ```bash
  grep -r "pattern" src/
  ```
- [ ] If 2+ places define same value → extracted to shared constant?
- [ ] After batch modification, all occurrences updated?

### C. Import/Dependency (creating new files)

- [ ] Correct import paths (relative vs absolute)?
- [ ] No circular dependencies?

### D. Same-Layer Consistency

- [ ] Other places using the same concept are consistent?

---

## Step 6: Report and Fix

On the non-relay path, report violations found and fix them directly, then re-run project checks. On the relay route, do not self-fix or spawn a self-fixing check: record findings read-only and return them to the sole writer as one counted consolidated repair (or escalate when no round remains).

Report exact commands, original exit statuses, the changed scope (worktree/revision plus dirty/untracked-state identity), thresholds/baselines, and NOT RUN / BLOCKED / NOT APPLICABLE items. Do not present a bare "Lint: Passed / TypeCheck: Passed" as if tests, coverage or browser validation also passed — state each duty separately.

Repair stays within the central two logical repair rounds for the task. After the cap, stop and escalate with the failing check and evidence; do not loop "until green" or change requirements/acceptance to obtain a pass.
