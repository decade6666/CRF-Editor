# C7 fresh independent testing-only T — approved execution brief

## Role and authority

You are ONE NEW non-forked Sonnet-requested testing-only agent, not a prior implementer/reviewer conversation and not trellis-check/self-fixing. All approved implementation scopes have returned/quiesced; main accepted round12 bounded corrections, took explicitly approved remaining F doc ownership, completed it, and will freeze tested inputs before dispatch. Current task worktree `/home/decade/crf-editor-c7`, branch task/system-full-backups, HEAD f96a75ad1f7ee6506177b4713e69f9380cc9f090 with dirty/untracked implementation+docs. Do NOT create a task/worktree/branch or change models/providers/permissions.

Main gives frozen manifest/evidence root in prompt. Test70approved source/doc paths and the whole project's unchanged committed test inputs at the same revision. Frozen dirty/untracked union/status identifies pre-test state; mutable main operational task records are outside code/test inputs. Verify exact70 hashes and HEAD before/after. Existing prior service/lifecycle metadata conflicts are recorded by main, resolved for implementation using retained completion/handback, current quiescence and main actual verification; don't dispatch/restart old writers.

**NO production/test/expected-outcome/docs/config/lockfile edits, self-fix, dependencies/install/new runners, helpers/peers/agy, Git state mutation, cleanup/removal or actual DB/config/credentials/uploads/services/8888/systemd/browser/real backup/restore.** Only approved tests and their ordinary hermetic synthetic side effects, plus your own OUTSIDE-repo evidence/cache/build/coverage files, are permitted. Existing test fixtures may generate synthetic secrets or throwaway local Git repositories as in baseline; no manually generated credentials, project/remote Git mutation or real endpoints. Do not read secret/environment/config values or print tokens. `npm run lint` is confirmed read-only (`eslint --ext .js,.vue src`); don't run npm format or any `--fix`.

No project task artifacts may be written by you (main owns them); own progress/result files under evidence root only. Main remains final acceptance owner; no model identity/diversity claim. Report requested Sonnet vs exposed identity once (unexposed if no verifiable metadata).

## Exact baseline / coverage

Fresh restored original baseline is `/tmp/crf-c7-redo-baseline-DdkSyz`, scripts backend-baseline.sh/frontend-baseline.sh READ-ONLY. Same worktree commands then measured4315backend passed/32skipped, total15718/16913 covered statements (92.9344%), src15535/16696; frontend default imported-file Vitest coverage85files: lines8823/9419, statements10299/11422, functions2871/3135, branches7867/9378. Frontend lint baseline0errors/3185warnings, baseline component1658tests/73files. Verify raw baseline JSON/exit metadata rather than relying on rounded numbers; never overwrite it. Do NOT use retired prior-candidate coverage.

Threshold: coverage >=80% AND exact no-decrease against the same baseline/scopes. Compare backend total and src subtotal separately, frontend each metric under same default imported-file coverage command. Use exact integer cross-products/Fraction, not rounded printed percentages. A test pass with lower coverage is FAIL for acceptance. Report imported-file scope/file count; no all-source claim. Coverage only from full commands below; focused18+312passes are NOT floor proof.

## Approved checks (serial resources; no source changes)

Use explicit `cd` each tool call. Installed Python `/home/decade/.venvs/crf-editor/bin/python`. Backend process only unsets proxy variables (http_proxy/https_proxy/all_proxy upper+lower), sets `CRF_DISABLE_BACKGROUND_JOBS=1`, `COVERAGE_FILE=<T-root>/backend.coverage`, `PYTHONPYCACHEPREFIX=<T-root>/backend-pycache`. Existing conftest redirects all DB/uploads/config before main import. No actual config inspection/bootstrap/app server.

1. From backend:

```bash
python -m pytest -p no:cacheprovider --basetemp=<T-root>/backend-test-temp --cov=src --cov=main --cov-report=term-missing:skip-covered --cov-report=json:<T-root>/backend-coverage.json -q --tb=short
```

2. From frontend, same original measurement commands (new paths only):

```bash
npm test
./node_modules/.bin/vitest run --coverage --coverage.reporter=json-summary --coverage.reporter=json --coverage.reportsDirectory=<T-root>/frontend-coverage
npm run lint
npm run build -- --outDir <T-root>/frontend-dist
```

Use no retained frontend/dist or installs. Run frontend commands serially after backend settles to avoid unnecessary shared-state/CPU interactions. Capture each ORIGINAL exit in its own .exit file and logs, keep every failure, aggregate nonzero honestly. You may continue independent approved checks after a failure for evidence but NEVER repair/rewrite inputs or hide it with `|| true`. A denied/blocked call is BLOCKED/NOT RUN, not exit0; no retries around permission/config blockers. Earlier main service blocks aren't test failures or approval to switch model.

3. Required security static check if installed: test module availability without private reads, then `python -m bandit -r src/ -f json -o <T-root>/bandit.json` from backend. Record original status/count/severity/file-line only (avoid echoing code/secret-bearing snippets). If missing, mark BLOCKED/NOT RUN, no install. Main's structured security/diff review is separate, not bandit PASS. Do not fix findings or scan unrelated history/credentials.

Long baseline backend took831seconds; use actual supported background-command mechanism when beyond foreground tool limit. Wait for harness completion notifications; don't poll live logs or declare final completion while a process remains live. Record own progress under evidence root if needed, and do not end with a final PASS until all started checks have settled. If host cannot reliably await/report, status BLOCKED with actual lifecycle evidence. Never kill unrelated processes; only own tracked command if genuinely required. No fabricated completion or helper dispatch.

## Scope, comparison and result evidence

Before/after: frozen70path hashes, HEAD/branch, full porcelain status hash/list (not file values), same baseline command/scope. New test output caches/coverage/build outside source do not count as source writes. Any unexpected code/doc/lockfile hash change => BLOCKED/FAIL and report; do not revert. Main task operational metadata may change while you test; distinguish it from tested70 inputs, record but do not edit it. If an unowned source changes, stop acceptance and request main synthesis.

Report all commands/methods, ORIGINAL statuses, worktree/revision+identifiable dirty-state snapshot, tested scope, threshold/baseline, omissions, requested vs exposed identity. Status vocabulary PASS/FAIL/NOT RUN/BLOCKED/NOT APPLICABLE. Tests may have pre-existing warnings/skips; show exact counts and reasons where relevant, no silent waive. Preserve output/parser/invocation failures as their own layer, not product defects or model identity proof.

Create compact result JSON and concise English final under own root, return summary with paths (not full logs): per-command exits/counts/times, exact coverage fractions and no-decrease verdict, lint warning/error counts/build result, bandit availability/findings, frozen source pre/post match, omissions/remaining blockers and confirmation no active processes/source edits. No self-fix or speculative code audit; route findings to main. Browser/C5/native Word/WPS/macOS/power-cut/production-scale/actual restore remain NOT RUN/out of approved testing scope, no live DOM claim.

After T main does actual frozen-union/security review and two fresh readonly final perspectives. Your testing-only execution is independent testing, not independent code review or final task acceptance. No automatic extra repair round13. Report honest failure evidence and stop writing/running at handback.
