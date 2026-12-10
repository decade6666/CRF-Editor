# Thinking Guides

> **Purpose**: Expand your thinking to catch things you might not have considered.

---

## Why Thinking Guides?

**Most bugs and tech debt come from "didn't think of that"**, not from lack of skill:

- Didn't think about what happens at layer boundaries → cross-layer bugs
- Didn't think about code patterns repeating → duplicated code everywhere
- Didn't think about edge cases → runtime errors
- Didn't think about future maintainers → unreadable code

These guides help you **ask the right questions before coding**.

---

## Available Guides

| Guide | Purpose | When to Use |
|-------|---------|-------------|
| [Code Reuse Thinking Guide](./code-reuse-thinking-guide.md) | Identify patterns and reduce duplication | When you notice repeated patterns |
| [Cross-Layer Thinking Guide](./cross-layer-thinking-guide.md) | Think through data flow across layers | Features spanning multiple layers |
| [Cross-Stack Contracts](./cross-stack-contracts.md) | Backend-frontend shared contracts, including formal archives/frozen rendering (§18) and historical differences/revision summaries (§19) | Changing shared constants/fixtures or administrator archive/comparison boundaries |
| [Stored Data Compatibility](./stored-data-compatibility.md) | Five checks (legacy data, copy/import/restore, uniqueness & case, free-text, rollback) before changing persisted data | Changing writers, schemas, migrations, normalization, copy/import/restore, or uniqueness on stored values |
| [Git & Tooling Conventions](./git-and-tooling-conventions.md) | Chinese commit messages, direct-to-`main` policy, worktree workflow, sub-agent ownership contract, local pre-commit gate | Committing or merging any update; reviewing frontend changes |

---

## Quick Reference: Thinking Triggers

### When to Think About Cross-Stack Contracts

- [ ] Changing a constant used in both backend and frontend
- [ ] Modifying shared test fixtures
- [ ] Changing API request/response schema
- [ ] Updating authentication token structure

→ Read [Cross-Stack Contracts](./cross-stack-contracts.md)

### When to Think About Stored Data Compatibility

- [ ] Adding, changing or removing a writer, schema, migration or validation on a stored column
- [ ] Touching a copy / duplicate / import / snapshot-restore / recycle-bin path
- [ ] Adding a uniqueness, conflict or candidate-match comparison on stored values
- [ ] Applying case, trim or encoding normalization at entry or write time
- [ ] A requirement says "make X uppercase/lowercase/trimmed" or "make X unique"

→ Read [Stored Data Compatibility](./stored-data-compatibility.md)

### When to Think About Cross-Layer Issues

- [ ] Feature touches 3+ layers (API, Service, Component, Database)
- [ ] Data format changes between layers
- [ ] Multiple consumers need the same data
- [ ] You're not sure where to put some logic

→ Read [Cross-Layer Thinking Guide](./cross-layer-thinking-guide.md)

### When to Think About Code Reuse

- [ ] You're writing similar code to something that exists
- [ ] You see the same pattern repeated 3+ times
- [ ] You're adding a new field to multiple places
- [ ] **You're modifying any constant or config**
- [ ] **You're creating a new utility/helper function** ← Search first!

→ Read [Code Reuse Thinking Guide](./code-reuse-thinking-guide.md)

### When to Think About Local vs Shared Config

- [ ] Changing `.gitignore`, IDE settings, AI tool settings, or local harness files
- [ ] A file contains developer-local state, absolute paths, secrets, or per-machine preferences
- [ ] A generated evidence or baseline file changed only because reproducible metadata was refreshed

→ Treat developer-local settings as ignored/local-only; commit only shared configuration or reproducible evidence outputs.

### When to Commit, Merge, or Review

- [ ] Writing a commit message (Chinese description)
- [ ] Finishing a code change (worktree → merge to `main` → cleanup)
- [ ] Updating anything under `.trellis/` (standalone commit)
- [ ] Reviewing frontend modifications
- [ ] The user says 「收尾」 after implementation → run the full wrap-up pipeline (§8 of Git & Tooling Conventions)

→ Read [Git & Tooling Conventions](./git-and-tooling-conventions.md): updates commit directly to `main` without a PR; `.trellis/` changes get standalone commits.

---

## Pre-Modification Rule (CRITICAL)

> **Before changing ANY value, ALWAYS search first!**

```bash
# Search for the value you're about to change
grep -r "value_to_change" .
```

This single habit prevents most "forgot to update X" bugs.

---

## How to Use This Directory

1. **Before coding**: Skim the relevant thinking guide
2. **During coding**: If something feels repetitive or complex, check the guides
3. **After bugs**: Add new insights to the relevant guide (learn from mistakes)

---

## Contributing

Found a new "didn't think of that" moment? Add it to the relevant guide.

---

**Core Principle**: 30 minutes of thinking saves 3 hours of debugging.
