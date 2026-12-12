# C6 S1b-2 — Cleanup-Preview Execution / Verification

## Scope / Authority

Current board for the existing in_progress C6 task at `/home/decade/crf-editor-c6-s1a`, branch `task/periodic-design-snapshots`, base/main `ef40884`. Main is sole writer; the existing human review-gated S1b continuation, not a peer message, supplies scope. Fable's bounded source-plan narrow GO and main's pre-RED A1–A4/B1–B8 acceptance are in [s1b-preview-plan.md](./s1b-preview-plan.md). Accepted S1b-1 evidence is [s1b-read-progress.md](./s1b-read-progress.md).

Only S1b-2 pure cleanup-preview is newly implemented. No cleanup/delete/VACUUM execution, producer/job, config save or real config/DB/credentials, pin creation/consumption, restore, frontend, service/8888/deployment, dependencies/runners/CI or Git lifecycle. S1a storage/codec/guards and four measurement tools are outside the write scope. The original WSL diagnostic STOP remains +5.120219s; no rerun/threshold/clock/storage/export change, qualifying pre-S2 evidence or S2 start authority. C6 is not complete.

## Actual Implementation

- New `services/design_quick_retention.py`:98 lines, frozen RetentionRow/RetentionPlan, pure age-first/quota-next oldest-sequence union and reuse of the frozen take_deletion_batch. Statistics/all quick, quota/all scheduled, past-age and eligibility are separate. Latest/pins count against size; a verified maximum scheduled anchor is age-exempt. Disabled precedes unowned; neither chooses candidates. Full-plan unmet does not include batch truncation; projected priority suspended > partial > limits_unmet > complete. No IO or caller-data mutation.
- Existing `services/design_quick_reader.py`: new metadata projection and shared SQL age/lifecycle expressions, exactly one enabled active scheduled-anchor decode (otherwise zero), same guard-compatible pin predicate, and a separate response projection. Payload load is outside the decode-only SnapshotError catch. No older corrupt-row decode or protection-as-anchor; unsupported/invalid/limit latest projects suspension, while DB/read/memory faults remain actual errors. The small shared helpers preserve existing status behavior.
- Existing schema: closed QuickCleanupPreview and nested summaries/latest/unmet, no batch execution IDs. full_plan versus next_batch and after-plan/after-batch retained scheduled bytes stay distinct. automatic_cleanup_available=false; projected status is hypothetical after a successful next batch with no concurrent change, not N2 progress.
- Existing router: one additive GET `/api/admin/projects/{project_id}/quick-history/cleanup-preview`, existing archive_scope first, closed empty query/4096B cap and existing no-store handling. Recycled/missing still404, unowned readable but excluded. No new router/slot/admission rule.
- Two new test files only; original S1b-1 tests remain unchanged. Tests use existing hermetic fixtures and synthetic temporary WAL/metadata, not real business data.

## RED / GREEN / Fresh Full Run

1. Unit RED: `bash /tmp/crf-c6-s1a-pytest-20261129.sh tests/test_design_quick_retention.py -q --tb=short` → missing module collection error, exit2,0.17s; log `/tmp/crf-c6-s1b2-unit-red-20261201.log`. This is import/feature absence, not19 evaluated failing assertions.
2. API RED: same wrapper `tests/test_design_quick_cleanup_preview_api.py -q --tb=line` →22failed/2passed/25warnings,1.12s, exit1; log `/tmp/crf-c6-s1b2-api-red-20261201.log`. Missing route returned404; the two missing/recycle404 controls passing before implementation do not prove admission. Test setup was checked before running: use content-hash corruption (stored-hash corruption is rejected by insert preparation), and unexpected decoder failure is expected as middleware500, not a swallowed successful projection.
3. Minimal implementation: both new files with `-q --tb=short` →43passed/47warnings,1.43s; log `/tmp/crf-c6-s1b2-green1-20261201.log`.
4. Four more API regressions (size-only/protection-only/foreign payload/read-error boundary), format declared six files, extract response assembly from snapshot orchestration after reviewing the function responsibility threshold, then both new suites plus `test_design_quick_reader.py test_design_quick_history_api.py -q --tb=short` →148passed/185warnings,32.56s; log `/tmp/crf-c6-s1b2-green2-20261201.log`. This is47 preview +101 existing read cases. Ruff check reports262 files already formatted.
5. Freeze the six actual files in `/tmp/crf-c6-s1b2-frozen-code-20261201.json`; main read the actual three-file production delta versus the accepted read closure plus the whole pure module and new reader code. No source/test changes during the full run.
6. Fresh full command (no append, no F2 opt-in): `bash /tmp/crf-c6-s1a-pytest-20261129.sh --cov=src --cov=main --cov-report=term-missing:skip-covered --cov-report=json:/tmp/crf-c6-s1b2-full-coverage-20261201.json` → **3384passed/1skipped/3128warnings**,512.65s, exit0 (backgroundbw82g7e18 completed). Log `/tmp/crf-c6-s1b2-full-20261201.log:380`. Scale remains default-skipped, not F2 acceptance. All six pre-run hashes still match after completion. Existing synthetic short-HMAC and Starlette/anyio warnings remain disclosed, not fixed through production config.

### Coverage — Same Configuration, Fresh Full

Against accepted S1b-1 full+focused evidence:

| Scope | Accepted S1b-1 | S1b-2 fresh full |
|---|---|---|
| All src+main |13016/14232=91.455874%|13144/14360=91.532033%|
| src only |12833/14015=91.566179%|12961/14143=91.642509%|

Main checked integer cross-products: both >=80% and nondecreasing. Retention59/59 statements, reader151/151 and DTO108/108, no missing statements; no branch-coverage claim. Do not conflate the original read-slice3325 full/101 focused with this new3384 full run. Original evidence files remain unchanged.

### Frozen Files at GREEN / Full / Review

| File | SHA256 |
|---|---|
| backend/src/services/design_quick_retention.py |6fb5df6a3ad2942cc511fe5cc7730bee93933014ae44cc901e758d24fdb18e30|
| backend/src/services/design_quick_reader.py |6270bc1787074dae5701f2059005f2b80f93bb22bef3bf6cc3a10b2cd687db59|
| backend/src/schemas/design_quick_history.py |f095ed2cf46f9a3a3ea9a86687f8fe31144f62fc332754b6b99b23d3cf33d60a|
| backend/src/routers/design_baselines.py |08025c9ba912492b9fccf59ee0d855c3a526fd6c4e1f891ebdd29a7704f28d9d|
| backend/tests/test_design_quick_retention.py |84ffde37cadf0ae6b27d10bf9e0fa1c52fd8a254021908cc533458bc21d13c3e|
| backend/tests/test_design_quick_cleanup_preview_api.py |5b8c9d5a2aa9ac79c6cc16b4a18d5979cc7e0c48593207678c96ec8d5bc29e1e|

## Review / Security / Documentation

Main's actual diff/self-review checked the pure pools/union/immutability, one/zero payload reads, typed cutoff/pin comparisons, same-snapshot current-admin/lifecycle scope, no DML/files/private-state disclosure and truthful hypothetical statuses. Pin tests establish typed expiry length26, active ±1day/consumed behavior, guard-matching SQL and deterministic same-step strftime/CURRENT_TIMESTAMP conservative second precision. No sleep, clock probe or performance claim. This is self-review, not the independent verdict.

Fable's actual six-file implementation review53e43149 and final code/spec/doc/full-artifact check11d8a96e found0 supported production defects. They matched six frozen fingerprints, read the real GREEN/full summaries and coverage JSON, and checked the complete normative extension/document pointers; they did not execute tests, verify the private backup or compare against main's S1a baseline. The artifact JSON alone cannot prove no-append; main's actual full command above records that provenance. Low T1 invalid test patch is corrected in the narrow closure below; optional O1/O3/O4/O5 remain deferred (future callers must establish lifecycle, existing guard tests remain in S1a, SQL0/1 truthiness is unchanged, and non-NULL missing-owner coverage is not added). This is an independent static verdict plus artifact verification, never an independent runtime execution. Security-sensitive admission/inputs use the existing structured checklist; Bandit remains not run/not installed.

README zh/en, root/backend module pointers, index and the existing §18 normative owner now describe the preview without an executor/UI/producer. design.md explicitly aligns verified-anchor age exemption, recycled global-status handoff and no cleanup-preview heavy slot. Database guidelines/index point to the same owner, not a duplicate wire body.

G0: the §18 whole body now33744B and requires two Read chunks, C18a1498–1597/20979B and C18b1598–1650/12765B; C19 moved to1651–1719/13095B, C9m1778/386B. Both C18 reads are mandatory wherever a phase cut says C18. Main previously loaded the unchanged formal body within the original1498–1646 read and has now read the complete1598–1650 extension. All four routing references are synchronized; never raise tool limits or accept a truncated full body. Actual checks/candidate capture follow below; independent acceptance remains pending.

### Completed Static / Scope Checks

- `task.py validate .trellis/tasks/11-15-periodic-design-snapshots` now passes9/9 entries in both manifests. `ruff format --check backend` reports262 formatted; six-file py_compile and git diff --check pass.
- Main verified23 PRD owning rows identical to HEAD, all3 new index paths, active boards/log under20000chars, root CLAUDE31292chars/32591B, exact G0 sizes/current four references and no >50-line production function in the new planner/reader. No tooling limit was changed. The unchanged formal body was previously read inside1498–1646 and the complete updated extension was read1598–1650; these are actual loaded contents, not just a directory index.
- All18 original S1a product/tool digests match the pre-S1b manifest, and main is still clean at ef40884. Six current candidate digests remain unchanged. No staging, task archive or lifecycle action.
- Project-venv find_spec confirms Bandit still absent: not run/not installed, not an automated security-pass claim. Main's structured security/diff review and pending Fable review are separate evidence.
- Local redacted Gitleaks over the tracked diff plus31 allowed new source/test/task files scanned538808B with0findings, exit0; log `/tmp/crf-c6-s1b2-gitleaks-20261201.log`. It excludes immutable archive/private evidence and is not a whole-repository scan or diagnostic finding reclassification. Index timestamp was refreshed from actual UTC2026-12-01T04:58:44Z, not used as performance/clock evidence.

### Candidate Small Evidence Capture

Main exclusively captured24 current source/docs plus8 actual RED/GREEN/full/coverage/fingerprint/scan artifacts and the tracked production patch at `~/.local/state/crf-editor/c6-s1b-evidence/2026-12-01-preview-candidate-v1/`: **33payloads/1593115B plus manifest**, SHA256 `e015e5ae6f5efd16ff5a25e11f3592dcb3d9770c34bdd76a7dac1e32303240ff`. All33 source/copy hashes,0600files/0700directories/exclusive creation/fsync and unchanged source/status/main checks passed. Each intermediate directory was explicitly created0700; no repeat of the prior closure-capture intermediate-mode issue. No real DB/config/credential/business data, old large roots or private diagnostic evidence was copied. This is a local candidate, not off-host recovery, independent acceptance or a new performance source manifest. Original test logs were ordinary console captures; exclusive-creation claims apply to the backup copies. Later progress/log/task notes are outside this immutable capture. No older evidence was overwritten or removed.

### Narrow Test-Only Review Closure

Main verified T1 against both reader's by-name codec import and the API test's codec-module patch. Only the test changes: patch reader.decode_quick_design, retain the AssertionError sentinel and assert_not_called; add no-store assertions to missing/recycled404 controls so an absent route cannot satisfy them. This corrects test hygiene, not a new production bug or a replacement for the separately reported feature RED. Main also clarified three normative wordings (QuickCleanupPreview in the schema list, empty cleanup-preview query and disabled policy versus unowned lifecycle). Runtime/wire unchanged; C18b now12765B, whole33744B and routing references updated. Main inspected the actual test delta.

After final formatting/check/compile, the four focused suites ran via the existing wrapper with `-q --tb=short --cov=src --cov=main --cov-append --cov-report=json:/tmp/crf-c6-s1b2-review-coverage-20261201.json` → **148passed/185warnings/44.09s**, exit0; log `/tmp/crf-c6-s1b2-review-tests-20261201.log`. All appended coverage totals exactly equal the original fresh full result (13144/14360 and12961/14143); label this3384full +148focused, not a new full count. All four production files and the retention unit test remain byte-identical to the frozen table. Corrected API test SHA256 `388d94c2ae0122fe32d9f85cbd3a6853f0563c4ac6336ef97ce61dab1ff7566d`. The old full/candidate frozen JSON and artifacts were not overwritten.

Fable's final bounded delta verdict9064befa closes T1/O2, confirms the corrected test digest/unchanged production and three wording fixes, and reports no new supported issue. The reviewer did not read the new focused log/JSON or run tests; those remain main's verified44.09s execution evidence. Original code/spec/full-artifact reviews plus main's actual delta, post-fix tests/static/source/evidence checks complete S1b-2 acceptance under the existing human scope. Final task9/9,23PRD/currentG0/18original-source/main checks passed again. A corrected local redacted source/task deliverable scan544427B/31allowed new files has0findings, exit0; log `/tmp/crf-c6-s1b2-review-gitleaks-20261201.log`.

Main exclusively captured the corrected24 current source/docs,11 old/full/post-fix artifacts and production patch in a separate `~/.local/state/crf-editor/c6-s1b-evidence/2026-12-01-preview-closure-v1/`: **36payloads/2414909B plus manifest**, SHA256 `98edb90e5702e4778c70a6fdefccbfea84fcb59fcaa63cc2349373c25674246e`. All36 source/copy bindings,0600files/explicit0700directories/exclusive/fsync and unchanged source/status/main passed. The included original frozen JSON identifies the pre-fix test/full-run candidate; the source copy's manifest hash identifies the corrected API test. No original manifest/log/JSON was overwritten and no DB/config/credential/old diagnostic evidence was copied. Later progress/log/task acceptance notes are outside this capture, not retroactively bound.

## Remaining Acceptance Checks

- [x] Existing human scope, main sole writer, Fable source-plan A1–A4/B1–B8 accepted before RED and branch log recorded.
- [x] RED absence then43/148 GREEN,262-file format, six-file compile, actual production diff/security self-review.
- [x] Fresh full3384/1defaultskip and exact nondecreasing coverage, all six source hashes unchanged.
- [x] Independent Fable actual-code53e43149 and final11d8a96e code/spec/doc/artifact verdicts:0production findings; main corrected low test T1 and strengthened404 controls without runtime changes.
- [x] Corrected-source closure task/PRD/G0/original-source/main checks,544427B scan and36-payload immutable capture complete; later notes outside capture.
- [x] Bounded final test/doc delta verdict9064befa closes T1/O2 with no new findings; static review is not independent test execution.
- [x] Task/index/path/23-PRD/G0/document/old-S1a-tools/main checks, redacted local deliverable scan and33-payload immutable candidate capture; later notes explicitly outside capture.
- [x] Main accepts only S1b-2. Next is a separate read-only S1b-3 policy-save approach review; no policy-save code/real configuration write, S2 or C6 completion follows.

Not run: new scale/native-production/clock measurements, browser/desktop/Word visual or adapter E2E, actual cleanup, policy save, jobs/restore, production/deploy or Git lifecycle/removal. No frontend changed; no live DOM claim. All large synthetic evidence remains untouched.
