# Word 导出提速与导出服务精简

Parent: `12-22-code-slimming` (ownership map and session rules).

## Goal

Exporting a large project finishes in a fraction of the time and produces the same document.

## Confirmed facts

- python-docx rebuilds the full cell list on every `row.cells`, `table.cell()` and `column.cells`, so per-row access costs O(rows²). In the measured export about 1561 calls came from `_apply_grid_table_style`, 3000 from `_add_field_row`, 1000 from the visit flow table.
- Merging cells changes the cell list, so a list taken before a merge must not be reused for merged rows after it.
- `/home/decade/crf-editor-word-form-auto-numbering` has unmerged changes to `export_service.py` around lines 175, 295, 725–790 and 1502–1531. They do not overlap the edits below; leave those regions alone.

## Requirements

1. Remove the repeated scans at `export_service.py` `_apply_cell_borders` loop (~2705), visit flow table (~1386–1459), `_add_log_row` / `_add_label_row` / `_add_field_row` (~1927–2008) and `_add_inline_table` (~2136–2203). Iterate the row's own cells or take the list once per table. Do not patch python-docx globally.
2. Delete unreferenced code: `_add_fill_line_run`, `_apply_cover_page_table_style`, `render_default_html`, `WidthToken`, and unused imports and variables in the owned files.
3. `export_project_to_word` raises on failure instead of returning `False`; it still returns `True` on success. Update both callers (`routers/export.py`, `frozen_render_service.py`). HTTP status, `detail` and `code` stay the same, and the temp file is removed on every failure path through one cleanup point.
4. Only ordinary header logo insertion failures warn and continue; frozen originals must still fail. Preserve distinct generation and validation 500 bodies. User approved updating the generation-failure mock to raise, preserving assertions.
5. Replace `getattr(x, "col", default)` with direct access only where `x` is always one of our ORM objects. Keep `or` fallbacks that handle NULL.

## Acceptance criteria

- [x] `export_check.py` reports no differing parts for eCRF and aCRF, and at most half the baseline time on the same machine.
- [x] New tests cover: a table with merged log and label rows keeps its structure; the number of full cell scans does not grow with row count; a failed logo logs a warning; a failed export returns the existing 500 body and leaves no temp file.
- [x] Export, frozen-render, width-planning and parity tests pass, then the full backend suite.

## Verification

```bash
S=/home/decade/CRF-Editor/.trellis/tasks/archive/2026-12/12-22-code-slimming/research/export_check.py
~/.venvs/crf-editor/bin/python $S <worktree>/backend /tmp/export_base.json                       # before editing
~/.venvs/crf-editor/bin/python $S <worktree>/backend /tmp/export_new.json /tmp/export_base.json  # after; exit 1 = output changed
```

The script uses a throwaway database. On unmodified `main` two runs matched on all 181 parts at about 13.8 s each.

## Out of scope

`plan_unified_table_width`: only tests use it in the backend, but it mirrors a frontend function under cross-stack §1.

## Handoff

Verification: [integrated evidence and scope](../12-22-code-slimming/implement.md).
