# C6 S1b-1 Read Chain — Execution / Verification

## Current Scope / Authority

This is the current execution board for the existing in_progress C6 task in `/home/decade/crf-editor-c6-s1a`, branch `task/periodic-design-snapshots`, base/main `ef40884`. The human's review-gated C6 continuation and latest `继续` authorize the bounded S1b work after Fable review, not a new task or S2. Main is sole writer. `s1b-plan.md` retains the artifact/source reviews, accepted D1–D4 contract, G0 reads and immutable pre-S1b backup.

Only S1b-1 is implemented: current-admin composed formal/quick list/detail/comparison, metadata status and file-policy reads. No producer/job, policy save, cleanup preview/execution, actual deletion, review/pin creation, restore, frontend or quick report/original route. The single WSL diagnostic remains STOP at +5.120219s near the clock-uncertain boundary; no rerun, no threshold/storage/export rewrite, no qualifying pre-S2 evidence or S2 permission. No Git lifecycle, deployment/service/8888, real config/DB/credentials, old evidence reads/copies/removal, dependencies/runners/CI or global cache operations.

## Accepted Approach / Implementation

- `backend/src/config.py`: strict closed file-only `DesignHistoryConfig.quick`, seven-day age/on, sizeoff/null, fixed interval only in readonly DTO. Days/non-null bytes1..2**53-1 are browser integer representation limits, not retention/disk capacity. No env override or config write.
- `backend/src/services/design_quick_reader.py`: one grouped composed list (formal C2 order first; quick seq DESC), metadata-only SQL including counts, scoped collision rejection, canonical quick decode/project agreement and unchanged formal adapters. C3 comparison retains direction/hash/capability limits and formal-original verification; original formal routes remain unchanged. Global status groups metadata without payload, reports independent nullable recorded capture/cleanup/round state and retained recycled/unowned bytes. UTC cutoff underflow retains safely.
- `backend/src/schemas/design_quick_history.py`: closed discriminated list/detail and truthful status/policy responses. No synthetic disabled/success when round is absent; automatic_capture_available=false.
- `backend/src/routers/design_baselines.py`: five additive GETs using existing fresh-admin/read-snapshot admission, closed query/4096-byte limits, no-store and no DML. No new router file or RWG inventory change.

Main inspected the actual tracked config/router diff and both complete new production files after formatting. The grouped read method remains below the50-line review threshold; source files remain below800 lines. Main's structured security pass checked schema boundaries/SQL binds, current-admin versus owner/Agent isolation, fresh WAL reauthorization, metadata projections, no mutation, safe errors/no private config DTOs and original-file adapters. This is self-review, not an independent verdict. Fable's later actual-code verdict and bounded closure are recorded below.

## RED / GREEN / Full Verification

1. Initial tests were written before production changes:
   `bash /tmp/crf-c6-s1a-pytest-20261129.sh tests/test_design_quick_reader.py tests/test_design_quick_history_api.py -q --tb=line`
   → **73failed/2passed**,26.58s, exit1. Log `/tmp/crf-c6-s1b-red-20261201.log`. Missing config/reader and404 new routes are expected RED. One test initially overmatched the existing formal-storage env key; main checked `_ENV_OVERRIDE_MAP` and corrected only that test to the new top-level policy namespace before implementation. Do not present that test mistake as a production defect or claim every initial failure was a valid feature assertion.
2. Minimal implementation, same two suites with `-q --tb=short` → **75passed**,26.02s. Log `/tmp/crf-c6-s1b-green1-20261201.log`.
3. Added regression depth (not a new performance experiment), formatted exactly the six changed Python files, same suites → **89passed**,31.82s. Log `/tmp/crf-c6-s1b-green2-20261201.log`. Source/code frozen for independent review and full run after this checkpoint.
4. Full backend command, from the isolated backend cwd, using the existing proxy-scrubbing project-venv wrapper:
   `bash /tmp/crf-c6-s1a-pytest-20261129.sh --cov=src --cov=main --cov-report=term-missing:skip-covered --cov-report=json:/tmp/crf-c6-s1b-full-coverage-20261201.json`
   → **3325passed/1skipped/3050warnings**,526.56s, exit0. Log `/tmp/crf-c6-s1b-full-20261201.log`; JSON at the command path. The only skip is `test_design_quick_scale.py`, default-off and explicitly not F2 acceptance. No F2 marker inherited or enabled.
5. `python -m ruff format --check backend` via project venv → **259 files already formatted**. `python -m py_compile` on the six changed files → passed. No lint/type checker beyond existing format/compile configuration is claimed.

Warnings include the existing Starlette/anyio deprecation and short-HMAC synthetic C2 fixture keys; no production secret was read or changed. They are not hidden or claimed eliminated.

### Comparable Coverage — Corrected Labels

Main parsed the original `/tmp/crf-c6-continuation-hardening-coverage-20261130.json` and the new full-run JSON and compared integer cross-products:

| Scope | Historical | Current full run |
| --- | --- | --- |
| All (`src` + `main`) |12770/13986 =91.305591%|13015/14232 =91.448848%|
| `src/` only |12587/13769 =91.415499%|12832/14015 =91.559044%|

Both exceed80% and are nondecreasing. Earlier boards used the word `src` for the combined12770/13986 statistic; the immutable evidence remains unchanged, and these labels are the correction. New reader117/118 statements (99.152542%), new DTO76/76 (100%) at the original full-run checkpoint. The then-uncovered missing-comparison refusal is covered by the later closure regression below, without a production behavior change. No branch-coverage claim.

## Frozen S1b-1 Code at Full Run / Review

| File | SHA256 |
| --- | --- |
| `backend/src/config.py` |fe5ef6abd1e559922f482369b27276e8054bb3dedd31f22128452b150107e4e7|
| `backend/src/routers/design_baselines.py` |abad8948f87ec65e509a12c405676f8f344e8886b7d61789e3dcdd48acf1eae7|
| `backend/src/services/design_quick_reader.py` |0008168ae8d1dacc1c56b2160ca825c0e95df4ea0a934473f216121f37fcc09c|
| `backend/src/schemas/design_quick_history.py` |1b9b294c28915dc9a32547dc38a09ef3b5ce143076c80cedb1987fa147ea6a99|
| `backend/tests/test_design_quick_reader.py` |e4e1a5c37c3640520f13800898c7a3a8a8ee7ac0ca993dba8081ed54e5019524|
| `backend/tests/test_design_quick_history_api.py` |5fa058d6ba79b935a65758fb0cd8ad92e40a4f5807dc66f257fdb0a53f66f7f3|

Main made no code/test edits during the full run; only subsequent documentation changes. These current hashes identify the reviewed candidate, not a retroactively captured performance source manifest. The original seven S1a production files and four measurement tools remain outside the write scope; recheck their digests at final acceptance.

## Documentation / Contract

README zh/en, root/backend module pointers and `.claude/index.json` now describe backend reads without claiming UI, cleanup or a producer. API/default/error/test bodies live once in cross-stack §18's seven-part `C6 S1b Read Extension`; §19 keeps the original UI/report formal-only while linking the new composed reads. Database guidelines point to that owner. After the extension, G0 C18=1498–1646/28928B (remeasured after the recorded/config compatibility clarification), C19=1647–1715/13095B, C9m=1774/386B; each full chunk remains<=32768B. Current handoff/implementation-context coordinates are synchronized, and represent the uncommitted C6 worktree, not main.

## Completed Static / Document Checks

- `git diff --check` and explicit no-index whitespace checks for the three active untracked phase boards passed. `task.py validate` now passes7/7 entries in each manifest after adding this current board; earlier6/6 results are historical.
- Main verified all23 PRD requirement/acceptance rows unchanged against HEAD, new index entries resolve, root CLAUDE remains31256 characters/32555 UTF8B and G0 C18/C19/C9m actual byte ranges match. No tooling/injection limit was patched.
- All18 pre-S1b captured product/test digests remain unchanged, covering the original S1a seven production files and observation tools; main remains clean at ef40884. New S1b config/router/services/schema/tests are the declared separate scope.
- Local `gitleaks stdin --config .gitleaks.toml --redact --no-banner` over the current tracked diff and allowed new deliverable files scanned463627 bytes with0 findings. This is a source-deliverable scan, not a rescan or rewrite of the diagnostic's preserved49-source-hash raw findings and not a whole-repository secret-free claim.
- Project-venv `importlib.util.find_spec('bandit')` returned absent. **Bandit was not run due to the existing environment**, and no dependency was installed; structured main security review plus the pending independent review are reported separately, not as an automated Bandit pass.

## Candidate Small Evidence Backup

Before independent acceptance, main exclusively captured the six frozen code/test files, relevant docs/context, actual RED/GREEN/full logs and coverage JSON plus tracked production patch at `~/.local/state/crf-editor/c6-s1b-evidence/2026-12-01-read-candidate-v1/`: **30 payloads/1572892 bytes plus manifest**, SHA256 `13cf20afadbb5b8a94afff2a36b170ab9a5c7a2c40b2ac413140ff003db11093`. Every source/copy digest and new0600 files/0700 directories/fsync was verified; source/status/main unchanged during capture. No DB, real config/credential/business data, old large roots or private diagnostic artifacts were copied. This is a local candidate backup, not off-host recovery, independent acceptance, a secret scan or F2 proof; later board/log updates are not in that immutable capture. Original test logs were ordinary pytest console captures; exclusive-creation claims apply to the backup copies, not retroactively to their creation.

## Actual Independent Review / Accepted Closure

Fable's actual-code review18a819e5 reports zero blocking findings, low L1 (recorded ambiguity), optional performance/representation observations and seven test gaps. The subsequent fingerprint/log/JSON check matches all six original candidates and confirms3325/1 and117/118 reader statements; it is artifact verification, not an independent test rerun. The old §19 formal-only API wording was already corrected before that follow-up. No peer message supplies new permissions.

Main selected the non-behavior-changing L1 remedy: recorded is bookkeeping-row presence, possibly sequence-highwater-only, not a capture/cleanup/round outcome. Two DTO comments and the normative contract/README zh/en now state that clients inspect separate nullable outcome codes; highwater-only and empty-round assertions fix this semantics. The same docs also disclose that a previously ignored unrelated/misspelled design_history config section now fails startup. No real configuration was inspected.

Closure tests add missing/foreign comparison in both directions, detail-query rejection, real-WAL global reauthorization (status/policy role/auth_version), strict-age ±1us/equality for both origins, metadata-only status SQL and maximum-valid-offset paging. O1/O2 query/table optimization, unrelated existing issues and O3 active-pin/exact-second-boundary validation remain deferred, not verified away. No runtime behavior or S1a structure changed.

### Closure Commands / Evidence (not a second full suite)

- `bash /tmp/crf-c6-s1a-pytest-20261129.sh tests/test_design_quick_reader.py tests/test_design_quick_history_api.py -q --tb=short --cov=src --cov=main --cov-append --cov-report=json:/tmp/crf-c6-s1b-review-coverage-20261201.json` → **101passed/131warnings**,38.70s; log `/tmp/crf-c6-s1b-review-tests-20261201.log`. Existing-behavior assertions passed first; this is not a new RED cycle.
- The first format check reported two test signatures needing formatting and stopped its command chain. Main formatted only this test file, then reran format (**259formatted**), compile on the two changed files and actual delta/security self-review. The four S1b production ASTs match the original full-run candidate exactly; only two DTO comments differ. Reader/config/router/unit-test SHA values remain the original table's values. Current DTO SHA256 `eac02051d07922b3ec53da99581c6a437ed8c773c3a42858e6873a019a79625f`; formatted API-test SHA256 `3a3f81cf6c137ba28d4050773310a13b23d63df15f00d9574779966f5af24f90`.
- Same focused command after formatting, JSON `/tmp/crf-c6-s1b-review-final-coverage-20261201.json` → **101passed/131warnings**,36.06s; log `/tmp/crf-c6-s1b-review-final-tests-20261201.log`. Appended coverage is **all13016/14232=91.455874%, src12833/14015=91.566179%, reader118/118 and DTO76/76**. This combines the original3325-test full run with focused closure execution; do not claim a new full3337-test run or overwrite the original full JSON/log.
- Task contexts7/7 each,23 owning PRD rows, four index paths, root31256chars/32555B and active-record<20000 checks passed. The first hash probe selected the wrong manifest prefix, and the second included intentionally changed backend documentation; the isolated code/test inventory then verified all18 original S1a product/tool hashes unchanged. These were metadata-probe errors, not failed code tests or source drift. Main remains clean at ef40884.
- Current C18=1498–1646/28928B, C19=1647–1715/13095B and C9m=1774/386B are synchronized in all four G0 routing references. Current local redacted deliverable scan (tracked diff plus26 allowed new source/test/task files) scanned453392B with0findings; log `/tmp/crf-c6-s1b-review-gitleaks-20261201.log`. This scope excludes immutable archive/private evidence and is not a whole-repository scan or reclassification of the original diagnostic findings.

Fable's bounded delta reviewda1b1927 explicitly closes L1 and finds no supported new defect. It statically reviewed the current fingerprints, tests, DTO and normative/README changes, but did not read the new logs/JSON/backup or execute tests. Its statement that the formatted candidate had never run was stale: the final36.06s101-pass run above occurred after formatting, with the unchanged3a3f81cf test digest; main rechecked both source and final log/JSON bindings. This correction is main's verified execution evidence, not a retroactive independent artifact check. Append semantics were already explicit above. R1–R7 remain optional and nonblocking: pin second-boundary/default-path SQL/extra nullable assertions, offset browser precision, documentation-only recorded visibility, symmetric error-table wording and unmeasured query/table costs. Do not turn these into unrelated fixes or performance acceptance. Main accepts S1b-1 under the existing human scope; S1b-2 still needs its own concrete approach review, and S2 remains closed.

Main completed a new local closure capture at `~/.local/state/crf-editor/c6-s1b-evidence/2026-12-01-read-closure-v1/`: **36payloads/3200984B plus manifest**, SHA256 `e479302f3489ed1eeda81c7fe687502209a3eba3e587ac78a351bff88d2e1aad`. It binds24 current source/docs,11 original/focused/scan artifacts and the tracked production patch. The initial directory-finalization assertion found nine intermediate directories at0755; the outer root stayed0700 throughout. Main inspected their type/identity, tightened only those newly created directories through non-following descriptors, then verified all36 bindings,0600files/0700directories and fsync. No payload/manifest was overwritten. No DB/config/credential/old large evidence was copied. Subsequent board/log acceptance notes are outside this immutable capture.

The final pre-capture deliverable scan `/tmp/crf-c6-s1b-review-final-gitleaks-20261201.log` scanned456218B/26allowed new files with0findings, exit0. Original full-run artifacts and both earlier candidate/pre-S1b backups remain unchanged.

## Remaining Checks / Next Action

- [x] Source approach and D1–D4 accepted, current writer/main/source baseline rechecked, pre-S1b small backup verified.
- [x] RED then75/89 GREEN, full3325/1skip and nondecreasing exact coverage; actual main diff/security self-review and format/compile.
- [x] Fable original actual-code verdict18a819e5:0blocking; six fingerprints/log/coverage artifact check matched. Main documented low L1 without behavior change and fixed its semantics with assertions; no peer grants authority.
- [x] Fable bounded comment/test/doc delta verdictda1b1927: L1 closed/no supported new defect; main corrected the stale format-before-test observation with the already completed final101 run and bindings. Review remained static.
- [x] Final missing/foreign-comparison and bounded review regressions:101passed after formatting; separately appended coverage, not a new full run.
- [x] Final doc/task/PRD-ID/G0/path/index/diff checks, local redacted source scan, immutable36-payload closure capture and unchanged18 original S1a/tool/main checks; later board/log descriptions explicitly outside capture.
- [x] Main accepts S1b-1 only. S1b-2 remains unimplemented; next is its concrete pure cleanup-preview plan/review, not S2 or real policy-save. C6 remains in_progress and no Git/production/deletion authority follows.

Next bounded approach board: [s1b-preview-plan.md](./s1b-preview-plan.md), currently review-only with no S1b-2 implementation. This accepted read-slice record remains the source/evidence handoff, not the next code-start instruction.

Not run: new scale/performance/clock/native-production experiments, frontend/browser/desktop/Word visual acceptance, adapter E2E or production operations. Bandit availability/structured-check reporting must distinguish actual environment checks from executed scans; no dependency installation is authorized. No commit/merge/push/task archive/branch or worktree removal/deploy/cleanup.
