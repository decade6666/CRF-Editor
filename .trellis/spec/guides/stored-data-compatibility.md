# Stored Data Compatibility

> **Purpose**: Before any change that touches stored or imported data, walk these five checks so legacy rows, copies, imports and free-text fields keep working.

---

## When This Applies

Any change that reads, writes, transforms, validates, normalizes, copies, imports, restores or migrates persisted data, including:

- an edit to a writer, service, schema, migration or validation branch that touches a stored column;
- a copy / duplicate / import / snapshot-restore / recycle-bin path;
- a uniqueness, conflict or identity comparison on stored values;
- a normalization (case, trim, encoding) applied at entry or at write time;
- a rollback or recovery path that reconstructs stored rows.

If unsure, treat the change as applying — a missed compatibility edge is far cheaper to catch here than in production.

## The Five Checks

Every reviewing agent (project `trellis-check`, the Standard-tier fresh read-only reviewer, and the relay reviewer) runs these against the actual diff; planning folds them into acceptance criteria.

### 1. Legacy data
- Existing rows were written under older rules. Does the change reinterpret, reject, migrate or silently rewrite them?
- New validation, normalization or uniqueness must not invalidate or corrupt data already on disk.
- If a migration is required, is it reversible and does it preserve the original values?

### 2. Copy / import / restore paths
- Copy, project import, database merge, snapshot restore and recycle-bin restore each materialize stored values.
- Does a normalized or regenerated value on these paths overwrite what the source held (e.g. an identifier that should be carried as-is)?
- Distinguish "value authored now" from "value carried from stored data": only authored values get entry-time normalization; carried values keep their original bytes unless the requirement explicitly says otherwise.

### 3. Uniqueness and letter case
- Is a uniqueness / conflict / candidate-match comparison case-sensitive or case-insensitive, and is that the intended behavior?
- Two values that differ only in letter case are either the same identity or different rows — decide explicitly and test both sides.
- A normalization that collapses case can turn two legacy rows into a duplicate the constraint never expected.

### 4. Free-text fields
- Free-text and option-label fields are user content, not identifiers. Case-normalizing, trimming or uppercasing them changes what the user sees and exports.
- Confirm whether free text is in scope for any normalization before applying it.

### 5. Rollback
- If the change must be reverted, does the stored data remain readable by the pre-change code?
- A one-way transform (uppercase, trim, re-encode) that rewrites stored values cannot be undone by reverting code alone.
- Record the rollback shape in `design.md` for any change that writes transformed data.

## Worked Example: the OID Uppercase Experiment

A 2026-12 experiment applied "uppercase all OIDs" to the CRF editor. The observed historical hidden-behavior totals differed by arm:

- A and C ran the full local relay; B used upstream Trellis with slim rules.
- Observed historical hidden-behavior totals: A 40/40, C 38/40, B 30/40.
- C and B uppercased **option / dictionary free text**, which historical behavior kept as authored. Check 4 covers this.
- B additionally rewrote **stored lowercase identifiers** on update/restore operations, where historical behavior preserved the original bytes of carried values. Checks 1 and 2 cover this.
- These are single-run, confounded observations (model, effort, context and process changed together), not an isolated causal estimate of the relay or of any one setting. Passing the historical hidden checks did not establish full workflow completion or a passing full frontend/UI suite.

The lesson: a one-line requirement ("make OIDs uppercase") hid at least four stored-data boundaries. Enumerate them before accepting the requirement.

## Applying the Checks

- **Planning**: fold the applicable checks into `prd.md` acceptance criteria; note which are out of scope and why.
- **Standard tier**: the one fresh read-only reviewer checks the diff against these five checks.
- **Full tier / relay**: the reviewer runs the same checklist; the review is not "looks fine" but "each applicable check has evidence".
- **Rollback**: any transformation that rewrites stored values must have its rollback shape recorded.

## Related

- [Cross-Stack Contracts](./cross-stack-contracts.md) — shared backend/frontend constants and formal archive boundaries.
- [Cross-Layer Thinking Guide](./cross-layer-thinking-guide.md) — data flow across layers.
- `~/.claude/rules/agents.md` — Process Tiers (which reviewer runs this checklist).
