# C5 B8 — Match empty-form preview to the existing Word skeleton

Base `27eec75`, branch `fix/empty-form-word-preview`. Medium, one writer. Explicit execution request; Sonnet requested for implementation and a separate fresh verification. Lead integrates and runs full frontend checks. Project channel `empty-preview-27eec75` coordinates handoff. No changes to the separate C5 evidence checkout or task closure.

## Scope and evidence

Replayed the original three-form synthetic C5 DOM JSON and DOCX with the unchanged strict comparator: exit 1, 4/5 rows, 8/10 cells, two `missing_preview_cell` findings on the first form. `backend/tests/test_export_service.py` requires a one-row two-empty-cell skeleton for fieldless forms (example and P9). Preserve the document and comparator. Do not normalize away empty rows, change width planning, generate fake fields or make this a new interaction. No change to the no-selection state, visits, template preview, imports, API, persisted data or real deployments.

## Acceptance and ownership

- [x] Sonnet `preview-writer` exclusively owns `frontend/src/components/DesignerWordPreview.vue` and one additional test in `frontend/tests/component/DesignerWordPreview.spec.js`. Confirm the new test is RED before changing production, then GREEN. No changes to existing tests/fixtures. Keep the title and `暂无字段` text outside the visible, noninteractive table inside `.wp-main`. Exactly one row with two empty cells, no column or row handles. Do not introduce a table when no form is selected, or extra tables for populated forms. Preserve eCRF/aCRF and the shared main, full-screen and archived preview wiring.
- [x] Independent Sonnet targeted verification after writer exits. Lead checks actual diff, front-end test, coverage ≥80% with no decrease, lint/build, and replays real Chrome DOM for the same synthetic three-form case against the original DOCX with `compare_word_table_parity.py` (expected 3 forms in order, 5/5 rows, 10/10 cells, 0 mismatches; no fabricated JSON). Original C5 failure remains historical. No new runner, dependency, Git lifecycle or cleanup.
- [x] Lead records review/validation and deferred boundaries here. Scope is this bug, not other C5, C6 or C7 limits.

## Review and decisions

Lead selected the existing export contract over changing the export or weakening parity. Read-only agy reviewed the redacted evidence and exact additive test below, exit 0 SUCCESS, no denials; PASS for both. This branch is inside the existing component and reuses the existing table style. The existing tests and exporter stay authoritative.

```js
  it('已选空表单保留 Word 的一行两列空骨架，未选择时不显示表格', async () => {
    const { wrapper } = mountPreview({ noFields: true, groupsView: [] });
    const tables = wrapper.findAll('.wp-main table');
    expect(tables).toHaveLength(1);
    expect(tables[0].findAll('tr')).toHaveLength(1);
    expect(tables[0].findAll('td').map((cell) => cell.text())).toEqual(['', '']);
    await wrapper.setProps({ selectedForm: null });
    expect(wrapper.find('table').exists()).toBe(false);
  });
```

## Verification — 2026-12-29

Tested on `fix/empty-form-word-preview` at `27eec75` with unstaged component (+8) and test (+10), untracked task record and PRD. The verified product diff was later committed separately as `30cf743`. No backend, comparison, tooling, dependency or existing assertion changes. Implementation and independent test members requested `sonnet`; returned as `preview-writer` and `preview-tester`, not independent proof of the backing model. Both agy reviews (design/test addition and final redacted diff) returned PASS, exit 0, SUCCESS without denials or errors; no fallback. The lead accepted the recommendations after checking the actual changes.

- Writer: `npx vitest run tests/component/DesignerWordPreview.spec.js`, test only: exit 1 (22 passed, 1 failed; expected one table, got none); with the fix: exit 0 (23 passed). After handoff the lead wrapped only the new row in `tbody`. SFC compile probe: 0 errors; warnings 1 base → 2 draft → 1 final (existing inline table).
- Independent verifier after integration: `npx vitest run tests/component/DesignerWordPreview.spec.js tests/component/DesignBaselinePreview.spec.js` exit 0 (32 passed); isolated backend `python -m pytest -q tests/test_export_unified.py tests/test_export_service.py tests/test_width_planning.py tests/test_word_table_parity.py tests/test_export_form_numbering.py` exit 0 (172 passed, 1 deprecation warning).
- Lead: `bash .context/current/qa/browser-check.sh` exit 0. Real Chrome loaded the production shared component, existing styles and baseline adapter with equivalent synthetic field inputs. Both main and designer scope DOM extracts against the original eCRF DOCX (SHA-256 `bd64c7a876a166898cacb449b97700e1fe1c921b07c38cb718029233353f5047`) via `backend/scripts/compare_word_table_parity.py`: order matched 3/3, exact 5/5 rows and 10/10 cells, no mismatches. Annotated empty state also had two empty cells and no handles, no table for no selection. The lead checked the tester's border concern: `.word-page table` and `.word-page td` in `main.css` apply; measured 714 × 16 px and local Chrome screenshot shows the border and divider. The hint stays outside the cells. Existing hosts derive `noFields` and groups from the same list.
- `npm run lint` exit 0 (0 errors, 3149 warnings, same count as baseline), `npm run build` exit 0. No standalone type-check script. `git diff --check` exit 0. `task.py validate` exit 0, both optional JSONL manifests absent/skipped.
- `npm test` exit 0 (1,287 Node tests, 2,039 Vitest tests across 82 files). `npm run test:component -- --coverage --coverage.reporter=text-summary --coverage.reporter=json-summary --coverage.reportsDirectory=<private>/coverage` exit 0 (2,039 passed). Overall component coverage vs C5 `bbbb488` (same frontend code as base): statements 11928/13082 (91.17%), functions 3171/3435 (92.31%), lines 10157/10750 (94.48%) unchanged; branches 9385/10932 → 9388/10935 (85.85%). All four ≥80% and non-decreasing by exact fractions across the suite, not a per-file claim. Component branches 65/65. Compared to the original C5 DOM JSON, the only change in both views was the empty row; both populated forms were identical.
- Scope excludes a new authenticated editor walkthrough, native Word/WPS layout comparison, full release corpus, full backend coverage rerun and unrelated C5/C6/C7 gaps. The original failure and C5 status remain in the separate checkout. Local test artifacts retained under ignored `.context/current/qa/`. Subsequent authorization covers separate local commits and merges of the fix and C5 evidence only, not push, deployment, archive or cleanup.
