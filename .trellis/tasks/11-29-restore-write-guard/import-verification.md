# RWG Minimal Import Repair — Verification

## Authority / Scope

Human explicitly approved the recommended minimal BEGIN IMMEDIATE repair on2026-11-29, including template-source IO under the database-wide writer and contention up to the existing5000ms busy timeout. Same RWG task/worktree/branch; no C6, rollout, real-data, browser provisioning, dependencies/runners, Git or removal authority.

One backend writer owns only `services/import_service.py`, `services/docx_import_service.py`, `tests/test_restore_write_import_races.py`, `tests/test_restore_write_imports.py`. Main owns documentation/final acceptance. Fable reviews only; no temporary comparison files are authorized.

## Decision / Existing Baseline

- Main checked both execute/auth/session call sites. Fable's narrow review finds router auth handoff unnecessary for this cached-ID defect; main retains the four-file slice, not the proposed router expansion. Existing admission-time auth/owner revocation windows remain pre-existing behavior, not a claimed new lock-internal authorization guarantee. The19+26 gated writers are unchanged.
- Word parses once outside the writer, then column-selects the current effective multiselect policy. Missing project/changed policy uses existing ValueError→400 and upload cleanup, never lock-internal parse or auto retry.
- Existing caller physical transactions remain caller-owned. No service commit/rollback/savepoint/expire-all/refresh. Real file/WAL evidence is required for both existing-writer rollback and stale-DEFERRED-snapshot upgrade refusal; do not rely only on the DBAPI transaction flag.
- Original semantic assertions were reconfirmed unchanged:2 failed/2 passed in1.50s; `/tmp/rwg-import-fix-red-20261129.log`. Prior frozen full result2925 passed/2 failed, raw12457/13679; see `verification.md` for previous RWG evidence and browser/optional limits. These are RED baselines, not repair acceptance.

## Current Status

**CODE / API / COMPONENT VERIFICATION PASSED.** Main's one frozen full run completed:2944 passed/2933 warnings in450.13s; raw coverage12472/13688=91.116306253653%,≥80% and nondecreasing versus both recorded baselines. Independent Ruff240 and236/236 pre/post/current hashes passed; Fable's4/4 reviewed hashes still match. All24 import cases pass in both targeted and full runs, closing LOW-1. The confirmed cached-ID blocker is resolved within this bounded evidence. No browser/desktop/C6 restore/production acceptance, C6 start or Git lifecycle authority follows.

Main synchronized canonical §17's required physical admission, caller ownership, Word column-policy/400 cleanup, error matrix and real-WAL assertion points. Existing business flush calls remain allowed; no admission-time flush or transaction reset is added. Current G0 ranges: C17a1286–1321/8459B and1322–1357/27730B; C17b1358–1497/22585B; C18 1498–1599/20900B; C19 unchanged body1600–1668/13001B; C9m1727/386B. Handoff and both manifests match. These are contract/documentation updates, not runtime repair evidence.

Required evidence: original binding regressions; real BEGIN before target context with no earlier import DML; Word parse without writer ownership; both policy-change directions with zero imported graph and original upload cleanup; post-DML rollback/lock release; caller-writer rollback; stale read-snapshot refusal; related/full comparable backend tests, independent Ruff, exact frozen hashes and actual-diff/security review.

## Interim RED / GREEN — Not Frozen Acceptance

- Expanded RED:9 failed/13 passed/38 warnings in6.08s; `/tmp/rwg-import-fix-expanded-red-20261129.log`. Main checked the actual failure summary and policy/missing-target traces. Failures are the original two semantic bindings, two absent physical-BEGIN witnesses, two competing-writer timeout witnesses, both policy-change directions returning200, and missing target reaching an FK error rather than the specified ValueError. This is not a fixture failure.
- First GREEN:22 passed/38 warnings in35.14s; `/tmp/rwg-import-fix-targeted-green-20261129.log`, actual summary checked by main. This preceded same-policy, missing-target zero-DML and template-source-read lock strengthening; it is not the final frozen-run evidence.
- Main inspected both actual product diffs: only three inline admission lines in the template service and six admission/column-policy lines in the Word service. `Project.db_type` is non-nullable in the model; the scalar column query does not reuse the cached ORM Project. No router, schema, HTTP DTO, auth handoff or service transaction completion was added.
- The worker's real stale-DEFERRED case reports zero explicit service commit/rollback calls and a locked first import DML. SQLAlchemy's failed flush can itself end the physical transaction; its failed logical transaction still needs the caller's actual rollback. Do not call every pre-existing physical transaction a writer or claim the service keeps a failed physical transaction open. Final actual-test-delta review and current full verification are complete below.

## Frozen Delta / Main Integrity Check

Main read all four exact stage patches and the current service/context/rollback assertion points. A read-only hash/AST/diff check independently confirmed232/232 backend source/test files outside this slice match `/tmp/rwg-backend-post-review-20261129.sha256`; all four pre-slice snapshots match that same manifest; every stored patch hunk matches the actual before→current diff; all4 original test functions, including their decorators, are AST-identical. No old test assertion was deleted/relaxed. This main actual-diff/security pass is self-review, not Fable's independent verdict.

| Frozen file under `backend/` | Main-verified SHA256 |
|---|---|
| `src/services/import_service.py` | `a9054525c9627aa4065a4ccba019f7a0a2fa6814e6a54929484357a4088186d9` |
| `src/services/docx_import_service.py` | `d5e5f5232817ac10b36b14d1277abd5f638d37f46f43e82d2a1729484ef374cd` |
| `tests/test_restore_write_import_races.py` | `b5dab5bf2a8b44bc13acbee8d9a899d9d74a51dd1e08bdfb110e143f3031c169` |
| `tests/test_restore_write_imports.py` | `9464e4aa7d69af15923fd98837f673d299f4405dd3eab8d5772a739d81a312d8` |

Formal worker manifest `/tmp/rwg-import-fix-candidate-20261129.sha256` has been read by main and matches all four values above. Patches: `/tmp/rwg-import-fix-delta-{import_service.py,docx_import_service.py,test_restore_write_import_races.py,test_restore_write_imports.py}.patch`. Before snapshots use `/tmp/rwg-import-fix-before-<filename>`. Fable reviewed this exact candidate, repo/data read-only, without file-writing probes or duplicate pytest runs. The completed related handoff was recovered from disk. Main completed the remaining full/coverage/Ruff verification after the worker became unreachable; its original targeted/related runs were not duplicated. Any future source/test drift invalidates this freeze.

## Independent Fable Delta Review

- Delivered for the four frozen hashes above:4/4 match; no supported introduced CRITICAL/HIGH/MEDIUM code issue or other actionable code defect. Fable inspected actual services/tests, patches, call sites, policy/model/migration, error/finally mapping, §17 and logs. The two routers, dependencies and database remain unchanged. AST equality was main's independent check, not a separately rerun Fable AST claim.
- **LOW-1 — verification gap, now closed by recovered runtime:** Fable correctly noted the original22-case logs did not run the final template-source-lock and other→太美 controls or establish the strengthened missing-target zero-DML assertion. Main independently counted15+9 static cases, then recovered `/tmp/rwg-import-fix-targeted-green-v2-20261129.log`:24 passed/42 warnings in36.25s, both complete files, with the same four hashes. That completed log—not the static count or initial22—is the evidence for closure. No new pytest/collect-only run was needed.
- Nonblocking optional observations, not implemented: the post-DEFERRED writer-admission check alone cannot prove a read snapshot released (the actual driver-state assertion does); policy400 rollback has no dedicated released-lock assertion, while the shared500 rollback path has one; policy RED proves required refusal, not a separately demonstrated wrong-multiselect graph. Existing auth/owner/lifecycle windows, accepted IO/contention/generic500 limits remain disclosed, not newly introduced blockers.
- Review performed: read-only hashes/diff/source/patch/log checks, reusing earlier pure-memory probe/diff evidence; no new probe, pytest, collect-only, coverage, Ruff, full/related suite or browser. This review wrote no files; earlier `/tmp/.rv_profile.cmp` and `/tmp/.rv_guard.cmp` remain untouched. It grants no implementation/deployment/Git/cleanup authority.
- Worker has supplied the actual first command in the original pending chain: `cd backend && <venv-python> -m pytest tests/test_restore_write_import_races.py tests/test_restore_write_imports.py -q --tb=short`, output `/tmp/rwg-import-fix-targeted-green-v2-20261129.log`. It names both complete frozen files without `-k`, marker/path exclusions, skip or xfail. `-q` supplies no per-node verbose evidence; do not pretend otherwise. The command is worker-supplied provenance, and main has now read its completed24-pass output plus the completed related-regression log. No live log was polled and no duplicate targeted/related run was started.
- Closure condition satisfied: same-hash targeted/full runtime includes all24 cases without exclusion or weakened assertions; full comparable coverage, independent Ruff and pre/post/current integrity checks pass. No code change was requested by LOW-1 or optional notes.

## Completed Frozen Regressions / Verification Takeover

- Actual complete frozen files: `/tmp/rwg-import-fix-targeted-green-v2-20261129.log`, **24 passed/42 warnings in36.25s**. Its24 dots and final summary were read by main; no skip/xfail/deselection was reported. This closes Fable LOW-1 without changing any test.
- Actual original related run: `/tmp/rwg-import-fix-related-regression-20261129.log`, **561 passed/720 warnings in137.83s**, read in full by main. The log covers import selection/contract/error mapping, project import, isolation/subresource/permission guards, C4 revision boundaries/transitions, C2 baselines/history and Agent access/exports/authoring/shared changes/read/edit. The precise original path-list command was not delivered before the worker disconnected; report the recovered result and file-family evidence, not a fabricated command.
- On human continuation, `ListAgents` showed no reachable worker/reviewer; `pgrep -f '[p]ytest'` found no remaining test process, and a task-scoped artifact inventory found no new full-run result. Main rechecked frozen4/4 and prior236/236 source/test/fixture hashes before starting one full run. The first inventory assertion omitted the old manifest's3 JSON fixtures, failed safely before testing, and was corrected to include them; no candidate drift or test failure resulted.
- Existing tools verified: Python3.10.21, pytest7.4.4, Ruff0.16.10. Existing pytest.ini has no test-selection addopts, inherited `PYTEST_ADDOPTS` is empty, and conftest redirects DB/config/uploads before main import. The one-shot external wrapper unsets six proxy variables and forces background jobs off; no credentials/config/real data are read.
- Main's completed full command: `cd /home/decade/crf-editor-c6-safety-plan/backend && <venv-python> -m pytest --cov=src --cov=main --cov-report=term-missing:skip-covered --cov-report=json:/tmp/crf-rwg-import-final-DanWF5/coverage.json`. Independent format command: `<venv-python> -m ruff format --check .`, run even if pytest fails, with separate exit codes.
- Completed evidence directory `/tmp/crf-rwg-import-final-DanWF5/`: `run.sh`, `before.sha256`, `pytest.log`/`coverage.json`, `ruff.log`, `after.sha256`/`integrity.log`/`status.json`. Background task `b1vpbez25` completed exit0; status.json records pytest0/Ruff0/integrity0 separately. Main read only the completed outputs and independently recomputed raw coverage/current hashes; no live-log polling or duplicate full run.
- Bandit availability rechecked: not installed; no dependency was added. Browser/Sortable/restore/production/Git/cleanup restrictions remain unchanged. Earlier evidence files and temporary artifacts are retained, not removed.

## Final Verification / Bounded Acceptance

| Check | Actual result |
|---|---|
| Full backend, no selection filters |2944 collected/2944 passed,2933 warnings,450.13s; exit0 |
| Frozen import files in full output |15 race cases +9 import cases passed; no test skip/xfail/deselection reported |
| Backend coverage, original baseline |12227/13478 (90.71820744917643%) →12472/13688 (91.116306253653%) |
| Backend coverage, pre-import RED tree |12457/13679 (91.066598435558%) →12472/13688; integer cross products pass |
| New product lines |9/9 executed according to raw coverage; no claim that every pre-existing module individually exceeds80% |
| Independent Ruff format check |240 files already formatted, exit0 |
| Before/after/current integrity |236/236 identical; exact Fable-reviewed import hashes4/4 unchanged |
| Frontend reused same-hash v5 |node1150, components1163, lint0 errors/3185 warnings, build passed; no new frontend run |

Main rechecked all11 reviewed frontend product hash prefixes and raw v5 coverage: statements8729/9786, functions2486/2737, branches6608/8039, lines7483/8063; each≥80% and integer-nondecreasing from the same original baseline. No baseline lint count exists, so not all3185 warnings are asserted pre-existing. Backend warnings remain visible, including short synthetic-test HMAC/deprecation warnings; no warning gate was suppressed. The coverage report's42 fully covered files are omitted only from its table, not skipped tests.

Final main acceptance covers RWG-R1–R8/AC1–AC7 in the approved code/API/component/synthetic-WAL scope: exact19/26/22 partition and12 coherent reads, original-seed frontend authority, profile transaction/file behavior, rotation primitive/C2 handoff and additive-import preservation/concurrency. Fable's independent reviews and the actual-diff/coverage/integrity evidence close the introduced findings and confirmed cached-ID blocker. No unresolved supported must-fix code finding remains within that scope. The task stays `in_progress` pending separately requested lifecycle wrap-up; C6 stays `planning`, with no engine/start/rollout implied. Live authenticated browser/Sortable/desktop, real restore journey, external-caller rollout inventory and production/max-size contention timing are not established. Existing import admission-time auth semantics and accepted writer/generic500 limitations remain, without an auth/HTTP expansion.

## Documentation Checkpoint

- `git diff --check`: passed; main inspected the actual new import contract and bilingual README/module/index diffs. README zh/en explain additive import, policy-change reupload and the accepted contention limit without claiming final acceptance. All4 import product/test index paths exist; root context31081 Unicode characters (<40000).
- `python3 ./.trellis/scripts/task.py validate .trellis/tasks/11-29-restore-write-guard`: implement/check5/5 passed.
- Same validation for `11-15-periodic-design-snapshots`: implement/check6/6 passed.
- Read-only structure check: all8 requirement IDs/all7 acceptance IDs retained;14/14 C-range byte counts match their actual source and are≤32768B; both five-entry RWG manifests resolve existing paths. RWG remains `in_progress`, C6 `planning`; main checkout stayed clean.
- At the original documentation checkpoint, main ran no code tests and the backend worker owned RED/GREEN/related verification. After the completed logs were recovered and the worker was confirmed unreachable, main took over the remaining single full coverage/Ruff run as recorded above; no duplicated implementation or targeted/related run.

Retain the accepted contention limitation and unmeasured production/max-size timing. No warning-only handoff or automatic C6 start.
