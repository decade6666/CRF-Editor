# C3 Verification Evidence — 2026-11-28

## Scope, authorization and delivery state

- User requested completion of the next child of `11-15-crf-versioned-delivery`; the parent sequence selects C3 after C1/C4/C2. Implementation is isolated in `/home/decade/crf-editor-c3`, branch `task/crf-c3`, base `163f9fd`.
- C3 implementation, synthetic verification and the Fable repair recheck are ready for Git integration. After those checks, a separate AskUserQuestion answer authorized product/Trellis commits, C3 archival/journal and local merge into main. Retain the worktree/branch; push, deployment, live build/service changes and temporary-file deletion remain unauthorized. C6/C7/C8 producers/restoration remain out of scope.
- The explicit AskUserQuestion answer on 2026-11-28 authorized task-only random temporary credentials, loopback-only disposable services/browser, synthetic data, and stopping only those task-owned processes. No existing password/config/database was read; systemd/8888 was untouched. Temporary files under `/tmp/crf-c3-checks-B5RtRh` are retained, not deleted; the private credential file remains mode0600.
- Below, `<temp>` means that initial task-only directory, `<followup>` means `/tmp/crf-c3-fable-followup-styyto`, and `<python>` means `/home/decade/.venvs/crf-editor/bin/python`. All relative commands ran inside this worktree. Backend full runs unset the six proxy variables and set `CRF_DISABLE_BACKGROUND_JOBS=1`. The Fable follow-up reused only the previously authorized synthetic DB/credentials, with fresh temporary browser/download directories; no new credentials or production resources were used.

## Baseline — passed before product changes

| Command | Result |
|---|---|
| `cd backend && <python> -m pytest --cov=src --cov=main --cov-report=term-missing:skip-covered --cov-report=json:<temp>/backend-baseline.json` | 2139 passed; 11694/12937 statements,90.391899% |
| `cd frontend && npm ci --offline` | Passed; existing lockfile only, no dependency change |
| `cd frontend && node --test tests/*.test.js` | Passed |
| `cd frontend && npm run test:component -- --coverage --coverage.reporter=json-summary --coverage.reporter=text --coverage.reportsDirectory=<temp>/frontend-baseline` | 56 files /1022 tests passed |

Baseline frontend coverage: lines92.04%, statements88.55%, functions90.16%, branches81.59%. Evidence: `<temp>/backend-baseline.*`, `frontend-node-baseline.log`, `frontend-baseline.log`, `frontend-baseline/coverage-summary.json`.

## TDD — observed RED, then GREEN

- Pure comparison and Word-report suites first failed collection because their production modules did not exist. The new API comparison case first returned422 before its route existed, rather than expected200.
- One test changed `label_bold` to its existing default1; model evidence corrected the test to0, without changing production behavior. An exact centimeter/EMU page-size assertion failed because OOXML dimensions are quantized; assertions now compare twips.
- Identity/record-boundary RED cases reproduced quadratic candidate scans (160000 signature calls for200+200 unmatched rows), missed same-key parent ambiguity, returned metadata aliasing, missing layout provenance, removed-form layout-key misattribution and non-scalar artifact-kind TypeError. Indexed evidence, explicit ambiguity, copied metadata, layout mode, typed layout-key routing and closed artifact validation made them green.
- Initial focused run: `pytest tests/test_design_comparison.py tests/test_design_comparison_bounds.py tests/test_design_revision_report.py tests/test_design_comparison_api.py` with module/router coverage passed108 cases, aggregate96% including the reused C2 router. Logs/reports: `<temp>/backend-focused.*`.
- Independent review then exposed two implementation defects; new `test_design_comparison_regression.py` cases first yielded2 failed /1 passed. After minimal fixes the pure/bounds/report/regression run passed88 cases, and the pre-Fable full suite includes all111 then-new backend cases. Evidence: `<temp>/review-red.log`, `review-green.log`.
- Frontend implementation followed RED→GREEN for53 new mounted behavior cases and11 source-contract cases. The main session inspected actual host/component/composable changes after the frontend writer returned its exclusive file ownership.

## Independent review and fixes

The read-only backend/security reviewer independently inspected the schema, reader, comparison/report services, administrator route and tests. Main-session source/diff review is separate, not a claim of independent frontend review.

1. **Impact-index memory amplification**: copying a shared codelist's affected-form set into every option caused Cartesian allocation before output-budget checks, even for an unchanged comparison. Build direct memberships once, freeze them, and let every option reference the same parent `frozenset`. The512-form/512-option regression verifies object sharing and zero differences, not just a timing threshold.
2. **Incorrect option NULL ordering**: the comparator used999999 for options, while the real `get_option_labels` renderer places NULL last. Option ordering now uses+infinity; form ordering retains its existing999999 sentinel. Regressions compare actual rendering at NULL/1000000→999998 and both diff directions.

The same reviewer independently re-ran the three regressions and the changed-file Ruff format check, confirming both fixes with no residual blocker in that limited recheck. No40,000-row extreme-load benchmark or production-capacity guarantee is claimed.

## Pre-Fable automated verification — passed

| Command | Result at that checkpoint |
|---|---|
| `cd backend && <python> -m pytest --cov=src --cov=main --cov-report=term-missing:skip-covered --cov-report=json:<temp>/backend-reviewed-final.json` | **2250 passed**,1656 warnings,327.84s;12222/13474 statements,**90.708030%** |
| `cd backend && <python> -m ruff format --check .` | **231 files already formatted**; this project's Ruff configuration is format-only |
| `cd frontend && npm test` | **1140 node:test cases passed**,0 failed/cancelled/skipped; **57 component files /1075 tests passed** |
| `cd frontend && npm run test:component -- --coverage --coverage.reporter=json-summary --coverage.reporter=text --coverage.reportsDirectory=<temp>/frontend-final` | **1075 passed**; coverage below |
| `cd frontend && npm run lint` | Passed |
| `cd frontend && npm run build` | Passed |
| `cd frontend && VITE_BASE_PATH=/crf/ npm run build -- --outDir <temp>/subpath-dist` | Passed |
| `cd frontend && ./node_modules/.bin/prettier --check src/components/DesignBaselineComparison.vue src/composables/useDesignBaselineComparison.js src/components/DesignBaselinesView.vue tests/component/DesignBaselineComparison.spec.js tests/designBaselineComparison.test.js` | All5 files passed; no formatting writes |
| `gitleaks stdin --redact=100 --config .gitleaks.toml --no-banner --exit-code 1 < <changed-file>` for the15 changed/new source and test files | Passed; no secret values displayed |
| `git diff --check` plus `python3 -I <temp>/check_final_inventory.py` | Passed;28 expected changed paths,13 indexed new product files; root context30532 characters, below40000; no unrequested product/config/dependency changes |
| `python3 ./.trellis/scripts/task.py validate .trellis/tasks/11-15-baseline-diff-report` | Both3-entry context manifests passed; oversized auto-injection warnings noted below |

| Coverage | Baseline | Pre-Fable |
|---|---:|---:|
| Backend statements |90.391899%|90.708030%|
| Frontend lines |92.04%|92.23%|
| Frontend statements |88.55%|88.81%|
| Frontend functions |90.16%|90.35%|
| Frontend branches |81.59%|82.10%|

All reported comparable coverage measures remain at least80% and do not decrease. The full backend run includes existing C2 archive/storage/exchange/purge/frozen-render, field-restoration, Word-parity/export-error and Agent-shared-change regressions. Existing DesignerWordPreview table/tr build warnings remain visible and were not suppressed or fixed outside scope.

Pre-Fable evidence: `<temp>/backend-reviewed-final.log`, `backend-reviewed-final.json`, `backend-reviewed-format.log`, `frontend-final-tests.log`, `frontend-final-coverage.log`, `frontend-final/coverage-summary.json`, `frontend-lint.log`, `frontend-build.log`, `frontend-subpath-build.log`, `source-secrets-final.log`, `final-inventory-check.json`.

## Real isolated application/browser verification — passed

The temporary backend used loopback port8903, a nonexistent temporary config source, and only task-scoped DB/upload/history/Word-import/screenshot/temp paths. A task-only loopback proxy on8904 served the separately built `/crf/` frontend and stripped that prefix only when forwarding to the fixed isolated backend. No deployment/Nginx/build-script changes were made.

- Created two actual synthetic formal pairs (`V1 合成留档` / `V2 合成留档`) through the administrator API. Comparison returned10 differences:6 semantic,1 layout,1 relative move,2 delivery. Independent summary download passed; the ordinary project owner received403. No real project data was used.
- **Root path, desktop1280×1000**: actual project/record selection and comparison showed10 unique details and6 shared references, matching API counts. Screenshot was captured and inspected: `browser-desktop.png`.
- **Root path, filters**: choosing layout cleared the prior result, then explicit comparison showed1/10 differences. FU-form+semantic filtering showed4/10 differences, retained the unplaced library edit and excluded the other form's `dm.Mixed` value.
- **Root path,390×844**: actual innerWidth390; comparison panel left28/right347/width319; all visible comparison buttons/selects stayed within the viewport. Controls stacked and long text/hash values wrapped. Screenshot was captured and inspected: `browser-390.png`.
- **Root path, actual Word downloads**: complete39364-byte and filtered38980-byte DOCX downloads completed. Actual file SHA-256 matched the UI's separate recent-report hash, and python-docx verified pair/result hash/filter scope and before/after content. Evidence: `browser-report-download.log`, `browser-filtered-download.log`, `browser-download-check.json`, `browser-filtered-download-check.json`; Word-content assertions were also run against the downloaded files.
- **Root path, lifecycle**: leave archives for user management and return; comparison output and both record selections were empty. Component cases additionally cover delayed responses, same-batch A→B→A, auth loss, deactivation and disposal.
- **`/crf/` path**: actual login/project/record selection/comparison showed10 differences; layout filtering showed1/10, with prior result/report cleared on filter change. Resource/API paths retained `/crf/`; actual report download completed at38767 bytes, with SHA matching the displayed report hash. The downloaded document contained the current pair/result hash, layout scope,1/10 counts and orientation before/after, and excluded `dm.Mixed`. No browser error/warning messages were reported. Screenshot was captured and inspected: `browser-subpath.png`. Machine-readable checks: `browser-subpath-check.json`, `browser-subpath-word-check.json`; event log: `browser-subpath-report-download.log`.

Browser verification used the actual built app and real temporary backend, not mocks. Screenshots are browser UI evidence, not Word/WPS visual-rendering evidence.

## Resolved acceptance-harness failures

- The first synthetic seed directly swapped unique form ordinals and failed with `UNIQUE constraint failed: form.project_id, form.order_index`; that transaction rolled back. V1 was retained and setup resumed through the existing two-phase `OrderService.reorder_batch`, after which seeding and API checks passed. This was a temporary-fixture fault, not a product regression.
- Initial MCP report clicks returned200 and updated the visible hash but did not yield a completed disk download. A task-only minimal Blob probe isolated download mechanics; configuring permission and dispatching the real button click through one private CDP connection produced `downloadProgress:completed`. Successful report checks use actual downloaded files. Production object-URL revocation code remained unchanged; no unproven browser-cause claim is made.
- One subpath wait used a nonexistent label (`比较结果 SHA-256`) and timed out. The actual DOM already contained the successful result under `比较结果校验值`; checking the real label/count completed acceptance without a product-code change.
- The final inventory helper initially imposed whole-file formatting on existing files: generated `task.json` lacks a trailing newline in the base commit, and README retains one byte-identical pre-existing trailing-space line shifted by the added section. Isolated baseline comparisons and `git diff --check` confirmed these were not introduced defects. The helper now parses JSON, checks full formatting only for new files and delegates tracked-change whitespace to `git diff --check`. No product file was reformatted for these helper faults.

## Fable review follow-up — latest verification

The user explicitly requested Fable review and continuation. One model=`fable` read-only reviewer examined current C3 source, dependencies, tests and contracts, reporting one MEDIUM and three LOW introduced defects, not authorization, disclosure or write-boundary defects. The reviewer made no project edits. Its independent initial runs passed111 backend cases,53 component cases and11 node cases; separate synthetic probes exposed gaps those tests did not cover. Probe scripts remain under `/tmp/c3-fable-review-20261128-201611`.

### Findings, RED evidence and minimal repairs

1. **MEDIUM, quadratic Word table construction**: python-docx1.0.1 `row.cells` expands the whole table for every appended row. Reviewer measured250/500/1000/2000 differences at1.55/6.62/24.98/101.13s; larger old-version timings were extrapolations, not measurements. Main-session regressions counted real external `_Cell` constructions:32/128 rows produced2600/33896 calls and failed a linear budget. `_fill_row` now populates only fresh unmerged row XML cells, preserving text sanitization, dual widths and bounded package saving. The comparator/report API, C2 read lease and physical transaction lifetimes are unchanged; moving rendering outside that boundary was not bundled into this minimal fix.
2. **LOW, misleading chronological direction**: reversed selected records were reported under hard-coded earlier/later headings. UI, report and README now use selected start/end and start/end values and explicitly do not reorder by time. A different-time reversed pair has both Word and mounted regressions. Query/result fields and `contract_version` remain unchanged.
3. **LOW, inconsistent move identity confidence**: OID-changed attribute items were ambiguous but their move remained unverified, losing uncertain counts under an order filter. Attributes and moves now reuse `_matched_confidence`; forward/reverse and full/order-only cases preserve ambiguity.
4. **LOW, library NULL-order fidelity**: unit/field-definition NULL-first lists and codelist NULL-last queries were all treated as999999. An entity-specific NULL policy now follows those existing surfaces, while keeping Word's form999999 and option NULL-last rules. Regressions run the actual field-definition repository and the existing unit/codelist SQLAlchemy ORDER BY shapes against the synthetic DB before/after reindexing; ordinary list/render code is not changed.

Observed RED:10 new backend cases all failed on the intended symptoms;1 mounted direction case also failed on the actual visible old/new captions. GREEN after implementation:10 backend cases passed (1.13s),1 mounted case passed (other53 deliberately excluded by the name filter). Logs: `<followup>/backend-red.log`, `backend-green.log`, `frontend-label-red.log`, `frontend-green.log`.

### Latest full automated results — passed

| Command | Result |
|---|---|
| `cd backend && bash <followup>/run_backend_followup.sh --cov=src --cov=main --cov-report=term-missing:skip-covered --cov-report=json:<followup>/backend-final.json` | **2260 passed**,1656 warnings,368.49s;12227/13478 statements,**90.718207%**, up from90.708030% pre-Fable and90.391899% baseline |
| `cd backend && <python> -m ruff format --check .` |231 files already formatted |
| `cd frontend && npm test` |**1140 node cases and1076 component cases passed**; no failed/skipped node cases |
| `cd frontend && npm run test:component -- --coverage --coverage.reporter=json-summary --coverage.reporter=text --coverage.reportsDirectory=<followup>/frontend-coverage` |1076 passed; lines92.23%, statements88.81%, functions90.35%, branches82.10%; unchanged from pre-Fable and above baseline |
| `cd frontend && npm run lint` |Passed |
| `cd frontend && ./node_modules/.bin/prettier --check src/components/DesignBaselineComparison.vue tests/component/DesignBaselineComparison.spec.js` |Passed |
| `cd frontend && npm run build` |Passed |
| `cd frontend && VITE_BASE_PATH=/crf/ npm run build -- --outDir <followup>/subpath-dist` |Passed |
| Redacted `gitleaks stdin` scan with the existing config over the15 C3 source/test files; `git diff --check` |Passed; no dependency/config/build-runner changes |
| `python3 -I <followup>/check_followup_delivery.py` |28 expected changed paths,13 indexed new files, root context30547 characters; comparable coverage and retained reverse-browser/Word evidence passed |
| `python3 ./.trellis/scripts/task.py validate .trellis/tasks/11-15-baseline-diff-report` |Both context manifests passed; the same explicit oversized-injection warnings remain |

Evidence is in `<followup>/backend-final.*`, `backend-format.log`, `frontend-tests.log`, `frontend-coverage.log`, `frontend-coverage/coverage-summary.json`, `frontend-lint.log`, `frontend-format.log`, `frontend-build.log`, `frontend-subpath-build.log`, `source-secrets.log`. Main-session actual new-file patch review covered the changed comparison/report/template regions; patches are retained in the same directory. After receiving the completed Fable recheck, only task/spec/decision documentation changed: all15 source/test SHA-256 values matched the full-verification checkpoint. No code tests were rerun for that text-only recording step; inventory/path/coverage-evidence checks, task validation and `git diff --check` passed again.

### Latest real browser and downloaded-document checks — passed

- Reused only the existing synthetic V1/V2 records and private task credentials. A new task-only Chrome profile and fresh per-download directories preserve earlier evidence. No real config/DB/password was read; no new secret was generated.
- On both root and `/crf/`, actual controls selected **V2 as start → V1 as end**, preserving the deliberately reversed creation times. Labels/metadata/value columns were neutral, full comparison showed10 items and layout filtering showed1/10. Changing the filter cleared the previous result/report before explicit comparison.
- Root390px verification again measured panel left28/right347/width319; all comparison controls fit within the viewport. Captured and inspected screenshots: `<followup>/browser-root-390.png`, `browser-subpath-desktop.png`. Both pages reported no console errors/warnings.
- Actual native browser downloads completed: root full reverse report39385 bytes, `/crf/` layout-filtered reverse report38793 bytes. For each, independently recomputed file SHA matched the UI; python-docx verified that the selected start really had a later timestamp, metadata/order and neutral headings/value columns were correct, displayed result hash occurred in the document, counts/filter matched and the request bound that hash. All API paths retained the expected root/subpath prefix. Check command: `<python> -I <followup>/verify_downloaded_words.py`.
- Evidence: `browser-root-reverse-ui.json`, `browser-root-narrow-filter.json`, `browser-subpath-reverse-ui.json`, `browser-subpath-filter.json`, `browser-root-report-check.json`, `browser-subpath-report-check.json`, and both `browser-*-word-check.json` files under `<followup>`.
- Follow-up proxy/Chrome/backend were stopped through their exact task IDs; a later socket check again showed no8903/8904/9222 listeners. Temporary files are retained; real systemd/8888 was untouched.

### Limited independent recheck

Fable's read-only limited recheck is complete: **4/4 repairs confirmed, no introduced regression or residual blocking finding in the rechecked scope**. This is separate from the main session's full-suite/browser evidence above; Fable did not inspect those temporary logs or run the full suites/browser.

Independent evidence:

- Swapping only the old/new row helper on the same current60-change mixed-section/filtered input produced17 identical uncompressed ZIP parts (`differing: []`). This verifies the cell-construction repair's package-part parity, not equivalence to the earlier chronological captions or archived eCRF/aCRF originals.
- Real external `_Cell` construction counts were4081 at1000 rows and16081 at4000 rows (`4N+81`). Pure rendering of synthetic5000/10000/20000-row DTOs took3.69/9.02/24.70s on that WSL2 machine. These are single-run local measurements, not production latency upper bounds or proof that every such DTO fits the live API's separate8MiB result budget.
- Current source and synthetic probes confirmed neutral selected direction, shared OID ambiguity/uncertain counts and entity-specific NULL order. Fable also confirmed the updated module documentation and §19 contracts.

Reported actual commands (executed by Fable under the isolated test environment, not repeated merely to retrieve the report):

```bash
cd backend && <python> -m pytest -c pytest.ini tests/test_design_revision_report.py tests/test_design_comparison_regression.py tests/test_design_comparison.py tests/test_design_comparison_bounds.py::test_should_ignore_pure_ordinal_renumbering_with_identical_relative_order tests/test_design_comparison_api.py::test_should_reject_expired_auth_version_on_report tests/test_design_comparison_api.py::test_should_generate_separate_word_summary_bound_to_displayed_result tests/test_design_comparison_api.py::test_should_refuse_report_without_matching_displayed_result tests/test_design_comparison_api.py::test_should_keep_original_bytes_and_database_unchanged_on_compare_and_report -q -p no:cacheprovider
# 79 passed, 30.92s; 11 warnings
cd backend && <python> -m pytest -c pytest.ini tests/test_design_revision_report.py::test_should_label_reversed_report_by_selected_endpoints_not_chronology /tmp/c3-fable-review-20261128-201611/test_semantics_probe.py -q -s -p no:cacheprovider
# 4 passed
cd frontend && npx vitest run tests/component/DesignBaselineComparison.spec.js
# 54 passed
cd frontend && node --test tests/designBaselineComparison.test.js
# 11 passed
```

Fable additionally ran `test_should_fail_before_exceeding_report_byte_limit` followed by each retained `/tmp/c3-fable-review-followup-20261128-211112/test_report_fix_probe.py` and `test_report_growth_probe.py` with `pytest -c pytest.ini ... -q -s -p no:cacheprovider`:3 passed per invocation (33.13s and105.99s). A separate library-only `python -I` microbenchmark wrote no files and imported no project runtime.

**Nonblocking residual, recorded rather than expanded into another optimization:** python-docx/lxml table-grid lookup costs still grow with the existing row count, via `add_row()` and `table.columns`. Profiling the synthetic20000-row case recorded40086 child-element lookups and14.04s in that lookup helper. `_Cell` counting does not cover this residual, so no end-to-end linear-time claim is made. The precise C-level prefetch attribution is based on black-box timing/profile evidence, not inspected Cython source. During a report request, the unchanged protected reader can still block same-project history removal with409; no concurrent-removal measurement was added in this follow-up. Retain current budgets and re-evaluate scaling/lease duration before increasing them.

The report's optional `(变更前)/(变更后)` headings describe the already-explained selected diff direction; they are not a chronology claim and were not changed again. No dependency update, transaction/lease redesign or optional UI cleanup was bundled into this completed review loop.

### Scope exclusions and corrected helper failures

Fable's pre-existing token-renewal-header/storage-reset/build-warning observations and optional null-text/per-request parsing/UI-volume/same-label suggestions were not silently fixed. The binary-download object-URL pattern was separately exercised successfully in the actual browser; no production delay workaround was added.

The first mounted assertion looked for Element Plus's `aria-label` on its outer wrapper and got undefined. It was corrected to inspect the actual visible labels before implementation, then failed on the intended old/new captions. The first combined browser driver matched an outgoing dropdown during its close animation and changed the wrong selection; scoping options to each input's `aria-controls` listbox and waiting for closure/enablement corrected the helper without changing product code.

Bandit/full XSD, Word/WPS visuals, Windows/macOS C3 acceptance, extreme-scale guarantees and production remain subject to the explicit limits below; they were not rerun or claimed successful by this follow-up.

## Environment-blocked / not run

- **Blocked at startup**: `cd backend && <python> -m bandit -r src/ -f json -o <temp>/bandit.json` — `No module named bandit`. No dependency was installed. Independent security review, redacted Gitleaks scanning and targeted permission tests are separate evidence, not a Bandit pass.
- **Blocked at startup**: installed DOCX skill `scripts/office/validate.py <temp>/browser-revision-summary.docx` could not import `DOCXSchemaValidator`; direct use of the installed class also lacked `defusedxml`. No tool/config/dependency patches were made. Existing python-docx/ZIP/XML/content/fixed-width/bounded-write checks passed, but full XSD validation is **not run**. Evidence: `word-validation.log`, `word-validation-direct.log`.
- **Warning, not a failed validation**: Trellis context validation notes that the complete cross-stack contract and frontend state-management files exceed the32768-byte automatic-injection limit. The task-relevant contract/lifecycle sections were explicitly located and read by range during implementation/review; do not assume truncated injection includes §19. No hook, injection-limit or spec-organization changes were introduced.
- **Not run**: standalone mypy/pyright or Ruff lint; this project has no configured backend type-check entry and `backend/ruff.toml` explicitly enables format-only use. No new checker configuration was introduced.
- **Not run**: real Word/WPS visual rendering, Windows/macOS C3 runtime acceptance, end-to-end maximum-input/production-capacity benchmarking, production deployment or real-data comparison. The reviewer's retained pure-render timing probes are not substitutes for those checks, nor are Linux tests or Chrome screenshots.

## Authorized local finishing

The user explicitly selected local finishing through AskUserQuestion: separate product/Trellis commits, archive only C3, record the journal and locally merge task/crf-c3 into main. Worktree/branch and temporary evidence remain; no push, deployment or live-main build/restart is authorized.

- Product commit: `9e5ff632289736b2d1cb7e39973464b9eac65328` (`feat(history): 新增历史差异对比与独立修订说明`),22 product source/test/doc paths; no Trellis content mixed in. The normal staged Gitleaks, whitespace, Python compile and Ruff0.16.10 gates passed.
- Added the concise root change-log pointer and appended the C3 narrative to the existing context archive. A prefix comparison confirms all pre-existing archive text is byte-preserved; root context30766 characters stays below40000. Functional source/tests still match the full-verification SHA checkpoint; these text-only finishing records do not require rerunning code tests.
- Before staging,29 expected changed paths were reconciled and the prior28-path pending state plus decision log were backed up to a task-only directory outside the repository. No credentials/private configuration were included.
- This standalone Trellis record commit precedes archive/journal. Their IDs and the final local merge result are reported by the journal/final handoff rather than guessed here. No other unfinished parent/child task is archived.

## Resource and integration handoff

- Task-owned subpath proxy, Chrome and temporary backend were stopped through their tracked task IDs. A subsequent socket check showed no listeners on8903/8904/9222. No broad process kill, systemd change or file deletion occurred.
- README zh/en, root/module context, new-file index and cross-stack §19 are synchronized; §18 ownership is unchanged. Main-session actual-diff review and the independent backend/security pass are complete.
- Local finishing is now separately authorized: product/Trellis commits, archive only C3, record the journal and locally merge task/crf-c3 into main. Its worktree/branch and temporary evidence must remain. Do not begin C6, push, deploy, rebuild live main-checkout frontend assets or restart systemd/8888. The journal/final delivery records the resulting commit IDs; this verification file records the checked implementation, not its own future commit hash.
